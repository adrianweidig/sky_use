"""Remember only which Studio page to open. Never restore a live session."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from .studio_launcher import _check_path, _exists


def _path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    path = base / "SkyUse" / "studio-startup.json"
    _check_path(path)
    if _exists(path) and path.stat().st_size > 128:
        raise ValueError("Invalid Studio startup preference.")
    return path


def open_live_page() -> bool:
    try:
        with _path().open("rb") as stream:
            data = stream.read(129)
        return len(data) <= 128 and json.loads(data) == {"page": "live"}
    except (OSError, KeyError, ValueError, RuntimeError):
        return False


def set_live_page(enabled: bool) -> bool:
    """Write a page name only after the user changes the checkbox."""
    if type(enabled) is not bool:
        raise ValueError("Expected a page selection.")
    temp = None
    try:
        path = _path()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _check_path(path)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(json.dumps({"page": "live" if enabled else "task"}).encode("utf-8"))
            out.flush()
            os.fsync(out.fileno())
        temp.replace(path)
        return True
    except (OSError, KeyError, ValueError, RuntimeError):
        return False
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
