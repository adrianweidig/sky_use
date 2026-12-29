"""Neutral, offline comparison of a staged openWakeWord preselector.

Run with companion Python -I -B on a Windows ARM64 DLA host. Uses generated
speech in memory only. No live microphone, speaker, recordings, UI, commands,
network, or writes to installed assets. The output is a report, never a grant.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
import ctypes as C
from datetime import datetime, timezone
import itertools
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import perf_counter as clock
from unittest.mock import patch

import numpy as np
import onnxruntime as rt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark_parallel import Activity, background, check, graphics, native_library
from skydive_pipeline import wake_dla as wd, wake_models as wm, wake_signal, wake_windows as ww
from skydive_pipeline.wake_dla_worker import FILES, verify_pack


NAME = "hey_jarvis_v0.1.onnx"
ROW = {"openwakeword": {"file": NAME, "sha256": wd.HEAD}}
MODEL_DIR = "voice-trials/openwakeword-v0.5.1"
ROUTES = ("stock", "cpu_contiguous", "guarded_dla")


def synth(text, index, rate):
    from win32com.client import dynamic
    voice = dynamic.Dispatch("SAPI.SpVoice")
    choices = list(voice.GetVoices())
    matches = [v for v in choices if v.GetDescription().startswith(
        ("Microsoft Hedda Desktop", "Microsoft Zira Desktop")[index])]
    check(len(matches) == 1, "missing_desktop_test_voice")
    voice.Voice = matches[0]
    stream = dynamic.Dispatch("SAPI.SpMemoryStream")
    fmt = dynamic.Dispatch("SAPI.SpAudioFormat")
    fmt.Type = 18  # 16 kHz, signed 16-bit mono.
    stream.Format = fmt
    voice.AllowAudioOutputFormatChangesOnNextSet = False
    voice.AudioOutputStream = stream
    voice.Rate = rate
    voice.Speak(text, 16)
    check(stream.Format.Type == 18, "unexpected_speech_format")
    return np.frombuffer(bytes(stream.GetData()), "<i2").copy()


def pcm(samples):
    return np.clip(np.rint(samples), -32768, 32767).astype("<i2").tobytes()


def examples():
    signals = []
    for voice, speed in itertools.product((0, 1), (-2, 1, 3)):
        for j, text in enumerate(("Hey Jarvis", "hey Jarvis!", "Jarvis", "Hey Jervis",
                                  "Hey Charlie", "Start the stopwatch", "Please scroll down",
                                  "Noch eine Frage")):
            x = np.pad(synth(text, voice, speed)[:55200], (3200, 3200)).astype("f")
            if j == 1:
                rng = np.random.default_rng(42 + voice + speed)
                x += rng.standard_normal(len(x), dtype="f") * 150
            signals.append(wake_signal.prepare(pcm(x)))
    for n in (3200, 16000, 32000, 64000):
        impulse = np.zeros(n)
        impulse[::100] = 25000
        for x in (np.zeros(n), np.random.default_rng(n).normal(0, 1265, n),
                  np.sin(np.arange(n)*np.pi*2*205/16000)*3200, impulse):
            signals.append(x.astype("<i2").tobytes())
    return signals


def holdout():
    """Different phrases/rates, alignments, lengths, gain and signal-to-noise."""
    result = []
    rng = np.random.default_rng(9231)
    for voice, speed in itertools.product((0, 1), (-3, 0, 4)):
        for text in ("Hey Jarvis?", "Hey, Jarvis", "Jarvis please", "Hey Travis",
                     "Hey Jasper", "Hier ist der Kalender", "close this window", "stop"):
            raw = synth(text, voice, speed).astype("f")
            for gain, noise in ((1., 0.), (.6, 250.), (1.8, 1900.), (.25, 800.)):
                size = int(rng.integers(16000, 64001))
                left = int(rng.integers(700, 5000))
                x = np.pad(raw, (left, size))[:size]
                x = gain*x + rng.standard_normal(size)*noise
                result.append(wake_signal.prepare(pcm(x)))
    # Full range of input lengths. Include both sides of the 48/49 boundary.
    for n in (3200, 32799, 32800, 33119, 33120, 33759, 33760, 33800, 33999,
              34000, 34399, 34400, 34600, 34999, 63999, 64000):
        result.append(pcm(rng.normal(0, 1000, n)))
    return result


def vote(y):
    check(0 <= y <= 1, "invalid_vote")
    return 2 if y >= .90 else 1 if y >= .50 else 0


def stock(audio):
    return wm.open_wake_score(audio, ROW)


def accelerated(audio):
    return wm.open_wake_score(audio, ROW, for_vote=True)


def contiguous(audio):
    """Same concurrent file integrity check as the NPU, same warmed models."""
    base = wm.base()
    mel, encode, score = wm._wake_models(NAME, wd.HEAD)
    pending = VERIFIER.submit(wm.asset, ROW, "openwakeword", base / "openwakeword-v0.5.1")
    try:
        x = np.frombuffer(audio, "<i2").astype("f")
        spec = mel(np.pad(x, (24000, 16000))[None, :]).squeeze()/10 + 2
        n = (len(spec)-76)//8 + 1
        vec = ww.cpu(base.parent, spec[:76+(n-1)*8])
        peak = 0.
        for i in range(len(vec)-15):
            peak = max(peak, float(score(vec[None, i:i+16]).ravel()[0]))
            if peak >= .92:
                break
        if min(abs(peak-.50), abs(peak-.90)) < .01:
            frames = np.stack([spec[k:k+76] for k in range(0,len(spec)-75,8)])[:,:,:,None]
            vec = encode(frames).reshape(-1,96)
            return max(float(score(vec[None,i:i+16]).ravel()[0]) for i in range(len(vec)-15))
        return peak
    finally:
        pending.result()


VERIFIER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="benchmark verification")


def margins(signals):
    # Find synthetic mixtures on both sides of each original decision boundary.
    mel, _, score = wm._wake_models(NAME, wd.HEAD)
    cases = []
    for i in (8, 16, 24, 32, 40, 43):
        raw = np.frombuffer(signals[i], "<i2").astype("f")
        noise = np.random.default_rng(i+19).normal(0, 2000, len(raw)).astype("f")
        for threshold in (.50, .90):
            lo, hi, above, below = 0., 1., None, None
            for _ in range(17):
                t = (hi+lo)/2.
                mixed = pcm(t*raw + (1.-t)*noise)
                x = np.frombuffer(mixed, "<i2").astype("f")
                spec = mel(np.pad(x, (24000, 16000))[None, :]).squeeze()/10 + 2
                vec = ww.cpu(wm.base().parent, spec)
                y = max(float(score(vec[None, j:j+16]).ravel()[0]) for j in range(len(vec)-15))
                if y >= threshold:
                    above, hi = (mixed, y), t
                else:
                    below, lo = (mixed, y), t
                if above and below and above[1] - below[1] < .001:
                    break
            for item in (above, below):
                if item and abs(item[1]-threshold) < .04:
                    cases.append(item[0])
    return cases


def stats(times):
    return dict(n=len(times), median_ms=round(float(np.median(times)), 4),
                p95_ms=round(float(np.percentile(times, 95)), 4),
                mean_ms=round(float(np.mean(times)), 4))


def memory_mib(pid):
    class Memory(C.Structure):
        _fields_ = [("cb", C.c_uint32), ("faults", C.c_uint32), ("peak", C.c_size_t),
                    ("working", C.c_size_t), ("other", C.c_size_t*6)]
    api = C.WinDLL("psapi.dll", winmode=0x800).GetProcessMemoryInfo
    api.argtypes = [C.c_void_p, C.c_void_p, C.c_uint32]
    api.restype = C.c_int
    value = Memory()
    value.cb = C.sizeof(value)
    k = C.WinDLL("kernel32.dll", winmode=0x800)
    k.OpenProcess.argtypes = [C.c_uint32, C.c_int, C.c_uint32]
    k.OpenProcess.restype = C.c_void_p
    k.CloseHandle.argtypes = [C.c_void_p]
    handle = k.OpenProcess(0x1000, False, pid)  # Query this benchmark child only.
    if not handle:
        return None
    try:
        if api(handle, C.byref(value), value.cb):
            return round(value.working/1048576, 2)
        return None
    finally:
        k.CloseHandle(handle)

class Trace:
    def __init__(self):
        self.decide = wd.decide
        self.n = 0
        self.reference = 0
        self.fast_negative = 0
        self.sizes = Counter()

    def vote(self, vectors, spec, cpu, score):
        self.n += 1
        self.sizes[48 if len(vectors) <= 48 else 72] += 1
        y = self.decide(vectors, spec, cpu, score)
        self.reference += y is None
        self.fast_negative += y == 0.
        return y


def compare(signals, trace, activity, counts, *, loaded, rounds=3):
    runs = (stock, contiguous, accelerated)
    orders = list(itertools.permutations(range(3)))
    samples = []
    rng = np.random.default_rng(216)
    for run in runs:
        run(signals[0])
    before = trace.n
    counts_before = counts.copy()
    activity.start()
    start = clock()
    for iteration in range(rounds):
        for i in rng.permutation(len(signals)):
            # Every case sees each route first, second and third once per phase.
            order = orders[(i+3*int(loaded)) % len(orders)]
            order = order[iteration:] + order[:iteration]
            item = {}
            for j in order:
                t = clock()
                value = runs[j](signals[i])
                ms = (clock()-t)*1000
                item[ROUTES[j]] = (round(ms, 6), vote(value))
            check(len({result[1] for result in item.values()}) == 1, "vote_mismatch")
            samples.append(dict(index=int(i), length=len(signals[i])//2, vote=item["stock"][1],
                                ms={key: x[0] for key, x in item.items()}))
    elapsed = clock()-start
    engines = activity.read() or {}
    load = {k: v-counts_before[k] for k, v in counts.items()}
    check(not loaded or len(load) == 2 and min(load.values()) > 0, "missing_parallel_load")
    check(trace.n - before == len(samples), "not_all_cases_reached_dla")
    check(any(k.upper().startswith("NPU") and v > 0 for k, v in engines.items()), "no_npu_counter")
    per_vote = {}
    for value in (0, 1, 2):
        group = [s for s in samples if s["vote"] == value]
        if group:
            per_vote[value] = {r: stats([s["ms"][r] for s in group]) for r in ROUTES}
    results = {r: stats([s["ms"][r] for s in samples]) for r in ROUTES}
    paired = {}
    for key in ROUTES[:2]:
        delta = np.asarray([s["ms"][key] - s["ms"]["guarded_dla"] for s in samples])
        paired[key] = dict(wins=int(np.sum(delta>0)),
                           median_saved_ms=round(float(np.median(delta)), 4))
    return dict(load=loaded, background=load, wall_s=round(elapsed, 4), worker_engines=engines,
                matched=len(samples), timings=results, by_vote=per_vote, paired=paired,
                samples=samples)


def validate(cases, trace):
    before, original = trace.n, trace.reference
    decisions = Counter()
    for sample in cases:
        target = vote(stock(sample))
        decisions[target] += 1
        check(vote(accelerated(sample)) == target, "validation_mismatch")
    check(trace.n-before == len(cases), "missing_dla_comparison")
    return dict(matched=len(cases), reference_rechecks=trace.reference-original, decisions=decisions)


def evaluate(library, signals, edges, more):
    check(len(signals) == 64 and len(edges) >= 12 and len(more) >= 200, "insufficient_signals")
    devices, entries, _ = graphics.discover(native_library(), "cuda")
    choices = [c for i, c in entries if i == 0 and c.api == "cuda"]
    check(len(devices) == len(choices) == 1, "no_single_cuda_adapter")
    reference = stock(signals[0])
    started = clock()
    check(accelerated(signals[0]) == reference, "startup_not_cpu")
    lane = wd._lane
    check(lane is not None, "no_worker")
    try:
        while not lane.ready.wait(.01):
            check(not lane.stopped.is_set() and clock()-started < 15, "preflight_failed")
        cold_ms = round(1000*(clock()-started), 3)
        trace = Trace()
        phases = []
        with ExitStack() as stack:
            active = Activity()
            stack.callback(active.close)
            active.prefix = f"pid_{lane.pid}_"
            stack.enter_context(patch.object(wd, "decide", trace.vote))
            for loaded in (False, True):
                work = background(library, choices[0]) if loaded else nullcontext({})
                with work as counts:
                    phases.append(compare(signals, trace, active, counts, loaded=loaded))
            margins_result = validate(edges, trace)
            holdout_result = validate(more, trace)
            check(len(trace.sizes) == 2 and trace.reference >= len(edges)//2, "insufficient_coverage")
            check(lane.ready.is_set() and lane.proc.poll() is None, "premature_worker_exit")
            working = memory_mib(lane.pid)
    finally:
        lane.close()
        lane.thread.join(timeout=3)
    check(not lane.thread.is_alive() and lane.proc.poll() == 0, "unclean_stop")
    return dict(method="skyuse-wake-dla-v2", source=wd.revision(), synthetic=True, live_audio=False,
                device=devices[0].name, gpu_fallback=False, py=list(sys.version_info[:3]),
                numpy=np.__version__, onnxruntime=rt.__version__, trt_lean="11.5.0.63",
                warmup_ms=cold_ms, working_set_mib=working, clean_exit=True,
                signals=len(signals), timings=phases, near_threshold=margins_result,
                independent=holdout_result, sizes=trace.sizes, reference_rechecks=trace.reference,
                accelerated_calls=trace.n, fast_rejects=trace.fast_negative, vote_mismatches=0,
                completed_utc=datetime.now(timezone.utc).isoformat())


def stage(home, pack, location):
    verify_pack(pack)
    target = location / "SkyUse"
    (target / MODEL_DIR).mkdir(parents=True)
    for name in (NAME, "embedding_model.onnx", "melspectrogram.onnx"):
        src = home / MODEL_DIR / name
        check(src.resolve(strict=True) == src and src.stat().st_size < 2000000, "invalid_model_path")
        shutil.copyfile(src, target / MODEL_DIR / name)
    folder = (target / wd.MARKER).parent
    (folder / "tensorrt_lean").mkdir(parents=True)
    for name in FILES:
        shutil.copyfile(pack / name, folder / name)
    (target / wd.MARKER).write_text(json.dumps(dict(schema=1, enabled=True,
        revision=wd.revision(), classifier_sha256=wd.HEAD)), encoding="utf-8")
    os.environ["LOCALAPPDATA"] = str(location)
    check(wm.base().parent == target, "not_isolated")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("pack", type=Path)
    parser.add_argument("load_library", type=Path)
    args = parser.parse_args()
    check(sys.platform == "win32" and sys.flags.isolated and sys.dont_write_bytecode, "use -I -B")
    library = args.load_library
    check(library.is_absolute() and library.resolve(strict=True) == library
          and not str(library).startswith("\\\\") and library.name == "layout_load.dll",
          "expected_local_test_build")
    rt.disable_telemetry_events()
    home = Path(os.environ["LOCALAPPDATA"]) / "SkyUse"
    with tempfile.TemporaryDirectory(prefix="skyuse-wake-dla-") as tmp:
        stage(home, args.pack, Path(tmp).resolve())
        signals = examples()
        report = evaluate(library, signals, margins(signals), holdout())
        print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
