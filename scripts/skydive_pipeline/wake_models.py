"""Optional local speech model adapters shared by recognition and diagnostics."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sys

from . import live_voice
from .voice_matching import normalize


def base():
    return live_voice.settings_path().parent / "voice-trials"


def binding(voice):
    """Use optional model files only for the exact phrase and recognition language."""
    from .studio_launcher import _exists, _check_path
    try:
        file = base() / "wake-models.json"
        _check_path(file)
        if not _exists(file) or file.stat().st_size > 32768:
            return {}
        rows = json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=live_voice._unique)
        if type(rows) is not list:
            return {}
        match, = (r for r in rows if live_voice.valid_word(r["word"])
                  and normalize(r["word"]) == normalize(voice.word) and r["hear"] == voice.hear)
        return match
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return {}


def available(voice):
    """Reuse only an exact binding, otherwise try the pack's own vocabulary."""
    from .wake_keywords import tokens
    row = binding(voice)
    if "sherpa" not in row:
        try:
            pieces = tokens(base() / "sherpa", voice.word)
        except (OSError, ValueError, RuntimeError):
            pieces = ()
        if pieces:
            row = {**row, "sherpa": pieces}
    return row


def asset(row, engine, root):
    """Bounded, local data files only. The profile cannot select Python code."""
    from .studio_launcher import _check_path, _exists
    entry = row[engine]
    name = entry["file"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,110}", name):
        raise ValueError("invalid_model_name")
    path = root / name
    _check_path(path)
    if not _exists(path) or hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        raise ValueError("invalid_model")
    return path


def supports_canary(voice):
    from freefall.audio import local_speech
    return voice.hear in local_speech.MODELS["canary:180m-flash"].languages


@lru_cache(maxsize=1)
def _sherpa():
    try:
        import sherpa_onnx
        return sherpa_onnx
    except ModuleNotFoundError as e:
        if e.name != "sherpa_onnx":
            raise
    # Compatibility with optional model packs installed outside the speech venv.
    runtime = base() / "sherpa/runtime"
    if runtime.resolve() != runtime or not (runtime / "sherpa_onnx").is_dir():
        raise ValueError("trial_unavailable")
    sys.path.append(str(runtime))
    try:
        import sherpa_onnx
        if not Path(sherpa_onnx.__file__).resolve().is_relative_to(runtime):
            raise ImportError("Unexpected local speech runtime")
        return sherpa_onnx
    finally:
        sys.path.remove(str(runtime))


@lru_cache(maxsize=2)
def _spotter(keywords, strict):
    """The native constructor consumes its keyword file synchronously."""
    from tempfile import TemporaryDirectory
    root = base() / "sherpa"
    parts = {k: str(root / (k+"-epoch-12-avg-2-chunk-16-left-64.int8.onnx"))
             for k in ("encoder", "decoder", "joiner")}
    required = [*map(Path,parts.values()), root/"tokens.txt"]
    if not all(p.is_file() and p.resolve()==p for p in required):
        raise ValueError("missing_assets")

    def build(path):
        return _sherpa().KeywordSpotter(
            tokens=str(root/"tokens.txt"), keywords_file=str(path), **parts,
            keywords_threshold=.30 if strict else .20, keywords_score=1.0 if strict else 1.5)

    if isinstance(keywords, Path):
        return build(keywords)
    # Dynamically generated tokens are not a new voice profile. A keyword
    # file is mandatory in this binding. Never persist one in settings.
    with TemporaryDirectory(prefix="skyuse-kws-") as directory:
        path = Path(directory) / "keywords.txt"
        path.write_text(" ".join(keywords) + " @wake\n", encoding="utf-8")
        return build(path)


def keyword(pcm, row, *, strict=False):
    import numpy as np
    # Only internal tokenization returns a tuple. JSON bindings use checked files.
    spec = row["sherpa"]
    keywords = spec if isinstance(spec, tuple) else asset(row, "sherpa", base() / "sherpa")
    spotter = _spotter(keywords, strict)
    stream = spotter.create_stream()
    samples = np.frombuffer(pcm,"<i2").astype("f")/32768
    stream.accept_waveform(16000, np.pad(samples, (3200,12000)))
    stream.input_finished()
    while spotter.is_ready(stream):
        spotter.decode_stream(stream)
        if spotter.get_result(stream):
            return True
    return False


@lru_cache(maxsize=1)
def _wake_models(filename, digest):
    import onnxruntime as rt
    root = base() / "openwakeword-v0.5.1"
    opts = rt.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3

    def model(name, sha):
        data = (root/name).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("invalid_assets")
        session = rt.InferenceSession(data, sess_options=opts, providers=["CPUExecutionProvider"])
        key = session.get_inputs()[0].name
        return lambda x: session.run(None, {key:x})[0]

    return (model("melspectrogram.onnx", "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f"),
            model("embedding_model.onnx", "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f"),
            model(filename, digest))


def open_wake_score(pcm, row, *, for_vote=False):
    """openWakeWord v0.5.1, 16 kHz PCM, 80 ms stride, 16 embeddings per window."""
    directory = base()
    entry = dict(row["openwakeword"])
    root = directory / "openwakeword-v0.5.1"

    def verify():
        return asset({"openwakeword": entry}, "openwakeword", root)

    accelerator = pending = None
    if for_vote and sys.platform == "win32":
        try:
            from . import wake_dla as accelerator
            pending = accelerator.overlap(directory.parent, entry, verify)
        except Exception:
            pass  # Failure to overlap must never skip file verification.
    if pending is None:
        file = verify()
        models = _wake_models(file.name, entry["sha256"])
    else:
        models, verification = pending
    try:
        return _open_wake_value(pcm, directory.parent, entry["sha256"], models, accelerator)
    finally:
        if pending is not None:
            # No score, including a negative or CPU fallback, can escape a failed check.
            verification.result()


def _open_wake_value(pcm, home, digest, models, accelerator):
    import numpy as np
    mel, encode, score = models
    x = np.frombuffer(pcm,"<i2").astype("f")
    spec = mel(np.pad(x, (24000,16000))[None,:]).squeeze()/10+2
    if accelerator is not None:
        try:
            result = accelerator.preselect(home, digest, spec, encode, score, mel=mel)
            if result is not None:
                return result
        except Exception:
            pass  # An optional accelerator must not suppress the CPU check.
    frames = np.stack([spec[k:k+76] for k in range(0,len(spec)-75,8)])[:,:,:,None]
    vectors = encode(frames).reshape(-1,96)
    return max(float(score(vectors[None,i:i+16]).ravel()[0]) for i in range(len(vectors)-15))


@lru_cache(maxsize=1)
def _qwen():
    root = base() / "qwen3-asr"
    if not all((root/n).is_file() for n in ("conv_frontend.onnx","encoder.int8.onnx",
                    "decoder.int8.onnx","merges.txt","vocab.json","tokenizer_config.json")):
        raise ValueError("missing_assets")
    return _sherpa().OfflineRecognizer.from_qwen3_asr(
        conv_frontend=str(root/"conv_frontend.onnx"), encoder=str(root/"encoder.int8.onnx"),
        decoder=str(root/"decoder.int8.onnx"), tokenizer=str(root), num_threads=4, max_new_tokens=54)


def qwen(pcm):
    import numpy as np
    recognizer = _qwen()
    stream = recognizer.create_stream()
    stream.accept_waveform(16000, np.frombuffer(pcm,"<i2").astype("f")/32768)
    recognizer.decode_stream(stream)
    return stream.result.text.strip()


@lru_cache(maxsize=2)
def recognizer(spec):
    from freefall.audio import local_speech
    if local_speech.problem(spec):
        raise ValueError("not_installed")
    return local_speech.Model(spec)
