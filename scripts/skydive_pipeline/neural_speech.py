"""Local synthesis using four pinned Supertonic 3 ONNX graphs and fixed presets.

The graph interface is documented in docs/voices.md. Text and PCM stay in this
worker. No microphone, network or system volume changes are involved here.
"""
from __future__ import annotations

from functools import lru_cache
import json
import math
import re
import unicodedata

from . import neural_catalog as catalog, neural_pack as pack, speech_cache
from .live_voice import Voice, safe_line

RATE = 44100
STEPS = 6


def _check(stop):
    if stop.is_set():
        raise InterruptedError


_PUNCTUATION = str.maketrans({
    "‘": "'", "’": "'", "ʼ": "'", "“": '"', "”": '"', "„": '"',
    "‑": "-", "‐": "-", "–": "-", "—": "-", "−": "-",
})


def _ids(table, text, language):
    sentence = unicodedata.normalize("NFKD", text).translate(_PUNCTUATION)
    if sentence[-1] not in ".!?。؟।":
        sentence += "."
    tagged = f"<{language}>{sentence}</{language}>"
    if len(tagged) > 400:
        raise ValueError("Text too long")
    codes = [table[ord(c)] if ord(c) < len(table) else -1 for c in tagged]
    if min(codes) < 0:
        raise ValueError("Unsupported voice character")
    return codes


@lru_cache(maxsize=1)
def _index(root):
    config = json.loads(pack.asset(root, "onnx/tts.json"))
    if (config["ae"]["sample_rate"], config["ae"]["base_chunk_size"],
            config["ttl"]["latent_dim"], config["ttl"]["chunk_compress_factor"]) != (RATE, 512, 24, 6):
        raise ValueError("Unexpected voice configuration")
    return json.loads(pack.asset(root, "onnx/unicode_indexer.json"))


def _graph(root, key):
    # Cache only the verified graphs, never text, PCM or per-request run options.
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    # Never pass a path to the runtime. Load the exact bytes that were verified.
    data = pack.asset(root, "onnx/" + key + ".onnx")
    return ort.InferenceSession(data, sess_options=options, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def _duration(root):
    return _graph(root, "duration_predictor")


@lru_cache(maxsize=1)
def _decoder(root):
    # Only after the duration check. Verify the largest graph alongside the
    # other two. No threads, samples or per-turn options survive in this cache.
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="skyuse-voice") as worker:
        estimator = worker.submit(_graph, root, "vector_estimator")
        encoder = _graph(root, "text_encoder")
        vocoder = _graph(root, "vocoder")
        return encoder, estimator.result(), vocoder


def _shape(raw, volume):
    """Keep short margins around the first and last audible frames. Keep internal pauses."""
    import numpy as np

    if not 0 < raw.size <= RATE * 25 or not np.isfinite(raw).all():
        raise ValueError("Invalid synthesized signal")
    block = RATE // 200
    view = raw[:raw.size // block * block].reshape(-1, block)
    energy = np.mean(view * view, axis=1)
    active = np.flatnonzero(energy > 0.001 ** 2)
    if not len(active):
        raise ValueError("Empty synthesized signal")
    start = max(0, int(active[0])*block - RATE*35//1000)
    end = int(active[-1]+1)*block + RATE*90//1000
    signal = raw[start:end].copy()
    edge = min(len(signal)//2, RATE//250)
    fade = np.linspace(0, 1, edge, dtype=np.float32)
    signal[:edge] *= fade
    signal[-edge:] *= fade[::-1]
    peak = float(np.max(np.abs(signal)))
    signal *= min(3.0, .86/max(peak, .001))*volume/100
    return np.rint(np.clip(signal, -1, 1)*32767).astype("<i2").tobytes()


def render(text: str, voice: Voice, ui: str, stop):
    """Synthesize a single short reply. Caller owns the playback lock."""
    _check(stop)
    if (not isinstance(voice, Voice) or voice.mode == "off" or not safe_line(text, 240)
            or not catalog.supported(voice.lang(ui)) or voice.name not in catalog.NAMES
            or not pack.installed()):
        return None

    # Supertonic can fuse comma-separated short words or drop a second
    # sentence. Synthesize the complete units, then open a single stream.
    language = voice.lang(ui)
    if text.strip() == voice.acknowledgment(ui) and len(text) <= 64:
        # Keep the user's language for both halves of a short acknowledgement.
        text = re.sub(r"(?<=\w)[,，]\s*(?=\w)", ". ", text)
    sentences = re.split(r"(?<=[.!?。！？])\s+(?=\w)", text)
    parts = [(part, language) for part in sentences]
    audio = []
    for part, lang in parts:
        _check(stop)
        result = _render_part(part, voice, lang, stop)
        if result is None:
            return None
        audio.append(result)
    gap = bytes((RATE * 95 // 1000) * 2)
    pcm = gap.join(audio)
    if len(pcm) > 2 * RATE * 25:
        return None
    return speech_cache.Reply(pcm, rate=RATE)


def _render_part(text, voice, language, stop):
    import numpy as np
    import onnxruntime as ort

    folder = pack.directory()
    slot = catalog.NAMES[voice.name]
    data = json.loads(pack.asset(folder, "voice_styles/" + slot + ".json"))
    tokens = _ids(_index(folder), text, language)
    stop.run_options = ort.RunOptions()

    def apply(graph, **params):
        _check(stop)
        return graph.run(None, params, stop.run_options)[0]

    def style(key):
        item = data[key]
        return np.asarray(item["data"], dtype=np.float32).reshape(item["dims"])

    common = dict(text_ids=np.asarray([tokens], dtype=np.int64),
                  text_mask=np.ones((1, 1, len(tokens)), dtype=np.float32))
    speed = 1.05 * (1.055 ** voice.rate)
    _check(stop)
    seconds = float(apply(_duration(folder), style_dp=style("style_dp"), **common).item()) / speed
    if not .08 < seconds <= 25:
        return None
    _check(stop)
    encoder, estimator, vocoder = _decoder(folder)
    samples = int(RATE * seconds)
    length = math.ceil(samples / 3072)
    style_ttl = style("style_ttl")
    encoded = apply(encoder, style_ttl=style_ttl, **common)
    latent = np.random.default_rng(2145).standard_normal((1, 144, length), dtype=np.float32)
    fixed = dict(text_emb=encoded, style_ttl=style_ttl, text_mask=common["text_mask"],
                 latent_mask=np.ones((1, 1, length), np.float32),
                 total_step=np.asarray([STEPS], dtype=np.float32))
    for step in range(STEPS):
        latent = apply(estimator, noisy_latent=latent,
                       current_step=np.asarray([step], dtype=np.float32), **fixed)
    waveform = apply(vocoder, latent=latent).reshape(-1)[:samples]
    _check(stop)
    return _shape(waveform, voice.volume)


def speak(text, voice, ui, cancelled, timeout):
    reply = render(text, voice, ui, cancelled)
    if reply is None or cancelled.is_set():
        return False
    return speech_cache.play(reply, cancelled, timeout) is True
