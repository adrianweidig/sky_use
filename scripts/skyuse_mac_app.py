"""Build the macOS companion against SkyUse's isolated Freefall environment.

The original Swift sources are staged privately. The companion gets its own
bundle ID and Keychain service, and an absolute interpreter path in its signed
Info.plist. A build never changes the user's stand-alone brain.json or signing
keychain and never starts a capture session.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile


APP_ID = "io.github.skyuse.freefall"
NAME = "SkyUse"
APP = NAME + ".app"
LEGACY_APP = "Freefall.app"
PIPELINE = Path(__file__).resolve().parent / "skydive_pipeline"
CLIENT = "freefall-client"
FIXTURE = "FixtureApp.app"
PRODUCTS = (APP, FIXTURE, CLIENT)
MARKER = ".skyuse-build.json"
INPUTS = (
    "app/Package.swift",
    "app/scripts/bundle.sh",
    "app/Resources/Freefall-Info.plist",
    "app/Resources/Freefall.entitlements",
    "app/Resources/FixtureApp-Info.plist",
    "app/Resources/FixtureApp.entitlements",
    "app/Resources/AppIcon.icns",
    "src/freefall/model_picks.json",
)


def mac_supported() -> bool:
    if sys.platform != "darwin":
        return False
    major = platform.mac_ver()[0].split(".")[0]
    return major.isdigit() and int(major) >= 14


def source_files(root: Path) -> list[Path]:
    files = [root / name for name in INPUTS]
    # SwiftPM also resolves the declared test targets when building products.
    for name in ("Sources", "Tests"):
        paths = sorted((root / "app" / name).rglob("*.swift"))
        if not paths:
            raise RuntimeError(f"Missing Swift {name}. Reinstall the SkyUse companion sources.")
        files.extend(paths)
    for parent in {path.parent for path in files}:
        if parent.resolve() != parent:
            raise RuntimeError(f"Redirected build directory: {parent.relative_to(root)}")
    for path in files:
        if not path.is_file() or path.is_symlink():
            raise RuntimeError(f"Missing or redirected build input: {path.relative_to(root)}")
    return files


def fingerprint(root: Path, python: Path, files: list[Path]) -> str:
    digest = hashlib.sha256(Path(__file__).read_bytes())
    digest.update(os.fsencode(python))
    for file in (PIPELINE / "__init__.py", PIPELINE / "studio_launcher.py"):
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    for file in files:
        digest.update(b"\0" + file.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise RuntimeError(f"Unexpected Freefall source in {path.name}. Check the pinned version.")
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def product_version() -> str:
    from skydive_pipeline import __version__

    if not re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,2}\.[0-9]{1,2}", __version__):
        raise RuntimeError("The SkyUse app needs a numeric release version.")
    return __version__


def stage_identity(folder: Path) -> None:
    """Brand the signed product without renaming Swift targets, IPC or upstream source files."""
    from skydive_pipeline.studio_launcher import icon_image

    app = folder / "app"
    icon_image(1024).save(app / "Resources/AppIcon.icns", format="ICNS")
    bundle = app / "scripts/bundle.sh"
    replace_once(bundle, 'make_app "Freefall" FreefallApp', 'make_app "SkyUse" FreefallApp')
    replace_once(bundle, 'if [ "$name" = Freefall ]; then', 'if [ "$name" = SkyUse ]; then')
    replace_once(bundle, '$OUT/Freefall.app/Contents/Info.plist', '$OUT/SkyUse.app/Contents/Info.plist')
    replace_once(bundle, 'done: $OUT/Freefall.app ', 'done: $OUT/SkyUse.app ')

    # Change user-facing strings only. Keep the native protocol identifier,
    # Swift imports and qualified names, app data locations, NSError domains,
    # source attributions and upstream release metadata intact.
    swift = app / "Sources"
    literal = re.compile(r'"(?:\\.|[^"\\\n])*"')
    brand = re.compile(r"(?<![A-Za-z0-9_/.])Freefall(?![A-Za-z0-9_/]|\.[A-Za-z])")
    for module in ("FreefallCore", "FreefallClient", "FreefallApp"):
        for path in (swift / module).rglob("*.swift"):
            if path.name in {"Protocol.swift", "UpdateCheck.swift", "UpdateInstall.swift", "UpdateController.swift"}:
                continue
            lines = path.read_text("utf-8").splitlines(keepends=True)
            for i, line in enumerate(lines):
                if line.lstrip().startswith("//") or "domain:" in line or ".domain ==" in line:
                    continue
                lines[i] = literal.sub(lambda m: brand.sub(NAME, m[0]), line)
            path.write_text("".join(lines), encoding="utf-8", newline="\n")

    settings = swift / "FreefallApp/SettingsView.swift"
    replace_once(settings, r"Version \(Freefall.version). Open source, model-agnostic.",
                 f"Version {product_version()} · Includes Freefall (MIT)")
    for file, text in (
        ("SpeechModel.swift", "On-device speech is not part of this brain. Freefall.dmg includes it; "
         "for a source install with Python 3.12 or 3.13, run in the SkyUse folder: make app"),
        ("SpeechModel.swift", "On-device speech needs Python 3.12 or 3.13. Install Python 3.13, "
         "delete the .venv folder in the SkyUse folder, then run: make app"),
        ("OnboardingVoiceStep.swift", "On-device speech is not part of this brain. "
         "Freefall.dmg includes it. You can still use the cloud."),
    ):
        replace_once(swift / "FreefallApp" / file, text,
                     "Use Python 3.12 or 3.13 and run skyuse companion install --local-stt, then skyuse app build.")
    launch = swift / "FreefallCore/BrainLaunch.swift"
    for original in ("SkyUse could not find its brain. In the SkyUse folder, run: make app",
                     "SkyUse's built-in brain is damaged. Download SkyUse again and replace the app.",
                     "The brain's Python setup is incomplete. In the SkyUse folder, run: make app",
                     "The brain needs Python 3.11 or newer. Run: make app"):
        replace_once(launch, original, "Run skyuse companion install with Python 3.11+ and then skyuse app build.")


def stage(root: Path, python: Path, files: list[Path], folder: Path) -> None:
    for source in files:
        target = folder / source.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == ".icns":
            shutil.copyfile(source, target)
        else:
            target.write_text(source.read_text("utf-8"), encoding="utf-8", newline="\n")

    plist = folder / "app/Resources/Freefall-Info.plist"
    info = plistlib.loads(plist.read_bytes())
    version = product_version()
    info.update(CFBundleIdentifier=APP_ID, CFBundleDisplayName=NAME, CFBundleName=NAME, CFBundleExecutable=NAME,
                CFBundleShortVersionString=version, CFBundleVersion=version, SkyUsePython=str(python))
    for key in info:
        if key.endswith("UsageDescription"):
            info[key] = info[key].replace("Freefall", NAME)
    plist.write_bytes(plistlib.dumps(info))

    swift = folder / "app/Sources"
    # This branch runs before any external install, uv or .venv lookup. Paths
    # are read from the signed bundle as data, never interpolated into Swift.
    anchor = "        let bundled = bundledPython(bundlePath: bundlePath)"
    replace_once(swift / "FreefallCore/BrainLaunch.swift", anchor, """
        if let skyPython = Bundle.main.object(forInfoDictionaryKey: "SkyUsePython") as? String {
            guard exists(skyPython) else { throw LaunchError.notInstalled }
            return Command(executable: skyPython, arguments: bundledFlags + cli)
        }
""" + anchor)
    replace_once(swift / "FreefallClient/KeychainWrite.swift", '?? "ai.freefall.app"', f'?? "{APP_ID}"')
    # Only the exact built-in decider spelling is local. Keep every unknown
    # vendor or future SkyUse transport visible in the recipient disclosure.
    disclosure = "        if offlineSpecs.contains(vendor) { return nil }"
    replace_once(swift / "FreefallCore/Disclosure.swift", disclosure,
                 '        if raw.lowercased() == "skyuse" { return nil }\n' + disclosure)
    replace_once(swift / "FreefallClient/BrainProcess.swift", '("Freefall/brain.json")',
                 '("SkyUse/Freefall/brain.json")')
    replace_once(swift / "FreefallClient/BrainProcess.swift", '("Logs/Freefall")', '("Logs/SkyUse/Freefall")')
    replace_once(swift / "FreefallCore/BrainLaunch.swift", "Logs/Freefall/brain.log", "Logs/SkyUse/Freefall/brain.log")
    replace_once(swift / "FreefallCore/InputReadiness.swift", "Application Support/Freefall/readiness.json",
                 "Application Support/SkyUse/Freefall/readiness.json")
    for filename in ("FreefallApp/AppState.swift", "FreefallApp/UpdateController.swift"):
        replace_once(swift / filename, '.appendingPathComponent("Freefall")',
                     '.appendingPathComponent("SkyUse/Freefall")')
    stage_identity(folder)


def compile_bundle(folder: Path) -> Path:
    # Do not inherit FREEFALL_SIGN_ID, FREEFALL_LOCAL_SIGN or provider secrets.
    env = {key: os.environ[key] for key in ("HOME", "USER", "TMPDIR", "LANG", "DEVELOPER_DIR") if key in os.environ}
    env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin", FREEFALL_SIGNING="adhoc", FREEFALL_CONFIG="release")
    subprocess.run(["/bin/sh", "app/scripts/bundle.sh"], cwd=folder, env=env, check=True)
    return folder / "app/build"


def check_runtime(root: Path, python: Path) -> None:
    if not python.is_file():
        raise RuntimeError("The SkyUse Freefall runtime is missing. Install the companion first.")
    # Resolving the interpreter symlink here would select the system Python.
    cmd = (
        "import pathlib, sys, freefall; "
        "expected = pathlib.Path(sys.argv[1]).resolve(); "
        "sys.exit(0 if sys.prefix != sys.base_prefix and pathlib.Path(freefall.__file__).resolve() == expected else 1)"
    )
    if subprocess.run([str(python), "-I", "-B", "-c", cmd, str(root / "src/freefall/__init__.py")],
                      timeout=20).returncode:
        raise RuntimeError("The selected Python environment does not load SkyUse's Freefall snapshot.")


def installed(folder: Path) -> dict:
    if folder.is_symlink():
        raise RuntimeError("Refusing a redirected macOS installation.")
    if not folder.exists():
        return {}
    marker = folder / MARKER
    if not folder.is_dir() or not marker.is_file() or marker.is_symlink():
        raise RuntimeError("The existing folder is not a SkyUse macOS installation.")
    data = json.loads(marker.read_text("utf-8"))
    if not isinstance(data, dict) or data.get("bundle") != APP_ID:
        raise RuntimeError("Unrecognized macOS build record.")
    return data


def verify(folder: Path, python: Path) -> None:
    for product in (APP, FIXTURE):
        executable = folder / product / "Contents/MacOS" / Path(product).stem
        if not executable.is_file() or executable.is_symlink():
            raise RuntimeError(f"{product} is incomplete. Run skyuse app build.")
    for name in PRODUCTS:
        path = folder / name
        if path.is_symlink() or not path.exists():
            raise RuntimeError("Missing or redirected companion. Run skyuse app build.")
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(path)], check=True)
    info = plistlib.loads((folder / APP / "Contents/Info.plist").read_bytes())
    if (info.get("CFBundleIdentifier") != APP_ID or info.get("SkyUsePython") != str(python)
            or info.get("CFBundleShortVersionString") != product_version()
            or any(info.get(k) != NAME for k in ("CFBundleName", "CFBundleDisplayName", "CFBundleExecutable"))):
        raise RuntimeError("The app was built for a different runtime. Run skyuse app build.")


def build(root: Path, python: Path, current: Path, files: list[Path], signature: str) -> None:
    existing = installed(current)
    allowed = {*PRODUCTS, MARKER}
    old = current / LEGACY_APP
    if existing and old.is_dir() and not old.is_symlink() and not (current / APP).exists():
        # A previous SkyUse build used the upstream filename. Never replace
        # a separately installed copy accompanied by an unrelated marker.
        plist = old / "Contents/Info.plist"
        if plist.is_file() and plist.resolve() == plist:
            info = plistlib.loads(plist.read_bytes())
            if isinstance(info, dict) and info.get("CFBundleIdentifier") == APP_ID and info.get("SkyUsePython"):
                allowed = {LEGACY_APP, FIXTURE, CLIENT, MARKER}
    if existing and any(p.name not in allowed or p.is_symlink() for p in current.iterdir()):
        raise RuntimeError("The app folder has unrecognized files. Preserve them before rebuilding.")
    previous = current.with_name("previous")
    if previous.exists() or previous.is_symlink():
        raise RuntimeError("A previous build needs recovery. Check the mac-app folder before rebuilding.")
    current.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="stage-", dir=current.parent) as tmp:
        folder = Path(tmp)
        stage(root, python, files, folder)
        result = compile_bundle(folder)
        verify(result, python)
        publish = folder / "ready"
        publish.mkdir(mode=0o700)
        for name in PRODUCTS:
            (result / name).rename(publish / name)
        (publish / MARKER).write_text(json.dumps({"bundle": APP_ID, "source": signature}), encoding="utf-8")
        if existing:
            current.rename(previous)
        try:
            publish.rename(current)
        except OSError:
            if existing and previous.exists():
                previous.rename(current)
            raise
        if existing:
            previous.rename(folder / "old")


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skyuse app", description=__doc__,
                                     epilog="build reuses an unchanged signed app. Pass build --rebuild to replace it.")
    parser.add_argument("--root", type=Path, required=True, help=argparse.SUPPRESS)
    parser.add_argument("--python", type=Path, required=True, help=argparse.SUPPRESS)
    parser.add_argument("--home", type=Path, required=True, help=argparse.SUPPRESS)
    parser.add_argument("action", choices=("status", "build", "open", "client", "bench"))
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    opts = parser.parse_args(args)
    rest = opts.arguments
    if rest[:1] == ["--"]:
        rest = rest[1:]
    rebuild = opts.action == "build" and rest == ["--rebuild"]
    if opts.action == "build" and rest and not rebuild:
        parser.error("build accepts only --rebuild.")
    if opts.action not in ("client", "bench", "build") and rest:
        parser.error("Only client and bench take additional arguments.")
    root, python = opts.root.resolve(), opts.python.absolute()
    current = opts.home.resolve() / "mac-app/current"
    try:
        if current.parent.is_symlink():
            raise RuntimeError("Refusing a redirected macOS build directory.")
        files = source_files(root)
        signature = fingerprint(root, python, files)
        info = installed(current)
        fresh = info.get("source") == signature and all((current / name).exists() for name in PRODUCTS)
        if opts.action == "status":
            print(json.dumps({"macos_14_or_later": mac_supported(), "architecture": platform.machine(),
                              "runtime_present": python.is_file(), "built_for_current_sources": fresh,
                              "bundle": str(current / APP), "signing": "adhoc"}))
            return 0
        if not mac_supported():
            raise RuntimeError("The menu bar app and Swift client need macOS 14+ and Swift 6.")
        check_runtime(root, python)
        if opts.action == "build":
            # Re-signing identical source can needlessly invalidate the user's
            # macOS permissions. Check both the source key and signatures.
            if fresh and not rebuild:
                try:
                    verify(current, python)
                except (RuntimeError, ValueError, OSError, subprocess.SubprocessError,
                        plistlib.InvalidFileException) as exc:
                    raise RuntimeError("The cached app failed verification. Run skyuse app build --rebuild.") from exc
                print(f"Using the existing signed app at {current / APP}")
                return 0
            build(root, python, current, files, signature)
            print(f"Built {current / APP}. Run skyuse app open. macOS may ask for permissions after a rebuild.")
            return 0
        if not fresh:
            raise RuntimeError("Run skyuse app build before starting the companion.")
        verify(current, python)
        if opts.action == "open":
            return subprocess.call(["/usr/bin/open", str(current / APP)])
        if opts.action == "bench":
            # Keep the built executables authoritative. The unchanged CLI accepts
            # user-selected paths for standalone benchmarks.
            return subprocess.call([str(python), "-I", "-B", "-m", "freefall", "bench", "live", *rest,
                                    "--freefall", str(current / CLIENT), "--fixture", str(current / FIXTURE)])
        return subprocess.call([str(current / CLIENT), *rest])
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, plistlib.InvalidFileException) as exc:
        print(f"SkyUse app: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
