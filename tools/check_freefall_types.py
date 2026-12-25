"""Run the pinned Freefall type checker against a real companion environment."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import venv

SOURCE = Path(__file__).resolve().parents[1] / "vendor/freefall"
TOOLS = {"ast-serialize", "librt", "mypy", "mypy-extensions", "pathspec", "typing-extensions"}


def requirements() -> str:
    """Select the six locked wheels without installing unrelated maintainer tools."""
    lock = (SOURCE / "scripts/ci/requirements-tools.txt").read_text(encoding="utf-8")
    blocks = re.finditer(
        r"(?m)^(?P<name>[a-z0-9-]+)==[0-9.]+(?: ; platform_python_implementation != 'PyPy')?[ \t]*\\\n"
        r"(?:[ \t]+--hash=sha256:[0-9a-f]{64}[ \t]*\\\n)*"
        r"[ \t]+--hash=sha256:[0-9a-f]{64}[ \t]*(?:\n|\Z)", lock,
    )
    selected = [b for b in blocks if b["name"] in TOOLS]
    if len(selected) != len(TOOLS) or {b["name"] for b in selected} != TOOLS:
        raise ValueError("Check the tool names and hashes in the Freefall lockfile.")
    return "\n".join(b[0] for b in selected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("python", type=Path, help="Python in the installed Freefall environment")
    parser.add_argument("--wheel-dir", type=Path, help="Use cached wheels offline")
    args = parser.parse_args()
    # Do not dereference bin/python. The symlink selects the installed environment.
    target = args.python.absolute()
    if not target.is_file():
        parser.error("Expected an installed Freefall interpreter")
    with tempfile.TemporaryDirectory(prefix="skyuse-types-") as directory:
        root = Path(directory)
        lock = root / "requirements.txt"
        lock.write_text(requirements(), encoding="utf-8")
        venv.EnvBuilder(with_pip=True).create(root)
        python = root / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        source = (["--no-index", "--find-links", args.wheel_dir.resolve(strict=True)]
                  if args.wheel_dir else ["--index-url", "https://pypi.org/simple"])
        subprocess.run([python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
                        "install", *source, "--only-binary=:all:", "--no-deps", "--require-hashes",
                        "--no-compile", "-r", lock], cwd=root, check=True, timeout=180)
        subprocess.run([python, "-I", "-m", "mypy", "--config-file", "pyproject.toml",
                        "--cache-dir", root / "cache", "--python-executable", target],
                       cwd=SOURCE, check=True, timeout=180)


if __name__ == "__main__":
    main()
