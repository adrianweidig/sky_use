"""Private data files without changing the process-wide umask (Freefall #1760)."""
from __future__ import annotations

import os
from pathlib import Path
import stat
import sys


def _link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def ensure_private_dir(path: Path | str) -> Path:
    directory = Path(path)
    if _link(directory):
        raise PermissionError("The data folder must not be a link.")
    if sys.platform == "win32":
        directory.mkdir(parents=True, exist_ok=True)
        return directory
    normal = Path.home() / ".freefall"
    if directory.absolute().parent == normal:
        # mkdir(parents=True) applies the requested mode only to the leaf.
        # A first write inside a subfolder must also protect the control folder.
        ensure_private_dir(normal)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise PermissionError("The data folder must belong to this user and forbid shared writes.")
        # Only the application's own default directories may have their access narrowed.
        # An explicitly configured working directory may be shared for unrelated purposes.
        own = {normal, normal / "catalog", normal / "chatgpt-workdir", normal / "runs"}
        if info.st_mode & 0o077 and directory.absolute() in own:
            os.fchmod(fd, 0o700)
    finally:
        os.close(fd)
    return directory


def make_owner_only(path: Path | str, *, create=True) -> None:
    target = Path(path)
    if _link(target):
        raise PermissionError("A private file must not be a link.")
    if not create and not target.exists():
        return
    if sys.platform == "win32":
        if target.exists() and (not target.is_file() or target.stat().st_nlink != 1):
            raise PermissionError("Use a regular unshared file.")
        return
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        flags |= os.O_CREAT
    fd = os.open(target, flags, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o022):
            raise PermissionError("Use a regular unshared file owned by this user.")
        if info.st_mode & 0o077:
            os.fchmod(fd, 0o600)
    finally:
        os.close(fd)
