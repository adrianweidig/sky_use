"""Reproduce the installed Freefall allowlist from the audited source snapshot."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "vendor" / "freefall"
COMMIT = "88548c8f4d5e2bd84ec94f2fb47c63e7241db218"
OPTIONAL_AUDIO = {
    f"tests/fixtures/{folder}/{stem}.wav"
    for folder, stems in (
        ("voice", "ar_open_type ar_stop cough en_fast en_open_type en_stop fr_open_type fr_stop silence"),
        ("voice-bench", "answer click find pause scroll search trailing"),
    )
    for stem in stems.split()
}


def runtime(p):
    rel = p.relative_to(FOLDER)
    if any(part in (".git", ".build", "target", "build", "__pycache__", ".venv") for part in rel.parts):
        return False
    if rel.parts[0] == "app":
        return p.suffix in (".swift", ".plist", ".entitlements", ".icns") or rel.as_posix()=="app/scripts/bundle.sh"
    if rel.parts[0] == "clients":
        return "tests" not in rel.parts and (p.suffix in (".toml", ".rs", ".jpg") or p.name == "Cargo.lock")
    if rel.parts[0] in ("src", "protocol"):
        return p.suffix in (".py", ".json", ".md")
    return rel.as_posix() in ("pyproject.toml", "LICENSE", "LICENSE-Dexter")


def render():
    files = {p.relative_to(FOLDER).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(FOLDER.rglob("*"),key=lambda p:p.as_posix()) if p.is_file() and runtime(p)}
    return (json.dumps(dict(upstream="https://github.com/walidboulanouar/freefall", revision=COMMIT,
                            license="MIT", files=files), indent=2) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Update after reviewing source changes.")
    parser.add_argument("--upstream", type=Path, help="Local clean checkout for full provenance comparison.")
    args = parser.parse_args()
    path = FOLDER / "skyuse-runtime.json"
    data = render()
    if args.upstream:
        def git(*args_):
            return subprocess.check_output(["git", "-C", str(args.upstream), *args_]).decode().strip()
        if git("rev-parse","HEAD") != COMMIT or git("status","--porcelain","--untracked-files=no"):
            raise SystemExit("Expected an unmodified pinned checkout.")
        changed, omitted, total = [], [], 0
        for line in git("ls-tree", "-r", COMMIT).splitlines():
            _, _, oid, name = line.split(maxsplit=3)
            total += 1
            local = FOLDER / name
            if not local.is_file():
                omitted.append(name)
                continue
            content = local.read_bytes()
            if hashlib.sha1(f"blob {len(content)}\0".encode()+content).hexdigest() != oid:
                changed.append(name)
        print(json.dumps(dict(total=total, changed=changed, omitted=omitted),indent=2))
        if any(s.startswith(("src/", "clients/", "protocol/", "app/", "tests/", "scripts/", "benchmarks/"))
               and s not in OPTIONAL_AUDIO for s in omitted):
            raise SystemExit("Functional upstream source missing.")
    if args.write:
        path.write_bytes(data)
    if path.read_bytes() != data:
        raise SystemExit("Freefall runtime manifest is stale.")
    print("Runtime files:", len(json.loads(data)["files"]))


if __name__ == "__main__":
    main()
