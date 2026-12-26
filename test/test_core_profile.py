"""Verify the shipped core from its own files with Tk, voice and site packages unavailable."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from skyuse_profiles import CORE_FILES, CORE_MODULES, core_file


class CoreProfile(unittest.TestCase):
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
                "import sys,json; sys.path.insert(0,sys.argv[1]); "
                "import skyuse_profiles,skytools; from skydive_pipeline import live_scope; "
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
