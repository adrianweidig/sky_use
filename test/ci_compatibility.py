"""Fresh portable install check for hosted runners. Run with Python 3.13.

Setup and the isolated numerical check download dependencies. The MCP exchange uses one finite stdio
batch. Linux selects the X11 schema with no display connection. On macOS we
compile and verify the actual Swift products without opening them. Pass
--swift-tests on a disposable runner to exercise the Swift test suite too.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
FLAGS = ["-I", "-B", "-X", "utf8"]
VENV_PYTHON = "Scripts/python.exe" if os.name == "nt" else "bin/python"
FREEFALL = {"freefall_" + name for name in (
    "observe", "run_task", "task_status", "tasks", "act", "point", "decide", "stop", "set_mode")}
CORE = {"skyuse_" + name for name in (
    "apps", "memory", "control", "windows", "status", "start", "inspect", "observe", "run", "stop")}
if sys.platform == "win32":
    CORE.update({"skyuse_demo", "skyuse_pipeline"})


def sandbox(work: Path) -> tuple[Path, dict[str, str]]:
    """Redirect all installation and application data to this temporary profile."""
    profile, temp = work / "Test User", work / "tmp"
    profile.mkdir()
    temp.mkdir()
    # Do not pass runner tokens, provider settings, display sockets or credentials.
    names = ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE",
             "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "PROCESSOR_ARCHITECTURE",
             "NUMBER_OF_PROCESSORS", "USER", "USERNAME", "LANG", "LC_ALL", "LD_LIBRARY_PATH",
             "DEVELOPER_DIR", "SDKROOT", "CARGO_HOME", "RUSTUP_HOME")
    env = {name: os.environ[name] for name in names if name in os.environ}
    if sys.platform != "win32":
        # The runner's preinstalled Cargo can be a rustup proxy. Keep its
        # toolchain accessible when HOME is isolated. The kernel builds offline.
        env.setdefault("RUSTUP_HOME", str(Path.home() / ".rustup"))
        env.setdefault("CARGO_HOME", str(Path.home() / ".cargo"))
    env.update(HOME=str(profile), USERPROFILE=str(profile), LOCALAPPDATA=str(profile / "Local"),
               APPDATA=str(profile / "Roaming"), XDG_DATA_HOME=str(profile / "data"),
               XDG_CONFIG_HOME=str(profile / "config"), XDG_STATE_HOME=str(profile / "state"),
               XDG_CACHE_HOME=str(profile / "cache"), TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp),
               PIP_NO_INPUT="1", PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_CONFIG_FILE=os.devnull)
    if sys.platform == "linux":
        env["XDG_SESSION_TYPE"] = "x11"
    base = {"win32": profile / "Local", "darwin": profile / "Library/Application Support",
            "linux": profile / "data"}[sys.platform]
    return base / "SkyUse", env


def seed_index(home: Path, env: dict[str, str]) -> str:
    """Replace only the application source. Exercise the installed index on disk."""
    with patch.dict(os.environ, env, clear=True), patch.object(sys, "path", [str(home / "scripts"), *sys.path]):
        from skydive_pipeline import learning

        assert Path(learning.__file__).resolve().is_relative_to(home)
        assert learning.path().resolve().is_relative_to(Path(env["HOME"]))
        assert not learning.status()["enabled"]
        kind, suffix = {"win32": ("windows_exe", ".exe"), "linux": ("linux_desktop", ".desktop"),
                        "darwin": ("mac_bundle", ".app")}[sys.platform]
        editor = dict(name="Fixture Editor", kind=kind, target=str(home / ("Fixture" + suffix)),
                      source="synthetic", aliases=["FixtureTool"])
        if sys.platform == "linux":
            editor["exec_id"] = "a" * 64
        items = [editor, dict(name="Fixture Reader", kind="installed", target="", source="synthetic", aliases=[])]
        with patch.object(learning.app_inventory, "inventory", return_value=(items, [])):
            info = learning.scan()
        assert info["apps"] == 2 and info["launchable"] == 1
        match = learning.find("FixtureTool")
        assert match["unique"] and match["matches"][0]["launchable"]
        return match["matches"][0]["id"]


def check_mac_index(home: Path, env: dict[str, str], bundle: Path):
    """Scan only the built app and verify its disappearance without opening it."""
    bundle = bundle.resolve(strict=True)
    assert bundle.is_relative_to(home) and bundle.suffix == ".app"
    with patch.dict(os.environ, env, clear=True), patch.object(sys, "path", [str(home / "scripts"), *sys.path]):
        from skydive_pipeline import learning
        assert Path(learning.__file__).resolve().is_relative_to(home)
        root = Path(env["HOME"]) / "Applications"
        root.mkdir(exist_ok=True)
        with patch.object(learning.app_inventory, "_mac_roots", return_value=(root,)), \
                patch.object(learning, "_launch", side_effect=AssertionError("unexpected launch")) as launch:
            with tempfile.TemporaryDirectory(dir=root) as folder:
                target = Path(folder) / bundle.name
                shutil.copytree(bundle, target, symlinks=True)
                summary = learning.scan()
                assert summary["apps"] == 1 and summary["launchable"] == 1, summary
                match = learning.find("SkyUse")
                entry, = learning.browse()["matches"]
                assert match["unique"] and match["matches"] == [{**entry, "score": 100}]
                item = match["matches"][0]["id"]
                assert learning.app_inventory.valid_target("mac_bundle", str(target), "SkyUse")
            try:
                learning.open_app(item, apply=True)
            except ValueError as exc:
                assert "Registration changed" in str(exc)
            else:
                raise AssertionError("A removed application was still eligible for launch")
            launch.assert_not_called()
            assert learning.scan()["removed"] == 1
            assert learning.clear(confirm=True)["cleared"]
    print("Verified local app discovery and stale launch rejection using the signed app.")


def companion_venv(home: Path) -> Path:
    """Locate the companion environment that setup actually installed."""
    meta = json.loads((home / "companion/current.json").read_bytes())
    venv = (home / "companion" / meta["venv"]).resolve(strict=True)
    assert venv.parent == home / "companion" and (venv / VENV_PYTHON).is_file()
    return venv


def check_headless(python: Path, companion: Path, run):
    """Discover each selected file once, isolating platform stubs in separate interpreters."""
    # Studio tests skip when Tk is unavailable. The sandbox omits the GUI fixture opt-in.
    targets = ["session_access", "codex_migration", "update", "managed_update",
               "memory", "studio_launcher_migration", "docs_check", "export", "release_check",
               "setup_archive", "setup_studio", "windows_isolation", "skydive_interop", "npu",
               "stdio_handoff", "compact_vision", "model_connection",
               "desktop_actions", "desktop_commands", "desktop_source", "live_desktop", "pilot_whole",
               "local_navigation", "live_scroll", "mcp_profiles", "mcpb", "studio_agents", "self_benchmark", "core_profile",
               "decision_benchmark", "paired_checks", "check_advice", "check_semantic",
               "label_choice", "suggestion_client", "suggestion_session", "observer_facts",
               "listen_worker", "live_voice", "live_diagnostics", "local_discovery", "local_speech_output",
               "studio_checks", "studio_discovery", "studio_listen", "studio_picker_scope",
               "studio_protected", "studio_voice", "studio_tutorial_listen", "studio_heard", "overlay_follow",
               "language_packs", "studio_input_menu", "studio_meter", "local_languages",
               "speech_cache", "speech_compute", "standby_output", "studio_recognizer", "wake_store",
               "wake_check", "wake_probe_cli", "personal_wake", "personal_listen", "studio_guidance", "goal_evidence"]
    if os.name == "nt":
        targets.extend(["adapters", "indicator_cli", "indicator_activity", "pipe_shutdown", "managed_launchers",
                        "reader_local", "reader_timeout", "feedback"])
    if sys.platform == "linux":
        targets.extend(["portal", "wayland_capabilities"])
        run([python, *FLAGS, "-S", ROOT / "benchmarks/spoken_questions.py", "--published"], timeout=30, stream=True)
    # Use the installed Freefall dependencies for the synthetic speech and planner tests.
    companion_targets = ["microphone_live", "microphone_level", "protected_planner", "protected_provider",
                         "audio_route", "voice_words", "live_questions", "reader_speech", "live_speech_bridge",
                         "voice_sequence", "studio_bound_planner", "studio_freefall", "companion_live"]
    for interpreter, modules in ((python, targets), (companion, companion_targets)):
        for target in modules:
            run([interpreter, *FLAGS, "-m", "unittest", "discover", "-s", ROOT / "test",
                 "-p", f"test_{target}.py", "-v"], timeout=180, stream=True)


def check_swift(work: Path, home: Path, run):
    """Run isolated macOS tests with the companion that setup actually installed."""
    venv = companion_venv(home)
    # Keep build output and the upstream test-only .venv lookup in this profile.
    # Never attach to a developer's real checkout, user login or API keys.
    source = work / "SwiftTests"
    shutil.copytree(ROOT / "vendor/freefall", source,
                    ignore=shutil.ignore_patterns(".git", ".build", ".venv", "__pycache__", "target"))
    (source / ".venv").symlink_to(venv, target_is_directory=True)
    print("Running Swift tests with the installed Freefall environment.", flush=True)
    # Individual .serialized suites can still compete with one another for the
    # main queue. Keep the upstream timing assertions and run suites in sequence.
    run(["/bin/sh", source / "app/scripts/test.sh", "--no-parallel"], timeout=1600, stream=True)


def check_mcp(home: Path, python: Path, item: str, run):
    """Use exactly the installed stdio registration, with no background server."""
    cfg = json.loads((home / "mcp.json").read_bytes())
    for client in ("codex", "claude"):
        assert json.loads((home / "plugins/skyuse" / f"{client}.mcp.json").read_bytes()) == cfg
    spec = cfg["mcpServers"]["skyuse"]
    assert spec == {"command": str(python), "args": [*FLAGS, str(home / "scripts/skytools.py")]}
    calls = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25",
         "capabilities": {}, "clientInfo": {"name": "skyuse-compatibility", "version": "1"}}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "skyuse_apps", "arguments": {"query": "Pencil"}}},
        {"id": 4, "method": "tools/call", "params": {"name": "skyuse_apps", "arguments": {"id": item}}},
    ]
    wire = "".join(json.dumps({"jsonrpc": "2.0", **call}) + "\n" for call in calls)
    raw = run([spec["command"], *spec["args"]], input=wire)
    replies = [json.loads(line) for line in raw.splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4]
    hello, catalog, search, preview = (reply["result"] for reply in replies)
    assert "tools" in hello["capabilities"]
    tools = catalog["tools"]
    names = [tool["name"] for tool in tools]
    assert set(names) == CORE | FREEFALL and len(set(names)) == len(names), sorted(names)
    assert all(tool["inputSchema"]["type"] == "object" for tool in tools)
    assert not search["isError"] and not preview["isError"]
    match, selection = (json.loads(r["content"][0]["text"]) for r in (search, preview))
    assert match["unique"] and match["matches"][0]["id"] == item
    assert selection["name"] == "Fixture Editor" and selection["launched"] is False
    assert "target" not in selection and "target" not in match["matches"][0]
    print(f"Verified {len(CORE)} SkyUse and {len(FREEFALL)} Freefall tools, alias search and preview.", flush=True)


def main():
    if set(sys.argv[1:]) - {"--swift-tests", "--type-check"}:
        raise SystemExit("Expected only --swift-tests or --type-check.")
    if not __debug__ or sys.version_info[:2] != (3, 13):
        raise SystemExit("Run without -O using Python 3.13.")
    print(sys.platform, platform.machine(), platform.python_version(), flush=True)
    with tempfile.TemporaryDirectory(prefix="skyuse-ci-") as directory:
        work = Path(directory).resolve()
        home, env = sandbox(work)
        assert not home.exists() and home.is_relative_to(work)
        python = home / "pipeline-venv" / VENV_PYTHON
        launcher = home / ("skyuse.cmd" if os.name == "nt" else "skyuse")

        def run(argv, *, input=None, timeout=60, stream=False):
            return subprocess.run(argv, cwd=work, env=env, input=input,
                                  stdin=subprocess.DEVNULL if input is None else None,
                                  stdout=None if stream else subprocess.PIPE, text=True,
                                  encoding="utf-8", timeout=timeout, check=True).stdout

        # Build from the checked-out revision. The installer removes its staging
        # folder before any test below, so runtime dependencies cannot point there.
        minimal = work / "SkyUse Core.pyz"
        run([sys.executable, *FLAGS, ROOT / "distribution/build_setup.py", "--core", minimal], stream=True)
        run([sys.executable, *FLAGS, minimal, "--verify"], stream=True)
        run([sys.executable, *FLAGS, minimal, "install"], timeout=360, stream=True)
        assert not (home / "scripts/skyuse_studio.py").exists() and not (home / "vendor").exists()
        overview = json.loads(run([launcher, "capabilities", "--json"]))
        assert {tool["name"] for tool in overview["tools"]} == CORE - {"skyuse_demo"}
        stats = json.loads(run([launcher, "benchmark", "--json", "--samples", "20"]))
        assert stats["tool_count"] == len(overview["tools"]) and stats["median_ms"] > 0
        # A normal installation upgrades the same clean Core instance in place.
        archive = work / "SkyUse Setup.pyz"
        run([sys.executable, *FLAGS, ROOT / "distribution/build_setup.py", archive], stream=True)
        run([sys.executable, *FLAGS, archive, "--verify"], stream=True)
        run([sys.executable, *FLAGS, archive, "install", "--with-freefall"], timeout=900, stream=True)
        assert python.is_file() and launcher.is_file()
        # A link can resolve in the source tree while its illustration is missing
        # from the single-file installer. Check the actual installed guides.
        for guide in (home / "docs").glob("*.md"):
            for name in re.findall(r"\(media/(skyuse-[a-z0-9-]+\.png)\)", guide.read_text("utf-8")):
                assert (guide.parent / "media" / name).is_file(), (guide.name, name)
        features = json.loads(run([launcher, "capabilities", "--json"]))
        names = [entry["name"] for entry in features["tools"]]
        assert features["name"] == "SkyUse" and set(names) == CORE | FREEFALL, sorted(names)
        assert len(names) == len(set(names)), "Each installed tool must occur exactly once"
        assert features["version"] == json.loads((ROOT / "package.json").read_bytes())["version"]
        companion = companion_venv(home) / VENV_PYTHON
        check_headless(python, companion, run)
        status = json.loads(run([launcher, "companion", "status"]))
        assert status["enabled"] and set(status["tools"]) == FREEFALL
        pinned = json.loads((ROOT / "tools/freefall/pin.json").read_bytes())
        assert status["skyuse_version"] == features["version"] and status["profile"] == "studio"
        assert status["version"] == status["freefall_version"] == pinned["version"]
        assert status["freefall_revision"] == pinned["revision"]
        assert not any(status[key] for key in ("local_stt", "capture_started", "model_started"))
        detail = json.loads(run([launcher, "companion", "status", "--decision"]))
        assert detail == {**status, "decision": {"state": "missing"}}
        assert "--voice-file" in run([launcher, "dictate", "--help"])
        if os.name == "posix":
            run([python, *FLAGS, "-m", "unittest", "discover", "-s", ROOT / "test",
                 "-p", "test_control_path.py", "-v"], stream=True)
        item = seed_index(home, env)
        assert json.loads(run([launcher, "learn", "remember", item, "Pencil"]))["remembered"]
        check_mcp(home, python, item, run)
        if sys.platform == "linux" and "--type-check" in sys.argv:
            run([sys.executable, *FLAGS, ROOT / "tools/check_freefall_types.py", companion], timeout=410, stream=True)
        first = json.loads(run([launcher, "learn", "browse", "--limit", "1"]))
        assert first["more"] and first["matches"] == [
            {"id": item, "name": "Fixture Editor", "launchable": True}]
        assert json.loads(run([launcher, "learn", "nicknames", item]))["nicknames"] == ["Pencil"]
        assert json.loads(run([launcher, "learn", "forget", item, "Pencil"]))["forgotten"]
        assert json.loads(run([launcher, "learn", "nicknames", item]))["nicknames"] == []
        assert json.loads(run([launcher, "learn", "clear", "--confirm"]))["cleared"]
        # Test the actual acoustic classifier without installing a recognizer
        # or downloading weights. Only this disposable companion gets NumPy.
        with (ROOT / "vendor/freefall/pyproject.toml").open("rb") as file:
            speech = tomllib.load(file)["project"]["optional-dependencies"]["local-stt"]
        numpy, = [s.partition(";")[0] for s in speech if s.startswith("numpy==")]
        assert re.fullmatch(r"numpy==\d+\.\d+\.\d+", numpy)
        run([companion, *FLAGS, "-m", "pip", "install", "--no-deps", "--only-binary=:all:", numpy],
            timeout=180, stream=True)
        run([companion, *FLAGS, "-c", "import numpy"])
        for module in ("wake_pattern", "neural_voice"):
            run([companion, *FLAGS, "-m", "unittest", "discover", "-s", ROOT / "test",
                 "-p", f"test_{module}.py", "-v"], stream=True)
        if sys.platform == "darwin":
            run([launcher, "app", "build"], timeout=1100, stream=True)
            result = json.loads(run([launcher, "app", "status"]))
            assert result["built_for_current_sources"] and result["signing"] == "adhoc"
            print("Built and signed the macOS app, fixture and Swift client. None was opened.")
            check_mac_index(home, env, Path(result["bundle"]))
            if "--swift-tests" in sys.argv:
                check_swift(work, home, run)


if __name__ == "__main__":
    main()
