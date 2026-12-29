"""Additional offline comparison with two real, local keyword engines.

Uses the same neutral speech fixtures as benchmark_wake_dla. Only the public
keyword vocabulary and model weights are used, never a personal enrolment,
an OS input device, a transcript from a session or a command dispatcher.
"""
from pathlib import Path
import argparse
import hashlib
import itertools
import json
import os
import shutil
import sys
import tempfile
from time import perf_counter as clock
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark_wake_dla as bench
from skydive_pipeline import wake_decision as decision, wake_keywords
from benchmark_wake_dla import wd, wm, check, ROW, stock, contiguous, stats


def compare(signals):
    # This fixture deliberately includes no personal reference or prior wake.
    voice = SimpleNamespace(word="Hey Jarvis", hear="en")
    token_ids = wake_keywords.tokens(wm.base() / "sherpa", voice.word)
    check(bool(token_ids), "no_keyword_vocabulary")
    row = {**ROW, "sherpa": token_ids}
    changes = []
    actual = wm.open_wake_score
    def mark(event):
        check(event == "wake_keyword", "unexpected_marker")
    def baseline(audio):
        # Original order for an unambiguous multiword name with no spelling vote.
        strong = wm.keyword(audio, row, strict=True)
        weak = not strong and wm.keyword(audio, row)
        score = stock(audio)
        return bool(strong or score >= .90 or weak and score >= .50)
    def combined(audio):
        with patch.object(wm, "available", lambda v: row):
            return decision._local_wake_only(audio, voice, [], False, mark)
    def cpu(audio):
        with patch.object(wm, "open_wake_score", lambda *a, **k: contiguous(audio)):
            return combined(audio)
    def noted(audio, binding, *, for_vote=False):
        result = actual(audio, binding, for_vote=for_vote)
        if for_vote:
            changes.append(bench.vote(result))
        return result

    # Load both Sherpa settings and all acoustic models outside the timed loop.
    for strict in (True, False):
        wm.keyword(signals[0], row, strict=strict)
    stock(signals[0])
    bench.accelerated(signals[0])
    lane = wd._lane
    check(lane is not None, "no_worker")
    rows = []
    try:
        check(lane.ready.wait(13.), "failed_preflight")
        routes = ("stock", "cpu_contiguous", "guarded_dla")
        methods = (baseline, cpu, combined)
        for f in methods:
            f(signals[1])
        orders = list(itertools.permutations(range(3)))
        trace = bench.Trace()
        with (patch.object(wm, "open_wake_score", noted), patch.object(wd, "decide", trace.vote)):
            for idx in np.random.default_rng(413).permutation(len(signals)):
                sample = signals[idx]
                values = {}
                elapsed = {}
                for j in orders[idx % len(orders)]:
                    t = clock()
                    value = methods[j](sample)
                    elapsed[routes[j]] = round((clock()-t)*1000, 5)
                    values[routes[j]] = value
                check(len(set(values.values())) == 1, "hybrid_vote_changed")
                rows.append(dict(index=int(idx), match=bool(value), ms=elapsed))
        check(trace.n == len(rows) == len(changes), "missing_dla_decision")
    finally:
        lane.close()
        lane.thread.join(timeout=3)
    check(not lane.thread.is_alive() and lane.proc.poll() == 0, "unclean_stop")
    return dict(method="skyuse-two-keyword-engines-v1", source=wd.revision(),
                synthetic=True, microphone=False, device_input=False, reference_profile=False,
                prior_transcript=False, personal_audio=False, commands=False, warm=True, decisions=len(rows),
                positives=sum(s["match"] for s in rows), mismatches=0,
                npu_calls=trace.n, strong_early_returns=changes.count(2),
                skipped_weak_checks_on_zero=changes.count(0),
                timings={name: stats([s["ms"][name] for s in rows]) for name in routes},
                samples=rows, clean_exit=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("pack", type=Path)
    args = parser.parse_args()
    check(sys.platform == "win32" and sys.flags.isolated and sys.dont_write_bytecode, "use -I -B")
    bench.rt.disable_telemetry_events()
    home = Path(os.environ["LOCALAPPDATA"]) / "SkyUse"
    wm._sherpa()
    with tempfile.TemporaryDirectory(prefix="skyuse-hybrid-") as tmp:
        bench.stage(home, args.pack, Path(tmp).resolve())
        target = wm.base() / "sherpa"
        target.mkdir()
        hashes = {}
        files = [name+"-epoch-12-avg-2-chunk-16-left-64.int8.onnx"
                 for name in ("encoder", "decoder", "joiner")]
        for filename in [*files, "tokens.txt"]:
            source = home / "voice-trials/sherpa" / filename
            check(source.resolve(strict=True) == source and source.stat().st_size <= 6000000,
                  "unexpected_sherpa_asset")
            shutil.copyfile(source, target / filename)
            hashes[filename] = hashlib.sha256((target / filename).read_bytes()).hexdigest()
        result = compare(bench.examples()[:48])
        print(json.dumps(dict(result, sherpa=hashes), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
