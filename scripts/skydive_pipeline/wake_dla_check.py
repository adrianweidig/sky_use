"""Opt-in check of the installed wake accelerator, using only generated data."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
import sys
import time


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(wd, wm, ww, home):
    import numpy as np
    import onnxruntime as rt
    rt.disable_telemetry_events()
    filename = "hey_jarvis_v0.1.onnx"
    row = {"openwakeword": {"file": filename, "sha256": wd.HEAD}}
    check(wm.base().parent == home, "unexpected_home")
    check(wd.eligible(home), "qualification_missing")
    audio = bytes(6400)
    first = wm.open_wake_score(audio, row)
    start = time.perf_counter()
    first_vote = wm.open_wake_score(audio, row, for_vote=True)
    lane = wd._lane
    check(lane is not None, "worker_unavailable")
    rows = []
    try:
        check(first == first_vote, "incorrect_startup_vote")
        while not lane.ready.wait(.01):
            check(not lane.stopped.is_set() and time.perf_counter()-start < 15, "preflight_failed")
        cold = (time.perf_counter()-start)*1000
        _, original, _ = wm._wake_models(filename, wd.HEAD)
        rng = np.random.default_rng(411)
        for size in (48, 72):
            spec = rng.standard_normal((76 + 8*(size-1), 32), dtype=np.float32)
            want = original(np.stack([spec[k:k+76] for k in range(0, len(spec)-75, 8)])
                            [:,:,:,None]).reshape(-1, 96)
            times = [[], []]
            peak = 0.
            for i in range(12):
                for index in (i % 2, 1 - i % 2):
                    t = time.perf_counter()
                    vectors = lane.try_encode(spec) if index else ww.cpu(home, spec)
                    elapsed = (time.perf_counter()-t)*1000
                    check(vectors is not None and vectors.shape == want.shape, "worker_unavailable")
                    error = float(np.max(np.abs(want-vectors)))
                    check(error <= (.2 if index else .0002), "numerical_check_failed")
                    peak = max(peak, error)
                    times[index].append(elapsed)
            rows.append(dict(windows=size, samples=len(times[1]), max_abs_error=round(peak, 6),
                             cpu_median_ms=round(median(times[0]), 4),
                             dla_with_ipc_median_ms=round(median(times[1]), 4)))
        for length in (6400, 128000):
            audio = bytes(length)
            check(wm.open_wake_score(audio, row) < .50
                  and wm.open_wake_score(audio, row, for_vote=True) < .50
                  and lane.ready.is_set(), "silence_check_failed")
    finally:
        lane.close()
        lane.thread.join(timeout=3)
    check(not lane.thread.is_alive() and lane.proc.poll() == 0, "unclean_stop")
    return dict(status="verified", npu_inference_verified=True, gpu_fallback=False,
                synthetic=True, live_audio=False, clean_exit=True, scope="wake_encoder",
                startup_ms=round(cold, 3), revision=wd.revision(), results=rows)


def cli(args):
    parser = argparse.ArgumentParser(prog="skyuse benchmark --npu --wake", allow_abbrev=False)
    parser.add_argument("--json", action="store_true")
    options = parser.parse_args(args)
    home = Path(__file__).resolve().parents[2]
    report = dict(method="skyuse-dla-wake-check-v1", npu_inference_verified=False)
    try:
        from skydive_pipeline import wake_dla as wd, wake_models as wm, wake_windows as ww
        if not wd.eligible(home):
            report.update(status="qualification_missing")
        else:
            report.update(run(wd, wm, ww, home))
    except Exception as exc:
        # Never display local data or a native provider's file paths.
        errors = {"qualification_missing", "worker_unavailable", "incorrect_startup_vote",
                  "preflight_failed", "numerical_check_failed", "silence_check_failed",
                  "unclean_stop", "invalid_model", "invalid_assets"}
        status = str(exc) if isinstance(exc, ValueError) and str(exc) in errors else "unavailable"
        report.update(status=status)
    if options.json:
        print(json.dumps(report, allow_nan=False))
    else:
        print("SkyUse wake DLA  ", report["status"])
        for item in report.get("results", []):
            print(f"  {item['windows']} windows    CPU {item['cpu_median_ms']} ms"
                  f"    DLA including IPC {item['dla_with_ipc_median_ms']} ms")
        print("Encoder only. No microphone, speaker, input or settings changes.")
    return 0 if report["npu_inference_verified"] else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    raise SystemExit(cli(sys.argv[1:]))
