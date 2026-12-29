"""Check export boundaries and license notices before packaging. Never print data."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Use exact file names and bounded token lengths. No backtracking across
# generated single-line JSON fixtures, diff files or embedded documents.
# This upstream example has eight empty key assignments and comments only.
EXAMPLE = "vendor/freefall/.env.example"
EMPTY_TEMPLATE = "134106d8aab28224a21339c038a4c6b2f0f56e1ad203bb6812630c32c66e99d9"
PRIVATE = frozenset({
    ".env", ".npmrc", "pip.ini", "apps.json", "decision.json", "install.json",
    "managed-install.json", "auth.json", "credentials.json", "engine.key",
    "update-policy.json", "update-result.json", ".update.lock", ".studio-shortcut.json", "live-voice.json",
    "voice-words.json", "studio-recognizer.json", "studio-planner.json", "wake-pattern.json", "live.off",
    "qualified.json", "cudla.dll", "nvdla_compiler.dll",
})
STATE = re.compile(r"\.(?:sqlite3?|db)(?:$|[-.])", re.I)
CONTENTS = (
    (b"-----BEGIN " + b"PRIVATE KEY-----", "private key"),
    (b"-----BEGIN OPENSSH " + b"PRIVATE KEY-----", "OpenSSH key"),
    (b"-----BEGIN RSA " + b"PRIVATE KEY-----", "RSA key"),
    (b"-----BEGIN EC " + b"PRIVATE KEY-----", "EC key"),
    (b"SQLite format " + b"3\x00", "database header"),
)
TRACE = re.compile(rb"\bcodex-clipboard-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", re.I)


def reject_path(path: str) -> bool:
    item = PurePosixPath(path)
    name = item.name.casefold()
    return (item.is_absolute() or ".." in item.parts or "\\" in path
            or bool(re.fullmatch(r"live-[0-9]{8}-[0-9]{6}-[0-9]{6}-[a-f0-9]{12}\.json", name))
            or (item.parent.name.casefold() == "diagnostics" and name.startswith(".live-"))
            or any(part.casefold() in {"wake-dla-1", "tensorrt_lean"} for part in item.parts)
            or name.startswith("nvinfer") and name.endswith(".dll")
            or name.endswith((".plan", ".engine", ".nvdla", ".pyd", ".onnx", ".safetensors"))
            or name in PRIVATE or name.startswith((".env.", ".live-voice-", ".voice-words-", ".studio-recognizer-",
                                                   ".studio-planner-", ".wake-pattern-"))
            or bool(STATE.search(name)) or "__pycache__" in item.parts
            or name.endswith((".key", ".pfx", ".p12", ".pyc", ".log", ".pem", ".wav")))


def check_content(data: bytes) -> str | None:
    for marker, message in CONTENTS:
        if marker in data:
            return message
    if TRACE.search(data):
        return "a local clipboard reference"
    return None


def audit(paths: list[str], root: Path) -> list[str]:
    errors = []
    for path in paths:
        f = root / path
        if (f.is_symlink() or not f.resolve().is_relative_to(root.resolve()) or not f.is_file()
                or (reject_path(path) and not (path == EXAMPLE and
                    hashlib.sha256(f.read_bytes()).hexdigest() == EMPTY_TEMPLATE))):
            errors.append(f"{path} · unexpected path or local data")
            continue
        reason = check_content(f.read_bytes())
        if reason:
            errors.append(f"{path} · {reason}")
    required = {
        "vendor/freefall/LICENSE": ["Copyright (c) 2026 Freefall contributors", "MIT License"],
        "vendor/freefall/LICENSE-Dexter": ["Apache License"],
        "docs/site/OFL-Manrope.txt": ["Manrope Project Authors", "SIL OPEN FONT LICENSE"],
        "LICENSE": ["PolyForm Noncommercial License 1.0.0", "Changes and New Works License"],
        "COMMERCIAL.md": ["https://github.com/adrianweidig", "Required Notice: Copyright"],
        "LICENSES.md": ["vendor/freefall/LICENSE", "docs/site/OFL-Manrope.txt", "Required Notice: Copyright"],
    }
    for path, phrases in required.items():
        if path not in paths or not (root / path).is_file():
            errors.append(f"{path} · missing notice")
        elif any(t not in (root / path).read_text(encoding="utf-8") for t in phrases):
            errors.append(f"{path} · attribution incomplete")
    return errors


def main() -> int:
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode("utf-8")
    files = [p for p in names.split("\0") if p]
    errors = audit(files, ROOT)
    print(json.dumps({"tracked": len(files), "problems": len(errors)}, sort_keys=True))
    for diagnostic in errors[:20]:
        print(diagnostic, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
