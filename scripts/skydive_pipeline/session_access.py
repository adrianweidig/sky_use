"""Immutable access policy for a SkyUse desktop stream.

The worker, not a particular MCP client, enforces the allow-list. A reader
never holds the desktop input lease and cannot be promoted in place.
"""
from __future__ import annotations

MODES = ("control", "observe", "auto")
UPDATE_EVENT = r"Local\SkyUse.Installing.v1"
# Keep the existing 4.0 controller lock effective during a rolling upgrade.
CONTROL_EVENT = r"Local\SkyDiveLocal.Stop.v1"
OBSERVERS_EVENT = r"Local\SkyUse.Readers.Stop.v1"
VOICE_EVENT = r"Local\SkyUse.Microphone.v1"
READ_OPS = frozenset({"stats", "status", "inspect", "observe", "stop"})
READ_ONLY = "Nur Lesen. Diese Sitzung erlaubt keine Eingaben, App-Starts oder Fokuswechsel."
BUSY = "Steuerung belegt. Keine fremde Sitzung beenden."


class ControlBusy(ValueError):
    """An input lease is held. Missing permissions and I/O errors are distinct."""


def event_exists(name):
    """Query one Windows object without importing the desktop capture engine."""
    import sys
    if sys.platform!="win32":return False
    import ctypes as c
    from ctypes import wintypes as w
    k=c.WinDLL("kernel32",use_last_error=True)
    k.OpenEventW.argtypes=[w.DWORD,w.BOOL,w.LPCWSTR]
    k.OpenEventW.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    h=k.OpenEventW(0x00100000,False,name)
    if h:
        k.CloseHandle(h)
        return True
    error=c.get_last_error()
    if error!=2:raise c.WinError(error)
    return False


def check_update_lock():
    if event_exists(UPDATE_EVENT):
        raise RuntimeError("SkyUse wird aktualisiert. Danach eine neue Sitzung starten.")


def select(access, activate=False, *, permissions=False, portal=False):
    if access not in MODES:
        raise ValueError("access muss control, observe oder auto sein.")
    if portal and access == "control":
        raise ValueError("Desktopportal erlaubt nur Beobachtung.")
    if (portal or access == "observe") and (activate or permissions):
        raise ValueError(READ_ONLY)
    if portal:
        return "observe"
    if activate or permissions:
        return "control"
    return access


def require_access(access, op):
    if access == "control":
        return
    if access != "observe" or not isinstance(op, str) or op not in READ_OPS:
        raise ValueError(READ_ONLY)


def report(value, access):
    """Only add receipt fields. Never include a different session's details."""
    if access not in ("control", "observe"):
        raise ValueError("Ungültiger Sitzungszugriff.")
    if isinstance(value, dict):
        value["access"] = access
        if access == "observe":
            value.update(read_only=True, input=False)
            value.pop("focus_step", None)
        stream = value.get("stream")
        if isinstance(stream, dict):
            stream["access"] = access
            if access == "observe":
                stream.update(read_only=True, input=False)
    return value
