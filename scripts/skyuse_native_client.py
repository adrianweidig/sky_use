"""Build the pinned desktop client and run it against a private Freefall brain.

The caller supplies the managed Python interpreter. Rust handles target binding,
OS permissions, sharing consent, stop monitors, action checks and input. This
launcher never converts a SkyUse permission into '--yes' or enables Drive.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

BRAIN_OPTIONS = ("provider", "decider", "config", "pointer", "runs_dir")


def _loopback(value: str) -> str:
    match = re.fullmatch(r"ws://(localhost|[0-9.]+|\[[0-9a-fA-F:]+\]):([0-9]{1,5})/v1/session", value)
    if match and 1 <= int(match[2]) <= 65535:
        host = match[1]
        try:
            if host == "localhost" or ipaddress.ip_address(host.strip("[]")).is_loopback:
                return value
        except ValueError:
            pass
    raise argparse.ArgumentTypeError("expected ws://127.0.0.1:PORT/v1/session on this machine")


def _args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="skyuse native", allow_abbrev=False,
        description="Terminal client for Windows or Linux. Omit --text and --stay for a no-frame connection check.",
        epilog="The first build needs Rust and Cargo. Drive requires the app's consent UI. "
               "Esc twice stops Windows or X11. On Linux you can also run 'skyuse native stop'.",
    )
    p.add_argument("command", nargs="?", choices=("build", "stop"), help="omit for a session")
    p.add_argument("--offline", action="store_true", help="build using only the local Cargo cache")
    p.add_argument("--pipewire", action="store_true", help="enable Linux Wayland support (requires PipeWire and Clang)")
    p.add_argument("--brain", type=_loopback, help="attach to an existing local Freefall server using its model settings")
    p.add_argument("--expect-provider", metavar="SPEC",
                   help="require an exact planner spec from --brain before sending the request or any frame")
    p.add_argument("--text", help="task for the brain")
    p.add_argument("--stay", type=int, metavar="SECONDS",
                   help="share a private app with an explicit local --brain for external control after consent")
    p.add_argument("--show-data", action="store_true", help="include extracted text in the data.result JSON line")
    p.add_argument("--tts", choices=("off", "system"),
                   help="read say replies aloud with a local system voice (default off, no microphone)")
    p.add_argument("--private", metavar="APP", help="share only this application")
    p.add_argument("--local-ocr", action="store_true",
                   help="Windows only, read visible text locally when one private window has no accessible controls")
    p.add_argument("--ocr-press", metavar="LABEL",
                   help="allow one exact OCR label in Background after a fresh check, requires --local-ocr")
    p.add_argument("--window-title", metavar="TITLE",
                   help="Linux only, share one exactly named private window's accessible text without pixels")
    p.add_argument("--mode", choices=("dry-run", "guide", "background"))
    p.add_argument("--seconds", type=int, help="task timeout in seconds (default 30)")
    p.add_argument("--max-width", type=int, help="Linux capture width in pixels (320 to 7680)")
    p.add_argument("--yes", action="store_true", help="accept the named data recipients without the terminal prompt")
    p.add_argument("--show-password-managers", action="store_true", help="disable the client's password manager mask")
    p.add_argument("--fake", action="store_true", help="fixture devices and a scripted private brain unless --brain is set")
    group = p.add_argument_group("private brain overrides", "Otherwise uses your Freefall config and environment.")
    group.add_argument("--marks", action="store_true", help="number visible controls in private frames sent to the model")
    for name in BRAIN_OPTIONS:
        group.add_argument("--" + name.replace("_", "-"))
    a = p.parse_args(argv)
    linux = sys.platform == "linux"
    if sys.platform != "win32" and not linux:
        p.error("the Rust desktop clients support Windows and Linux")
    if not linux and (a.pipewire or a.max_width is not None or a.command == "stop"):
        p.error("stop, --pipewire and --max-width require Linux")
    if a.max_width is not None and not 320 <= a.max_width <= 7680:
        p.error("--max-width must be between 320 and 7680")
    if a.seconds is not None and not 0 <= a.seconds < 2**64:
        p.error("--seconds must be a nonnegative integer in range")
    if a.seconds == 0 and a.text:
        p.error("--seconds must be positive with --text")
    if a.private and len(a.private) > 256:
        p.error("--private accepts at most 256 characters")
    if a.window_title is not None:
        if not (linux and a.private and (a.text or a.stay)):
            p.error("--window-title requires Linux, --private APP and --text or --stay")
        if a.fake or a.marks or a.mode == "guide" or a.max_width or a.show_password_managers:
            p.error("--window-title is controls-only. No Guide, fake or image options.")
        if len(a.window_title) > 512 or not a.window_title.isprintable():
            p.error("--window-title must fit 512 printable characters")
    if a.stay is not None:
        if not (0 < a.stay < 2**64 and a.private and a.brain):
            p.error("--stay needs positive seconds, --private APP and --brain URL")
        if a.text is not None or a.seconds is not None or a.show_password_managers:
            p.error("--stay excludes --text, --seconds and --show-password-managers")
    if a.fake and a.tts == "system":
        p.error("--fake never opens an audio device. Use --tts off.")
    if a.mode == "background" and not a.private:
        p.error("background mode requires --private APP")
    for name in ("text", "private", "window_title", *BRAIN_OPTIONS):
        value = getattr(a, name)
        if value is not None and (not value.strip() or (linux and value == "--max-width")):
            p.error(f"invalid value for --{name.replace('_', '-')}")
    if a.expect_provider is not None:
        if not a.brain:
            p.error("--expect-provider requires --brain. Use --provider SPEC to select a private server's planner.")
        if (len(a.expect_provider) > 256 or "//" in a.expect_provider
                or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*(?::[a-zA-Z0-9][a-zA-Z0-9_.:+/-]*)?", a.expect_provider)):
            p.error("--expect-provider needs a provider spec such as ollama:example:7b")
    if a.command and (a.brain or a.marks or _client_args(a) or any(getattr(a, name) for name in BRAIN_OPTIONS)):
        p.error("build and stop cannot be combined with session options")
    if a.brain and a.provider:
        p.error("--brain connects to an existing server. Set --provider SPEC when starting that server, "
                "then use --expect-provider SPEC to check it here.")
    if (a.brain or a.fake) and (a.marks or any(getattr(a, name) for name in BRAIN_OPTIONS)):
        p.error("private brain overrides require a local session without --brain and --fake")
    if a.marks and not a.private:
        p.error("--marks requires an accessibility target. Add --private APP.")
    if a.ocr_press is not None and not a.local_ocr:
        p.error("--ocr-press requires --local-ocr")
    if a.local_ocr:
        if (linux or not a.private or not a.text or a.fake or a.brain or a.show_password_managers
                or a.runs_dir or a.yes or a.command):
            p.error("--local-ocr needs Windows, --private APP, --text and a private local session "
                    "with sharing consent and password masking")
        if (a.ocr_press is not None) != (a.mode == "background"):
            p.error("OCR Background needs --ocr-press LABEL. Omit both for a dry run.")
        if a.ocr_press is not None and (not 1 <= len(a.ocr_press) <= 96 or not a.ocr_press.isprintable()
                                        or a.ocr_press != a.ocr_press.strip()):
            p.error("--ocr-press requires 1 to 96 printable characters without outer spaces")
    return a


def _client_args(a: argparse.Namespace) -> list[str]:
    args = []
    for key in ("expect_provider", "text", "private", "window_title", "mode", "seconds", "stay", "max_width", "tts", "ocr_press"):
        value = getattr(a, key)
        if value is not None:
            args.extend(["--" + key.replace("_", "-"), str(value)])
    for key in ("fake", "yes", "show_password_managers", "show_data", "local_ocr"):
        if getattr(a, key):
            args.append("--" + key.replace("_", "-"))
    return args


def _revision(workspace: Path) -> str:
    """Invalidate a build on source, dependency or host changes."""
    digest = hashlib.sha256(platform.machine().encode())
    for name in ("Cargo.toml", "Cargo.lock"):
        digest.update((workspace / name).read_bytes())
    for item in sorted(workspace.rglob("*")):
        if item.name != "Cargo.toml" and item.suffix not in (".rs", ".jpg", ".json"):
            continue
        key = item.relative_to(workspace)
        if "target" in key.parts or "tests" in key.parts:
            continue
        # The managed runtime excludes JSON fixtures used only by integration
        # tests. A release built from the full checkout must have the same ID.
        if item.suffix == ".json" and "fixtures" in key.parts:
            continue
        digest.update(key.as_posix().encode())
        digest.update(hashlib.sha256(item.read_bytes()).digest())
    return digest.hexdigest()


def _binary(home: Path, source: Path, a: argparse.Namespace, *, installed_only: bool = False) -> Path:
    workspace = source / "clients"
    windows = sys.platform == "win32"
    package = "freefall-windows" if windows else "freefall-linux"
    suffix = ".exe" if windows else ""
    target = home / "companion" / "native"
    if target.resolve() != home.resolve() / "companion" / "native":
        raise RuntimeError("native client directory is a link")
    if not installed_only:
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
    exe = target / (package + suffix)
    manifest = target / f"{package}.sha256"
    if exe.is_symlink() or manifest.is_symlink():
        raise RuntimeError("refusing linked native client files")
    revision = _revision(workspace)
    wayland = (not windows and bool(os.environ.get("WAYLAND_DISPLAY")) and not a.fake
               and not a.window_title and bool(a.text or a.stay))
    pipewire = a.pipewire or wayland
    if manifest.is_file() and exe.is_file():
        record = manifest.read_text("ascii").split()
        if len(record) == 3 and record[0] == revision and record[1] in ("plain", "pipewire"):
            with exe.open("rb") as stream:
                intact = hashlib.file_digest(stream, "sha256").hexdigest() == record[2]
            if not intact and a.command != "build":
                raise RuntimeError("native client checksum changed, run 'skyuse native build' to rebuild it")
            if intact and (not pipewire or record[1] == "pipewire"):
                return exe
    if installed_only:
        raise RuntimeError("Run 'skyuse native build' first to prepare the current client.")
    if a.command == "stop":
        raise RuntimeError("native client unavailable, use SIGUSR1 with the Linux client PID shown at startup")
    cargo = shutil.which("cargo")
    if not cargo:
        raise RuntimeError("Rust with Cargo is required for the first native build (https://rustup.rs/)")
    print(f"Building {package} from the bundled Cargo.lock.", file=sys.stderr, flush=True)
    # A short, fresh target directory avoids MSVC's path limit and leaves no build cache in the repo.
    with tempfile.TemporaryDirectory(prefix="sky-rs-") as tmp:
        cmd = [cargo, "build", "--release", "--locked", "--target-dir", tmp,
               "--package", package, "--bin", package]
        if a.offline:
            cmd.append("--offline")
        if pipewire:
            cmd.extend(["--features", "pipewire"])
        subprocess.run(cmd, cwd=workspace, check=True)
        built = Path(tmp) / "release" / (package + suffix)
        staging = target / (package + "." + secrets.token_hex(8))
        stamp = staging.with_name(staging.name + ".sha256")
        try:
            with built.open("rb") as input_file, staging.open("xb") as output:
                shutil.copyfileobj(input_file, output)
            try:
                staging.chmod(0o700)
            except PermissionError as exc:
                if windows:
                    raise
                raise RuntimeError(
                    "Cannot set private executable permissions. Install SkyUse on a native Linux "
                    "filesystem such as ~/.local/share. Windows bind mounts can deny chmod."
                ) from exc
            with staging.open("rb") as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            with stamp.open("x", encoding="ascii") as output:
                output.write(f"{revision} {'pipewire' if pipewire else 'plain'} {checksum}\n")
            staging.replace(exe)
            stamp.replace(manifest)
        finally:
            staging.unlink(missing_ok=True)
            stamp.unlink(missing_ok=True)
    return exe


def _configuration(a: argparse.Namespace, data: str):
    from freefall.cli import serve_notes
    from freefall.config import Config, load_config
    from freefall.redact import redact
    from freefall.safety.egress import keep_unnamed_local

    if a.fake:
        # Never consult real model settings, task history or an app's notes during the smoke test.
        return Config(provider="fake:demo", decider="fake", stt="off", data_dir=data)
    overrides = {name: getattr(a, name) for name in BRAIN_OPTIONS if name != "config"}
    if a.marks:
        overrides["marks"] = True
    cfg = load_config(a.config, overrides)
    if a.local_ocr:
        from freefall.safety.egress import is_local

        if (not is_local("provider", cfg.provider, cfg) or not is_local("decider", cfg.decider, cfg)
                or cfg.fallback or cfg.mcp_servers or cfg.browser_lane or not cfg.confirmations
                or cfg.pointer.strip().lower() not in ("", "off", "none")):
            raise ValueError("--local-ocr requires a local planner and decider with confirmations enabled, "
                             "without fallbacks, external tools, a browser lane or a pointer service")
        # This one-shot text task has neither audio nor a saved activity log.
        cfg.stt, cfg.grounder = "off", ""
        cfg.app_notes = cfg.log_sessions = False
        cfg.data_dir = cfg.runs_dir = data
    if a.runs_dir:
        cfg.log_sessions = True
    cfg.kept_local += keep_unnamed_local(cfg, "the native client uses only named hosted services")
    for note in serve_notes(cfg):
        print(f"note: {redact(note)}", file=sys.stderr, flush=True)
    return cfg


def _client_env(cfg, url: str) -> dict[str, str]:
    # The brain reports sanitized session endpoints. The client never
    # needs raw model addresses, API keys or an inherited launch proof.
    credentials = {k.upper() for names in cfg.key_envs.values() for k in names}
    credentials.update(("ECLIPSE_DECISION_API_KEY", "FREEFALL_OWNER_TOKEN", "FREEFALL_OWNER_PIPE", "FREEFALL_OWNER_BRAIN"))
    env = {k: v for k, v in os.environ.items() if k.upper() not in credentials
           and not (k.upper().startswith("FREEFALL_") and k.upper().endswith("_BASE_URL"))}
    env["FREEFALL_OWNER_BRAIN"] = url
    return env


@contextmanager
def _owner_pipe(token: str):
    """One anonymous pipe and no stdin redirection. The user's terminal remains interactive."""
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid private launch proof.")
    reader, writer = os.pipe()
    try:
        try:
            if os.write(writer, token.encode("ascii") + b"\n") != 65:
                raise OSError("Private launch pipe unavailable.")
        finally:
            os.close(writer)
        if os.name == "nt":
            import msvcrt

            handle = msvcrt.get_osfhandle(reader)
            info = subprocess.STARTUPINFO()
            info.lpAttributeList = {"handle_list": [handle]}
            os.set_handle_inheritable(handle, True)
            yield str(handle), {"close_fds": True, "startupinfo": info}
        else:
            if reader < 3:
                raise OSError("Private launch pipe unavailable.")
            yield str(reader), {"pass_fds": (reader,)}
    finally:
        os.close(reader)


async def _private_session(exe: Path, a: argparse.Namespace) -> int:
    import asyncio

    from freefall.server import Hub, listen, ws_logger
    from freefall.typed_text import scrub_console

    scrub_console()
    with tempfile.TemporaryDirectory(prefix="sky-fixture-") as scratch:
        cfg = _configuration(a, scratch)
        token = secrets.token_hex(32)
        hub = Hub(cfg, owner_token=token)
        # Bind once, let the OS choose the port and let both peers prove ownership
        # before any task or frame. No shared control socket for one-shot sessions.
        async with listen(hub.websocket, "127.0.0.1", 0, max_size=8 << 20,
                          origins=[None], logger=ws_logger()) as server:
            url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1/session"
            env = _client_env(cfg, url)
            with _owner_pipe(token) as (descriptor, options):
                env["FREEFALL_OWNER_PIPE"] = descriptor
                child = await asyncio.create_subprocess_exec(str(exe), "--brain", url, *_client_args(a), env=env, **options)
            try:
                return await child.wait()
            finally:
                if child.returncode is None:
                    # Let Rust release held input on disconnect before terminating a stuck client.
                    server.close()
                    try:
                        await asyncio.wait_for(child.wait(), timeout=3)
                    except TimeoutError:
                        try:
                            child.terminate()
                        except ProcessLookupError:
                            pass
                        await child.wait()


def run(argv: list[str], *, python: Path, home: Path, source: Path) -> int:
    """Run after the native subcommand. Never silently attach to a listening brain."""
    try:
        a = _args(argv)
        exe = _binary(home.absolute(), source.absolute(), a)
        if a.command == "build":
            print(exe)
            return 0
        if a.command == "stop":
            return subprocess.call([str(exe), "stop"])
        # A Windows MSI client can start its own adjacent Python when an
        # endpoint disappears. SkyUse manages its own connection exclusively.
        if sys.platform == "win32" and not a.fake and (exe.parent.parent / "brain/python/python.exe").is_file():
            raise RuntimeError("Unexpected bundled Windows brain. Use a separate SkyUse installation.")
        if sys.platform == "linux" and (a.text or a.stay) and not a.fake:
            print("SkyUse: run 'skyuse native stop' in another terminal to request a stop.",
                  file=sys.stderr, flush=True)
        if a.brain:
            return subprocess.call([str(exe), "--brain", a.brain, *_client_args(a)])
        return subprocess.call([str(python), "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
                                str(exe), *argv])
    except SystemExit as exc:
        return int(exc.code or 0)
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"skyuse native: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    import asyncio

    from freefall.config import ConfigError
    from freefall.redact import redact

    try:
        raise SystemExit(asyncio.run(_private_session(Path(sys.argv[1]), _args(sys.argv[2:]))))
    except (ConfigError, OSError, ValueError) as exc:
        print(f"skyuse native: {redact(str(exc))}", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
