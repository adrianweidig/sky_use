"""Reproduce the two hidden Win32 EDIT checks with local Git and offline Cargo."""
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PIN = "93169402c31e2edf342be7260bd767c59bd2841b"
INPUT = "clients/windows/src/win/input.rs"
DIGESTS = {
    INPUT: "da24475d9f3921b34d9ef983de4e14aa0141baec2890e21a91114418cd8c87f9",
    "clients/windows/src/win/edit.rs": "286296f760b8ea874d68c978316b4a540c3bce23bd5dd9473ace528da4e6512b",
    "clients/Cargo.lock": "ba82bf2daf3869ffed789f0d06d330bb15989edc9cd08e5252d2046bc9f7dce4",
}
TESTS = [
    "win::input::windows_edit_probe::delayed_edit_replaces_a_selection_once",
    "win::input::windows_edit_probe::queued_without_dispatch_reports_unchanged",
]


def stage(root: Path) -> None:
    """Export regular Rust sources, manifests, license and one embedded fixture."""
    # Match the verified Windows export regardless of the checkout's line endings.
    archive = subprocess.check_output(
        ["git", "--no-replace-objects", "-c", "core.autocrlf=true", "archive",
         "--format=tar", PIN + ":vendor/freefall", "clients", "LICENSE"],
        cwd=REPO, env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
                           GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0"),
    )
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
        for item in tar:
            path = PurePosixPath(item.name)
            if not item.isfile() or not (
                path.name in {"Cargo.toml", "Cargo.lock", "LICENSE"}
                or (path.suffix == ".rs" and "src" in path.parts)
                or item.name == "clients/core/fixtures/frame.jpg"
            ):
                continue
            dest = root.joinpath(*path.parts).resolve()
            if not dest.is_relative_to(root):
                raise SystemExit("Unexpected archive path")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(tar.extractfile(item).read())

    for name, digest in DIGESTS.items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise SystemExit(f"Pinned file differs from the reference: {name}")
    print(f"Verified input.rs, edit.rs and Cargo.lock at {PIN}", flush=True)
    (root / "probe.rs").write_bytes((HERE / "probe.rs").read_bytes())
    with (root / INPUT).open("ab") as out:
        out.write(b'\n#[cfg(test)]\nmod windows_edit_probe {\n'
                  b'    include!(concat!(env!("CARGO_MANIFEST_DIR"), "/../../probe.rs"));\n}\n')


def check(root: Path) -> None:
    target = root / "target"
    env = dict(os.environ, CARGO_NET_OFFLINE="true", RUSTUP_AUTO_INSTALL="0",
               CARGO_TARGET_DIR=str(target), CARGO_BUILD_BUILD_DIR=str(target),
               CARGO_INCREMENTAL="0", CARGO_TERM_COLOR="never", CARGO_PROFILE_TEST_DEBUG="0",
               TEMP=str(root), TMP=str(root), TMPDIR=str(root))
    clients = root / "clients"
    meta = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--frozen", "--no-deps", "--format-version=1"],
        cwd=clients, env=env,
    ))
    for key in ("target_directory", "build_directory"):
        if Path(meta.get(key, meta["target_directory"])).resolve() != target:
            raise SystemExit(f"Unexpected Cargo {key}")

    result = subprocess.run(
        ["cargo", "test", "--frozen", "--lib", "-p", "freefall-windows", "--",
         "--exact", "--test-threads=1", "--nocapture", *TESTS],
        cwd=clients, env=env, text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    print(result.stdout.replace(str(root), "<probe>").replace(str(Path.home()), "<home>"))
    if (result.returncode or "2 passed; 0 failed; 0 ignored" not in result.stdout
            or not all(test in result.stdout for test in TESTS)):
        raise SystemExit("Both Win32 probes must run and pass")


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Requires native Windows")
    base = Path(os.environ["TEMP"]).resolve(strict=True)
    if base.is_relative_to(REPO):
        raise SystemExit("Set TEMP to a directory outside the checkout")
    with tempfile.TemporaryDirectory(prefix="skyuse-edit-", dir=base) as tmp:
        root = Path(tmp).resolve()
        stage(root)
        check(root)


if __name__ == "__main__":
    main()
