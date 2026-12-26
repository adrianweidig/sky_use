"""Entry point of the portable SkyUse setup archive. Standard library only."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile


INDEX = "skyuse-setup.json"
RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.I)


def safe(name):
    """Check all destination components even on a non-Windows build host."""
    return isinstance(name, str) and name.isascii() and all(
        re.fullmatch(r"[a-zA-Z0-9_+.-]+", part) and not part.endswith(".") and not RESERVED.match(part)
        for part in name.split("/")
    )


def unpack(archive, folder=None):
    """Check the complete file set and its contents before launching any installer."""
    members = archive.infolist()
    if (len(members) > 4000 or sum(m.file_size for m in members) > 96 * 1024**2
            or len({m.filename.lower() for m in members}) != len(members)
            or not all(safe(m.filename) for m in members)):
        raise ValueError("Invalid archive entries.")
    index = json.loads(archive.read(INDEX))
    files = index["files"]
    profile = index.get("profile", "studio")
    if profile not in ("core", "studio"):
        raise ValueError("Unknown SkyUse profile.")
    parts = ({"scripts/skyuse_profiles.py", "scripts/skytools.py", "scripts/skydive_pipeline/mcp_profiles.py",
              "requirements-core.txt"} if profile == "core" else
             {"setup_studio.py", "vendor/freefall/LICENSE", "vendor/freefall/skyuse-runtime.json"})
    if (not isinstance(files, dict) or set(files) | {INDEX} != set(archive.namelist()) or INDEX in files
            or not {"bootstrap.py", "__main__.py", "LICENSE", "COMMERCIAL.md", "LICENSES.md",
                    "scripts/skyuse_companion.py", *parts} <= files.keys()
            or not re.fullmatch(r"\d+\.\d+\.\d+", index["version"])):
        raise ValueError("Incomplete SkyUse package.")
    for name, digest in files.items():
        data = archive.read(name)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("The installer contains a modified file.")
        if folder is not None and name != "__main__.py":
            dest = folder / name
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(data)
    return index["version"], len(files)


def main(args):
    if sys.version_info < (3, 11):
        raise SystemExit("Install Python 3.13 with Tk. SkyUse needs at least Python 3.11.")
    with zipfile.ZipFile(sys.argv[0]) as package:
        if args in (["--verify"], ["--version"]):
            version, count = unpack(package)
            if args == ["--verify"]:
                print(f"SkyUse {version} · {count} files verified. Nothing installed.")
            else:
                print(f"SkyUse {version}")
            return 0
        with tempfile.TemporaryDirectory(prefix="skyuse-setup-") as work:
            folder = Path(work).resolve()
            unpack(package, folder)
            if not args and not (folder / "setup_studio.py").is_file():
                args = ["--help"]
            script = "bootstrap.py" if args else "setup_studio.py"
            return subprocess.call([sys.executable, "-I", "-B", "-X", "utf8", str(folder / script), *args],
                                   cwd=folder)


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, zipfile.BadZipFile):
        raise SystemExit("SkyUse could not read or extract this package. Check the release checksum and available storage.") from None
