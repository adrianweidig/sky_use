"""Opt-in Windows learning test. Opens only the neutral Win32 test fixture.

Build the trusted freefall-fixture from the bundled Rust sources first.
Run with the SkyUse interpreter on an unlocked test desktop.
The default test needs no capture or input. --session opens two test windows
and uses a real SkyUse window stream and focus switch, with no keyboard or mouse input.
"""
from pathlib import Path
import argparse
import ctypes as C
from ctypes import wintypes as W
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def verify_executable(pid, target):
    k = C.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.OpenProcess.restype = W.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
    k.CloseHandle.argtypes = [W.HANDLE]
    proc = k.OpenProcess(0x1000, False, pid)
    assert proc
    try:
        path = C.create_unicode_buffer(32768)
        size = W.DWORD(len(path))
        assert k.QueryFullProcessImageNameW(proc, 0, path, C.byref(size))
        assert Path(path.value).samefile(target)
    finally:
        k.CloseHandle(proc)


def run(home, source, live_session=False, resize=False):
    sys.path.insert(0, str(ROOT / "scripts"))
    from skydive_pipeline import learning, studio_launcher
    from skytools import invoke

    u = C.WinDLL("user32", use_last_error=True)
    u.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
    u.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    u.IsWindow.argtypes = [W.HWND]
    u.SetWindowPos.argtypes = [W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT]
    token = secrets.token_hex(4)
    name = "SkyUse learning lab " + token
    alias = "Practice " + token
    target = home / ("skyuse-lab-" + token + ".exe")
    shortcut = home / "roaming/Microsoft/Windows/Start Menu/Programs" / (name + ".lnk")
    shortcut.parent.mkdir(parents=True)
    shutil.copyfile(source, target)
    shortcut.write_bytes(studio_launcher._windows_link(home, [str(target)], target))
    assert learning.path().resolve().is_relative_to(home)
    learning.scan()
    search = invoke("skydive_apps", dict(query=name))
    assert search["unique"] and len(search["matches"]) == 1
    selected = search["matches"][0]
    assert selected["name"] == name and selected["launchable"]
    key = selected["id"]
    learning.remember(key, alias)
    assert invoke("skydive_apps", dict(query=alias))["matches"][0]["id"] == key
    assert invoke("skydive_apps", dict(id=key))["launched"] is False
    assert not invoke("skydive_windows", dict(query=target.name))["windows"]
    owner = session = verified = None
    try:
        if live_session:
            owner_exe = home / ("skyuse-owner-" + token + ".exe")
            shutil.copyfile(source,owner_exe)
            owner = subprocess.Popen([str(owner_exe)])
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                rows = [w for w in invoke("skydive_windows",dict(query=owner_exe.name))["windows"]
                        if w["window"].split(".")[1]==str(owner.pid)]
                if rows:
                    break
                time.sleep(.04)
            current, = rows
            verify_executable(owner.pid,owner_exe)
            opened = invoke("skydive_start",dict(window=current["window"],activate=False,
                                                 goal="Open the second neutral test window."))
            assert "session" in opened,opened.get("error")
            session = opened["session"]
            try:
                invoke("skydive_apps",dict(id=key,apply=True))
            except ValueError as exc:
                assert "acting" in str(exc)
            else:
                raise AssertionError("A separate controller must not be able to launch.")
        start = time.monotonic()
        options = dict(session=session) if session else {}
        launched = invoke("skydive_apps", dict(id=key, apply=True, wait_window_ms=2000, **options))
        submitted = round(1000 * (time.monotonic() - start), 1)
        assert launched.get("launched") and not launched["verified"], launched
        deadline = start + 10
        found = launched
        # If the combined request misses the window, locate it solely to
        # clean up the test program. Never send another launch request.
        while not found.get("windows") and time.monotonic() < deadline:
            found = invoke("skydive_windows", dict(app_id=key))
            if found.get("windows"):
                break
            time.sleep(0.04)
        assert found.get("matched_by") == "local_app_index"
        row, = found["windows"]
        assert row["app"].casefold() == target.name.casefold()
        win, pid = map(int, row["window"].split("."))
        actual = W.DWORD()
        assert u.GetWindowThreadProcessId(win, C.byref(actual)) and actual.value == pid
        verify_executable(pid, target)
        verified = (win, pid)
        assert launched["window_state"] == "visible" and launched["windows"] == found["windows"]
        elapsed = round(1000 * (time.monotonic() - start), 1)
        assert invoke("skydive_windows",dict(query=alias))["windows"][0]["window"] == row["window"]
        if session:
            from skyuse_pilot import arguments, select_window
            from skyuse import Desktop
            with Desktop() as chooser:
                choice = arguments(["--app",alias,"--region","8","8","90","90","--text","scroll down"])
                assert select_window(choice,chooser)["window"] == choice.window == row["window"]
            state = invoke("skydive_status",dict(session=session))
            assert state["task"]["actions"]==1 and state["window"]==current["window"]
            change = invoke("skydive_run",dict(session=session,apply=True,plan=[dict(action="focus",window=row["window"])]))
            assert not change.get("error") and change["stream"]["window"]==row["window"],change.get("error")
        if resize:
            if not session:
                session = invoke("skydive_start",dict(window=row["window"],activate=False,
                                                       goal="Check capture termination on a resized test window."))["session"]
            # Only resize our verified test process. A changed crop cannot
            # authorize more input or a retry against the old generation.
            assert u.SetWindowPos(win,None,0,0,row["bounds"][2]+120,row["bounds"][3]+60,0x16)
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                status=invoke("skydive_status",dict(session=session))
                if status.get("already_ended"):
                    break
                time.sleep(.08)
            assert status.get("code")=="capture_ended" and status.get("check_effect_before_retry"),status.get("code")
            stopped=invoke("skydive_stop",dict(session=session))
            assert stopped.get("stopped") and stopped.get("already_ended") and not stopped.get("error")
            session=None
    finally:
        try:
            if session:
                invoke("skydive_stop",dict(session=session))
        finally:
            if owner and owner.poll() is None:
                owner.terminate()
                owner.wait(5)
            if verified and u.IsWindow(verified[0]):
                win,pid = verified
                assert u.GetWindowThreadProcessId(win, C.byref(actual)) and actual.value == pid
                verify_executable(pid,target)
                assert u.PostMessageW(win, 0x0010, 0, 0)
                deadline = time.monotonic() + 5
                while u.IsWindow(win) and time.monotonic() < deadline:
                    time.sleep(.05)
                assert not u.IsWindow(win)
    shortcut.unlink()
    try:
        invoke("skydive_apps", dict(id=key, apply=True))
    except ValueError as exc:
        assert "Registration changed" in str(exc)
    else:
        raise AssertionError("The removed registration must not launch.")
    assert learning.clear(confirm=True)["cleared"]
    print(f"PASS. Real shortcut, alias, preview, launch, window identity and removal. "
          f"Single launch and window lookup {submitted} ms. Independent process check complete at {elapsed} ms.")


if __name__ == "__main__":
    if sys.platform != "win32" or not __debug__:
        raise SystemExit("Run under Windows with assertions enabled.")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--session", action="store_true",help="Use two new neutral test windows, launch under the live session and change focus.")
    p.add_argument("--resize",action="store_true",help="Test stream termination and cleanup after resizing the neutral fixture.")
    p.add_argument("--fixture", type=Path, default=ROOT / "vendor/freefall/clients/target/debug/freefall-fixture.exe")
    options = p.parse_args()
    source = options.fixture.resolve(strict=True)
    if source.name != "freefall-fixture.exe":
        raise SystemExit("Use only the neutral test fixture.")
    base = Path(os.environ["LOCALAPPDATA"]).resolve()
    with tempfile.TemporaryDirectory(prefix="skyuse-learning-lab-", dir=base) as folder:
        home = Path(folder).resolve()
        assert home.parent == base
        with patch.dict(os.environ, LOCALAPPDATA=str(home), APPDATA=str(home / "roaming")):
            run(home, source, options.session, options.resize)
