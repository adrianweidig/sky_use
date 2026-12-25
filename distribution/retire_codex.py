"""Retire one owned Codex switch when a running v4.0 client holds its cache open."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import tempfile
import tomllib

LEGACY = "skydivelocal@asus-local"
CURRENT = "skyuse@asus-local"
SWITCH = re.compile(
    r'^\[plugins\."skydivelocal@asus-local"\][ \t]*\r?\n'
    r'enabled[ \t]*=[ \t]*(?:true|false)[ \t]*(?:\r?\n|\Z)', re.M
)


def migrate(raw: bytes) -> bytes:
    text=raw.decode("utf-8-sig")
    before=tomllib.loads(text)
    plugins=before.get("plugins",{})
    if plugins.get(CURRENT,{}).get("enabled") is not True:
        raise ValueError("SkyUse must be active before retiring a registration.")
    if LEGACY not in plugins:
        return raw
    old=plugins.pop(LEGACY)
    if set(old)!={"enabled"} or type(old["enabled"]) is not bool:
        raise ValueError("The previous entry is customized. It has been preserved.")
    updated, count=SWITCH.subn("",text)
    if count!=1 or tomllib.loads(updated)!=before:
        raise ValueError("Unexpected Codex settings. No changes written.")
    return updated.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")


def remove_switch(home: Path):
    cfg=home/"config.toml"
    if not cfg.is_file() or cfg.is_symlink() or cfg.stat().st_size>8*1024*1024:
        raise ValueError("The local Codex configuration is not a regular settings file.")
    previous=cfg.read_bytes()
    after=migrate(previous)
    if after==previous:
        return
    with tempfile.NamedTemporaryFile(dir=home,prefix=".skyuse-",delete=False) as out:
        stage=Path(out.name)
        out.write(after)
        out.flush()
        os.fsync(out.fileno())
    try:
        # Keep the original file's ACL. ReplaceFileW is atomic on the local
        # volume. A different writer's update is never knowingly discarded.
        if cfg.read_bytes()!=previous:
            raise RuntimeError("Codex settings changed. Please retry.")
        if os.name=="nt":
            import ctypes as c
            replace=c.WinDLL("kernel32",use_last_error=True).ReplaceFileW
            replace.argtypes=[c.c_wchar_p,c.c_wchar_p,c.c_wchar_p,c.c_uint,c.c_void_p,c.c_void_p]
            replace.restype=c.c_int
            if not replace(str(cfg),str(stage),None,0,None,None):
                raise c.WinError(c.get_last_error())
        else:
            stage.replace(cfg)
        if cfg.read_bytes()!=after:
            raise RuntimeError("Codex settings changed during registration.")
    finally:
        stage.unlink(missing_ok=True)


if __name__=="__main__":
    remove_switch(Path(sys.argv[1]))
