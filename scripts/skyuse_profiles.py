"""Source and release packaging share a positive list for the MCP-only install."""
import json
from pathlib import PurePosixPath

# A new module never reaches the small installer by accident. All window/input
# guards, the native status indicator and the same MCP server remain present.
_SCRIPTS = """
continuous desktop_atspi desktop_macos desktop_portal desktop_x11 engine indicator
pipeline_entry portable_input portable_stream portable_targets risk setup_model sky
skyportable skytools skyuse skyuse_companion skyuse_indicator skyuse_managed_update
skyuse_profiles skyuse_stdio skyuse_update skyuse_windows
"""
_PIPELINE = """
annotations audio_meter canvas_archive clip_review command_updates cursor_gpu cursor_motion display_overview encoded_video input_review
edge_spirv gpu_devices gpu_cuda gpu_metal gpu_vulkan graphics image_compute npu npu_filter
local_events local_interop local_recording media_audio media_delivery media_packets
skydive_interop task_workspace xaml_controls
__init__ __main__ anchors app_inventory attached brand browser clef_caption clef_layout
clef_pixels clef_vision clef_window compact_vision
config connection control control_context cursor_surface decision decision_benchmark desktop_source
desktop_source_windows draft execution feedback frames gesture goal_evidence goal_route grounding
indicator_activity inference label_choice label_wait learning live_scope local_commands
mcp_profiles memory_hindsight memory_store memory_tasks motion motion_advisor
motion_service native observer owned_dialog ownership pipeline planner pointer preview_target
safety self_benchmark session_access session_end simulation steering target_export
targets task text_choice transport types vision_marks visual watcher window_placement
"""
CORE_MODULES = frozenset(
    [f"scripts/{name}.py" for name in _SCRIPTS.split()]
    + [f"scripts/skydive_pipeline/{name}.py" for name in _PIPELINE.split()]
)
CORE_FILES = CORE_MODULES | {
    "docs/skydive-interop.md", "docs/skydive-motion.md", "docs/skydive-media.md",
    "docs/skydive-commands.md", "docs/skydive-coverage.md", "docs/graphics.md",
    "docs/offline-verification.md",
    "bootstrap.py", "setup.cmd", "setup.sh", "requirements-core.txt",
    "LICENSE", "COMMERCIAL.md", "LICENSES.md", "docs/core.md", "docs/self-benchmark.md",
    ".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json",
    "native/Cargo.toml", "native/Cargo.lock",
}
CORE_ACTIONS = frozenset((
    "status", "capabilities", "config", "benchmark", "update", "windows", "indicator",
    "learn", "lernmodus", "memory", "model", "check", "mcp", "companion",
))


def core_file(name):
    if name in CORE_FILES:
        return True
    path = PurePosixPath(name)
    if name.startswith("plugins/skyuse/"):
        return path.suffix in {".json", ".cmd", ".cjs", ".md", ".py"}
    if str(path.parent) == "native/src":
        return path.suffix == ".rs"
    return (str(path.parent) in {"scripts", "scripts/x64", "scripts/x86"}
            and path.name in {"stream-31.dll", "features.dll"})


def voice_interface(home):
    """Voice shares the Live widgets and settings. Only its entry point is exposed."""
    marker = home / "install.json"
    try:
        if marker.is_file() and not marker.is_symlink() and marker.stat().st_size <= 4 * 1024**2:
            return json.loads(marker.read_bytes()).get("interface") == "voice"
    except (OSError, ValueError, RecursionError, AttributeError):
        pass
    return False


def core_only(home):
    scripts = home / "scripts"
    return (scripts / "skyuse_profiles.py").is_file() and not (scripts / "skyuse_studio.py").exists()
