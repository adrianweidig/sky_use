"""Verify the shipped core from its own files with Tk, voice and site packages unavailable."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from skyuse_profiles import CORE_FILES, CORE_MODULES, core_file


class CoreProfile(unittest.TestCase):
    @unittest.skipUnless(os.name=="nt" and find_spec("PIL") and find_spec("pydantic_settings"),
                         "requires Windows and the core runtime dependencies")
    def test_isolated_windows_payload_loads_local_control_and_motion(self):
        # Inspect the bytes bootstrap would deploy. Never run install, initialize
        # a session or contact a desktop, input device or model.
        with tempfile.TemporaryDirectory() as base:
            home = Path(base)
            script = """
import sys, json
from pathlib import Path
root, home = map(Path, sys.argv[1:])
sys.path.insert(0,str(root))
import bootstrap
files = bootstrap.payload(core=True)
assert bootstrap.CORE_MODULES <= files.keys()
for key, data in files.items():
    if key.endswith(".py") and key.startswith("scripts/"):
        dest=home/key
        assert dest.resolve().is_relative_to(home)
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(data)
print(json.dumps(sorted(files)))
"""
            flags = [sys.executable, "-I", "-B", "-X", "utf8", "-c"]
            names = json.loads(subprocess.check_output([*flags, script, ROOT, home],
                                                       cwd=home, timeout=30))
            self.assertTrue({"scripts/stream-31.dll","scripts/x64/stream-31.dll",
                             "scripts/x86/stream-31.dll","docs/skydive-coverage.md",
                             "docs/graphics.md","scripts/skydive_pipeline/edge_spirv.py"} <= set(names))
            probe = """
import sys, ctypes
from pathlib import Path
from unittest.mock import Mock, patch
scripts=Path(sys.argv[1])/"scripts"
sys.path.insert(0,str(scripts))
with patch.object(ctypes,"WinDLL",side_effect=lambda *a,**k: Mock()), \
     patch("skydive_pipeline.motion.library",return_value=Mock()):
    import sky, engine
    from skydive_pipeline import clef_window, clef_caption, local_interop, display_overview
    from skydive_pipeline import graphics, gpu_devices, gpu_cuda, gpu_metal, gpu_vulkan, edge_spirv, image_compute
    assert image_compute.status()["last"]=="unused"
    from skydive_pipeline.command_updates import KINDS
    from skydive_pipeline import local_recording, media_delivery, media_audio, audio_meter
    from skydive_pipeline.cursor_motion import Flight
    from skydive_pipeline.encoded_video import VideoOptions
    assert callable(sky.Session.local_control) and callable(sky.Session.encoded_stream)
    assert len(KINDS)==33
    assert VideoOptions(codec="h264").codec=="h264"
    engine.validate(dict(action="click",via="clef_window",window_state="maximized"))
    flight=Flight.plan((0,0),(500,300),dpi=120)
    assert 0<flight.at(flight.seconds/2)[0]<500 and flight.at(flight.seconds)==(500,300)
    for key, mod in list(sys.modules.items()):
        if key in ("engine","sky") or key.startswith("skydive_pipeline."):
            assert Path(mod.__file__).resolve().is_relative_to(scripts), key
"""
            subprocess.run([*flags, probe, home], cwd=home, timeout=15, check=True)

    def test_motion_and_local_media_use_only_available_core_components(self):
        names = ("annotations audio_meter command_updates cursor_gpu cursor_motion display_overview "
                 "edge_spirv gpu_devices gpu_cuda gpu_metal gpu_vulkan graphics image_compute "
                 "encoded_video input_review local_events local_interop local_recording media_audio "
                 "media_delivery media_packets skydive_interop task_workspace xaml_controls")
        for component in names.split():
            path = "scripts/skydive_pipeline/" + component + ".py"
            self.assertIn(path, CORE_MODULES)
            for node in ast.walk(ast.parse((ROOT/path).read_bytes())):
                if isinstance(node, ast.ImportFrom) and node.level==1 and node.module:
                    self.assertIn("scripts/skydive_pipeline/"+node.module+".py", CORE_MODULES, path)

    def test_components_are_positive_and_the_gui_never_leaks_into_core(self):
        for name in CORE_FILES:
            self.assertTrue(core_file(name), name)
            self.assertTrue((ROOT / name).is_file(), name)
        for name in ["setup_studio.py", "requirements-studio.txt", "scripts/demo.py",
                     "scripts/skyuse_studio.py", "scripts/skyuse_voice.py", "scripts/skyuse_dictate.py",
                     "scripts/skydive_pipeline/studio_i18n.py", "scripts/skydive_pipeline/wake_pattern.py",
                     "scripts/skydive_pipeline/live_speech.py", "scripts/skydive_pipeline/microphone.py",
                     "scripts/new_module.py", "scripts/config.yaml", "vendor/freefall/pyproject.toml"]:
            self.assertFalse(core_file(name), name)
        for name in CORE_MODULES:
            module = ast.parse((ROOT / name).read_bytes())
            for node in ast.walk(module):
                if isinstance(node, ast.Import):
                    names = [entry.name for entry in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                else:
                    continue
                self.assertFalse({n.split(".")[0] for n in names} &
                                 {"tkinter", "sounddevice", "onnxruntime", "pyaudio", "pyttsx3"}, name)

    def test_core_discovery_is_independent_of_studio(self):
        with tempfile.TemporaryDirectory() as base:
            home = Path(base) / "SkyUse"
            for name in CORE_MODULES | {"bootstrap.py"}:
                path = home / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / name).read_bytes())
            check = (
                "import sys,json,importlib.util; sys.path.insert(0,sys.argv[1]); "
                "import skyuse_profiles,skytools; from skydive_pipeline import live_scope,window_placement; "
                # The engine loads this route lazily and requires Pillow only on use.
                "assert importlib.util.find_spec('skydive_pipeline.clef_pixels') is not None; "
                "assert skyuse_profiles.core_only(skytools.ROOT.parent); "
                "assert live_scope.region([0,0,10,10],[100,100])==(0,0,10,10); "
                "assert not {'tkinter','freefall','sounddevice','onnxruntime'} & set(sys.modules); "
                "print(json.dumps([t['name'] for t in skytools.TOOLS]))"
            )
            flags = [sys.executable, "-I", "-S", "-B", "-X", "utf8"]
            names = json.loads(subprocess.check_output([*flags, "-c", check, home / "scripts"],
                                                       timeout=15, cwd=home))
            self.assertTrue({"skyuse_memory", "skyuse_windows", "skyuse_run", "skyuse_stop"} <= set(names))
            self.assertNotIn("skyuse_demo", names)
            self.assertEqual(len(names), 11 if os.name == "nt" else 10)
            status = json.loads(subprocess.check_output(
                [*flags, home / "scripts/skyuse_companion.py", "companion", "status"],
                timeout=15, cwd=home))
            self.assertEqual(status["skyuse_version"], json.loads((ROOT / "package.json").read_bytes())["version"])
            self.assertEqual(status["profile"], "core")
            self.assertIsNone(status["freefall_version"])
            self.assertIsNone(status["freefall_revision"])
            self.assertFalse(status["enabled"] or status["capture_started"] or status["model_started"])
            failure = subprocess.run([*flags, home / "bootstrap.py", "install", "--profile", "voice"],
                                     cwd=home, capture_output=True, timeout=15)
            self.assertEqual(failure.returncode, 2)
            self.assertIn(b"full SkyUse installer", failure.stderr)


if __name__ == "__main__":
    unittest.main()
