"""Opt-in Installed Apps entry for the per-user Windows Studio launcher.

The Settings command runs this file directly with isolated Python and no
site packages. Its only removable files are the three fixed launcher paths.
The application, environment, client registrations and user data stay put.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid


DISPLAY_NAME = "SkyUse Studio launcher"
APP_ID = "io.github.skyuse.Studio"
KEY = APP_ID + ".Launcher"
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
SCRIPT = "scripts/skydive_pipeline/studio_installation.py"
VERSION = re.compile(r"[0-9][0-9A-Za-z._+-]{0,62}")
DIGEST = re.compile(r"[0-9a-f]{64}")
KEPT = ("SkyUse runtime", "client connections", "settings", "learning data", "databases", "models")
ERRORS = {
    "platform": "Only available on Windows.",
    "location": "Use the normal local SkyUse installation. Links and redirected locations are not supported.",
    "legacy": "The separately managed SkydiveLocal installation must be managed by its original installer.",
    "receipt": "The original Studio launcher or installation receipt is missing, incomplete or changed.",
    "registry": "An existing Installed Apps entry has unexpected values. It was left in place.",
    "changed": "The installation changed during this operation. Check the launcher and its registration.",
    "cleanup": "Launcher removal was incomplete. A protected or locked file was kept. Check the Start menu and SkyUse folder.",
    "access": "Windows could not manage this launcher registration. Check access and whether the shortcut is in use.",
}


class Refused(Exception):
    """Fixed codes only. No path, registry value, or user data in diagnostics."""


def _check(condition: bool, code: str = "receipt"):
    if not condition:
        raise Refused(code)


def _regular(info, *, directory=False):
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        return False
    return stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def _location(path: Path):
    _check(path.is_absolute() and ".." not in path.parts and not path.anchor.startswith(("\\", "//"))
           and str(path).isprintable() and '"' not in str(path)
           and not any(":" in part for part in path.parts[1:]), "location")
    for parent in reversed(path.parents):
        try:
            _check(_regular(parent.lstat(), directory=True), "location")
        except FileNotFoundError:
            break


def _present(path: Path):
    _location(path)
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _paths(home: Path) -> tuple[Path, Path, Path]:
    base = Path(os.environ["LOCALAPPDATA"])
    _check(home == base / "SkyUse", "location")
    _check(not _present(base / "SkydiveLocal/install.json"), "legacy")
    link = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/SkyUse Studio.lnk"
    files = (link, home / "studio.ico", home / ".studio-shortcut.json")
    for path in files:
        _location(path)
    return files


def _sha(data: bytes):
    return hashlib.sha256(data).hexdigest()


def _read(path: Path, limit: int = 4 << 20) -> tuple[bytes, tuple[int, int, str]]:
    _location(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise Refused("receipt") from None
    _check(_regular(info) and 0 < info.st_size <= limit, "location")
    with path.open("rb") as stream:
        _check(os.path.samestat(info, os.fstat(stream.fileno())), "changed")
        data = stream.read(limit + 1)
    _check(len(data) == info.st_size, "changed")
    return data, (info.st_dev, info.st_ino, _sha(data))


def _json(raw: bytes) -> dict:
    def unique(pairs):
        record = dict(pairs)
        _check(len(record) == len(pairs))
        return record

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise Refused("receipt") from None
    _check(isinstance(value, dict))
    return value


def _record(home: Path, version: str, receipt: str) -> dict:
    _check(isinstance(version, str) and VERSION.fullmatch(version), "registry")
    _check(isinstance(receipt, str) and DIGEST.fullmatch(receipt), "registry")
    python = home / "pipeline-venv/Scripts/pythonw.exe"
    # REG_SZ, direct executable, absolute quoted paths. No shell, PATH, site
    # packages, caller-supplied arguments, silent switch or install tree delete.
    record = {
        "DisplayVersion": version,
        "DisplayIcon": f'"{home / "studio.ico"}",0',
        "Publisher": "SkyUse",
        "NoModify": 1,
        "NoRepair": 1,
        "Comments": "Removes the Start menu launcher only. SkyUse and its data remain installed.",
        "UninstallString": f'"{python}" -I -S -B -X utf8 "{home / SCRIPT}" uninstall',
        "SkyUseShortcutReceipt": receipt,
        "SkyUseComponent": KEY + "/1",
    }
    # Detect accidental edits. This is not a signature against a malicious local user.
    record["SkyUseRecord"] = _sha(json.dumps(record, sort_keys=True).encode())
    record["DisplayName"] = DISPLAY_NAME  # publish only after the other values were written
    return record


def _validate(home: Path, record: dict):
    expected = _record(home, record.get("DisplayVersion"), record.get("SkyUseShortcutReceipt"))
    _check(record == expected, "registry")


def _component(home: Path, paths: tuple[Path, Path, Path]):
    link, icon, marker = paths
    install = _json(_read(home / "install.json", 8 << 20)[0])
    payload = install.get("files")
    _check(isinstance(payload, dict) and isinstance(install.get("version"), str) and VERSION.fullmatch(install["version"]))
    for name in (SCRIPT, "scripts/skydive_pipeline/studio_launcher.py", "scripts/skyuse_studio.py"):
        _check(payload.get(name) == _read(home / name)[1][2])
    _read(home / "pipeline-venv/Scripts/pythonw.exe", 16 << 20)
    raw, receipt = _read(marker, 16384)
    fingerprints = {p: _read(p)[1] for p in (link, icon)}
    _check(_json(raw) == {
        "entry": _sha(os.fsencode(link)),
        "files": {"entry": fingerprints[link][2], "icon": fingerprints[icon][2]},
        "app_id": APP_ID,
    })
    fingerprints[marker] = receipt
    return _record(home, install["version"], receipt[2]), fingerprints


def _exclusive_key(parent, access: int):
    """Create *only* our final key. winreg.CreateKeyEx alone also opens an existing key."""
    from ctypes import wintypes as w

    create = ctypes.WinDLL("advapi32.dll", winmode=0x800).RegCreateKeyExW
    create.argtypes = [w.HKEY, w.LPCWSTR, w.DWORD, w.LPWSTR, w.DWORD, w.DWORD, ctypes.c_void_p,
                       ctypes.POINTER(w.HKEY), ctypes.POINTER(w.DWORD)]
    create.restype = w.LONG
    handle, disposition = w.HKEY(), w.DWORD()
    status = create(int(parent), KEY, 0, None, 0, access, None, ctypes.byref(handle), ctypes.byref(disposition))
    if status:
        raise ctypes.WinError(status)
    return handle.value, disposition.value == 1  # REG_CREATED_NEW_KEY


class _Registry:
    def __init__(self):
        import winreg
        self.api = winreg
        self.name = UNINSTALL + "\\" + KEY

    def _values(self, key) -> dict:
        api = self.api
        count, n, _ = api.QueryInfoKey(key)
        _check(not count and n <= 16, "registry")
        record = {}
        for i in range(n):
            name, value, kind = api.EnumValue(key, i)
            expected = api.REG_DWORD if name in {"NoModify", "NoRepair"} else api.REG_SZ
            _check(kind == expected, "registry")
            record[name] = value
        _check(len(record) == n, "registry")
        return record

    def read(self):
        try:
            key = self.api.OpenKey(self.api.HKEY_CURRENT_USER, self.name)
        except FileNotFoundError:
            return None
        with key:
            return self._values(key)

    def publish(self, record):
        api = self.api
        with api.CreateKeyEx(api.HKEY_CURRENT_USER, UNINSTALL, 0, api.KEY_CREATE_SUB_KEY) as parent:
            key, created = _exclusive_key(parent, api.KEY_READ | api.KEY_SET_VALUE)
        try:
            _check(created, "registry")
            written = {}
            try:
                for name, value in record.items():
                    kind = api.REG_DWORD if isinstance(value, int) else api.REG_SZ
                    api.SetValueEx(key, name, 0, kind, value)
                    written[name] = value
                _check(self._values(key) == record, "changed")
            except (OSError, Refused):
                # Never remove a value added by somebody else during setup.
                self.remove(written)
                raise
        finally:
            api.CloseKey(key)

    def remove(self, expected):
        _check(self.read() == expected, "changed")
        self.api.DeleteKey(self.api.HKEY_CURRENT_USER, self.name)

    def refresh(self, old, new):
        """Only refresh a release number for an unchanged, verified launcher."""
        api = self.api
        fields = ("DisplayVersion", "SkyUseRecord")
        _check(new == old | {name: new[name] for name in fields}, "changed")
        with api.OpenKey(api.HKEY_CURRENT_USER, self.name, 0, api.KEY_READ | api.KEY_SET_VALUE) as key:
            written = old.copy()
            try:
                for name in fields:
                    _check(self._values(key) == written, "changed")
                    api.SetValueEx(key, name, 0, api.REG_SZ, new[name])
                    written[name] = new[name]
                _check(self._values(key) == new, "changed")
            except (OSError, Refused):
                if self._values(key) == written:
                    for name in fields:
                        if written[name] != old[name]:
                            api.SetValueEx(key, name, 0, api.REG_SZ, old[name])
                raise


def _restore(staged):
    remaining = []
    for path, held, digest in reversed(staged):
        try:
            _check(not _present(path) and _read(held)[1] == digest, "changed")
            held.rename(path)
        except (OSError, Refused):
            remaining.append(held.name)
    if remaining:
        raise Refused("cleanup", remaining)


def _remove(registry, record: dict, originals: dict):
    """Stage only receipt-proven files beside themselves. Never enumerate a directory."""
    staged = []
    try:
        for path, digest in originals.items():
            _check(_read(path)[1] == digest, "changed")
            held = path.with_name(".skyuse-launcher-" + uuid.uuid4().hex + ".tmp")
            _check(not _present(held), "changed")
            path.rename(held)
            staged.append((path, held, digest))
            _check(_read(held)[1] == digest, "changed")
        _check(not any(_present(path) for path in originals), "changed")
        registry.remove(record)
    except (OSError, Refused):
        _restore(staged)
        raise
    for i, (_, held, digest) in enumerate(staged):
        try:
            _check(_read(held)[1] == digest, "changed")
            held.unlink()
        except (OSError, Refused):
            # Keep the receipt with the remaining files so that a later
            # shortcut removal can recognize an incomplete launcher.
            _restore(staged[i:])
            raise Refused("cleanup", [p.name for p, _, _ in staged[i:]]) from None


def _dialog(stage: str, reason: str = "", remaining=()) -> bool:
    """Only Windows Settings' explicit Uninstall action may display a dialog."""
    kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
    german = (kernel.GetUserDefaultUILanguage() & 0x3ff) == 7
    if stage == "ask":
        message = ("Nur den Eintrag im Startmenü, das Symbol, die Verknüpfungsquittung und diesen "
                   "Programmeintrag entfernen?" if german else
                   "Remove only the Start menu shortcut, its icon, its receipt and this Installed Apps entry?")
        flags = 0x0004 | 0x0030 | 0x0100  # MB_YESNO, MB_ICONWARNING, default No
    elif stage == "done":
        message = "Die Studio-Verknüpfung wurde entfernt." if german else "The Studio launcher was removed."
        flags = 0x0040
    else:
        message = {
            "location": "Der Installationspfad ist umgeleitet oder nicht eindeutig.",
            "legacy": "Diese Installation wird separat über SkydiveLocal verwaltet.",
            "receipt": "Die Originalquittung fehlt oder die Verknüpfung wurde seit der Installation geändert.",
            "registry": "Ein bestehender Programmeintrag weicht vom Original ab. Er bleibt unverändert.",
            "changed": "Die Installation wurde während des Vorgangs geändert. Bitte prüfe den Eintrag.",
            "cleanup": "Die Verknüpfung konnte nur teilweise entfernt werden. Folgende Dateien bleiben erhalten.",
            "access": "Windows konnte den Eintrag nicht verwalten. Bitte prüfe die Zugriffsrechte.",
        }.get(reason, ERRORS[reason]) if german else ERRORS[reason]
        if remaining:
            message += "\n\n" + "\n".join(remaining)
        flags = 0x0010
    message += ("\n\nSkyUse, die Python-Laufzeit, Client-Verbindungen, Einstellungen, Lerndaten, "
                "Datenbanken und Modelle bleiben erhalten." if german else
                "\n\nSkyUse, its Python runtime, client connections, settings, learning data, databases and models stay installed.")
    show = ctypes.WinDLL("user32.dll", winmode=0x800).MessageBoxW
    show.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    show.restype = ctypes.c_int
    return show(None, message, DISPLAY_NAME, flags) == 6  # IDYES


def _result(status: str, registered: bool, **details):
    return dict(component=DISPLAY_NAME, status=status, registered=registered, **details)


def _manage(home: Path, action: str) -> dict:
    _check(action in ("status", "register", "unregister", "uninstall"), "access")
    paths = _paths(home)
    registry = _Registry()
    record = registry.read()
    if record is None:
        if action != "register":
            return _result("absent", False)
        new, _ = _component(home, paths)
        registry.publish(new)
        return _result("registered", True, version=new["DisplayVersion"])
    _validate(home, record)
    if action == "unregister":
        registry.remove(record)
        return _result("absent", False, removed=["registration"], kept=["Start menu launcher", *KEPT])
    try:
        current, files = _component(home, paths)
        _check(record["SkyUseShortcutReceipt"] == current["SkyUseShortcutReceipt"], "changed")
    except (Refused, OSError):
        if action == "status":
            return _result("changed", True, reason="receipt", can_uninstall=False)
        raise
    if action == "register" and current != record:
        registry.refresh(record, current)
        record = current
    result = _result("registered", True, version=record["DisplayVersion"], can_uninstall=True)
    if action != "uninstall":
        return result
    if not _dialog("ask"):
        return dict(result, cancelled=True)
    # Re-check all proofs after the user prompt. Never trust a receipt to
    # name a file, or delete a freshly installed replacement launcher.
    _check(paths == _paths(home) and registry.read() == record and
           (current, files) == _component(home, paths), "changed")
    _remove(registry, record, files)
    _dialog("done")
    return _result("absent", False, removed=["Start menu launcher", "icon", "launcher receipt", "registration"], kept=KEPT)


def check_shortcut_removal(home: Path) -> None:
    """Prevent leaving our optional Installed Apps entry behind."""
    location = os.environ.get("LOCALAPPDATA")
    if sys.platform != "win32" or not location or home != Path(location) / "SkyUse":
        return
    try:
        record = _Registry().read()
    except (Refused, KeyError, ImportError, OSError, ValueError):
        raise ValueError("Check the SkyUse Studio launcher in Windows Installed apps before removing it.") from None
    if record is not None:
        raise ValueError("Run skyuse launcher unregister first or remove the SkyUse Studio launcher in Windows Installed apps.")


def cli(home: Path, args: list[str]) -> int:
    action = args[0] if len(args) == 1 else "status" if not args else ""
    if action in ("--help", "-h"):
        print("skyuse launcher [status|register|unregister]\n"
              "List the Windows Studio launcher in Installed apps. Requires skyuse shortcut install.\n"
              "Unregister removes the listing only. Uninstall from Settings removes the launcher as well.")
        return 0
    if sys.platform != "win32" and action == "status":
        print(json.dumps(_result("unsupported", False)))
        return 0
    try:
        _check(sys.platform == "win32", "platform")
        result = _manage(home, action)
    except (Refused, OSError, KeyError, ValueError, ImportError) as error:
        reason = error.args[0] if isinstance(error, Refused) else "access"
        remaining = error.args[1] if isinstance(error, Refused) and len(error.args) > 1 else ()
        if action == "uninstall" and sys.platform == "win32":
            if remaining:
                _dialog("error", reason, remaining)
            else:
                _dialog("error", reason)
        result = _result("changed", False, reason=reason, error=ERRORS[reason], leftovers=remaining, kept=KEPT)
        if action != "status":
            if sys.stderr is not None:
                print(json.dumps(result), file=sys.stderr)
            return 1
    if sys.stdout is not None:
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli(Path(__file__).absolute().parents[2], sys.argv[1:]))
