"""Review pinned Freefall sources and maintain the SkyUse patch without touching Git's index.

Only Git objects are read. The candidate, its patch and its manifest must
round-trip in a scratch directory before a reviewed update reaches the tree.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import difflib
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from freefall_manifest import INDEX, PIN, UPSTREAM, encode


VENDOR = "vendor/freefall"
PATCH = "tools/freefall/skyuse.patch"
LIMIT = 80 * 1024 * 1024
FIXED = {
    "LICENSE": "88609e5af51d7179633b2f967375596b4d99dc9f3c58d713d3be57b23ba9d9ad",
    "LICENSE-Dexter": "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
    "app/Resources/AppIcon.icns": "6164b2c939fd8087f1c86c15f6ea3906b5cc5a7ed5d728db91d0b3b3810e7dc7",
    "clients/core/fixtures/frame.jpg": "f526f82d4a4ced4b7844fafeb37c14fc3324784e64f8f45e3700ccc8b1f5d604",
}
AUDIO = {
    f"tests/fixtures/{folder}/{stem}.wav"
    for folder, stems in (
        ("voice", "ar_open_type ar_stop cough en_fast en_open_type en_stop fr_open_type fr_stop silence"),
        ("voice-bench", "answer click find pause scroll search trailing"),
    )
    for stem in stems.split()
}
EXCLUDE = AUDIO | {".gitignore", "docs/.nojekyll", "docs/robots.txt", "docs/og.png",
                   "docs/dee8404ce0aee35aaf893b67ccdd3dc5.txt"}
CI_FIXTURES = {".github/workflows/ci.yml", ".github/workflows/release.yml"}
TOP = {"app", "benchmarks", "clients", "docs", "packaging", "protocol", "scripts", "src", "tests"}
TEXT = {".cmd", ".css", ".desktop", ".entitlements", ".html", ".in", ".json", ".lock", ".md",
        ".plist", ".ps1", ".py", ".rb", ".rs", ".sh", ".svg", ".swift", ".toml", ".txt", ".wxs", ".xml"}
SPECIAL = CI_FIXTURES | {"app/.gitignore", "clients/.gitignore", "clients/linux/packaging/AppRun",
                         ".env.example", "BENCHMARKS.md", "CONTRIBUTING.md", "Makefile", "README.md",
                         "SECURITY.md", "SKYUSE.md", "pyproject.toml"}


class Review(ValueError):
    """Stop before publishing an unsupported import."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def revision(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{40}", value):
        raise Review("Specify a full lowercase 40-character commit ID.")
    return value


def validate_path(name: str):
    for part in name.split("/"):
        if (not re.fullmatch(r"[a-zA-Z0-9_+.-]+", part) or part.endswith(".")
                or part.casefold() in {".git", ".gitattributes", ".gitmodules"}
                or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)", part, re.I)):
            raise Review(f"Unsupported source path {name!r}")


def included(name: str) -> bool:
    validate_path(name)
    if name in EXCLUDE or name.startswith(("assets/", "docs/assets/")):
        return False
    if name.startswith(".github/") and name not in CI_FIXTURES:
        return False
    if name not in FIXED and name not in SPECIAL:
        path = PurePosixPath(name)
        if path.parts[0] not in TOP or path.suffix not in TEXT or any(p.startswith(".") for p in path.parts):
            raise Review(f"Review this new resource type before import: {name}")
    return True


def validate_files(files: dict[str, bytes]):
    if len(files) > 4000 or sum(map(len, files.values())) > LIMIT:
        raise Review("The candidate exceeds the reviewed source budget.")
    names = {name.casefold() for name in files}
    if len(names) != len(files):
        raise Review("Case-insensitive path collision.")
    for name, data in files.items():
        if not included(name) or any(str(p).casefold() in names for p in PurePosixPath(name).parents):
            raise Review(f"Excluded or conflicting file: {name}")
        if name in FIXED:
            if sha(data) != FIXED[name]:
                raise Review(f"Review the new license or asset before updating its digest: {name}")
        elif b"\0" in data or data.startswith(b"version https://git-lfs.github.com/spec/"):
            raise Review(f"Binary data or LFS pointer outside the approved assets: {name}")
        else:
            data.decode("utf-8")


def git(directory: Path, *args, data=b"", allow=(0,)):
    # Do not consult a caller's index, environment overrides, URL rewriting,
    # text converters, worktree filters, hooks or replacement refs.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1",
               GIT_TERMINAL_PROMPT="0", GIT_CEILING_DIRECTORIES=str(directory.resolve().parent))
    proc = subprocess.run(["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.autocrlf=false", *args],
                          input=data, capture_output=True, env=env, cwd=directory, timeout=180)
    if proc.returncode not in allow:
        reason = proc.stderr.decode("utf-8", "replace").strip()[:420]
        raise Review(f"git {args[0]} failed. {reason}")
    return proc


@contextmanager
def repository(local: Path | None, fetch: bool, revisions: list[str]):
    if not fetch:
        yield (local or ROOT).resolve()
        return
    with tempfile.TemporaryDirectory(prefix="skyuse-source-") as work:
        repo = Path(work)
        git(repo, "init", "--bare", "--template=")
        git(repo, "fetch", "--no-tags", "--no-recurse-submodules", "--depth=1", UPSTREAM + ".git",
            *dict.fromkeys(map(revision, revisions)))
        yield repo


@dataclass
class Source:
    commit: str
    files: dict[str, bytes]
    omitted: list[str]

    @property
    def version(self):
        return tomllib.loads(self.files["pyproject.toml"].decode())["project"]["version"]


def read_source(repo: Path, commit: str) -> Source:
    """Read the exact objects and modes. No checkout, filters or source execution."""
    if git(repo, "cat-file", "-t", revision(commit)).stdout.strip() != b"commit":
        raise Review("The specified object is not a commit.")
    listing = git(repo, "ls-tree", "-rlz", "--full-tree", commit).stdout
    selected, omitted, total = {}, [], 0
    for line in listing.split(b"\0"):
        if not line:
            continue
        meta, raw_name = line.split(b"\t", 1)
        mode, kind, oid, size = meta.split()
        name = raw_name.decode("utf-8")
        if mode not in (b"100644", b"100755") or kind != b"blob":
            raise Review(f"Refusing a symlink, submodule or non-file: {name!r}")
        if not included(name):
            omitted.append(name)
            continue
        total += int(size)
        if total > LIMIT or name in selected or len(selected) >= 4000:
            raise Review("Duplicate or too large upstream tree.")
        selected[name] = oid
    request = b"".join(oid + b"\n" for oid in selected.values())
    stream = io.BytesIO(git(repo, "cat-file", "--batch", data=request).stdout)
    files = {}
    for name, expected in selected.items():
        oid, kind, length = stream.readline().split()
        files[name] = stream.read(int(length))
        if oid != expected or kind != b"blob" or stream.read(1) != b"\n":
            raise Review(f"Invalid Git response for {name}")
    validate_files(files)
    if not {"LICENSE", "pyproject.toml", "app/Package.swift", "clients/Cargo.lock",
            "clients/core/fixtures/frame.jpg", "app/Resources/AppIcon.icns", "src/freefall/cli.py"} <= files.keys():
        raise Review("Not a complete Freefall source tree.")
    return Source(commit, files, sorted(omitted))


def _normal(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))):
        raise Review(f"Refusing a redirected or special file: {path.name}")
    return True


def live_tree(root: Path) -> dict[str, bytes]:
    base = root / VENDOR
    if not (_normal(base.parent) and _normal(base)):
        raise Review("Missing Freefall snapshot.")
    files = {}
    for folder, dirs, names in os.walk(base, onerror=raise_io):
        for d in dirs.copy():
            path = Path(folder) / d
            _normal(path)
            if d in ("__pycache__", ".pytest_cache") or path.relative_to(base).as_posix() in (
                    "clients/target", "app/.build", "app/build", ".venv"):
                dirs.remove(d)
        for file in names:
            path = Path(folder) / file
            _normal(path)
            name = path.relative_to(base).as_posix()
            if name != INDEX:
                if not included(name):
                    raise Review(f"Do not distribute this local file: {name}")
                files[name] = path.read_bytes()
    validate_files(files)
    return files


def raise_io(exc):
    raise exc


def changes(a, b):
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


def patch_bytes(base: dict[str, bytes], local: dict[str, bytes]) -> bytes:
    """Canonical unified patch. All locally maintained additions are text."""
    if missing := sorted(base.keys() - local.keys()):
        raise Review(f"Upstream files cannot disappear from the snapshot: {missing[:5]}")
    parts = []
    for name in changes(base, local):
        raw = name.encode("ascii")
        parts.append(b"diff --git a/" + raw + b" b/" + raw + b"\n")
        if name not in base:
            parts.append(b"new file mode 100644\n")
        for line in difflib.diff_bytes(difflib.unified_diff, base.get(name, b"").splitlines(True),
                                       local[name].splitlines(True),
                                       b"a/" + raw if name in base else b"/dev/null", b"b/" + raw):
            parts.append(line if line.endswith(b"\n") else line + b"\n\\ No newline at end of file\n")
    return b"".join(parts)


def replay(source: Source, patch: bytes, expected: dict[str, bytes]):
    """Only apply a patch just regenerated from validated, relative filenames."""
    if patch != patch_bytes(source.files, expected):
        raise Review("Patch differs from this snapshot. Review local edits and run record.")
    if not patch:
        return
    with tempfile.TemporaryDirectory(prefix="skyuse-replay-") as work:
        directory = Path(work)
        touched = changes(source.files, expected)
        for name in touched:
            if name in source.files:
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(source.files[name])
        git(directory, "apply", "--no-index", "--whitespace=nowarn", "-", data=patch)
        for name in touched:
            if (directory / name).read_bytes() != expected[name]:
                raise Review(f"Patch replay mismatch: {name}")


def merge(previous: Source, current: dict[str, bytes], target: Source, resolved: Path | None = None):
    """Carry changes to a new pin using only three plain files per overlap."""
    result = target.files.copy()
    conflicts = []
    with tempfile.TemporaryDirectory(prefix="skyuse-merge-") as work:
        for name in changes(previous.files, current):
            old, local, new = previous.files.get(name), current.get(name), target.files.get(name)
            if local == new:
                continue
            if old == new:
                result[name] = local
            elif None in (old, new, local):
                conflicts.append(name)
            else:
                for file, data in (("skyuse", local), ("base", old), ("upstream", new)):
                    (Path(work) / file).write_bytes(data)
                attempt = git(Path(work), "merge-file", "-p", "skyuse", "base", "upstream", allow=range(128))
                if attempt.returncode:
                    conflicts.append(name)
                else:
                    result[name] = attempt.stdout
    for name in conflicts:
        data = read(resolved, name) if resolved is not None else None
        if data is None or any(marker in data for marker in (b"<<<<<<< ", b">>>>>>> ")):
            raise Review("Conflicts. Review these files and supply --resolved DIR: " + ", ".join(conflicts))
        result[name] = data
    return result


def tree_sha(files: dict[str, bytes]):
    return sha(json.dumps({k: sha(v) for k, v in files.items()}, sort_keys=True).encode())


def read(root: Path, name: str) -> bytes | None:
    validate_path(name)
    path = root
    for part in name.split("/"):
        path /= part
        if not _normal(path):
            return None
    return path.read_bytes()


def receipt(source: Source, local: dict[str, bytes], patch: bytes, index: bytes):
    return dict(schema=1, upstream=UPSTREAM, revision=source.commit, version=source.version,
                license="MIT", tracked=len(source.files) + len(source.omitted), excluded=source.omitted,
                base_sha256=tree_sha(source.files), snapshot_sha256=tree_sha(local),
                patch_sha256=sha(patch), runtime_sha256=sha(index), patched=changes(source.files, local))


def verify(pin: dict, local: dict[str, bytes], patch: bytes, index: bytes):
    if (pin.get("schema") != 1 or pin.get("upstream") != UPSTREAM or pin.get("license") != "MIT"
            or pin.get("patch_sha256") != sha(patch)):
        raise Review("Unexpected pin or modified patch. Restore the reviewed pin and patch before updating.")
    if tree_sha(local) != pin["snapshot_sha256"] or sha(index) != pin["runtime_sha256"]:
        raise Review("Unrecorded changes. Review your edits and run record first.")
    if index != encode(local, revision(pin["revision"])):
        raise Review("The runtime manifest does not describe the pinned files.")


def links(data: bytes, previous: Source, target: Source) -> bytes:
    return (data.replace(previous.commit.encode(), target.commit.encode())
            .replace(("source tree at " + previous.commit[:7]).encode(),
                     ("source tree at " + target.commit[:7]).encode())
            .replace(("Freefall " + previous.version).encode(), ("Freefall " + target.version).encode())
            .replace((") " + previous.version + ",").encode(), (") " + target.version + ",").encode()))


def coverage(source: Source) -> str:
    def count(folder):
        return sum(name.startswith(folder + "/") for name in source.files)
    included_count = len(source.files)
    tests = count("tests")
    counts = [f"`{folder}/` ({count(folder)})" for folder in
              ("src", "app", "clients", "protocol", "scripts", "benchmarks")]
    return (f"The pinned tree has {included_count + len(source.omitted)} tracked paths. "
            f"This snapshot carries {included_count} of them, including all upstream files in "
            f"{', '.join(counts[:-1])} and {counts[-1]}. "
            f"It retains {tests} of the {tests + len(AUDIO.intersection(source.omitted))} files in `tests/`.")


def update_docs(root: Path, previous: Source, target: Source, edits: dict):
    for name in ("LICENSES.md", "docs/freefall-coverage.md"):
        old = read(root, name)
        if old is None or previous.commit.encode() not in old:
            raise Review(f"Update the provenance link in {name} before changing the pin.")
        new = links(old, previous, target)
        if name.startswith("docs/"):
            before = coverage(previous).encode()
            if old.count(before) != 1:
                raise Review("The coverage paragraph changed. Review docs/freefall-coverage.md.")
            new = new.replace(before, coverage(target).encode())
        edits[name] = (old, new)


def publish(root: Path, edits: dict):
    """Preflight every affected file before the first replacement. Roll back I/O errors."""
    jobs = {k: pair for k, pair in edits.items() if pair[0] != pair[1]}
    if not jobs:
        return
    with tempfile.TemporaryDirectory(prefix=".freefall-", dir=root) as work:
        stage = Path(work)
        staged, backups = {}, {}
        for i, (name, (before, after)) in enumerate(jobs.items()):
            if read(root, name) != before:
                raise Review(f"Concurrent modification: {name}")
            if before is not None:
                backups[name] = stage / f"old-{i}"
                backups[name].write_bytes(before)
                backups[name].chmod(stat.S_IMODE((root / name).stat().st_mode))
            if after is not None:
                staged[name] = stage / f"new-{i}"
                staged[name].write_bytes(after)
                if before is not None:
                    staged[name].chmod(stat.S_IMODE((root / name).stat().st_mode))
        for name, path in staged.items():
            if not _normal(path) or path.read_bytes() != jobs[name][1]:
                raise Review(f"Staged file changed unexpectedly: {name}")
        applied, created_dirs = [], []
        try:
            for name, (before, after) in jobs.items():
                path = root / name
                if read(root, name) != before:
                    raise Review(f"Concurrent modification: {name}")
                for parent in reversed(path.parents):
                    if parent != root and parent.is_relative_to(root) and not _normal(parent):
                        parent.mkdir()
                        created_dirs.append(parent)
                if after is None:
                    path.unlink()
                else:
                    staged[name].replace(path)
                applied.append((path, backups.get(name)))
        except BaseException:
            for path, saved in reversed(applied):
                if saved is None:
                    path.unlink(missing_ok=True)
                else:
                    saved.replace(path)
            for folder in reversed(created_dirs):
                folder.rmdir()
            raise


def execute(root: Path, args):
    local = live_tree(root)
    pin_bytes, patch = read(root, PIN), read(root, PATCH)
    index = read(root, f"{VENDOR}/{INDEX}")
    if index is None:
        raise Review("Missing existing runtime manifest.")
    pin = json.loads(pin_bytes) if pin_bytes is not None else None
    initial = args.action == "record" and pin is None and patch is None
    if not initial and (pin is None or patch is None):
        raise Review("Missing Freefall pin or patch.")
    old_id = revision((json.loads(index) if initial else pin)["revision"])
    if args.action != "record":
        verify(pin, local, patch, index)
    if args.action == "check" and not args.source and not args.fetch:
        return dict(revision=old_id, files=len(local), runtime=len(json.loads(index)["files"]), verified="snapshot")
    ids = [old_id]
    if args.action in ("plan", "apply"):
        ids.append(revision(args.revision))
    with repository(args.source, args.fetch, ids) as repo:
        previous = read_source(repo, old_id)
        if not initial and (tree_sha(previous.files) != pin["base_sha256"] or previous.omitted != pin["excluded"]
                            or sha(patch) != pin["patch_sha256"]):
            raise Review("The recorded patch or upstream selection changed. Review the pin and import policy.")
        if args.action != "record":
            replay(previous, patch, local)
            if receipt(previous, local, patch, index) != pin:
                raise Review("Pin metadata does not match the reviewed Git objects.")
        if args.action == "check":
            return dict(revision=old_id, files=len(local), runtime=len(json.loads(index)["files"]),
                        verified="source and patch", changed=pin["patched"], omitted=pin["excluded"])
        target = previous if ids[-1] == old_id else read_source(repo, ids[-1])
    edits = {}
    candidate = local.copy()
    if target is not previous:
        candidate = merge(previous, local, target, args.resolved)
        candidate["SKYUSE.md"] = links(candidate["SKYUSE.md"], previous, target)
        update_docs(root, previous, target, edits)
    validate_files(candidate)
    if not (FIXED.keys() | {"SKYUSE.md", "src/freefall/decide/skyuse.py"}) <= candidate.keys():
        raise Review("Keep the license, attribution, approved assets and SkyUse adapter in the snapshot.")
    generated = patch_bytes(target.files, candidate)
    replay(target, generated, candidate)
    runtime_index = encode(candidate, target.commit)
    lock = receipt(target, candidate, generated, runtime_index)
    new_pin = (json.dumps(lock, indent=2) + "\n").encode()
    changed = changes(local, candidate)
    for name in changed:
        edits[f"{VENDOR}/{name}"] = (local.get(name), candidate.get(name))
    edits.update({PATCH: (patch, generated), f"{VENDOR}/{INDEX}": (index, runtime_index), PIN: (pin_bytes, new_pin)})
    dry_run = args.action == "plan" or getattr(args, "dry_run", False)
    if not dry_run:
        expected = getattr(args, "expect", None)
        if expected is not None and lock["snapshot_sha256"] != expected:
            raise Review("The proposed snapshot differs from the reviewed plan.")
        if live_tree(root) != local:
            raise Review("The current snapshot changed during import.")
        publish(root, edits)
    return dict(action=args.action, written=not dry_run, previous=old_id, revision=target.commit,
                tracked=lock["tracked"], omitted=len(target.omitted), runtime=len(json.loads(runtime_index)["files"]),
                patched=lock["patched"], changes=changed, snapshot_sha256=lock["snapshot_sha256"])


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    for action, description in (
        ("check", "Verify the current snapshot offline. Add a source to replay the patch."),
        ("plan", "Preview a proposed exact commit. No working tree changes."),
        ("apply", "Import a reviewed commit and refresh its patch and manifest."),
        ("record", "Record all reviewed text edits against the current pin."),
    ):
        command = commands.add_parser(action, help=description)
        source = command.add_mutually_exclusive_group()
        source.add_argument("--source", type=Path, help="Local Git repository containing the requested objects.")
        source.add_argument("--fetch", action="store_true", help="Fetch exact IDs from Freefall into a temporary bare repo.")
        if action in ("plan", "apply"):
            command.add_argument("--revision", required=True, help="Exact 40-character upstream commit ID.")
            command.add_argument("--resolved", type=Path, help="Reviewed replacements for conflicted relative files.")
        if action == "record":
            command.add_argument("--dry-run", action="store_true", help="Preview the patch without writing files.")
        if action == "apply":
            command.add_argument("--expect", metavar="SHA256", help="Require the exact snapshot digest from plan.")
    args = cli.parse_args(argv)
    try:
        report = execute(ROOT, args)
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        cli.exit(1, f"Freefall import stopped: {exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
