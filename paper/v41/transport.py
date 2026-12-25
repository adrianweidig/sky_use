"""Summarize the bundled IPC timings offline. New measurements require explicit opt-in."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import platform
import secrets
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import types

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OLD = "641b27ab6b6e20490caed64df83b92b36415b6af"
NEW = "190709ca1ab2146742c5c4dd69118a58386dca13"
VERSIONS = {
    OLD: "457b084d69ff48f095dce5bd530b6d4377ca7fff6da03f0e912601f8158c0d1a",
    NEW: "298c21d9a449b4d4089de356fdef0d3621aae67a2a18d431e7ef642f3b113271",
}
SAMPLES = 220
WARMUPS = 20
BUNDLED = HERE / "transport.json"


def design():
    for index in range(8):
        for size in ((192, 8192) if index % 4 < 2 else (8192, 192)):
            yield index, size, [OLD, NEW] if index % 2 == 0 else [NEW, OLD]


def summary(data):
    if data["sha256"] != VERSIONS:
        raise ValueError("Unexpected transport revisions")
    rows = data["blocks"]
    for row, (idx, size, order) in zip(rows, design(), strict=True):
        if (row["id"], row["size"], row["order"]) != (idx, size, order):
            raise ValueError("Unexpected block order")
        if set(row["durations_ns"]) != set(VERSIONS):
            raise ValueError("Missing or unexpected transport")
        for values in row["durations_ns"].values():
            if len(values) != SAMPLES or any(type(t) is not int or t <= 0 for t in values):
                raise ValueError("Bad sample count or duration")
    results = {}
    for size in (192, 8192):
        pairs = [row["durations_ns"] for row in rows if row["size"] == size]
        ratios = [statistics.median(pair[OLD]) / statistics.median(pair[NEW]) for pair in pairs]
        result = {"wins": sum(r > 1 for r in ratios), "blocks": len(pairs),
                  "paired_ratio": round(statistics.median(ratios), 3)}
        for rev in VERSIONS:
            samples = sorted(t for pair in pairs for t in pair[rev])
            result[rev[:9]] = {"n": len(samples), **{
                f"p{q}_us": round(samples[math.ceil(q * len(samples) / 100) - 1] / 1000, 2)
                for q in (50, 95, 99)
            }}
        results[size] = result
    return results


def host(commit: str, folder: Path):
    # Both modules use the current checkout's runtime dependencies. The two
    # historical files are selected by fixed digest, never by an input file.
    content = subprocess.check_output(["git", "show", commit + ":scripts/sky.py"], cwd=ROOT)
    if hashlib.sha256(content).hexdigest() != VERSIONS[commit]:
        raise ValueError("Unexpected SkyUse transport source")
    path = folder / ("transport_" + commit[:9] + ".py")
    path.write_bytes(content)
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.sys = types.SimpleNamespace(stdout=types.SimpleNamespace(close=lambda: None))
    module.request = lambda req: dict(id=req["i"], data="s" * req["count"])
    module.native = lambda *_: {}
    return module


def sample(module, size):
    token = secrets.token_hex(12)
    worker = module.Session()
    ready = threading.Event()
    module.emit = lambda _: ready.set()
    server = threading.Thread(target=worker.serve, args=(token, {}), daemon=True)
    server.start()
    if not ready.wait(2):
        raise RuntimeError("The test transport did not start")
    values = []
    try:
        for i in range(-WARMUPS, SAMPLES):
            request = dict(op="stats", i=i, count=size)
            start = time.perf_counter_ns()
            reply = module.client(token, request)
            elapsed = time.perf_counter_ns() - start
            if reply["id"] != i or len(reply["data"]) != size:
                raise RuntimeError("Unexpected response from the test transport")
            if i >= 0:
                values.append(elapsed)
    finally:
        if module.client(token, {"op": "stop"}) != {"stopped": True}:
            raise RuntimeError("Test session shutdown was not acknowledged")
        server.join(2)
        if server.is_alive():
            raise RuntimeError("Test server did not stop")
    return values


def measure():
    if sys.platform != "win32" or not sys.flags.isolated:
        raise RuntimeError("Use an isolated Windows interpreter with the SkyUse runtime dependencies")
    sys.path.insert(0, str(ROOT / "scripts"))
    with tempfile.TemporaryDirectory() as temp:
        hosts = {rev: host(rev, Path(temp)) for rev in VERSIONS}
        blocks = [dict(id=i, size=size, order=order,
                       durations_ns={rev: sample(hosts[rev], size) for rev in order})
                  for i, size, order in design()]
    return dict(machine=platform.machine(), python=platform.python_version(), sha256=VERSIONS, blocks=blocks)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--read", type=Path, help="Summarize another recorded trial")
    mode.add_argument("--measure", type=Path, help="Write timings to a new file from a trusted Windows Git checkout")
    args = parser.parse_args()
    data = measure() if args.measure else json.loads((args.read or BUNDLED).read_bytes())
    report = summary(data)
    if args.measure:
        with args.measure.open("x", encoding="utf-8") as target:
            json.dump(data, target, separators=(",", ":"))
            target.write("\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
