"""Verify an explicitly opened Windows folder without reading titles or folder entries."""
from pathlib import PureWindowsPath
from time import monotonic, sleep


def _location(shell, hwnd, path):
    # Explorer tabs can share an HWND. Don't query even a location when the
    # newly opened window cannot be associated with exactly one shell view.
    views = [view for view in shell.Windows() if view.HWND == hwnd]
    if len(views) != 1:
        return False
    location = views[0].Document.Folder.Self.Path
    return isinstance(location, str) and str(PureWindowsPath(location)) == str(PureWindowsPath(path))


def prepare(session, path):
    """Snapshot only window identifiers. Lack of a COM bridge permits opening, never binding."""
    try:
        import pythoncom
        import win32api
        from win32com.client import Dispatch
        executable = str(PureWindowsPath(win32api.GetWindowsDirectory()) / "explorer.exe")
    except (ImportError, OSError, AttributeError):
        return None
    previous = {w["window"] for w in session.windows()}

    def follow():
        requested = session.result("folder_requested")
        end = monotonic() + 1.5
        while True:
            active = [w for w in session.windows() if w.get("active") is True]
            if len(active) == 1 and active[0]["window"] not in previous:
                if active[0].get("app", "").casefold() != "explorer.exe":
                    return requested
                window = active[0]["window"]
                break
            if monotonic() >= end or any(w["window"] != session.initial["window"] for w in active):
                return requested
            sleep(.04)
        hwnd = int(window.partition(".")[0])
        try:
            pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
        except pythoncom.com_error:
            return requested
        try:
            shell = Dispatch("Shell.Application")
            return session.follow(window, executable, lambda: _location(shell, hwnd, path), "folder")
        except (pythoncom.com_error, AttributeError, OSError):
            return requested
        finally:
            shell = None
            pythoncom.CoUninitialize()

    return follow
