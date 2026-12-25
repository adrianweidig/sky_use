"""Owner-only control endpoint shared by the brain, MCP and brain_ctl.

SkyUse adaptation for long Unix profile paths. Only the socket can move.
"""

import hashlib
import os
import stat
import sys
from pathlib import Path


def _short_directory(directory):
    # The sticky bit and root ownership keep other accounts from replacing
    # our directory after the ownership check. Never trust a shared TMPDIR.
    root = Path("/tmp")
    parent = root.stat()
    if parent.st_uid != 0 or not stat.S_ISDIR(parent.st_mode) or not parent.st_mode & stat.S_ISVTX:
        raise PermissionError("The short socket path requires a root-owned, sticky /tmp")
    tag = hashlib.sha256(os.fsencode(directory.resolve())).hexdigest()[:24]
    private = root / f"freefall-{os.getuid()}-{tag}"
    private.mkdir(mode=0o700, exist_ok=True)
    info = private.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise PermissionError("The short socket directory must be private (0700) and owned by this user")
    return private


def socket_path(port):
    directory = Path.home() / ".freefall"
    if sys.platform == "win32":
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"control-{port}.json"
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.stat()
    if info.st_uid == os.getuid() and info.st_mode & 0o077 and not info.st_mode & 0o022:
        # Made earlier under the default umask: others could read it but never
        # write to it, so nothing can have been planted and tightening is safe.
        directory.chmod(0o700)
        info = directory.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("~/.freefall must be private (0700)")
    name = f"control-{port}.sock"
    # Darwin's sockaddr_un.sun_path holds 104 bytes including the trailing NUL.
    if len(os.fsencode(directory / name)) >= 104:
        directory = _short_directory(directory)
    return directory / name
