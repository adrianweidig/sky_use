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


TITLE = "SkyUse Studio"
IDENTIFIER = "io.github.skyuse.Studio"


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
            call(link, 7, (wide,), TITLE)  # SetDescription
            call(link, 17, (wide, ctypes.c_int32), str(icon), 0)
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
    return (f"[Desktop Entry]\nType=Application\nName={TITLE}\nExec={command}\nIcon={image}\n"
            "Terminal=false\nCategories=Utility;Accessibility;\nStartupNotify=false\n").encode("utf-8")


def _layout(home: Path):
    if sys.platform == "win32":
        menu = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
        entry = menu / (TITLE + ".lnk")
        files = {"entry": entry, "icon": home / "studio.ico"}
    elif sys.platform == "darwin":
        entry = Path.home() / "Applications" / (TITLE + ".app")
        contents = entry / "Contents"
        files = {"entry": contents / "MacOS/SkyUseStudio", "icon": contents / "Resources/Studio.icns",
                 "info": contents / "Info.plist"}
    elif sys.platform.startswith("linux"):
        data = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
        entry = data / "applications" / (IDENTIFIER + ".desktop")
        files = {"entry": entry, "icon": home / "studio.png"}
    else:
        raise ValueError("This platform has no Studio launcher.")
    return entry, files


def _payload(home: Path, files: dict[str, Path]) -> dict[str, bytes]:
    python = home / "pipeline-venv" / ("Scripts/pythonw.exe" if sys.platform == "win32" else "bin/python")
    studio = home / "scripts/skyuse_studio.py"
    if not (python.is_file() and studio.is_file() and os.access(python, os.X_OK)):
        raise ValueError("Install the SkyUse Studio runtime first.")
    argv = [str(python), "-I", "-B", "-X", "utf8", str(studio)]
    if sys.platform == "win32":
        return {"icon": _image("ICO"), "entry": _windows_link(home, argv, files["icon"])}
    if sys.platform == "darwin":
        info = dict(CFBundleName=TITLE, CFBundleDisplayName=TITLE, CFBundleIdentifier=IDENTIFIER,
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


def _install(home: Path, marker: Path, entry: Path, files: dict[str, Path]):
    content = _payload(home, files)
    metadata = dict(entry=_digest(os.fsencode(entry)), files={k: _digest(data) for k, data in content.items()})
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


def cli(home: Path, args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="skyuse shortcut", description=__doc__)
    parser.add_argument("action", choices=("status", "install", "remove"), nargs="?", default="status")
    action = parser.parse_args(args).action
    try:
        entry, files = _layout(home)
        marker = home / ".studio-shortcut.json"
        status = _inspect(marker, entry, files)
        if action != "status" and status == "conflict":
            raise ValueError("An existing launcher or icon differs from the Studio installation. Nothing changed.")
        if action == "install" and status == "incomplete":
            raise ValueError("The shortcut is incomplete. Run skyuse shortcut remove before reinstalling.")
        if action == "install" and status == "absent":
            _install(home, marker, entry, files)
            status = _inspect(marker, entry, files)
        elif action == "remove" and status in {"installed", "incomplete"}:
            for path in files.values():
                path.unlink(missing_ok=True)
            if "info" in files:
                for folder in reversed(_bundle_dirs(entry)):
                    if _exists(folder, directory=True):
                        folder.rmdir()
            marker.unlink()
            status = "absent"
        print(json.dumps(dict(name=TITLE, platform=sys.platform, status=status, installed=status == "installed")))
        return 0
    except (ImportError, KeyError, OSError, ValueError) as exc:
        error = str(exc) if isinstance(exc, ValueError) else "Cannot manage the per-user SkyUse Studio launcher."
        print(json.dumps({"error": error}), file=sys.stderr)
        return 1
