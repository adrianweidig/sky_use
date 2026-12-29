"""Time one local SkyUse MCP startup and warmed tools/list requests without calling tools."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from statistics import median
import subprocess
import sys
import threading
from time import perf_counter_ns

from skyuse_companion import PY, TOOLS
from . import __version__
from .mcp_profiles import launcher


METHOD = "skyuse-stdio-tools-list-v1"
PROTOCOL = "2025-11-25"
WARMUP = 5
TIMEOUT = 15
MAX_REPLY = 1024 * 1024
MAX_REFERENCE = 32 * 1024
CORE = {"skyuse_" + name for name in (
    "apps", "control", "inspect", "memory", "observe", "run", "start", "status", "stop", "windows")}
COMPANION = {"freefall_" + name for name in TOOLS}
METRICS = ("startup_initialize_ms", "median_ms", "p95_ms")


class BenchmarkError(Exception):
    """Only fixed messages may be shown. Replies, file names and child diagnostics stay private."""


def _platform():
    if sys.platform == "linux":
        wayland = os.getenv("WAYLAND_DISPLAY") or os.getenv("XDG_SESSION_TYPE", "").lower() == "wayland"
        return "linux-wayland" if wayland else "linux-x11"
    return sys.platform


def _expected(home, platform):
    names = CORE.copy()
    if platform == "win32":
        names.add("skyuse_pipeline")
        if (home / "scripts/demo.py").is_file():
            names.add("skyuse_demo")
    if platform == "linux-wayland":
        names -= {"skyuse_apps", "skyuse_control", "skyuse_run"}
    if (home / "scripts/skyuse_freefall_mcp.py").is_file() and (home / "companion/current.json").is_file():
        return names, names | COMPANION
    return (names,)


def _wire(method, request_id=None, params=None):
    msg = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        msg["id"] = request_id
    if params is not None:
        msg["params"] = params
    return json.dumps(msg, separators=(",", ":")).encode() + b"\n"


def _request(process, request, request_id, started=None):
    # Encode before timing. Stop after receiving and decoding the complete reply.
    if started is None:
        started = perf_counter_ns()
    process.stdin.write(request)
    process.stdin.flush()
    raw = process.stdout.readline(MAX_REPLY + 1)
    if len(raw) > MAX_REPLY or not raw.endswith(b"\n"):
        raise BenchmarkError("Incomplete or oversized MCP reply.")
    reply = json.loads(raw.decode("utf-8"))
    elapsed = perf_counter_ns() - started
    if (not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0"
            or type(reply.get("id")) is not int or reply["id"] != request_id
            or "error" in reply or not isinstance(reply.get("result"), dict)):
        raise BenchmarkError("Unexpected MCP response.")
    return reply["result"], elapsed


def _catalog(result, expected):
    tools = result.get("tools")
    if (set(result) != {"tools"} or not isinstance(tools, list)
            or not all(isinstance(tool, dict) and isinstance(tool.get("name"), str)
                       and isinstance(tool.get("inputSchema"), dict)
                       and tool["inputSchema"].get("type") == "object" for tool in tools)):
        raise BenchmarkError("Invalid MCP tool definitions.")
    names = {tool["name"] for tool in tools}
    if len(names) != len(tools) or names not in expected:
        raise BenchmarkError("Unexpected, missing or duplicate MCP tools.")
    return tools


def _exchange(process, started, platform, expected, samples):
    hello, startup = _request(process, _wire("initialize", 1, {
        "protocolVersion": PROTOCOL, "capabilities": {},
        "clientInfo": {"name": "skyuse-benchmark", "version": "1"},
    }), 1, started)
    server, caps = hello.get("serverInfo"), hello.get("capabilities")
    if (hello.get("protocolVersion") != PROTOCOL or not isinstance(server, dict)
            or server.get("name") != "skyuse" or server.get("version") != __version__
            or not isinstance(caps, dict) or not isinstance(caps.get("tools"), dict)):
        raise BenchmarkError("SkyUse server, version or protocol mismatch.")
    process.stdin.write(_wire("notifications/initialized"))
    process.stdin.flush()
    catalog, times = None, []
    for index in range(WARMUP + samples):
        number = index + 2
        reply, elapsed = _request(process, _wire("tools/list", number), number)
        tools = _catalog(reply, expected)
        if catalog is None:
            catalog = tools
        elif tools != catalog:
            raise BenchmarkError("The MCP tool catalog changed during the run.")
        if index >= WARMUP:
            times.append(elapsed)
    process.stdin.close()
    if process.stdout.read(1) or process.wait() != 0:
        raise BenchmarkError("Unexpected MCP server shutdown.")
    fingerprint = hashlib.sha256(json.dumps(catalog, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return _report(__version__, platform, len(catalog), fingerprint, startup, times)


def _measure(home, samples):
    platform = _platform()
    python, script = home / "pipeline-venv" / PY, home / "scripts" / "skytools.py"
    if not home.is_absolute() or not python.is_file() or not script.is_file():
        raise BenchmarkError("Install the SkyUse runtime before running the benchmark.")
    command = launcher(python, script)
    expected = _expected(home, platform)
    # No desktop addresses, tokens, model settings, user profile or Windows badge preference.
    env = {k: os.environ[k] for k in ("SystemRoot", "SystemDrive", "WINDIR") if k in os.environ}
    if sys.platform == "linux":
        env["XDG_SESSION_TYPE"] = platform.removeprefix("linux-")
    started = perf_counter_ns()
    process = subprocess.Popen(
        [command["command"], *command["args"]], cwd=home, env=env, shell=False,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    result = []

    def run():
        try:
            with process.stdout, process.stdin:
                result.append(_exchange(process, started, platform, expected, samples))
        except BenchmarkError as exc:
            result.append(exc)
        except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
            result.append(BenchmarkError("Could not read the local MCP exchange."))

    # Blocking pipe reads need a deadline on Windows as well as on Unix.
    worker = threading.Thread(target=run, daemon=True)
    try:
        worker.start()
        worker.join(max(0, TIMEOUT - (perf_counter_ns() - started) / 1e9))
        if worker.is_alive():
            raise BenchmarkError("The local MCP benchmark timed out.")
        if not result:
            raise BenchmarkError("The local MCP exchange failed.")
        if isinstance(result[0], BenchmarkError):
            raise result[0]
        return result[0]
    finally:
        if process.poll() is None:
            # Windows venv launchers can forward the pipes to a child. Signal EOF too.
            try:
                process.stdin.close()
            except OSError:
                pass
            if process.poll() is None:
                process.kill()
            process.wait(timeout=1)
            worker.join(timeout=.25)


def _report(version, platform, count, fingerprint, startup, times):
    return {
        "method": METHOD, "skyuse_version": version, "platform": platform, "protocol": PROTOCOL,
        "tool_count": count, "catalog_sha256": fingerprint, "warmup": WARMUP, "samples": len(times),
        "startup_initialize_ns": startup, "startup_initialize_ms": startup / 1e6,
        "roundtrips_ns": times, "median_ms": median(times) / 1e6,
        "p95_ms": sorted(times)[(95 * len(times) - 1) // 100] / 1e6,
    }


def _unique(items):
    value = dict(items)
    if len(value) != len(items):
        raise ValueError
    return value


def _reference(home, filename, samples):
    from .app_inventory import _local, _remote_mounts

    try:
        if "://" in filename or filename.startswith(("//", "\\\\")):
            raise ValueError
        path = Path(filename).absolute()
        if not _local(path, _remote_mounts()):
            raise ValueError
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_REFERENCE:
            raise ValueError
        with path.open("rb") as stream:
            raw = stream.read(MAX_REFERENCE + 1)
        if len(raw) != info.st_size:
            raise ValueError
        data = json.loads(raw, object_pairs_hook=_unique)
        version, fingerprint = data["skyuse_version"], data["catalog_sha256"]
        startup, times = data["startup_initialize_ns"], data["roundtrips_ns"]
        platform, count = _platform(), data["tool_count"]
        counts = {len(names) for names in _expected(home, platform)}
        if (not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) or len(version) > 32
                or not re.fullmatch("[0-9a-f]{64}", fingerprint)
                or type(count) is not int or count not in counts
                or not isinstance(times, list) or len(times) != samples
                or any(type(t) is not int or t <= 0 for t in (startup, *times))
                or startup + sum(times) > TIMEOUT * 1_000_000_000):
            raise ValueError
        checked = _report(version, platform, count, fingerprint, startup, times)
        if json.dumps(data, sort_keys=True, allow_nan=False) != json.dumps(checked, sort_keys=True):
            raise ValueError
        return checked
    except (OSError, TypeError, KeyError, ValueError, RecursionError):
        raise BenchmarkError("Use a local SkyUse --json report with the same method, platform and sample count.") from None


def cli(home, args):
    parser = argparse.ArgumentParser(
        prog="skyuse benchmark", description=__doc__, allow_abbrev=False,
        epilog="Use 'skyuse benchmark --graphics --help' for offline image timings. "
               "Use 'skyuse benchmark --npu' to check local NPU support.")
    parser.add_argument("--samples", type=int, default=50, help="Timed round trips, 20 to 200 (default 50).")
    parser.add_argument("--json", action="store_true", help="Print a machine-readable report including raw timings.")
    parser.add_argument("--compare", metavar="FILE", help="Compare with your earlier local --json report.")
    opts = parser.parse_args(args)
    try:
        if not 20 <= opts.samples <= 200:
            raise BenchmarkError("Choose 20 to 200 samples.")
        home = Path(home)
        previous = _reference(home, opts.compare, opts.samples) if opts.compare is not None else None
        report = _measure(home, opts.samples)
        if previous:
            if any(previous[key] != report[key] for key in ("tool_count", "catalog_sha256")):
                raise BenchmarkError("The tool catalogs differ. Use a matching SkyUse report.")
            report["comparison"] = {
                "previous": {key: previous[key] for key in ("skyuse_version", *METRICS)},
                "current_minus_previous_ms": {
                    key.removesuffix("_ms"): round(report[key] - previous[key], 7) for key in METRICS},
            }
    except (BenchmarkError, OSError, subprocess.SubprocessError) as exc:
        reason = str(exc) if isinstance(exc, BenchmarkError) else "Could not run the local SkyUse server."
        print(json.dumps({"error": reason}) if opts.json else reason, file=sys.stdout if opts.json else sys.stderr)
        return 1
    if opts.json:
        print(json.dumps(report, allow_nan=False))
    else:
        print(f"SkyUse {__version__} on {report['platform']}\nLocal MCP over stdio with {report['tool_count']} tools")
        print(f"Process start through initialize (one run)  {report['startup_initialize_ms']:.3f} ms")
        print(f"Warm tools/list ({opts.samples} samples after {WARMUP} warmups)  "
              f"median {report['median_ms']:.3f} ms    p95 {report['p95_ms']:.3f} ms")
        if previous:
            change = report["comparison"]["current_minus_previous_ms"]
            print(f"Current minus SkyUse {previous['skyuse_version']} baseline  "
                  f"startup {change['startup_initialize']:+.3f} ms    median {change['median']:+.3f} ms    "
                  f"p95 {change['p95']:+.3f} ms")
        print("Discovery only. No desktop action, agent or model was timed.")
    return 0
