"""Local Studio translations. Only an explicit choice writes to disk."""
from __future__ import annotations

import json
import locale
import os
from pathlib import Path
import sys
import tempfile
from functools import lru_cache

from .studio_launcher import _check_path, _exists

# Importing a CLI helper must not access the current user's profile.
_language = "de"
LANGUAGES = {
    "en": "English", "de": "Deutsch", "es": "Español",
    "fr": "Français", "it": "Italiano", "pt": "Português", "zh": "简体中文",
}


@lru_cache(maxsize=5)
def _catalogue(code: str) -> dict[str, str]:
    # Explicit imports keep the single-file installer and a source checkout
    # equivalent. No pack name or path ever comes from the preference file.
    if code == "es":
        from .studio_locale_es import MESSAGES
    elif code == "fr":
        from .studio_locale_fr import MESSAGES
    elif code == "it":
        from .studio_locale_it import MESSAGES
    elif code == "pt":
        from .studio_locale_pt import MESSAGES
    elif code == "zh":
        from .studio_locale_zh import MESSAGES
    else:
        return {}
    return MESSAGES


def language() -> str:
    return _language


def tr(de: str, en: str | None = None) -> str:
    if _language == "de":
        return de
    if en is None:
        from .studio_strings import EN
        en = EN.get(de, de)
    if _language == "en":
        return en
    return _catalogue(_language).get(en, en)


def system_language() -> str:
    if sys.platform == "win32":
        try:
            import ctypes
            get_ui = ctypes.WinDLL("kernel32.dll", winmode=0x800).GetUserDefaultUILanguage
            get_ui.argtypes, get_ui.restype = [], ctypes.c_uint16
            lid = get_ui()
            return {7: "de", 10: "es", 12: "fr", 16: "it", 22: "pt", 4: "zh"}.get(lid & 0x3ff, "en")
        except (AttributeError, OSError):
            pass
    value = os.getenv("LC_ALL") or os.getenv("LC_MESSAGES") or os.getenv("LANG")
    if not value:
        try:
            value = locale.getlocale()[0]
        except (ValueError, locale.Error):
            value = None
    code = (value or "").lower().split(".", 1)[0].replace("-", "_").split("_", 1)[0]
    return code if code in LANGUAGES else "en"


def _file() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    path = base / "SkyUse" / "studio-language.json"
    _check_path(path)
    if _exists(path) and path.stat().st_size > 128:
        raise ValueError("Invalid language preference.")
    return path


def load_language() -> str:
    """Read the preference at Studio startup. Invalid files never prevent startup."""
    try:
        with _file().open("rb") as stream:
            value = json.loads(stream.read(129))
        if (isinstance(value, dict) and isinstance(value.get("language"), str)
                and value["language"] in LANGUAGES):
            set_language(value["language"])
            return language()
    except (OSError, KeyError, ValueError, RuntimeError):
        pass
    set_language(system_language())
    return language()


def set_language(code: str, *, persist: bool = False) -> bool:
    """Switch immediately. A false return means the choice only lasts this session."""
    global _language
    if not isinstance(code, str) or code not in LANGUAGES:
        raise ValueError("Unknown language.")
    _language = code
    if not persist:
        return True
    temp = None
    try:
        path = _file()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _check_path(path)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(json.dumps({"language": code}).encode("utf-8"))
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
