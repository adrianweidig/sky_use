"""SkyUse's optional, pinned Freefall runtime. Discovery never starts a model or capture."""
from __future__ import annotations

import argparse
import hashlib
import json
import locale
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
import tomllib

FLAGS = ["-I", "-B", "-X", "utf8"]
PY = Path("Scripts/python.exe" if os.name == "nt" else "bin/python")
FREEFALL = ("run", "serve", "doctor", "local-model", "notes", "references", "routines", "models", "replay", "bench", "speech-model", "update")
ACTIONS = ("status", "capabilities", "benchmark", "freefall", "native", "local-mcp", "background", "app", "companion", "indicator", "pilot", "live", "listen", "dictate", "voice", "windows", "studio", "diagnostics", "shortcut", "launcher", "learn", "lernmodus", "memory", "measure", *FREEFALL)
TOOLS = ("observe", "run_task", "task_status", "tasks", "act", "point", "decide", "stop", "set_mode")
ROOT = Path(__file__).resolve().parents[1]


def manifest(home):
    return home / "companion" / "current.json"


def source_dir(home):
    return home / "vendor" / "freefall"


def files(source):
    """Only distribute the explicitly recorded runtime payload. Never copy a checkout's build or logs."""
    base = source_dir(source)
    index = base / "skyuse-runtime.json"
    if not index.is_file() or not index.resolve().is_relative_to(source.resolve()):
        raise RuntimeError("The bundled Freefall manifest is missing. Use the complete SkyUse distribution.")
    yield index.relative_to(source).as_posix(), index.read_bytes()
    for name, fingerprint in json.loads(index.read_bytes())["files"].items():
        path = base / name
        if not path.resolve().is_relative_to(base.resolve()) or path.relative_to(base).as_posix() != name:
            raise RuntimeError("Invalid path in the Freefall manifest.")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != fingerprint:
            raise RuntimeError(f"Unexpected Freefall file contents: {name}. Extract the package again.")
        yield path.relative_to(source).as_posix(), data


def write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    tmp = Path(f.name)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def options(home):
    src = source_dir(home)
    project = tomllib.loads((src / "pyproject.toml").read_text("utf-8"))["project"]
    return project, hashlib.sha256((src / "skyuse-runtime.json").read_bytes()).hexdigest()


def recorded(home):
    path = manifest(home)
    if not path.is_file():
        return {}
    if path.stat().st_size > 256000 or not path.resolve().is_relative_to(home.resolve()):
        raise RuntimeError("Invalid companion registration.")
    cfg = json.loads(path.read_bytes())
    if not isinstance(cfg, dict) or cfg.get("format") != 1:
        raise RuntimeError("Invalid companion registration. Run companion install again.")
    return cfg


def python_path(home, cfg):
    tag = cfg.get("venv", "")
    if not (isinstance(tag, str) and len(tag) == 16 and all(c in "0123456789abcdef" for c in tag)):
        raise RuntimeError("Invalid companion environment identifier.")
    base = home / "companion" / tag
    if not base.resolve().is_relative_to(home.resolve()):
        raise RuntimeError("Companion environment must be inside SkyUse.")
    return base / PY  # resolving a Unix venv symlink here would lose the virtual environment


def ready(home):
    cfg = recorded(home)
    if not cfg or not cfg.get("enabled"):
        return None
    if cfg.get("snapshot") != options(home)[1] or not python_path(home, cfg).is_file():
        raise RuntimeError("Companion files changed. Run companion install again before using Freefall.")
    return cfg


def speech_dependencies(project, platform):
    # 1.23.2 is still required on Intel Macs, but has no native Windows ARM
    # wheel. Keep the exception scoped to the interpreter's actual platform.
    deps = list(project["optional-dependencies"]["local-stt"])
    if platform == "win-arm64":
        deps = [s.replace("onnxruntime==1.23.2;", "onnxruntime==1.24.4;") for s in deps]
    if platform.startswith("win"):
        deps.append("pyreadline3==3.6.1")
    return deps


def install(home, *, local_stt=False):
    """Resolve the pinned dependencies inside their own venv. Commit the MCP registration last."""
    if sys.version_info < (3, 11):
        raise RuntimeError("Python 3.11 or later is required.")
    if local_stt and sys.version_info[:2] not in ((3, 12), (3, 13)):
        raise RuntimeError("Bundled on-device speech needs Python 3.12 or 3.13.")
    if os.name == "nt" and sys.maxsize < 2**32:
        raise RuntimeError("The Freefall dependency set needs 64-bit Python on Windows. The SkyUse core supports x86.")
    src = source_dir(home)
    project, snapshot = options(home)
    for _ in files(home):
        pass
    deps = [*project["dependencies"], *project["optional-dependencies"]["voice"], "PyYAML>=6.0.2,<7"]
    if sys.platform == "linux":
        deps.append("python-xlib>=0.33,<0.34")
    elif sys.platform == "darwin":
        deps.append("pyobjc-framework-libdispatch==13.1")
    if local_stt:
        deps += speech_dependencies(project, sysconfig.get_platform())
    # macOS Intel may have to build cryptography from source (see docs). Other hosts use wheels.
    identity = [sys.implementation.cache_tag, sysconfig.get_platform(), sys.base_prefix, deps]
    tag = hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:16]
    cfg = dict(format=1, enabled=True, venv=tag, snapshot=snapshot, version=project["version"], local_stt=local_stt)
    exe = python_path(home, cfg)
    runtime = exe.parents[1]
    if not exe.is_file():
        runtime.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        subprocess.run([sys.executable, *FLAGS, "-m", "venv", str(runtime)], check=True)
    site = Path(subprocess.check_output([exe, *FLAGS, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                                        encoding="utf-8").strip())
    if not site.resolve().is_relative_to(runtime.resolve()):
        raise RuntimeError("Unexpected site-packages directory.")
    marker = runtime / "skyuse-ready"
    if not marker.is_file() or marker.read_text("utf-8") != tag:
        wheel = "--prefer-binary" if sys.platform == "darwin" else "--only-binary=:all:"
        subprocess.run([exe, *FLAGS, "-m", "pip", "install", "--no-input", "--disable-pip-version-check",
                        wheel, *deps], check=True)
    paths = [src / "src", home / "scripts"]
    if any(any(c in str(p) for c in "\r\n") for p in paths):
        raise ValueError("Invalid installation directory.")
    write(site / "skyuse_paths.pth", "".join(str(p) + "\n" for p in paths).encode("utf-8" if sys.version_info >= (3, 13) else locale.getencoding()))
    schema = """
import asyncio, json, freefall, yaml, skyuse_decision_bridge
from freefall.mcp import build
async def main():
    tools = await build().list_tools()
    print(json.dumps([t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]))
asyncio.run(main())
"""
    tools = json.loads(subprocess.check_output([exe, *FLAGS, "-c", schema], encoding="utf-8", timeout=50))
    if local_stt:
        subprocess.run([exe, *FLAGS, "-c", "import numpy, onnxruntime, onnx_asr"], check=True, timeout=60)
    if {t["name"] for t in tools} != {"freefall_" + s for s in TOOLS} or len(tools) != len(TOOLS):
        raise RuntimeError("The Freefall MCP schema differs from this integration.")
    cfg["tools"] = tools
    write(marker, tag.encode())
    write(manifest(home), (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode())
    from skydive_pipeline import __version__
    print(f"SkyUse {__version__} + Freefall {cfg['version']} provides {len(tools)} additional MCP tools. Reopen your agent.", flush=True)
    return cfg


def decision_status():
    """Read binding metadata only. Never connect, resolve a token or emit provider details."""
    try:
        from skydive_pipeline import connection
        from skydive_pipeline.config import Settings

        cfg = Settings.load()
        ep = cfg.decision
        if cfg.decision_mode != "model":
            return {"state": "disabled"}
        if ep is None:
            return {"state": cfg.discovery if cfg.discovery != "ready" else "missing"}
        if not connection.local_decider(ep):
            return {"state": "remote"}
        caps = set(connection.capabilities(ep)) & connection.ALLOWED
        if "choice" not in caps:
            return {"state": "invalid"}
        state = "ready" if isinstance(ep, connection.PublishedDecision) else "configured"
        return {"state": state, "capabilities": sorted(caps)}
    except Exception:
        # A malformed local configuration must not leak its contents or break Studio.
        return {"state": "invalid"}


def setup(home, args):
    p = argparse.ArgumentParser(prog="skyuse companion")
    p.add_argument("operation", choices=("install", "status", "disable"), nargs="?", default="status")
    p.add_argument("--local-stt", action="store_true", help="Also install on-device speech libraries on Python 3.12/3.13.")
    p.add_argument("--decision", action="store_true", help="Include local decider metadata in status without a network request.")
    opts = p.parse_args(args)
    if opts.decision and opts.operation != "status":
        p.error("--decision requires status")
    from skydive_pipeline import __version__
    from skyuse_profiles import core_only, voice_interface
    if core_only(home):
        if opts.operation != "status":
            p.error("Install the Studio profile to use the optional companion.")
        info = dict(skyuse_version=__version__, profile="core", freefall_version=None,
                    freefall_revision=None, enabled=False, tools=[], local_stt=False,
                    capture_started=False, model_started=False)
        if opts.decision:
            info["decision"] = decision_status()
        print(json.dumps(info))
        return 0
    if opts.operation == "install":
        previous = recorded(home)
        install(home, local_stt=opts.local_stt or previous.get("local_stt", False))
    elif opts.operation == "disable":
        cfg = recorded(home)
        if cfg:
            cfg["enabled"] = False
            write(manifest(home), json.dumps(cfg).encode())
        print("Freefall tools disabled for new sessions. Saved preferences and data are unchanged.")
    else:
        cfg = ready(home)
        # Older companion clients read "version" as the bundled Freefall version.
        # Studio and new consumers use the two named fields, even when disabled.
        version = options(home)[0]["version"]
        revision = json.loads((source_dir(home) / "skyuse-runtime.json").read_bytes())["revision"]
        interface = "voice-only" if voice_interface(home) else "studio"
        info = dict(skyuse_version=__version__, profile=interface, freefall_version=version,
                    freefall_revision=revision, enabled=bool(cfg), version=version,
                    tools=[t["name"] for t in cfg["tools"]] if cfg else [],
                    local_stt=bool(cfg and cfg.get("local_stt")),
                    capture_started=False, model_started=False)
        if opts.decision:
            info["decision"] = decision_status()
        print(json.dumps(info, indent=2))
    return 0


def _freefall_route(args):
    """Keep the Python subcommands and add the desktop launcher's entry points."""
    if sys.platform not in ("linux", "win32"):
        return "freefall", args
    if not args:
        return "native", []
    first, *rest = args
    if first == "brain":
        # Never let a later --host override the loopback binding.
        for i, arg in enumerate(rest):
            flag, eq, value = arg.partition("=")
            if flag == "--host":
                if not eq and i + 1 < len(rest):
                    value = rest[i + 1]
                if value != "127.0.0.1":
                    raise ValueError("The Freefall brain alias binds only to 127.0.0.1. Omit --host.")
        return "serve", ["--host", "127.0.0.1", *rest]
    if first == "client":
        if any(arg.partition("=")[0] == "--stay" for arg in rest):
            # External control always needs an explicitly named local endpoint.
            return "native", rest
        # Client-only is an explicit request to attach. As in AppRun, the
        # client's last --brain takes precedence over the default endpoint.
        return "native", ["--brain", "ws://127.0.0.1:8765/v1/session", *rest]
    if sys.platform == "linux" and first == "stop":
        return "native", args
    if first.partition("=")[0] in {
        "--brain", "--expect-provider", "--text", "--private", "--mode", "--seconds", "--max-width", "--marks",
        "--fake", "--yes", "--show-password-managers", "--offline", "--pipewire", "--tts", "--show-data", "--stay",
        "--window-title",
    }:
        return "native", args
    return "freefall", args


def command(home, action, args):
    """CLI passthrough with a stable location for native products and the brain."""
    from skyuse_profiles import CORE_ACTIONS, core_only
    core = core_only(home)
    if action in ("--version", "--help", "-h"):
        from skydive_pipeline import __version__
        print(f"SkyUse {__version__}")
        if action != "--version" and core:
            print("SkyUse Core: " + ", ".join(sorted(CORE_ACTIONS)))
        elif action != "--version":
            print("Commands: status, capabilities, benchmark, studio, diagnostics, shortcut, launcher, indicator, update, learn, memory, windows, model, check, measure, mcp, config, companion, pilot, live, listen, dictate, voice, local-model, references, routines, native, local-mcp, background, app, freefall.")
            print("Use 'skyuse freefall --help' for the original CLI or 'skyuse learn --help' for the app index.")
        return 0
    if core and action not in CORE_ACTIONS:
        raise ValueError("This command needs SkyUse Studio. Install the Studio or Voice profile to add it.")
    if action == "diagnostics":
        from skydive_pipeline.live_diagnostics import report
        parser = argparse.ArgumentParser(prog="skyuse diagnostics", allow_abbrev=False,
                                         description="Read local Studio Live timings and error codes.")
        parser.parse_args(args)
        print(report() or "No Live diagnostics saved.")
        return 0
    if action == "benchmark":
        if "--npu" in args:
            from skydive_pipeline.npu import cli
            options = list(args)
            options.remove("--npu")
            return cli(options)
        if "--graphics" in args:
            from skydive_pipeline.graphics import cli
            options = list(args)
            options.remove("--graphics")
            return cli(options)
        if "--decision" in args:
            from skydive_pipeline.decision_benchmark import cli
            options = list(args)
            options.remove("--decision")
            return cli(options)
        from skydive_pipeline.self_benchmark import cli
        return cli(home, args)
    if action == "config":
        from skydive_pipeline.mcp_profiles import cli, launcher
        return cli(launcher(home / 'pipeline-venv' / PY, home / 'scripts' / 'skytools.py'), args)
    if action in ("status", "capabilities"):
        parser = argparse.ArgumentParser(prog=f"skyuse {action}", allow_abbrev=False)
        parser.add_argument("--json", action="store_true", help="Output JSON (default).")
        parser.parse_args(args)
        import skytools
        if action == "capabilities":
            result = {"name": "SkyUse", "version": skytools.VERSION, "tools": skytools.TOOLS}
        else:
            result = skytools.invoke("skyuse_status", {})
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    if action in ("model", "check", "mcp"):
        python = home / "pipeline-venv" / PY
        if action == "mcp":
            return subprocess.call([python, *FLAGS, home / "scripts" / "skytools.py", *args])
        return subprocess.call([python, *FLAGS, home / "scripts" / "setup_model.py", action, *args])
    if action == "update":
        from skyuse_managed_update import cli
        return cli(args)
    if action == "indicator":
        from skyuse_indicator import cli
        return cli(args)
    if action == "companion":
        return setup(home, args)
    if action == "shortcut":
        from skydive_pipeline import studio_launcher
        return studio_launcher.cli(home, args)
    if action == "launcher":
        from skydive_pipeline import studio_installation
        return studio_installation.cli(home, args)
    if action in ("learn", "lernmodus"):
        from skydive_pipeline import learning
        return learning.cli(args)
    if action == "memory":
        from skydive_pipeline import memory_store
        return memory_store.cli(args)
    if action == "measure":
        cfg = ready(home) if "choices" in args else None
        python = python_path(home, cfg) if cfg else home / "pipeline-venv" / PY
        return subprocess.call([python, *FLAGS, home / "scripts" / "skyuse_measure.py", *args])
    if action in ("windows", "studio"):
        # The Studio profile also works without the optional companion.
        python = home / "pipeline-venv" / PY
        return subprocess.call([python, *FLAGS, home / "scripts" / f"skyuse_{action}.py", *args])
    if action == "freefall":
        # A saved Studio planner must never enter Freefall's normal profile
        # discovery. Only the dedicated worker accepts this private option.
        if ("SKYUSE_STUDIO_LOCAL_PLAN" in os.environ
                or any(arg.partition("=")[0] == "--studio-local-url" for arg in args)):
            cfg = ready(home)
            if not cfg:
                raise ValueError("Freefall is required.")
            return subprocess.call([python_path(home, cfg), *FLAGS, home / "scripts" / "skyuse_bound_run.py", *args])
        action, args = _freefall_route(args)
    cfg = ready(home)
    if action == "planner-check":
        if args or not cfg or sys.platform != "win32":
            raise ValueError("Protected local check unavailable.")
        return subprocess.call([python_path(home, cfg), *FLAGS, home / "scripts" / "skyuse_planner_check.py"])
    if action == "voice":
        python = python_path(home, cfg) if cfg else home / "pipeline-venv" / PY
        return subprocess.call([python, *FLAGS, home / "scripts" / "skyuse_voice.py", *args])
    if action in ("pilot", "live", "listen"):
        python = python_path(home, cfg) if cfg else home / "pipeline-venv" / PY
        mode = [] if cfg else ["--core-only"]
        cmd = [python, *FLAGS, home / "scripts" / f"skyuse_{action}.py", *mode, *args]
        if os.name == "nt" and "--activate" in args and "--stdio" not in args:
            from skydive_pipeline.session_end import allow_focus, read_owner
            import shutil
            # The GUI may launch us via a venv redirector. Pass Windows'
            # existing foreground right strictly to the actual input worker.
            cmd.insert(len(FLAGS)+2,"--report-owner")
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
                with child.stdin:
                    allow_focus(child,read_owner(child))
                    child.stdin.write(b"1")
                if action in ("live","listen"):
                    for line in child.stdout:
                        sys.stdout.buffer.write(line)
                        sys.stdout.buffer.flush()
                else:
                    shutil.copyfileobj(child.stdout, sys.stdout.buffer)
                return child.wait()
        return subprocess.call(cmd)
    if not cfg:
        raise RuntimeError("Enable Freefall with 'skyuse companion install' or 'setup install --with-freefall'.")
    python = python_path(home, cfg)
    src = source_dir(home)
    if action == "background":
        if sys.platform != "win32":
            raise ValueError("The background command requires Windows.")
        size = 65537 if "--flow" in args else 4097 if "--type" in args else 0
        data = sys.stdin.buffer.read(size) if size and sys.stdin and not sys.stdin.isatty() else b""
        child = subprocess.run([python, *FLAGS, home / "scripts" / "skyuse_background.py", *args],
                               input=data, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        sys.stdout.buffer.write(child.stdout)
        if child.returncode and not child.stdout:
            print('{"state":"unavailable","effect_verified":false,"check_effect_before_retry":true}')
        return child.returncode
    if action == "dictate":
        return subprocess.call([python, *FLAGS, home / "scripts" / "skyuse_dictate.py", *args])
    if action == "local-mcp":
        from skyuse_local_mcp import run
        return run(args, python=python, home=home, source=src)
    if action == "native":
        from skyuse_native_client import run
        return run(args, python=python, home=home, source=src)
    if action == "app":
        return subprocess.call([python, *FLAGS, home / "scripts" / "skyuse_mac_app.py",
                                "--root", src, "--python", python, "--home", home, *args])
    if action not in FREEFALL and action != "freefall":
        raise ValueError("Unknown SkyUse command.")
    tail = [*args] if action == "freefall" else [action, *args]
    if sys.platform == "darwin" and tail[:2] == ["bench", "live"]:
        for opt, name in (("--freefall", "freefall-client"), ("--fixture", "FixtureApp.app")):
            path = home / "mac-app" / "current" / name
            if path.exists() and not any(arg == opt or arg.startswith(opt + "=") for arg in tail):
                tail.extend([opt, str(path)])
    return subprocess.call([python, *FLAGS, "-m", "freefall", *tail])


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "scripts"))
    # Studio interrupts the entire private group. Let the worker release held input
    # before subprocess.call can kill it during the launcher's KeyboardInterrupt.
    if os.environ.pop("SKYUSE_STUDIO_WRAPPER", "") == "1" and sys.argv[1:2] in (["pilot"], ["live"], ["listen"], ["native"], ["freefall"], ["dictate"]):
        import signal
        signal.signal(signal.SIGINT, lambda *_: None)
    try:
        raise SystemExit(command(ROOT, sys.argv[1] if len(sys.argv)>1 else "companion", sys.argv[2:]))
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"SkyUse  {exc}", file=sys.stderr)
        raise SystemExit(1)
