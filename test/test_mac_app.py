"""Offline contract checks. No Swift compiler, desktop, Keychain or microphone."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skyuse_mac_app as app


class MacAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = (ROOT / "vendor/freefall").resolve()
        cls.files = app.source_files(cls.root)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.python = self.dir / "Tést Mac's env" / "bin/python"
        self.python.parent.mkdir(parents=True)
        self.python.write_text("test only")
        self.base = ["--root", str(self.root), "--home", str(self.dir), "--python", str(self.python)]
        self.current = self.dir / "mac-app/current"

    def run_app(self, *args):
        self.err, self.out = io.StringIO(), io.StringIO()
        with redirect_stderr(self.err), redirect_stdout(self.out):
            return app.main([*self.base, *args])

    def test_platform_and_status_do_not_start_anything(self):
        with patch.object(app, "mac_supported", return_value=False), \
             patch.object(app.subprocess, "run") as run, patch.object(app.subprocess, "call") as call:
            self.assertEqual(self.run_app("status"), 0)
            status = json.loads(self.out.getvalue())
            self.assertFalse(status["macos_14_or_later"])
            self.assertFalse(status["built_for_current_sources"])
            self.assertEqual(self.run_app("open"), 1)
            self.assertIn("macOS 14", self.err.getvalue())
            self.assertFalse(self.current.parent.exists())
            run.assert_not_called()
            call.assert_not_called()

    def test_macos_release_detection(self):
        with patch.object(app.sys, "platform", "darwin"):
            for release, supported in [("14.0", True), ("26.2", True), ("13.6", False), ("", False)]:
                with self.subTest(release=release), patch.object(app.platform, "mac_ver", return_value=(release,)):
                    self.assertIs(app.mac_supported(), supported)

    def test_staged_inputs_bind_private_environment(self):
        app.stage(self.root, self.python, self.files, self.dir)
        src = self.dir / "app/Sources"
        info = plistlib.loads((self.dir / "app/Resources/Freefall-Info.plist").read_bytes())
        self.assertEqual(info["SkyUsePython"], str(self.python))
        self.assertEqual(info["CFBundleIdentifier"], app.APP_ID)
        self.assertEqual(app.APP, "SkyUse.app")
        for field in ("CFBundleName", "CFBundleDisplayName", "CFBundleExecutable"):
            self.assertEqual(info[field], "SkyUse")
        self.assertEqual(info["CFBundleShortVersionString"], app.product_version())
        self.assertFalse(any("Freefall" in v for k, v in info.items() if k.endswith("UsageDescription")))
        bundle = (self.dir / "app/scripts/bundle.sh").read_text("utf-8")
        self.assertIn('make_app "SkyUse" FreefallApp', bundle)
        self.assertIn('if [ "$name" = SkyUse ]; then', bundle)
        self.assertNotIn("$OUT/Freefall.app", bundle)
        self.assertIn('Text("SkyUse")', (src / "FreefallApp/PopoverView.swift").read_text("utf-8"))
        # A physical newline inside this single-line Swift literal prevents compilation.
        self.assertIn(f'Text("Version {app.product_version()}\\nIncludes Freefall (MIT)")',
                      (src / "FreefallApp/SettingsView.swift").read_text("utf-8"))
        self.assertIn("Application Support/SkyUse/Freefall/readiness.json",
                      (src / "FreefallCore/InputReadiness.swift").read_text("utf-8"))
        self.assertIn("skyuse companion install --local-stt", (src / "FreefallApp/SpeechModel.swift").read_text("utf-8"))
        self.assertEqual((src / "FreefallCore/Protocol.swift").read_text("utf-8"),
                         (self.root / "app/Sources/FreefallCore/Protocol.swift").read_text("utf-8"))
        self.assertIn("Freefall.defaultBrainURL", (src / "FreefallApp/AppState.swift").read_text("utf-8"))
        self.assertIn("guard !Self.managedBySkyUse", (src / "FreefallApp/UpdateController.swift").read_text("utf-8"))
        self.assertIn("NSMicrophoneUsageDescription", info)
        self.assertIn("NSScreenCaptureUsageDescription", info)
        swift = (src / "FreefallCore/BrainLaunch.swift").read_text("utf-8")
        self.assertIn("guard exists(skyPython)", swift)
        self.assertIn("arguments: bundledFlags + cli", swift)
        self.assertNotIn(str(self.python), swift)
        self.assertLess(swift.index("if let skyPython"), swift.index("let bundled = bundledPython"))
        self.assertIn(app.APP_ID, (src / "FreefallClient/KeychainWrite.swift").read_text("utf-8"))
        disclosure = (src / "FreefallCore/Disclosure.swift").read_text("utf-8")
        self.assertIn('if raw.lowercased() == "skyuse" { return nil }', disclosure)
        self.assertIn('else { return vendor }', disclosure)
        self.assertIn("skyuse app build", (src / "FreefallApp/UpdateController.swift").read_text("utf-8"))
        self.assertNotIn("SkyUsePython", (self.root / "app/Sources/FreefallCore/BrainLaunch.swift").read_text("utf-8"))
        icon = (self.dir / "app/Resources/AppIcon.icns").read_bytes()
        self.assertEqual(icon[:4], b"icns")
        self.assertNotEqual(icon, (self.root / "app/Resources/AppIcon.icns").read_bytes())
        self.assertTrue((self.dir / "src/freefall/model_picks.json").is_file())

    def test_build_ignores_signing_and_provider_environment(self):
        with patch.dict(os.environ, {"FREEFALL_SIGN_ID": "unused", "FREEFALL_LOCAL_SIGN": "1",
                                     "FREEFALL_SIGNING": "stable", "TEST_API_KEY": "unused"}), \
             patch.object(app.subprocess, "run") as run:
            self.assertEqual(app.compile_bundle(self.dir), self.dir / "app/build")
            self.assertEqual(run.call_args.args[0], ["/bin/sh", "app/scripts/bundle.sh"])
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["FREEFALL_SIGNING"], "adhoc")
            self.assertFalse({"FREEFALL_SIGN_ID", "FREEFALL_LOCAL_SIGN", "TEST_API_KEY"} & set(env))
            self.assertTrue(run.call_args.kwargs["check"])

    def test_unrelated_folder_and_source_drift_stop_before_build(self):
        self.current.mkdir(parents=True)
        untouched = self.current / "personal.txt"
        untouched.write_text("test")
        with self.assertRaises(RuntimeError):
            app.build(self.root, self.python, self.current, self.files, "fixture")
        self.assertEqual(untouched.read_text(), "test")
        with self.assertRaises(RuntimeError):
            app.replace_once(untouched, "missing", "new")
        self.assertEqual(untouched.read_text(), "test")

    def test_build_restart_and_headless_forwarding(self):
        def compiler(folder):
            output = folder / "app/build"
            contents = output / app.APP / "Contents"
            (contents / "MacOS").mkdir(parents=True)
            (contents / "Info.plist").write_bytes((folder / "app/Resources/Freefall-Info.plist").read_bytes())
            (contents / "MacOS/SkyUse").touch()
            fixture = output / app.FIXTURE / "Contents/MacOS"
            fixture.mkdir(parents=True)
            (fixture / "FixtureApp").touch()
            (output / app.CLIENT).touch()
            return output

        with patch.object(app, "mac_supported", return_value=True), \
             patch.object(app, "compile_bundle", side_effect=compiler) as compile_bundle, \
             patch.object(app.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run, \
             patch.object(app.subprocess, "call", return_value=0) as call:
            self.assertEqual(self.run_app("build"), 0, self.err.getvalue())
            self.assertEqual(run.call_args_list[0].args[0][:4], [str(self.python), "-I", "-B", "-c"])
            self.assertEqual(run.call_args_list[-1].args[0][:3], ["/usr/bin/codesign", "--verify", "--strict"])
            call.assert_not_called()
            self.assertEqual(self.run_app("open"), 0, self.err.getvalue())
            call.assert_called_once_with(["/usr/bin/open", str(self.current / app.APP)])
            text = "wait & read 'A' ; B"
            self.assertEqual(self.run_app("client", "--", "act", "--mode", "dry-run", text), 0)
            call.assert_called_with([str(self.current / app.CLIENT), "act", "--mode", "dry-run", text])
            self.assertEqual(self.run_app("bench", "--runs", "2"), 0)
            call.assert_called_with([str(self.python), "-I", "-B", "-m", "freefall", "bench", "live",
                                     "--runs", "2", "--freefall", str(self.current / app.CLIENT),
                                     "--fixture", str(self.current / app.FIXTURE)])
            compile_bundle.side_effect = subprocess.CalledProcessError(2, "synthetic Swift error")
            self.assertEqual(self.run_app("build"), 0)
            self.assertEqual(compile_bundle.call_count, 1)
            self.assertEqual(self.run_app("build", "--rebuild"), 1)
            self.assertEqual(compile_bundle.call_count, 2)
            self.assertTrue((self.current / app.CLIENT).exists())
            # Only the previous managed bundle may migrate, even under a valid marker.
            legacy = self.current / "Freefall.app"
            (self.current / app.APP).rename(legacy)
            plist = legacy / "Contents/Info.plist"
            before = plist.read_bytes()
            plist.write_bytes(plistlib.dumps({"CFBundleIdentifier": "ai.freefall.app"}))
            self.assertEqual(self.run_app("build"), 1)
            self.assertTrue(legacy.is_dir())
            plist.write_bytes(before)
            compile_bundle.side_effect = compiler
            self.assertEqual(self.run_app("build"), 0, self.err.getvalue())
            self.assertTrue((self.current / app.APP).is_dir())
            self.assertFalse(legacy.exists())
            call.reset_mock()
            run.side_effect = subprocess.CalledProcessError(1, "bad signature")
            with patch.object(app, "check_runtime"):
                self.assertEqual(self.run_app("client", "doctor"), 1)
                self.assertEqual(self.run_app("build"), 1)
                self.assertIn("--rebuild", self.err.getvalue())
            call.assert_not_called()
            run.side_effect = None
            self.base[-1] = str(self.dir / "another-venv")
            with patch.object(app, "check_runtime"):
                self.assertEqual(self.run_app("open"), 1)
            call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
