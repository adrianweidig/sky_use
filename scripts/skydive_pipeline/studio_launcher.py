"""Install or remove a per-user shortcut for SkyUse Studio. Never start the UI."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import shlex
import stat
import subprocess
import sys
import tempfile
import uuid


SHORTCUT_NAME = "SkyUse Studio"
VOICE_NAME = "SkyUse Voice"
IDENTIFIER = "io.github.skyuse.Studio"


def identify_windows_process() -> bool:
    """Set the same taskbar identity as the Start menu link before creating any HWND."""
    if sys.platform != "win32":
        return False
    try:
        shell = ctypes.WinDLL("shell32.dll", winmode=0x800)
        identify = shell.SetCurrentProcessExplicitAppUserModelID
        identify.argtypes, identify.restype = [ctypes.c_wchar_p], ctypes.c_int32
        return identify(IDENTIFIER) >= 0
    except (AttributeError, OSError):
        return False


def _window_icon(user, side):
    """Create an owned HICON from a PNG resource without editing the signed interpreter."""
    if not 1 <= side <= 1024:
        raise ValueError("Invalid system icon metric.")
    data = io.BytesIO()
    icon_image(side).save(data, format="PNG")
    bits = ctypes.create_string_buffer(data.getvalue())
    create = user.CreateIconFromResourceEx
    create.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32,
                       ctypes.c_int, ctypes.c_int, ctypes.c_uint32]
    create.restype = ctypes.c_void_p
    icon = create(bits, data.tell(), 1, 0x30000, side, side, 0)
    if not icon:
        raise OSError("Windows could not create the Studio icon.")
    return icon


def set_windows_icons(root):
    """Set both icons on Tk's outer window. Keep iconphoto as a fallback."""
    if sys.platform != "win32":
        return None
    ptr, uint = ctypes.c_void_p, ctypes.c_uint32
    owned, previous = {}, {}
    try:
        user = ctypes.WinDLL("user32.dll", winmode=0x800)

        def function(name, result, *signature):
            method = getattr(user, name)
            method.argtypes, method.restype = list(signature), result
            return method

        ancestor = function("GetAncestor", ptr, ptr, uint)
        owner = function("GetWindowThreadProcessId", uint, ptr, ctypes.POINTER(uint))
        dpi_for = function("GetDpiForWindow", uint, ptr)
        metric = function("GetSystemMetricsForDpi", ctypes.c_int, ctypes.c_int, uint)
        send = function("SendMessageW", ptr, ptr, uint, ctypes.c_size_t, ptr)
        destroy = function("DestroyIcon", ctypes.c_int, ptr)
        root.update_idletasks()
        hwnd = ancestor(root.winfo_id(), 2)  # GA_ROOT, not the inner Tk client HWND

        def is_ours():
            pid = uint()
            return bool(hwnd and owner(hwnd, ctypes.byref(pid)) and pid.value == os.getpid())

        if not is_ours():
            return None
        dpi = dpi_for(hwnd)
        if not dpi:
            return None

        def release():
            for kind, icon in owned.items():
                # Never destroy a Tk-owned icon or alter a recycled foreign HWND.
                if kind in previous and is_ours() and send(hwnd, 0x007F, kind, 0) == icon:
                    send(hwnd, 0x0080, kind, previous[kind])
                destroy(icon)
            owned.clear()

        # ICON_SMALL / SM_CXSMICON and ICON_BIG / SM_CXICON. The 64-bit
        # LPARAM and LRESULT contain handles, not 32-bit integers.
        for kind, metric_id in ((0, 49), (1, 11)):
            owned[kind] = _window_icon(user, metric(metric_id, dpi))
        for kind, icon in owned.items():
            previous[kind] = send(hwnd, 0x0080, kind, icon)  # WM_SETICON
            if send(hwnd, 0x007F, kind, 0) != icon:  # WM_GETICON
                raise OSError("Studio icon was not retained.")
        return release
    except (AttributeError, ImportError, OSError, ValueError):
        if owned:
            release()
        return None


def _set_link_identity(link, call):
    """Assign PKEY_AppUserModel_ID on IShellLinkW before IPersistFile::Save."""
    ptr = ctypes.c_void_p
    store = ptr()
    iid = ctypes.create_string_buffer(uuid.UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99").bytes_le)
    call(link, 0, (ptr, ctypes.POINTER(ptr)), iid, ctypes.byref(store))  # IPropertyStore
    try:
        key = ctypes.create_string_buffer(
            uuid.UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3").bytes_le + (5).to_bytes(4, "little"))

        class StringPropVariant(ctypes.Structure):
            # VT_LPWSTR. The payload union is two pointer widths on Win32 and Win64.
            _fields_ = [("vt", ctypes.c_uint16), ("reserved", ctypes.c_uint16 * 3),
                        ("value", ctypes.c_wchar_p), ("padding", ptr)]

        # SetValue copies the string. Its source is managed by Python.
        value = StringPropVariant(vt=31, value=IDENTIFIER)
        call(store, 6, (ptr, ptr), key, ctypes.byref(value))
        call(store, 7)  # IPropertyStore::Commit
    finally:
        call(store, 2)


def icon_image(size: int = 1024):
    """Render the Studio paper plane at display or launcher resolution."""
    from PIL import Image, ImageDraw

    if type(size) is not int or not 1 <= size <= 1024:
        raise ValueError("Icon size must be 1 to 1024 pixels.")
    scale = 8 if size >= 512 else 4
    image = Image.new("RGBA", (256 * scale, 256 * scale))
    draw = ImageDraw.Draw(image)

    def xy(*points):
        return tuple(v * scale for v in points)

    draw.rounded_rectangle(xy(1, 1, 254, 254), 73 * scale, "#312944", outline="#654265", width=4 * scale)
    draw.polygon(xy(39, 118, 207, 45, 117, 213, 108, 151, 169, 83, 94, 134), fill="#ff81b3")
    draw.polygon(xy(108, 151, 169, 83, 117, 213), fill="#c5b8ff")
    draw.ellipse(xy(54, 58, 77, 81), fill="#a5cbff")
    return image.resize((size, size), Image.Resampling.LANCZOS)


def _image(fmt: str) -> bytes:
    stream = io.BytesIO()
    image = icon_image(1024)
    if fmt == "ICO":
        image.save(stream, format=fmt, sizes=[(i, i) for i in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)])
    else:
        image.save(stream, format=fmt)
    return stream.getvalue()


def _windows_link(home: Path, argv: list[str], icon: Path) -> bytes:
    """Save a private IShellLinkW through IPersistFile without executing anything."""
    ole = ctypes.WinDLL("ole32.dll", winmode=0x800)
    ptr, wide, hr = ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int32
    ole.CoInitializeEx.argtypes = [ptr, ctypes.c_uint32]
    ole.CoInitializeEx.restype = hr
    ole.CoUninitialize.argtypes = []
    ole.CoUninitialize.restype = None
    ole.CoCreateInstance.argtypes = [ptr, ptr, ctypes.c_uint32, ptr, ctypes.POINTER(ptr)]
    ole.CoCreateInstance.restype = hr

    def guid(value):
        return ctypes.create_string_buffer(uuid.UUID(value + "-0000-0000-c000-000000000046").bytes_le)

    def call(obj, slot, signature=(), *args):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ptr))).contents
        method = ctypes.WINFUNCTYPE(hr, ptr, *signature)(table[slot])
        if method(obj, *args) < 0:
            raise OSError("The system could not write the Studio shortcut.")

    # The vtable slots follow IShellLinkW and IPersistFile in the Windows SDK.
    link, storage = ptr(), ptr()
    with tempfile.TemporaryDirectory(dir=home) as work:
        path = Path(work) / "Studio.lnk"
        initial = ole.CoInitializeEx(None, 2)
        if initial not in (0, 1, -2147417850):  # STA, existing STA, existing MTA
            raise OSError("COM initialization failed.")
        try:
            if ole.CoCreateInstance(guid("00021401"), None, 1, guid("000214f9"), ctypes.byref(link)) < 0:
                raise OSError("IShellLinkW unavailable.")
            call(link, 20, (wide,), argv[0])  # SetPath
            call(link, 11, (wide,), subprocess.list2cmdline(argv[1:]))
            call(link, 9, (wide,), str(home))  # SetWorkingDirectory
            call(link, 7, (wide,), VOICE_NAME if argv[-1] == "--listen" else SHORTCUT_NAME)  # SetDescription
            call(link, 17, (wide, ctypes.c_int32), str(icon), 0)
            _set_link_identity(link, call)
            call(link, 0, (ptr, ctypes.POINTER(ptr)), guid("0000010b"), ctypes.byref(storage))
            call(storage, 6, (wide, ctypes.c_int32), str(path), 1)  # IPersistFile::Save
            return path.read_bytes()
        finally:
            if storage:
                call(storage, 2)
            if link:
                call(link, 2)
            if initial in (0, 1):
                ole.CoUninitialize()


def _desktop(argv: list[str], icon: Path) -> bytes:
    # Desktop entries unescape the value before parsing quoted Exec arguments.
    def quote(arg: str) -> str:
        value = "".join("\\" + c if c in '"\\$\x60' else c for c in arg)
        return '"' + value.replace("\\", "\\\\").replace("%", "%%") + '"'

    command = " ".join(quote(arg) for arg in argv)
    image = str(icon).replace("\\", "\\\\")
    return (f"[Desktop Entry]\nType=Application\nName={VOICE_NAME if argv[-1] == '--listen' else SHORTCUT_NAME}\nExec={command}\nIcon={image}\n"
            "Terminal=false\nCategories=Utility;Accessibility;\nStartupNotify=false\n").encode("utf-8")


def _layout(home: Path, *, voice=False):
    label = VOICE_NAME if voice else SHORTCUT_NAME
    if sys.platform == "win32":
        menu = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
        entry = menu / (label + ".lnk")
        files = {"entry": entry, "icon": home / ("voice.ico" if voice else "studio.ico")}
    elif sys.platform == "darwin":
        entry = Path.home() / "Applications" / (label + ".app")
        contents = entry / "Contents"
        files = {"entry": contents / "MacOS/SkyUseStudio", "icon": contents / "Resources/Studio.icns",
                 "info": contents / "Info.plist"}
    elif sys.platform.startswith("linux"):
        data = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
        entry = data / "applications" / (IDENTIFIER + (".voice.desktop" if voice else ".desktop"))
        files = {"entry": entry, "icon": home / ("voice.png" if voice else "studio.png")}
    else:
        raise ValueError("This platform has no Studio launcher.")
    return entry, files


def _payload(home: Path, files: dict[str, Path], *, voice=False) -> dict[str, bytes]:
    python = home / "pipeline-venv" / ("Scripts/pythonw.exe" if sys.platform == "win32" else "bin/python")
    studio = home / "scripts/skyuse_studio.py"
    if not (python.is_file() and studio.is_file() and os.access(python, os.X_OK)):
        raise ValueError("Install the SkyUse Studio runtime first.")
    argv = [str(python), "-I", "-B", "-X", "utf8", str(studio)]
    if voice:
        argv.append("--listen")
    if sys.platform == "win32":
        return {"icon": _image("ICO"), "entry": _windows_link(home, argv, files["icon"])}
    if sys.platform == "darwin":
        name = VOICE_NAME if voice else SHORTCUT_NAME
        info = dict(CFBundleName=name, CFBundleDisplayName=name, CFBundleIdentifier=IDENTIFIER + (".voice" if voice else ""),
                    CFBundlePackageType="APPL", CFBundleVersion="1", CFBundleShortVersionString="1.0",
                    CFBundleIconFile="Studio.icns", CFBundleExecutable="SkyUseStudio",
                    NSHighResolutionCapable=True)
        executable = "#!/bin/sh\nexec " + shlex.join(argv) + "\n"
        return {"icon": _image("ICNS"), "info": plistlib.dumps(info), "entry": executable.encode("utf-8")}
    return {"icon": _image("PNG"), "entry": _desktop(argv, files["icon"])}


def _exists(path: Path, *, directory=False) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    redirected = stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
    valid = stat.S_ISDIR(info.st_mode) if directory else (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size < 4 * 1024 * 1024)
    if redirected or not valid:
        raise ValueError("Refusing a redirected or unexpected shortcut path.")
    return True


def _check_path(path: Path):
    if (not path.is_absolute() or ".." in path.parts or path.anchor.startswith(("\\\\", "//"))
            or not str(path).isprintable()):
        raise ValueError("A local, absolute launcher path is required.")
    for parent in reversed(path.parents):
        if not _exists(parent, directory=True):
            break


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _inspect(marker: Path, entry: Path, files: dict[str, Path]) -> str:
    """Only compare preselected paths. A receipt can never supply deletion paths."""
    _check_path(marker)
    _check_path(entry)
    bundle = "info" in files
    present = _exists(entry, directory=bundle)
    if bundle and present:
        allowed = {entry, *files.values(), *(f.parent for f in files.values())}
        for folder in _bundle_dirs(entry):
            if _exists(folder, directory=True) and any(p not in allowed for p in folder.iterdir()):
                return "conflict"
    existing = {key for key, path in files.items() if _exists(path)}
    if not _exists(marker):
        return "conflict" if present or existing else "absent"
    try:
        record = json.loads(marker.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        return "conflict"
    if (not isinstance(record, dict) or record.get("entry") != _digest(os.fsencode(entry))
            or not isinstance(record.get("files"), dict) or record["files"].keys() != files.keys()):
        return "conflict"
    if any(record["files"][key] != _digest(files[key].read_bytes()) for key in existing):
        return "conflict"
    return "installed" if len(existing) == len(files) else "incomplete"


def _bundle_dirs(entry: Path) -> list[Path]:
    return [entry, entry / "Contents", entry / "Contents/MacOS", entry / "Contents/Resources"]


def _install(home: Path, marker: Path, entry: Path, files: dict[str, Path], *, content=None):
    if content is None:
        content = _payload(home, files)
    metadata = dict(entry=_digest(os.fsencode(entry)), files={k: _digest(data) for k, data in content.items()})
    if sys.platform == "win32":
        metadata["app_id"] = IDENTIFIER
    entry.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    created, folders = [], []
    try:
        if "info" in files:
            for folder in _bundle_dirs(entry):
                folder.mkdir(mode=0o700)
                folders.append(folder)
        writes = [(files[key], raw) for key, raw in content.items()]
        writes.append((marker, json.dumps(metadata).encode()))
        for path, data in writes:
            with path.open("xb") as stream:
                created.append((path, os.fstat(stream.fileno())))
                stream.write(data)
            if os.name == "posix":
                path.chmod(0o700 if "info" in files and path == files["entry"] else 0o600)
    except BaseException:
        for path, original in reversed(created):
            if _exists(path) and os.path.samestat(path.lstat(), original):
                path.unlink()
        for folder in reversed(folders):
            folder.rmdir()
        raise


def _upgrade_windows_link(home: Path, marker: Path, entry: Path, files: dict[str, Path]):
    """Refresh only our unchanged, pre-AppID shortcuts on an explicit install."""
    receipt = marker.read_bytes()
    record = json.loads(receipt)
    if record.get("app_id") == IDENTIFIER:
        return
    old = entry.read_bytes()
    new = _payload(home, files)["entry"]
    if _inspect(marker, entry, files) != "installed" or receipt != marker.read_bytes():
        raise ValueError("The Studio shortcut changed during installation.")
    record["files"]["entry"] = _digest(new)
    record["app_id"] = IDENTIFIER
    # Stage beside each target because Start menu and runtime may be on different drives.
    with tempfile.TemporaryDirectory(dir=entry.parent) as menu, tempfile.TemporaryDirectory(dir=home) as local:
        pending = Path(menu) / "Studio.lnk"
        pending.write_bytes(new)
        updated = Path(local) / "receipt.json"
        updated.write_bytes(json.dumps(record).encode())
        pending.replace(entry)
        try:
            updated.replace(marker)
        except OSError:
            if _exists(entry) and entry.read_bytes() == new:
                pending.write_bytes(old)
                pending.replace(entry)
            raise


def _strict_receipt(path: Path):
    def unique(pairs):
        values = {}
        for key, value in pairs:
            if key in values:
                raise ValueError
            values[key] = value
        return values

    _check_path(path)
    try:
        if _exists(path):
            data = path.read_bytes()
            record = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
            if isinstance(record, dict):
                return record, _digest(data)
    except (ValueError, RecursionError):
        pass
    raise ValueError("Missing or invalid managed Studio receipt.")


def _managed_studio(home: Path, receipt: str):
    """Use only the known local path. No paths from the installer manifest are opened."""
    index, fingerprint = _strict_receipt(home / receipt)
    script = home / "scripts/skyuse_studio.py"
    _check_path(script)
    hashes = [v for k, v in index.items() if os.path.normcase(k) == os.path.normcase(str(script))]
    if (len(hashes) != 1 or not isinstance(hashes[0], str) or not _exists(script)
            or hashes[0].lower() != _digest(script.read_bytes())):
        raise ValueError("The managed Studio script is missing or changed.")
    return fingerprint


def _adopt_windows_link(home: Path, marker: Path, entry: Path, files: dict[str, Path]) -> bool:
    """Transfer the shared Start menu path between two verified managed installations."""
    base = os.environ.get("LOCALAPPDATA")
    if not base or home != Path(base) / "SkyUse" or not _exists(entry):
        return False
    if _exists(marker) or _exists(files["icon"]) or _exists(home / "install.json"):
        return False
    old = Path(base) / "SkydiveLocal"
    original = old / marker.name

    def proof(link):
        old_hash = _managed_studio(old, "install.json")
        new_hash = _managed_studio(home, "managed-install.json")
        record, stamp = _strict_receipt(original)
        if (set(record) - {"entry", "files", "app_id"} or record.get("app_id", IDENTIFIER) != IDENTIFIER
                or _inspect(original, entry, {"entry": link, "icon": old / "studio.ico"}) != "installed"):
            raise ValueError("The previous Studio shortcut or icon was modified.")
        return record["files"]["entry"], stamp, old_hash, new_hash

    verified = proof(entry)
    content = _payload(home, files)
    if _digest(content["entry"]) == verified[0] or proof(entry) != verified:
        raise ValueError("Cannot transfer ownership of this Studio shortcut.")
    # Keep the original in its own directory until every exclusive create succeeds.
    # Windows rename refuses an occupied destination, including during rollback.
    parked = entry.with_name(f".SkyUse-{uuid.uuid4().hex}.previous")
    entry.rename(parked)
    try:
        if proof(parked) != verified or _exists(home / "install.json"):
            raise ValueError("The previous shortcut changed during transfer.")
        _install(home, marker, entry, files, content=content)
    except BaseException:
        if entry.exists():
            raise ValueError(f"Another link appeared. The previous link is preserved as {parked.name}.") from None
        parked.rename(entry)
        raise
    if not _exists(parked) or _digest(parked.read_bytes()) != verified[0]:
        raise ValueError("The previous shortcut changed during transfer. It has been preserved.")
    parked.unlink()
    return True


def cli(home: Path, args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="skyuse shortcut", description=__doc__)
    parser.add_argument("action", choices=("status", "install", "remove"), nargs="?", default="status")
    parser.add_argument("--voice", action="store_true", help="Manage the Voice launcher independently.")
    opts = parser.parse_args(args)
    action, voice = opts.action, opts.voice
    try:
        entry, files = _layout(home, voice=True) if voice else _layout(home)
        marker = home / (".voice-shortcut.json" if voice else ".studio-shortcut.json")
        status = _inspect(marker, entry, files)
        if (not voice and action == "install" and status == "conflict" and sys.platform == "win32"
                and _adopt_windows_link(home, marker, entry, files)):
            status = _inspect(marker, entry, files)
        if action != "status" and status == "conflict":
            raise ValueError("An existing launcher or icon differs from the Studio installation. Nothing changed.")
        if action == "install" and status == "incomplete":
            raise ValueError("The shortcut is incomplete. Run skyuse shortcut remove before reinstalling.")
        if action == "install" and status == "absent":
            if voice:
                _install(home, marker, entry, files, content=_payload(home, files, voice=True))
            else:
                _install(home, marker, entry, files)
            status = _inspect(marker, entry, files)
        elif not voice and action == "install" and status == "installed" and sys.platform == "win32":
            _upgrade_windows_link(home, marker, entry, files)
            status = _inspect(marker, entry, files)
        elif action == "remove" and status in {"installed", "incomplete"}:
            if not voice and sys.platform == "win32":
                from .studio_installation import check_shortcut_removal
                check_shortcut_removal(home)
            for path in files.values():
                path.unlink(missing_ok=True)
            if "info" in files:
                for folder in reversed(_bundle_dirs(entry)):
                    if _exists(folder, directory=True):
                        folder.rmdir()
            marker.unlink()
            status = "absent"
        print(json.dumps(dict(name=VOICE_NAME if voice else SHORTCUT_NAME, platform=sys.platform, status=status, installed=status == "installed")))
        return 0
    except (ImportError, KeyError, OSError, ValueError) as exc:
        error = str(exc) if isinstance(exc, ValueError) else "Cannot manage the per-user SkyUse Studio launcher."
        print(json.dumps({"error": error}), file=sys.stderr)
        return 1
