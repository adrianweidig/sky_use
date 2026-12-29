"""Local graphics discovery and timing. No devices are opened on import.

Benchmark only synthetic RGBX. An active desktop, a model and a capture grant
are neither required nor requested by this module.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
import os
import random
from statistics import median
import sys
from time import perf_counter_ns

from .gpu_devices import Candidate, MODES, NativeEdges, Unavailable, dxgi, native_library

SIZES = ((128,64),(320,192),(640,640),(1280,900))
MIN_PIXELS = 128*1024
LARGE_PIXELS = 720000
NATIVE, PORTABLE = "native_cpu","pillow"
CPU = (NATIVE,PORTABLE)


def mode():
    value = os.getenv("SKYUSE_COMPUTE","auto").strip().casefold()
    return value if value in MODES else "cpu"


def reference(image):
    """The original RGB max-channel difference rule. Keep unrecognized modes intact."""
    from PIL import Image, ImageChops
    out = Image.new("L",image.size)
    for dx,dy in ((1,0),(0,1)):
        delta = ImageChops.difference(image,ImageChops.offset(image,dx,dy))
        for band in delta.split():
            out = ImageChops.lighter(out,band)
    out.paste(0,(0,0,image.width,1))
    out.paste(0,(0,0,1,image.height))
    return out.point([0]*24+[255]*232)


def diagnostic(exc):
    if isinstance(exc,Unavailable):
        return str(exc)
    if isinstance(exc,(AttributeError,OSError)):
        return "runtime_unavailable"
    return "probe_failed"


def discover(dll, requested):
    """Match Windows APIs by LUID, never by vendor, label or display order."""
    if requested not in MODES:
        raise ValueError("invalid_backend")
    from . import gpu_cuda,gpu_vulkan,gpu_metal
    devices, entries, skipped = [], [], {}
    if requested == "cpu":
        return devices,entries,skipped
    windows = sys.platform == "win32"
    if windows:
        try:
            rows = dxgi(dll)
        except Exception as exc:
            rows = []
            skipped["dxgi"] = diagnostic(exc)
        for device,entry in rows:
            devices.append(device)
            if entry and requested in ("auto","d3d12"):
                entries.append((len(devices)-1,entry))
        if not devices:
            skipped.setdefault("dxgi","no_eligible_adapter")
            return devices,entries,skipped
        if requested in ("auto","d3d12") and not entries:
            skipped["d3d12"] = "no_compatible_device"
    else:
        if requested=="d3d12":
            skipped["d3d12"] = "unsupported_platform"
    if sys.platform=="darwin":
        probes = (("metal",gpu_metal),)
    else:
        probes = (("vulkan",gpu_vulkan),("cuda",gpu_cuda))
    if requested not in ("auto","d3d12") and requested not in (api for api,_ in probes):
        skipped[requested] = "unsupported_platform"
    for api,module in probes:
        if requested not in ("auto",api):
            continue
        if windows and api=="cuda" and all(dev.vendor!=0x10DE for dev in devices):
            skipped[api] = "no_compatible_device"
            continue
        try:
            for c in module.candidates():
                if windows:
                    matches = [n for n,dev in enumerate(devices) if dev.luid and
                               c.device.luid==dev.luid and c.device.vendor==dev.vendor]
                    if len(matches)!=1:
                        skipped[api] = "unmatched_device"
                        continue
                    idx = matches[0]
                else:
                    # Do not merge two identical boards using marketing names.
                    idx = len(devices)
                    devices.append(c.device)
                entries.append((idx,c))
            if not any(c.api==api for _,c in entries):
                skipped.setdefault(api,"no_compatible_device")
        except Exception as exc:
            skipped[api] = diagnostic(exc)
    return devices,entries,skipped


def fixture(w,h):
    """A low-contrast field with exact boundary differences and varying alpha."""
    from PIL import Image
    rng = random.Random((w<<16)|h)
    data = bytearray(rng.randbytes(4*w*h).translate(bytes(v%37 for v in range(256))))
    for y in range(0,h,7):
        a,b = y*4*w,(y+1)*4*w
        data[a:b] = (bytes((25,25,25,7,48,25,25,143,24,25,25,147,24,49,25,2))*
                     ((w+3)//4))[:4*w]
    pixels = bytes(data)
    image = Image.frombytes("RGB",(w,h),pixels,"raw","RGBX")
    return image,pixels,reference(image).tobytes()


def validate(backend):
    # Odd widths, short rows, vertical neighbors, group and vector tails.
    for w,h in ((1,1),(1,23),(23,1),(2,2),(17,5),(31,19),(129,7),(513,31)):
        _,raw,expected = fixture(w,h)
        if backend.run(w,h,raw) != expected:
            raise Unavailable("incorrect_pixels")


def _measure(backend, data, repetitions):
    from PIL import Image
    image,raw,expected = data
    w,h = image.size
    if backend is None:
        calc = lambda: reference(image)
    else:
        if backend.run(w,h,raw) != expected:
            raise Unavailable("incorrect_pixels")
        def calc():
            mask = backend.run(w,h,image.tobytes("raw","RGBX"))
            return Image.frombytes("L",(w,h),mask)
    samples = []
    for _ in range(repetitions):
        start = perf_counter_ns()
        mask = calc()
        elapsed = (perf_counter_ns()-start)/1e6
        if mask.tobytes()!=expected:
            raise Unavailable("unstable_pixels")
        samples.append(elapsed)
    samples.sort()
    return {"size":[w,h],"median_ms":round(median(samples),6),
            "p95_ms":round(samples[math.ceil(.95*repetitions)-1],6)}


def measure(index, candidate, samples, repetitions, stop=None):
    """The measured work includes conversion and readback. Verify outside the clock."""
    row = {"api":candidate.api,"device":index,"version":candidate.version}
    backend = None
    try:
        started = perf_counter_ns()
        backend = candidate.create()
        row["open_ms"] = round((perf_counter_ns()-started)/1e6,3)
        if backend is not None:
            validate(backend)
        costs = []
        for sample in samples:
            if stop and stop.is_set():
                raise Unavailable("cancelled")
            costs.append(_measure(backend,sample,repetitions))
        row.update(verified=True,timings=costs)
    except Exception as exc:
        row.update(verified=False,reason=diagnostic(exc))
    finally:
        if backend is not None:
            try:
                backend.close()
            except Exception:
                row.update(verified=False,reason="cleanup_failed")
    return row


def decision(rows, requested, size_index):
    """Return a row index. One device is retained, no GPU context per image size."""
    def cost(idx):
        return rows[idx]["timings"][size_index]
    def speed(idx):
        timing=cost(idx)
        return timing["median_ms"] + .10*timing["p95_ms"]
    def valid(idx):
        if not rows[idx].get("verified"):
            return False
        return all(math.isfinite(cost(idx)[k]) and cost(idx)[k]>=0 for k in ("median_ms","p95_ms"))
    good = [i for i in range(len(rows)) if valid(i)]
    cpu = min((i for i in good if rows[i]["api"] in CPU),key=speed)
    gpu = [i for i in good if rows[i]["api"] not in CPU and requested in ("auto",rows[i]["api"])]
    if not gpu:
        return cpu
    best = min(gpu,key=speed)
    if requested!="auto":
        return best
    w,h = cost(best)["size"]
    slow,fast = cost(cpu),cost(best)
    if (w*h < MIN_PIXELS or fast["median_ms"]+.06 >= .85*slow["median_ms"]
            or fast["p95_ms"]+.06 >= slow["p95_ms"]):
        return cpu
    return best


@dataclass
class Calibration:
    report: dict
    entries: list
    winners: list


def calibrate(dll, requested="auto", *, quick=False, stop=None):
    sizes = SIZES[2:] if quick else SIZES
    repetitions = 9 if quick else 31
    devices, accelerators, skipped = discover(dll,requested)
    entries = [(None,Candidate(PORTABLE,None,lambda:None))]
    if dll is not None:
        entries.append((None,Candidate(NATIVE,None,lambda:NativeEdges(dll))))
    entries.extend(accelerators)
    if stop and stop.is_set():
        raise Unavailable("cancelled")
    samples = [fixture(*size) for size in sizes]
    rows = []
    for index,candidate in entries:
        if stop and stop.is_set():
            raise Unavailable("cancelled")
        rows.append(measure(index,candidate,samples,repetitions,stop))
    if stop and stop.is_set():
        raise Unavailable("cancelled")
    if not rows[0]["verified"]:
        raise Unavailable("reference_failed")
    winners = [decision(rows,requested,k) for k in range(len(sizes))]
    # Hold at most one optional GPU context. Prefer the larger successful
    # workload. Do not silently substitute a slower board for the other size.
    chosen = next((idx for idx in reversed(winners) if rows[idx]["api"] not in CPU),None)
    for k,j in enumerate(winners):
        if j != chosen and rows[j]["api"] not in CPU:
            winners[k] = decision(rows,"cpu",k)
    selected = [{"size":list(size),"api":rows[j]["api"],"device":rows[j]["device"]}
                for size,j in zip(sizes,winners)]
    report = {"method":"skyuse-edge-v1","requested":requested,"samples":repetitions,
              "adapters":[d.summary() for d in devices],"unavailable":skipped,
              "results":rows,"selected":selected,"synthetic":True}
    return Calibration(report,entries,winners)


def cli(args):
    parser = argparse.ArgumentParser(prog="skyuse benchmark --graphics",allow_abbrev=False,
                                     description="Check local graphics with synthetic images only.")
    parser.add_argument("--json",action="store_true",help="Print a machine-readable local report.")
    parser.add_argument("--backend",choices=MODES,default=mode(),help="Test one backend or use auto.")
    options = parser.parse_args(args)
    report = calibrate(native_library(),options.backend).report
    if options.json:
        print(json.dumps(report,ensure_ascii=True,allow_nan=False))
    else:
        print("SkyUse graphics   Synthetic RGB image to edge mask   Median in ms")
        for idx,dev in enumerate(report["adapters"]):
            print(f'GPU {idx+1}   {dev["name"]}')
        print("Backend                 " + "".join(f"{w}x{h}".rjust(12) for w,h in SIZES))
        for row in report["results"]:
            label = row["api"]
            if row["device"] is not None:
                label += f'   GPU {row["device"]+1}'
            cols = ("".join(f'{v["median_ms"]:12.4f}' for v in row["timings"])
                    if row["verified"] else row["reason"])
            print(label.ljust(24)+cols)
        for api,reason in report["unavailable"].items():
            print(api,reason)
        print("Selected for host images")
        for row in report["selected"]:
            w,h = row["size"]
            detail = "" if row["device"] is None else f'   GPU {row["device"]+1}'
            print(f'{w}x{h}   {row["api"]}{detail}')
        print("Capture and video keep their source device. No screen or model was opened.")
    return 0
