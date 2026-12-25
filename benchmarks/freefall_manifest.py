"""Reproduce the installed Freefall allowlist from the audited source snapshot."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "vendor" / "freefall"
UPSTREAM = "https://github.com/walidboulanouar/freefall"
INDEX = "skyuse-runtime.json"
PIN = "tools/freefall/pin.json"
SKIP = frozenset({".git", ".build", "target", "build", "__pycache__", ".venv", ".pytest_cache"})


def runtime(name: str) -> bool:
    path = PurePosixPath(name)
    if SKIP.intersection(path.parts):
        return False
    if path.parts[0] == "app":
        return path.suffix in (".swift", ".plist", ".entitlements", ".icns") or name == "app/scripts/bundle.sh"
    if path.parts[0] == "clients":
        return "tests" not in path.parts and (path.suffix in (".toml", ".rs", ".jpg") or path.name == "Cargo.lock")
    if path.parts[0] in ("src", "protocol"):
        return path.suffix in (".py", ".json", ".md")
    return name in ("pyproject.toml", "LICENSE", "LICENSE-Dexter")


def encode(snapshot: dict[str, bytes], revision: str) -> bytes:
    files = {name: hashlib.sha256(snapshot[name]).hexdigest()
             for name in sorted(snapshot) if runtime(name)}
    return (json.dumps(dict(upstream=UPSTREAM, revision=revision, license="MIT", files=files), indent=2) + "\n").encode()


def render() -> bytes:
    pin = ROOT / PIN
    # The npm package carries only the runtime and its pinned index.
    revision = json.loads((pin if pin.is_file() else FOLDER / INDEX).read_bytes())["revision"]
    data = {}
    for path in FOLDER.rglob("*"):
        name = path.relative_to(FOLDER).as_posix()
        if runtime(name) and path.is_file():
            if path.is_symlink() or not path.resolve().is_relative_to(FOLDER.resolve()):
                raise ValueError(f"Redirected runtime file: {name}")
            data[name] = path.read_bytes()
    return encode(data, revision)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Regenerate just the installed file list.")
    parser.add_argument("--upstream", type=Path, help="Local Git repository containing the pinned commit.")
    args = parser.parse_args()
    path = FOLDER / INDEX
    data = render()
    if args.upstream:
        # Keep the original public command while sharing one import policy.
        result = subprocess.run([sys.executable, "-I", "-B", ROOT / "tools/freefall_upstream.py",
                                 "check", "--source", args.upstream])
        if result.returncode:
            raise SystemExit(result.returncode)
    if args.write:
        path.write_bytes(data)
    if path.read_bytes() != data:
        raise SystemExit("Freefall runtime manifest is stale. Review changes and run tools/freefall_upstream.py record.")
    print("Runtime files:", len(json.loads(data)["files"]))


if __name__ == "__main__":
    main()
