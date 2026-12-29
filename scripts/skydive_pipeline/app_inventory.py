"""Read local application registrations without invoking discovered programs.

Only application names and launch references leave this module. The caller
owns persistence, user intent matching and launch authorization. Warning codes
never include registry contents, file names or subprocess diagnostics.
"""
from __future__ import annotations

import configparser
import ctypes
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import plistlib
import re
import shlex
import stat
import struct
import subprocess
import sys


_MAX_FILE = 256 * 1024
_AUMID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{2,49}_[A-Za-z0-9]{13}![A-Za-z0-9][A-Za-z0-9.-]{0,63}")
_DOCUMENT = re.compile(r"\.(?:docx?|pptx?|xlsx?|pdf|rtf|txt|url|html?|lnk|png|jpe?g|bat|cmd|ps1)$", re.I)
_MAINTENANCE = re.compile(r"^(?:unins(?:tall(?:er)?)?|remove|setup|install(?:er)?|update(?:r)?|repair)(?:\d|\W|$)", re.I)
_RUNNERS = frozenset({
    "cmd", "powershell", "powershell_ise", "pwsh", "mshta", "rundll32", "regsvr32", "wscript",
    "cscript", "msiexec", "reg", "wmic", "shutdown", "schtasks", "explorer", "control",
    "sh", "dash", "bash", "zsh", "fish", "env", "sudo", "pkexec", "gio", "xdg-open", "open",
    "python", "python3", "pythonw", "node", "perl", "ruby", "wine", "java", "javaw",
})


def _label(value: object) -> str:
    if not isinstance(value, str) or not value.isprintable() or not (1 <= len(value) <= 200):
        return ""
    name = value.strip()
    if any(c in name for c in "/\\") or _DOCUMENT.search(name) or _MAINTENANCE.match(name):
        return ""
    return name


def _add(rows: list[dict], name: object, kind: str, target: str, source: str, *aliases: str) -> None:
    name = _label(name)
    if name:
        rows.append(dict(name=name, kind=kind, target=target, source=source,
                         aliases=list(dict.fromkeys(a for a in map(_label, aliases) if a))))


def _merge(rows: list[dict]) -> list[dict]:
    found = {}
    for row in rows:
        key = row["target"] or row["name"]
        if row["kind"] != "linux_desktop":
            key = key.casefold()
        old = found.setdefault((row["kind"], key), row)
        if old is not row:
            old["aliases"] = list(dict.fromkeys([*old["aliases"], row["name"], *row["aliases"]]))
    names = {name.casefold() for row in found.values() if row["target"]
             for name in (row["name"], *row["aliases"])}
    result = (row for row in found.values() if row["target"] or row["name"].casefold() not in names)
    return sorted(result, key=lambda row: (row["name"].casefold(), row["kind"], row["target"]))


def _local_drive(anchor: str) -> bool:
    # Exclude mapped network drives before touching their directory entries.
    return bool(re.fullmatch(r"[a-zA-Z]:\\", anchor)) and ctypes.windll.kernel32.GetDriveTypeW(anchor) == 3


def _remote_mounts() -> tuple[Path, ...]:
    if not sys.platform.startswith("linux"):
        return ()
    result = []
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                head, sep, tail = line.partition(" - ")
                if not sep or len(head.split()) < 5:
                    continue
                fs = tail.partition(" ")[0]
                if fs in {"nfs", "nfs4", "cifs", "smb3", "9p", "ceph", "autofs", "davfs", "afs"} or fs.startswith("fuse"):
                    result.append(Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), head.split()[4])))
    except OSError:
        return (Path("/"),)
    return tuple(result)


def _local(path: Path, mounts: tuple[Path, ...] = ()) -> bool:
    if not path.is_absolute() or ".." in path.parts or path.anchor.startswith(("//", "\\\\")):
        return False
    if os.name == "nt" and not _local_drive(path.anchor):
        return False
    if any(path.is_relative_to(mount) for mount in mounts):
        return False
    try:
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return False
            if sys.platform == "darwin" and hasattr(os, "ST_LOCAL"):
                if not os.statvfs(part).f_flag & os.ST_LOCAL:
                    return False
    except (OSError, ValueError):
        return False
    return True


def _walk(root: Path, suffix: str, mounts: tuple[Path, ...] = (), depth: int = 0, *, stem: str = ""):
    """Descend only within the explicitly supplied application menu."""
    if depth > 5 or not _local(root, mounts):
        return
    try:
        for item in sorted(root.iterdir(), key=lambda p: p.name):
            if item.name.startswith(".") or item.name.casefold() == "startup":
                continue
            if item.suffix.lower() == suffix:
                if stem and item.stem.strip().casefold() != stem:
                    continue
                if _local(item, mounts):
                    yield item
            elif item.suffix.lower() != ".app" and _local(item, mounts) and item.is_dir():
                yield from _walk(item, suffix, mounts, depth + 1, stem=stem)
    except OSError:
        return


def _read(path: Path, mounts: tuple[Path, ...] = ()) -> bytes:
    try:
        if _local(path, mounts) and path.is_file():
            with path.open("rb") as stream:
                data = stream.read(_MAX_FILE + 1)
            if len(data) <= _MAX_FILE:
                return data
    except OSError:
        pass
    return b""


def _plain_binary(name: str) -> bool:
    return bool(name and name not in {".", ".."} and name.isprintable() and
                not any(c in name for c in '/\\:"') and name.casefold() not in _RUNNERS and
                not _MAINTENANCE.match(name))


def _exe(value: object) -> str:
    if not isinstance(value, str) or not value.isprintable():
        return ""
    value = value.strip()
    if len(value) > 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
    path = PureWindowsPath(value)
    if (not re.fullmatch(r"[a-zA-Z]:\\", path.anchor) or path.suffix.casefold() != ".exe"
            or any(c in value[2:] for c in ':*?<>|"') or ".." in path.parts
            or not _plain_binary(path.stem) or any(part.endswith((" ", ".")) for part in path.parts)
            or any(part.casefold() in {"temp", "downloads", "desktop", "documents", "$recycle.bin"}
                   for part in path.parts)):
        return ""
    file = Path(str(path))
    return str(path) if _local(file) and file.is_file() else ""


# MS-SHLLINK sections 2.1 and 2.3. Never ask the shell to resolve or follow
# a shortcut. Accept only a local, argument-free executable from LinkInfo.
_HEADER = bytes.fromhex("4c0000000114020000000000c000000000000046")


def _shortcut(data: bytes) -> str:
    if len(data) < 76 or not data.startswith(_HEADER):
        return ""
    flags = struct.unpack_from("<I", data, 20)[0]
    if not flags & 2 or flags & (0x20 | 0x100 | 0x200 | 0x400 | 0x1000 | 0x2000 | 0x800000 | 0x2000000):
        return ""
    try:
        pos = 76
        if flags & 1:
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        size, head, kind, _, local, network, suffix = struct.unpack_from("<7I", data, pos)
        if (head != 28 and head < 36) or kind != 1 or network or not head <= size <= len(data) - pos:
            return ""
        block = data[pos:pos + size]
        if head >= 36:
            uni, uni_suffix = struct.unpack_from("<II", block, 28)
            if uni and uni_suffix:
                if not (head <= uni < size and head <= uni_suffix < size - 1 and
                        block[uni_suffix:uni_suffix + 2] == b"\0\0"):
                    return ""
                end = next(i for i in range(uni, size - 1, 2) if block[i:i + 2] == b"\0\0")
                return _exe(block[uni:end].decode("utf-16le"))
        if head <= local < size and head <= suffix < size and not block[suffix]:
            return _exe(block[local:block.index(0, local)].decode("mbcs" if os.name == "nt" else "ascii"))
    except (ValueError, StopIteration, struct.error):
        pass
    return ""


def _start_apps() -> list[dict]:
    # Use the system PowerShell on both native Windows and WOW64, with no
    # profiles, path lookup or application data interpolated into the command.
    buf = ctypes.create_unicode_buffer(32768)
    kernel = ctypes.windll.kernel32
    if not 0 < kernel.GetSystemWindowsDirectoryW(buf, len(buf)) < len(buf):
        raise OSError
    wow = ctypes.c_int()
    if not kernel.IsWow64Process(kernel.GetCurrentProcess(), ctypes.byref(wow)):
        raise OSError
    system = Path(buf.value) / ("Sysnative" if wow.value else "System32")
    exe = system / "WindowsPowerShell/v1.0/powershell.exe"
    script = (
        "$ErrorActionPreference='Stop'; $env:PSModulePath=$PSHOME+'\\Modules'; "
        "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
        "StartLayout\\Get-StartApps | Microsoft.PowerShell.Utility\\Select-Object Name, AppID | "
        "Microsoft.PowerShell.Utility\\ConvertTo-Json -Compress"
    )
    proc = subprocess.run([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
                          cwd=str(exe.parent), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=12, check=True, creationflags=0x08000000)
    if len(proc.stdout) > 4 * 1024 * 1024:
        raise ValueError
    parsed = json.loads(proc.stdout.decode("utf-8-sig").strip() or "[]")
    return parsed if isinstance(parsed, list) else [parsed]


@lru_cache(maxsize=1)
def _package_api():
    """Share only system DLL bindings, never a COM apartment or lookup result."""
    try:
        # Fixed system DLLs. SHParseDisplayName and SHGetNameFromIDList avoid
        # creating a shortcut, running a handler or manually indexing a COM vtable.
        ole = ctypes.WinDLL("ole32.dll", winmode=0x800)
        shell = ctypes.WinDLL("shell32.dll", winmode=0x800)
        kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        ptr, uint, wide = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p
        output = ctypes.POINTER(ptr)

        def api(fn, result, *args):
            fn.restype = result
            fn.argtypes = args
            return fn

        initialize = api(ole.CoInitializeEx, ctypes.c_int32, ptr, uint)
        uninitialize = api(ole.CoUninitialize, None)
        free = api(ole.CoTaskMemFree, None, ptr)
        packages = api(kernel.GetPackagesByPackageFamily, ctypes.c_int32, wide,
                       ctypes.POINTER(uint), ptr, ctypes.POINTER(uint), ptr)
        parse = api(shell.SHParseDisplayName, ctypes.c_int32, wide, ptr, output, uint, ptr)
        get_name = api(shell.SHGetNameFromIDList, ctypes.c_int32, ptr, uint, output)
        return initialize, uninitialize, free, packages, parse, get_name
    except (AttributeError, OSError):
        return None


@lru_cache(maxsize=1)
def _process_api():
    """Resolve local desktop identity APIs without loading anything from an app directory."""
    try:
        kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        user = ctypes.WinDLL("user32.dll", winmode=0x800)
        handle, uint = ctypes.c_void_p, ctypes.c_uint32
        out, buf = ctypes.POINTER(uint), ctypes.POINTER(ctypes.c_wchar)

        def bind(fn, result, *args):
            fn.restype = result
            fn.argtypes = args
            return fn

        return (bind(user.GetWindowThreadProcessId, uint, handle, out),
                bind(kernel.OpenProcess, handle, uint, ctypes.c_int32, uint),
                bind(kernel.CloseHandle, ctypes.c_int32, handle),
                bind(kernel.QueryFullProcessImageNameW, ctypes.c_int32, handle, uint, buf, out),
                bind(kernel.GetApplicationUserModelId, ctypes.c_int32, handle, out, buf))
    except (AttributeError, OSError):
        return None


def _frame_child(hwnd, owner):
    """Only the sole direct CoreWindow of an authenticated Windows frame."""
    user = ctypes.WinDLL("user32.dll", winmode=0x800)
    find = user.FindWindowExW
    find.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    find.restype = ctypes.c_void_p
    cls = "Windows.UI.Core.CoreWindow"
    child = find(hwnd, None, cls, None)
    if not child or find(hwnd, child, cls, None):
        return None
    pid = ctypes.c_uint32()
    if owner(child, ctypes.byref(pid)) and pid.value:
        return f"{child}.{pid.value}"
    return None


def matches_window(token: str, kind: str, target: str, *, _frame=True) -> bool:
    """Match one Windows registration. Never return the process path or package ID."""
    if not isinstance(token, str) or not re.fullmatch(r"[1-9]\d{0,19}\.[1-9]\d{0,9}", token, re.ASCII):
        return False
    hwnd, pid = map(int, token.split("."))
    if hwnd >= 1 << (ctypes.sizeof(ctypes.c_void_p) * 8) or pid > 0xffffffff:
        return False
    if kind == "windows_exe":
        if not PureWindowsPath(target).is_absolute() or not re.match(r"^[A-Za-z]:\\", target):
            return False
    elif kind != "windows_aumid" or not _AUMID.fullmatch(target):
        return False
    api = _process_api()
    if not api:
        return False
    owner, acquire, close, image_name, model_id = api

    def same_owner():
        actual = ctypes.c_uint32()
        return bool(owner(hwnd, ctypes.byref(actual))) and actual.value == pid

    proc = None
    try:
        if not same_owner():
            return False
        proc = acquire(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not proc:
            return False
        if kind == "windows_exe":
            size = ctypes.c_uint32(32768)
            path = ctypes.create_unicode_buffer(size.value)
            return (bool(image_name(proc, 0, path, ctypes.byref(size))) and
                    PureWindowsPath(path.value) == PureWindowsPath(target) and same_owner())
        size = ctypes.c_uint32(256)
        app_id = ctypes.create_unicode_buffer(size.value)
        if model_id(proc, ctypes.byref(size), app_id) == 0:
            return app_id.value == target and same_owner()
        if not _frame or sys.platform != "win32":
            return False
        size = ctypes.c_uint32(32768)
        path = ctypes.create_unicode_buffer(size.value)
        if not image_name(proc, 0, path, ctypes.byref(size)):
            return False
        system = ctypes.create_unicode_buffer(32768)
        kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        if not 0 < kernel.GetSystemDirectoryW(system, len(system)) < len(system):
            return False
        if PureWindowsPath(path.value) != PureWindowsPath(system.value) / "ApplicationFrameHost.exe":
            return False
        child = _frame_child(hwnd, owner)
        return bool(child and matches_window(child, kind, target, _frame=False)
                    and _frame_child(hwnd, owner) == child and same_owner())
    except (ValueError, OSError, OverflowError):
        return False
    finally:
        if proc:
            close(proc)


def _package_name(target: str) -> str | None:
    """Return a current user's AppsFolder name, '' for rejected, None for missing APIs."""
    if not isinstance(target, str) or not _AUMID.fullmatch(target):
        return ""
    api = _package_api()
    if api is None:
        return None
    initialize, uninitialize, free, packages, parse, get_name = api
    # A size probe checks the current user's package registration without
    # retrieving any package paths. ERROR_INSUFFICIENT_BUFFER means a match.
    count, size = ctypes.c_uint32(), ctypes.c_uint32()
    status = packages(target.partition("!")[0], ctypes.byref(count), None, ctypes.byref(size), None)
    if status in (50, 120):  # ERROR_NOT_SUPPORTED, ERROR_CALL_NOT_IMPLEMENTED
        return None
    if status != 122 or not count.value or not size.value:
        return ""
    result = initialize(None, 2)  # COINIT_APARTMENTTHREADED
    if result not in (0, 1, -2147417850):  # S_OK, S_FALSE, RPC_E_CHANGED_MODE
        return None
    item = ctypes.c_void_p()
    try:
        if parse("shell:AppsFolder\\" + target, None, ctypes.byref(item), 0, None) or not item:
            return ""

        def read_name(form: int) -> str:
            text = ctypes.c_void_p()
            try:
                if get_name(item, form, ctypes.byref(text)) or not text:
                    return ""
                return ctypes.wstring_at(text)
            finally:
                if text:
                    free(text)

        if read_name(0x80018001) != target:  # SIGDN_PARENTRELATIVEPARSING
            return ""
        return _label(read_name(0))  # SIGDN_NORMALDISPLAY
    finally:
        if item:
            free(item)
        if result in (0, 1):
            uninitialize()


def _registry(rows: list[dict], reg, *, application: str = "") -> None:
    base = r"Software\Microsoft\Windows\CurrentVersion"
    for hive in (reg.HKEY_CURRENT_USER, reg.HKEY_LOCAL_MACHINE):
        for view in (reg.KEY_WOW64_64KEY, reg.KEY_WOW64_32KEY):
            for section in (("App Paths",) if application else ("App Paths", "Uninstall")):
                try:
                    root = reg.OpenKey(hive, base + "\\" + section, 0, reg.KEY_READ | view)
                except OSError:
                    continue
                with root as parent:
                    for idx in range(1 if application else reg.QueryInfoKey(parent)[0]):
                        try:
                            key = application or reg.EnumKey(parent, idx)
                            with reg.OpenKey(parent, key, 0, reg.KEY_READ | view) as child:
                                if section == "App Paths" and key.lower().endswith(".exe"):
                                    value, typ = reg.QueryValueEx(child, "")
                                    target = _exe(value) if typ == reg.REG_SZ else ""
                                    if target and key.casefold() == PureWindowsPath(target).name.casefold():
                                        _add(rows, key[:-4], "windows_exe", target, "app_paths", key)
                                elif section == "Uninstall":
                                    try:
                                        if reg.QueryValueEx(child, "SystemComponent")[0]:
                                            continue
                                    except FileNotFoundError:
                                        pass
                                    value, typ = reg.QueryValueEx(child, "DisplayName")
                                    if typ == reg.REG_SZ:
                                        _add(rows, value, "installed", "", "registry")
                        except OSError:
                            continue


def _menus():
    for key in ("APPDATA", "PROGRAMDATA"):
        if os.environ.get(key):
            yield Path(os.environ[key]) / "Microsoft/Windows/Start Menu/Programs"


def _registered_exe(target: str, name: str | None) -> bool:
    """Reopen only matching registrations. Never trust a cached launch path alone."""
    import winreg
    exe = PureWindowsPath(target)
    label = name.strip().casefold() if name else ""
    alias = not label or label in (exe.name.casefold(), exe.stem.casefold())
    if alias:
        rows: list[dict] = []
        _registry(rows, winreg, application=exe.name)
        if any(row["target"] == target for row in rows):
            return True
    for menu in _menus():
        for path in _walk(menu, ".lnk", stem="" if alias else label):
            if _label(path.stem) and _shortcut(_read(path)) == target:
                return True
    return False


def _windows(include_packages: bool = True) -> tuple[list[dict], list[str]]:
    import winreg
    rows, warnings = [], []
    try:
        for item in (_start_apps() if include_packages else ()):
            if not isinstance(item, dict):
                continue
            appid = item.get("AppID")
            if isinstance(appid, str) and _AUMID.fullmatch(appid):
                _add(rows, item.get("Name"), "windows_aumid", appid, "start_apps")
    except (OSError, ValueError, subprocess.SubprocessError):
        warnings.append("start_apps_unavailable")
    for menu in _menus():
        for file in _walk(menu, ".lnk"):
            if target := _shortcut(_read(file)):
                exe = PureWindowsPath(target)
                _add(rows, file.stem, "windows_exe", target, "start_menu", exe.name, exe.stem)
    try:
        _registry(rows, winreg)
    except OSError:
        warnings.append("registry_partial")
    return rows, warnings


def _xdg_roots():
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for folder in dict.fromkeys([home, *dirs.split(":")]):
        if folder.startswith("/") and not folder.startswith("//") and ".." not in Path(folder).parts:
            yield Path(folder) / "applications"


def _program(token: str, mounts: tuple[Path, ...]) -> str | None:
    """Resolve the executable against the same fixed PATH used by gio launch."""
    path = Path(token)
    if not _plain_binary(path.name) or not re.fullmatch(r"[a-zA-Z0-9+_.-]+", path.name):
        return None
    if path.is_absolute():
        if not any(path.is_relative_to(base) for base in ("/usr/bin", "/usr/local/bin", "/opt")):
            return None
        candidates = [path]
    elif path.name == token:
        candidates = [Path(base) / token for base in ("/usr/local/bin", "/usr/bin")]
    else:
        return None
    return next((str(candidate) for candidate in candidates if _local(candidate, mounts)
                 and candidate.is_file() and os.access(candidate, os.X_OK)), None)


def _desktop(path: Path, mounts: tuple[Path, ...]) -> dict | None:
    config = configparser.ConfigParser(interpolation=None, delimiters=("=",), comment_prefixes=("#",))
    config.optionxform = str
    try:
        config.read_string(_read(path, mounts).decode("utf-8-sig"))
        group = config["Desktop Entry"]
        if (group.get("Type") != "Application" or config.defaults()
                or any(group.getboolean(key, fallback=False) for key in ("Hidden", "NoDisplay"))):
            return None
        name = _label(group.get("Name"))
        if not name or (group.get("TryExec") and not _program(group["TryExec"], mounts)):
            return None
        command = group.get("Exec", "")
        args = shlex.split(command)
        # gio launch receives no file arguments. Allow ordinary field codes,
        # never evaluate or replay commands, interpreter arguments or URLs.
        launchable = (args and not any(c in command for c in "\\\r\n'$;&|<>\x60")
                      and all(arg in {"%u", "%U", "%F", "%f"} for arg in args[1:])
                      and not any(group.getboolean(key, fallback=False) for key in
                                  ("Terminal", "DBusActivatable"))
                      and not group.get("Path"))
        if launchable and (program := _program(args[0], mounts)):
            # A menu file can keep its name and location while Exec changes.
            # Keep only a fingerprint of the resolved command in the index.
            exec_id = hashlib.sha256(json.dumps([program, *args[1:]]).encode()).hexdigest()
            return dict(name=name, kind="linux_desktop", target=str(path), source="xdg",
                        aliases=[Path(args[0]).name], exec_id=exec_id)
        return dict(name=name, kind="installed", target="", source="xdg", aliases=[])
    except (ValueError, KeyError, configparser.Error):
        return None


def _linux() -> tuple[list[dict], list[str]]:
    mounts = _remote_mounts()
    if Path("/") in mounts:
        return [], ["mount_info_unavailable"]
    rows, seen = [], set()
    for root in _xdg_roots():
        for path in _walk(root, ".desktop", mounts):
            # XDG shadowing applies even when the higher priority entry is hidden.
            key = "-".join(path.relative_to(root).parts)
            if key not in seen:
                seen.add(key)
                if row := _desktop(path, mounts):
                    rows.append(row)
    return rows, []


def _mac_roots():
    return (Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications")


def _mac() -> tuple[list[dict], list[str]]:
    from xml.parsers.expat import ExpatError
    rows = []
    for root in _mac_roots():
        for path in _walk(root, ".app"):
            try:
                info = plistlib.loads(_read(path / "Contents/Info.plist"))
                if not isinstance(info, dict) or info.get("CFBundlePackageType") != "APPL":
                    continue
                binary = info.get("CFBundleExecutable")
                if not isinstance(binary, str) or not _plain_binary(binary):
                    continue
                exe = path / "Contents/MacOS" / binary
                if not (_local(exe) and exe.is_file() and os.access(exe, os.X_OK)):
                    continue
                name = _label(info.get("CFBundleDisplayName")) or _label(info.get("CFBundleName")) or path.stem
                _add(rows, name, "mac_bundle", str(path), "applications", path.stem, binary)
            except (OSError, ValueError, TypeError, OverflowError, plistlib.InvalidFileException, ExpatError):
                continue
    return rows, []


def inventory() -> tuple[list[dict], list[str]]:
    """Collect the current user's local registered apps. No I/O beyond discovery."""
    try:
        if sys.platform == "win32":
            rows, warnings = _windows()
        elif sys.platform == "darwin":
            rows, warnings = _mac()
        elif sys.platform.startswith("linux"):
            rows, warnings = _linux()
        else:
            return [], ["unsupported_platform"]
        return _merge(rows), warnings
    except (OSError, RuntimeError, ValueError):
        return [], ["inventory_unavailable"]


def valid_target(kind: str, target: str, name: str | None = None, *, exec_id: str | None = None) -> bool:
    """Recheck a launch reference against current registrations before use."""
    if not isinstance(target, str) or not target or not target.isprintable():
        return False
    if name is not None and not _label(name):
        return False

    def named(row: dict) -> bool:
        return name is None or any(value.casefold() == name.strip().casefold()
                                   for value in (row["name"], *row["aliases"]))

    try:
        if sys.platform == "win32":
            if kind == "windows_aumid":
                active = _package_name(target)
                if active is not None:
                    return bool(active and named({"name": active, "aliases": []}))
                return any(
                    isinstance(item, dict) and item.get("AppID") == target and _label(item.get("Name"))
                    and named({"name": item["Name"], "aliases": []})
                    for item in _start_apps())
            if kind != "windows_exe" or _exe(target) != target:
                return False
            return _registered_exe(target, name)
        elif (sys.platform == "darwin" and kind == "mac_bundle") or (
                sys.platform.startswith("linux") and kind == "linux_desktop"):
            rows, _ = inventory()
        else:
            return False
        return any(row["target"] == target and row["kind"] == kind and named(row)
                   and (exec_id is None or row.get("exec_id") == exec_id) for row in rows)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return False
