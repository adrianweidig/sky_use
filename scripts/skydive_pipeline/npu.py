"""Opt-in local hardware probe. Never select an inference route from discovery."""
from __future__ import annotations

import argparse
import ctypes as C
import json
import sys

from .gpu_devices import model_name, native_library


class _Row(C.Structure):
    _fields_=[("flags",C.c_uint32),("level",C.c_uint32),("d3d",C.c_int32),
              ("dml",C.c_int32),("name",C.c_char*192)]


def _status(result):
    return f"0x{result & 0xFFFFFFFF:08X}"


def _device(row):
    flags=row.flags
    if (not flags&1 or flags&~31 or flags&16 and not flags&8 or
            bool(flags&8)!=bool(row.level) or flags&8 and row.d3d<0 or flags&16 and row.dml<0):
        raise ValueError("invalid_probe")
    name=row.name.decode("utf-8",errors="replace")
    return dict(name=model_name(name) if name else "NPU",hardware=True,
                generic_ml=bool(flags&2),core_compute=bool(flags&4),
                d3d12_bound=bool(flags&8),directml_bound=bool(flags&16),
                d3d12_level=hex(row.level) if row.level else None,
                d3d12_status=_status(row.d3d),
                directml_status=_status(row.dml) if flags&8 else None)


def inspect_hardware(dll):
    report=dict(method="skyuse-npu-v1",status="unavailable",adapters=[],
                inference_executed=False,selected=False,changes_to_runtime=False)
    if sys.platform!="win32":
        return dict(report,reason="probe_unsupported_platform")
    probe=getattr(dll,"sky_npu_probe",None)
    if probe is None:
        return dict(report,reason="probe_unavailable")
    rows=(_Row*16)()
    try:
        probe.argtypes=[C.c_void_p,C.c_uint32]
        probe.restype=C.c_int32
        count=probe(rows,C.sizeof(rows))
        if count==-2:
            return dict(report,reason="dxcore_unavailable")
        if type(count) is not int or not 0<=count<=len(rows):
            return dict(report,reason="probe_failed")
        if not count:
            return dict(report,status="none_detected")
        return dict(report,status="detected",adapters=[_device(rows[i]) for i in range(count)])
    except (OSError,ValueError,TypeError,AttributeError,C.ArgumentError):
        return dict(report,reason="probe_failed")
    finally:
        C.memset(rows,0,C.sizeof(rows))


def verify(dll):
    """Run only the built-in synthetic graph. No EP downloads or registrations."""
    from importlib import import_module
    from importlib.util import find_spec
    # Core has no ML dependencies. Only this explicitly requested graph may
    # look up optional providers already installed in the current interpreter.
    try:
        if any(find_spec(name) is None for name in ("numpy", "onnxruntime")):
            return dict(npu_verified=False,reason="optional_onnxruntime_or_numpy_missing")
        from .npu_filter import compare_ort
        rt=import_module("onnxruntime")
    except (ImportError, OSError, ValueError):
        return dict(npu_verified=False,reason="optional_onnxruntime_or_numpy_missing")
    try:
        # Called by the standalone benchmark process, never an active session.
        rt.disable_telemetry_events()
        if not (hasattr(rt,"get_ep_devices") and
                hasattr(rt.InferenceSession,"get_provider_graph_assignment_info") and
                hasattr(rt.SessionOptions,"add_provider_for_devices")):
            return dict(npu_verified=False,reason="onnxruntime_device_api_unavailable")
        return compare_ort(rt,dll)
    except Exception:
        return dict(npu_verified=False,reason="verification_failed")


def wake_cli(as_json):
    """Run the optional voice check under the installed companion, never install it."""
    import os
    from pathlib import Path
    import subprocess
    home = Path(__file__).resolve().parents[2]
    probe = Path(__file__).with_name("wake_dla_check.py")
    reason = "wake_profile_unavailable"
    if (sys.platform == "win32" and home == Path(os.environ.get("LOCALAPPDATA", "")) / "SkyUse"
            and probe.is_file() and probe.resolve() == probe):
        from skyuse_companion import FLAGS, python_path, ready
        try:
            cfg = ready(home)
            if cfg:
                command = [python_path(home, cfg), *FLAGS, probe]
                if as_json:
                    command.append("--json")
                completed = subprocess.run(command, timeout=40, creationflags=subprocess.CREATE_NO_WINDOW,
                                           capture_output=True, encoding="utf-8")
                if completed.stdout and completed.returncode in (0, 1):
                    print(completed.stdout, end="")
                    return completed.returncode
                reason = "wake_probe_failed"
        except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError):
            reason = "wake_probe_failed"
    if as_json:
        print(json.dumps(dict(method="skyuse-dla-wake-check-v1", status=reason,
                              npu_inference_verified=False)))
    else:
        print("SkyUse wake DLA  ", reason)
    return 1


def cli(args):
    parser=argparse.ArgumentParser(prog="skyuse benchmark --npu",allow_abbrev=False,
        description="Inspect hardware and optionally verify registered NPU providers on local test data.")
    parser.add_argument("--json",action="store_true",help="Print a machine-readable local report.")
    check=parser.add_mutually_exclusive_group()
    check.add_argument("--verify",action="store_true",
                       help="Run the synthetic edge graph with existing local ONNX Runtime providers.")
    check.add_argument("--wake",action="store_true",
                       help="Check a qualified local voice DLA pack using synthetic data, without audio devices.")
    options=parser.parse_args(args)
    if options.wake:
        return wake_cli(options.json)
    dll=native_library() if sys.platform=="win32" else None
    report=inspect_hardware(dll)
    if options.verify:
        workload=report["workload"]=verify(dll)
        report["inference_executed"]=any(r.get("ort_cpu",{}).get("verified") or
                any(trial["verified"] for trial in r["npu"]) for r in workload.get("results",()))
        report["npu_inference_verified"]=workload["npu_verified"]
    if options.json:
        print(json.dumps(report,ensure_ascii=True,allow_nan=False))
    else:
        print("SkyUse NPU   Local adapter and runtime check")
        if not report["adapters"]:
            print(report.get("reason",report["status"]))
        for device in report["adapters"]:
            print(device["name"])
            print("  Direct3D 12   ", "bound" if device["d3d12_bound"] else device["d3d12_status"])
            print("  DirectML      ", "bound" if device["directml_bound"] else
                  device["directml_status"] or "not attempted")
        if options.verify:
            print("  NPU verified  ",workload["npu_verified"])
            if "reason" in workload:
                print("  Verification  ",workload["reason"])
            for row in workload.get("results",()):
                w,h=row["size"]
                print(f"  {w}x{h}   {row['host_api']}   {row['host']['median_ms']} ms")
                if "ort_cpu" in row:
                    print("    ONNX CPU    ",row["ort_cpu"]["host_to_mask"]["median_ms"],"ms")
                for trial in row["npu"]:
                    print("    NPU   ",trial["provider"],trial.get("reason") or
                          f"{trial['host_to_mask']['median_ms']} ms")
        else:
            print("No inference was executed. Use --verify for the optional local graph.")
        print("Existing compute routes are unchanged.")
    return 0
