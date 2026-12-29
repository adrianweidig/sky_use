"""Run checked actions in one visible Windows window, without activation."""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import re
import sys
from time import perf_counter

HOME = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(HOME / "scripts"))

from skydive_pipeline import session_access as lease
from skydive_pipeline.background_actions import Refused, Request, perform


def require(ok, code):
    if not ok:
        raise Refused(code)


@contextlib.contextmanager
def control(*, observe=False):
    """Share the controller stop event. Never reuse or signal another controller."""
    lease.check_update_lock()
    k = C.WinDLL("kernel32", use_last_error=True)
    k.CreateEventW.argtypes = [C.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR]
    k.CreateEventW.restype = W.HANDLE
    k.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    k.WaitForSingleObject.restype = W.DWORD
    k.CloseHandle.argtypes = [W.HANDLE]
    u = C.WinDLL("user32", use_last_error=True)
    u.GetAsyncKeyState.argtypes = [C.c_int]
    u.GetAsyncKeyState.restype = C.c_short
    C.set_last_error(0)
    handle = k.CreateEventW(None, True, False, lease.OBSERVERS_EVENT if observe else lease.CONTROL_EVENT)
    exists = C.get_last_error() == 183
    require(handle, "control_unavailable")
    try:
        require(observe or not exists, "control_busy")

        def check():
            lease.check_update_lock()
            require(k.WaitForSingleObject(handle, 0) == 258 and not u.GetAsyncKeyState(0x1B) & 0x8000,
                    "stopped")

        check()
        yield check
    finally:
        k.CloseHandle(handle)


def bind_window(window, app):
    import engine
    import risk

    require(re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,9}", window), "invalid_window")
    require(app.casefold().endswith(".exe") and app.casefold() not in risk.SYSTEM_APPS
            and 4 < len(app) <= 256 and app.isprintable() and app.strip() == app
            and not app.startswith("-") and not any(c in app for c in "/\\:"), "unsupported_app")
    target = next((w for w in engine.windows() if w["window"] == window
                   and w["app"].casefold() == app.casefold()), None)
    require(target and target.get("bounds"), "window_changed")
    bounds = tuple(target["bounds"])
    hwnd, pid = map(int, window.split("."))
    from skydive_pipeline.owned_dialog import identity
    u = engine.U
    pinned = identity(pid)
    require(pinned, "process_unavailable")
    created = pinned[1]

    def verify():
        actual = W.DWORD()
        require(u.GetWindowThreadProcessId(hwnd, C.byref(actual)) and actual.value == pid
                and u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd)
                and identity(pid) == pinned, "window_changed")
        rect = W.RECT()
        require(engine.D.DwmGetWindowAttribute(hwnd, 9, C.byref(rect), C.sizeof(rect)) == 0
                and (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top) == bounds,
                "window_moved")

    verify()
    return f"{window}.{created}", verify, bounds


class ReaderGuard:
    """Bind the plan to the initiating read-only session, without promoting it."""
    def __init__(self, token, window, bounds):
        self.token, self.window, self.bounds = token, window, tuple(bounds)
        self.generation = None

    def __call__(self):
        import sky
        try:
            state = sky.client(self.token, {"op":"stats"})
        except (ValueError, OSError, RuntimeError):
            raise Refused("reader_unavailable") from None
        require(isinstance(state, dict) and not state.get("stopped") and "error" not in state
                and not state.get("requires_user_resume"), "reader_unavailable")
        require(state.get("access") == "observe" and state.get("read_only") is True
                and state.get("window") == self.window and state.get("bounds") == list(self.bounds)
                and type(state.get("generation")) is int, "reader_changed")
        if self.generation is None:
            self.generation = state["generation"]
        require(self.generation == state["generation"], "reader_changed")


class WindowGuard:
    """An expected modal can temporarily replace its own foreground parent."""
    def __init__(self, client, check, verify, window, *, track_focus, reader=None):
        from skydive_pipeline.owned_dialog import api
        self.client, self.check, self.verify = client, check, verify
        self.window, self.track_focus, self.reader = window, track_focus, reader
        self.parent = int(window.split(".")[0])
        self.user32 = api()[0]
        self.foreground = self.user32.GetForegroundWindow()
        self.expect_picker = False
        self.dialog = None

    def __call__(self):
        self.check()
        if self.reader:
            self.reader()
            self.check()
        self.verify()
        if self.track_focus:
            self.guard_focus(self.user32.GetForegroundWindow())
        if self.client.lifecycle is not None:
            self.client._active()

    def guard_focus(self, current):
        if current == self.foreground:
            return
        from skydive_pipeline.owned_dialog import modal, process_id
        require(self.foreground == self.parent and self.expect_picker and current, "focus_changed")
        candidate = f"{current}.{process_id(current)}"
        info = modal(self.window)
        require(info and info["state"] == "owned_dialog" and info["window"] == candidate
                and self.dialog in (None, candidate), "focus_changed")
        self.dialog = candidate


async def run(args, request, check):
    import skyuse_companion as companion
    import skyuse_local_mcp as private

    pin, verify, bounds = bind_window(args.window, args.app)
    options = private._args(["--private", args.app, "--share-app-with-mcp",
                             *(["--allow-background"] if args.apply else []), "--seconds", "90" if args.flow else "38"])
    client = private.PrivateApp(options, HOME, companion.source_dir(HOME), window_pin=pin)

    reader = ReaderGuard(request["reader"], args.window, bounds) if args.flow and "reader" in request else None
    guard = WindowGuard(client, check, verify, args.window, track_focus=args.flow and args.apply, reader=reader)
    timings = {} if args.timings else None
    started = perf_counter()
    try:
        if args.flow:
            from skydive_pipeline.background_flow import run_flow
            result = await run_flow(client, request, guard, window=args.window, bounds=bounds,
                                    apply=args.apply, timeout=args.wait_ms/1000, timings=args.timings)
        else:
            result = await perform(client, request, guard, apply=args.apply, result_timeout=args.wait_ms / 1000,
                                   bounds=bounds, timings=timings)
    finally:
        finished = perf_counter()
        await client.close()
    if timings is not None:
        timings["action_total"] = round((finished - started) * 1000)
        timings["shutdown"] = round((perf_counter() - finished) * 1000)
        result["timing_ms"] = timings
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Bad arguments can include UI text. Keep errors as short, fixed codes as well.
        raise Refused("invalid_arguments")


def main(argv=None):
    p = Parser(prog="skyuse background", description=__doc__, allow_abbrev=False)
    p.add_argument("window", help="HWND.PID from skyuse_windows")
    p.add_argument("app", help="Exact executable name from skyuse_windows")
    p.add_argument("label", nargs="?", help="Exact accessible name from skyuse_inspect")
    p.add_argument("--flow", action="store_true", help="Bounded JSON plan from UTF-8 stdin. No send step")
    p.add_argument("--role", help="Optional accessible role from skyuse_inspect, e.g. button or input")
    p.add_argument("--box", nargs=4, type=int, metavar=("X", "Y", "W", "H"),
                   help="Also require this inspected UIA box and --role. Never a click point")
    p.add_argument("--type", action="store_true", help="Append one ordinary UTF-8 line from stdin")
    p.add_argument("--expect", help="Unique, new accessible name that confirms the change")
    p.add_argument("--apply", action="store_true", help="Perform the input once. Default is dry-run")
    p.add_argument("--wait-ms", type=int, default=5000, help="Wait for effect, 250 to 15000 ms")
    p.add_argument("--timings", action="store_true", help="Include local phase durations in milliseconds")
    args = p.parse_args(argv)
    require(sys.platform == "win32", "unsupported_platform")
    require(250 <= args.wait_ms <= 15000, "invalid_timeout")
    value = None
    if args.flow:
        from skydive_pipeline.background_flow import MAX_BYTES, parse
        require(all(v is None for v in (args.label, args.role, args.box, args.expect)) and not args.type,
                "invalid_arguments")
        require(sys.stdin and not sys.stdin.isatty(), "stdin_required")
        request = parse(sys.stdin.buffer.read(MAX_BYTES+1))
        if request["steps"][0]["action"] == "verify_delivery":
            args.apply = False
    elif args.type:
        require(sys.stdin and not sys.stdin.isatty(), "stdin_required")
        data = sys.stdin.buffer.read(4097)
        require(len(data) <= 4096, "invalid_text")
        try:
            value = data.decode("utf8").removesuffix("\n").removesuffix("\r")
        except UnicodeDecodeError:
            raise Refused("invalid_text") from None
    if not args.flow:
        request = Request(args.label, args.expect, value, args.role, tuple(args.box) if args.box else None)
    with control(observe=not args.apply) as check:
        receipt = asyncio.run(run(args, request, check))
    print(json.dumps(stop_info(receipt)))
    return 0 if receipt["state"] == "ready" or receipt["effect_verified"] else 2


def stop_info(receipt):
    last = (receipt.get("steps") or [receipt])[-1]
    reason = last.get("reason", last.get("state", receipt.get("state")))
    if reason in {"stopped","draft_interrupted","manual_stop","reader_unavailable","reader_changed"}:
        receipt.update(requires_user_resume=True, input_state="stopped", check_effect_before_retry=True)
    if reason == "focus_changed":
        receipt.update(input_state="interrupted", check_effect_before_retry=True)
    return receipt


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Refused as exc:
        print(json.dumps(stop_info(dict(state=str(exc), attempted=False, effect_verified=False))))
        raise SystemExit(1)
    except (Exception, KeyboardInterrupt):
        print(json.dumps(dict(state="unavailable", effect_verified=False, check_effect_before_retry=True)))
        raise SystemExit(1)
