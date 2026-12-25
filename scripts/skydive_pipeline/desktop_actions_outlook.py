"""Outlook-only draft creation. Never target a default browser or an existing item."""
from __future__ import annotations

import ctypes
from pathlib import PureWindowsPath
import re
import sys
from urllib.parse import quote, urlencode
from uuid import UUID

from . import app_inventory
from .desktop_commands import _ADDRESS


_CLASSIC = "{0006F03A-0000-0000-C000-000000000046}"
_PACKAGE = "Microsoft.OutlookForWindows_8wekyb3d8bbwe!Microsoft.OutlookforWindows"


def _classic_path():
    """Require the local Outlook COM server and registered executable to agree."""
    import winreg
    try:
        key = "CLSID\\" + _CLASSIC + "\\LocalServer32"
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, key) as server:
            value, kind = winreg.QueryValueEx(server, "")
        if kind != winreg.REG_SZ:
            return None
        match = re.fullmatch(r'("[^"]+"|[^"]+?\.exe)(?: +[/-](?:automation|embedding))*',
                             value.strip(), re.I)
        path = app_inventory._exe(match[1]) if match else ""
        if not path or PureWindowsPath(path).name.casefold() != "outlook.exe":
            return None
        rows = []
        app_inventory._registry(rows, winreg, application="OUTLOOK.EXE")
        if any(PureWindowsPath(row["target"]) == PureWindowsPath(path) for row in rows):
            return path
    except OSError:
        pass
    return None


def _inspector_hwnd(inspector, com):
    try:
        hwnd = inspector.HWND
    except (AttributeError, com.com_error):
        # Classic Outlook versions without a public HWND expose IOleWindow
        # through the Inspector's own COM identity on supported pywin32 builds.
        try:
            from win32com.shell import shell
            iid = getattr(shell, "IID_IOleWindow", None) or com.IID_IOleWindow
            hwnd = inspector._oleobj_.QueryInterface(iid).GetWindow()
        except (ImportError, AttributeError, com.com_error):
            return None
    return hwnd if type(hwnd) is int and hwnd > 0 else None


def _classic(session, command, path):
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    try:
        session.before()
        app = Dispatch(pythoncom.CoCreateInstance(_CLASSIC, None, pythoncom.CLSCTX_LOCAL_SERVER,
                                                   pythoncom.IID_IDispatch))
        session.guard()
        item = app.CreateItem(0)  # olMailItem, always a new object
        if item.Sent is not False or item.EntryID:
            return session.result("check_effect_before_retry")
        for field, value in (("To", command.recipient), ("Subject", command.subject), ("Body", command.body)):
            session.guard()
            setattr(item, field, value)
        session.guard()
        item.Save()
        session.applied = True
        session.guard()
        item.Display(False)
        session.guard()
        try:
            inspector = item.GetInspector
            hwnd = _inspector_hwnd(inspector, pythoncom)
            if not hwnd:
                return session.result("draft_requested")
            windows = [w["window"] for w in session.windows() if w.get("active") is True
                       and w["window"].partition(".")[0] == str(hwnd)]
            if len(windows) != 1:
                return session.result("draft_requested")

            def proof():
                return (item.Sent is False and item.Saved is True and item.EntryID
                        and item.To == command.recipient and item.Subject == command.subject
                        and item.Body.rstrip("\r\n") == command.body
                        and inspector.CurrentItem.EntryID == item.EntryID
                        and _inspector_hwnd(inspector, pythoncom) == hwnd)

            return session.follow(windows[0], path, proof, "draft")
        except (AttributeError, pythoncom.com_error):
            return session.result("draft_requested")
    finally:
        # Drop all apartment-bound COM references before leaving the apartment.
        inspector = item = app = None
        pythoncom.CoUninitialize()


def _uri(command):
    fields = {k: v for k, v in (("subject", command.subject), ("body", command.body)) if v}
    params = urlencode(fields, quote_via=quote)
    return "mailto:" + quote(command.recipient, safe="@") + ("?" + params if params else "")


def _packaged(session, command):
    """ActivateForProtocol targets one registered AUMID, independent of default mail handlers."""
    ole = ctypes.WinDLL("ole32.dll", winmode=0x800)
    shell = ctypes.WinDLL("shell32.dll", winmode=0x800)
    ptr, wide, hr, uint = ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int32, ctypes.c_uint32
    out = ctypes.POINTER(ptr)

    def guid(g):
        return ctypes.create_string_buffer(UUID(g).bytes_le)

    def api(fn, *args):
        fn.restype, fn.argtypes = hr, args
        return fn

    def method(obj, slot, *args):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ptr))).contents
        return ctypes.WINFUNCTYPE(hr, ptr, *args)(table[slot])

    create = api(ole.CoCreateInstance, ptr, ptr, uint, ptr, out)
    item_from_name = api(shell.SHCreateItemFromParsingName, wide, ptr, ptr, out)
    array_from_item = api(shell.SHCreateShellItemArrayFromShellItem, ptr, ptr, out)
    ole.CoUninitialize.argtypes, ole.CoUninitialize.restype = (), None
    manager, item, items = ptr(), ptr(), ptr()
    initial = api(ole.CoInitializeEx, ptr, uint)(None, 2)
    if initial not in (0, 1, -2147417850):
        return session.result("outlook_unavailable")
    try:
        if (create(guid("45ba127d-10a8-46ea-8ab7-56ea9078943c"), None, 4,
                   guid("2e941141-7f97-4756-ba1d-9decde894a3d"), ctypes.byref(manager)) < 0
                or not manager
                or item_from_name(_uri(command), None, guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"),
                                  ctypes.byref(item)) < 0 or not item
                or array_from_item(item, guid("b63ea76d-1f85-456f-a19c-48159efa858b"),
                                   ctypes.byref(items)) < 0 or not items):
            return session.result("outlook_unavailable")
        activate = method(manager, 5, wide, ptr, ctypes.POINTER(uint))
        pid = uint()
        session.before()
        if activate(manager, _PACKAGE, items, ctypes.byref(pid)) < 0:
            return session.result("check_effect_before_retry")
        session.applied = True
        session.guard()
        # A successful protocol activation has no message read-back interface.
        return session.result("draft_requested")
    finally:
        for obj in (items, item, manager):
            if obj:
                method(obj, 2)(obj)  # IUnknown::Release
        if initial in (0, 1):
            ole.CoUninitialize()


def compose(session, command):
    address = command.recipient
    if (command.target not in ("", "Outlook") or len(command.subject) > 255
            or address and (not _ADDRESS.fullmatch(address) or len(address) > 254
                            or len(address.partition("@")[0]) > 64)):
        return session.result("unsupported_request")
    if sys.platform != "win32":
        return session.result("outlook_unavailable")
    window = session.initial["window"]
    classic = _classic_path()
    packaged = bool(app_inventory._package_name(_PACKAGE))
    if classic and app_inventory.matches_window(window, "windows_exe", classic):
        return _classic(session, command, classic)
    if packaged and app_inventory.matches_window(window, "windows_aumid", _PACKAGE):
        return _packaged(session, command)
    # A generic "new mail" only applies inside an already bound Outlook.
    if not command.target or not (classic or packaged):
        return session.result("outlook_unavailable")
    if classic and packaged:
        return session.result("ambiguous_target")
    return _classic(session, command, classic) if classic else _packaged(session, command)
