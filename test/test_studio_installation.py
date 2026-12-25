"""Temporary launcher receipts and an in-memory HKCU. No real Windows settings calls."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import studio_installation as app
from skydive_pipeline import studio_launcher as shortcut


class FakeHKCU:
    HKEY_CURRENT_USER = object()
    REG_SZ, REG_DWORD = 1, 4
    KEY_CREATE_SUB_KEY, KEY_SET_VALUE, KEY_READ = 4, 2, 0x20019

    def __init__(self):
        self.data = None
        self.fail_at = None
        self.child_keys = 0
        self.ops = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def check(self, root, name):
        assert root is self.HKEY_CURRENT_USER and name == app.UNINSTALL + "\\" + app.KEY

    def OpenKey(self, root, name, reserved=0, access=None):
        self.check(root, name)
        assert reserved == 0 and access in (None, self.KEY_READ | self.KEY_SET_VALUE)
        if self.data is None:
            raise FileNotFoundError()
        return self

    def CreateKeyEx(self, root, name, reserved, access):
        assert root is self.HKEY_CURRENT_USER and name == app.UNINSTALL
        assert reserved == 0 and access == self.KEY_CREATE_SUB_KEY
        self.ops.append("create")
        return self

    def exclusive(self, parent, access):
        assert parent is self and access == self.KEY_READ | self.KEY_SET_VALUE
        if self.data is not None:
            return self, False
        self.data = {}
        return self, True

    def QueryInfoKey(self, key):
        assert key is self
        return self.child_keys, len(self.data), 0

    def EnumValue(self, key, i):
        assert key is self
        name = list(self.data)[i]
        return name, *self.data[name]

    def SetValueEx(self, key, name, reserved, kind, value):
        assert key is self and reserved == 0
        if self.fail_at == name:
            raise PermissionError("neutral failure")
        self.ops.append(name)
        self.data[name] = (value, kind)

    def CloseKey(self, key):
        assert key is self

    def DeleteKey(self, root, name):
        self.check(root, name)
        if self.fail_at == "delete":
            raise PermissionError()
        self.ops.append("delete")
        self.data = None


class StudioInstallationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "Portable sample Ä & 5%"
        self.base, self.roaming = self.root / "Local", self.root / "Roaming"
        self.home = self.base / "SkyUse"
        self.hive = FakeHKCU()
        self.dialog = Mock(return_value=False)
        for mock in (patch.object(sys, "platform", "win32"),
                     patch.dict(os.environ, {"LOCALAPPDATA": str(self.base), "APPDATA": str(self.roaming)}),
                     patch.dict(sys.modules, {"winreg": self.hive}),
                     patch.object(app, "_exclusive_key", self.hive.exclusive),
                     patch.object(app, "_dialog", self.dialog),
                     patch.object(app.ctypes, "WinDLL", create=True, side_effect=AssertionError("OS access")),
                     patch("subprocess.Popen", side_effect=AssertionError("no process starts"))):
            mock.start()
            self.addCleanup(mock.stop)
        self.install = self.home / "install.json"
        files = {}
        for rel in (app.SCRIPT, "scripts/skydive_pipeline/studio_launcher.py", "scripts/skyuse_studio.py"):
            script = self.home / rel
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_bytes(b"# Neutral fixture")
            files[rel] = hashlib.sha256(script.read_bytes()).hexdigest()
        self.python = self.home / "pipeline-venv/Scripts/pythonw.exe"
        self.python.parent.mkdir(parents=True)
        self.python.write_bytes(b"fixture, never executed")
        self.install.write_text(json.dumps({"version": "4.1.0", "files": files}), encoding="utf-8")
        self.link, files = shortcut._layout(self.home)
        self.marker = self.home / ".studio-shortcut.json"
        self.icon = files["icon"]
        with patch.object(shortcut, "_payload", return_value={"entry": b"sample shortcut", "icon": b"sample icon"}):
            shortcut._install(self.home, self.marker, self.link, files)
        self.assets = {p: p.read_bytes() for p in (self.link, self.icon, self.marker)}

    def invoke(self, *args, home=None, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = app.cli(home or self.home, list(args))
        self.assertEqual(status, code, err.getvalue())
        reply = out.getvalue() or err.getvalue()
        self.assertNotIn(str(self.root), reply)
        self.assertNotIn("sample shortcut", reply)
        return json.loads(reply)

    def original(self):
        for path, data in self.assets.items():
            self.assertEqual(path.read_bytes(), data)

    def test_registration_is_opt_in_idempotent_per_user_and_uses_absolute_gui_paths(self):
        self.assertEqual(self.invoke()["status"], "absent")
        self.assertEqual(self.hive.ops, [])
        self.assertTrue(self.invoke("register")["registered"])
        data = self.hive.data
        self.assertEqual(data["DisplayName"], ("SkyUse Studio launcher", self.hive.REG_SZ))
        self.assertEqual(data["DisplayVersion"][0], "4.1.0")
        self.assertEqual(data["DisplayIcon"][0], f'"{self.icon}",0')
        expected = f'"{self.python}" -I -S -B -X utf8 "{self.home / app.SCRIPT}" uninstall'
        self.assertEqual(data["UninstallString"], (expected, self.hive.REG_SZ))
        self.assertNotIn("QuietUninstallString", data)
        self.assertNotIn("InstallLocation", data)
        self.assertEqual(data["NoModify"], (1, self.hive.REG_DWORD))
        self.assertEqual(data["NoRepair"], (1, self.hive.REG_DWORD))
        self.assertEqual(self.hive.ops[-1], "DisplayName")
        before = self.hive.ops.copy()
        self.assertTrue(self.invoke("register")["can_uninstall"])
        self.assertEqual(self.invoke("status")["status"], "registered")
        self.assertEqual(self.hive.ops, before)
        self.original()
        self.dialog.assert_not_called()

    def test_unregister_never_removes_shortcut_data_or_receipts(self):
        self.invoke("register")
        self.assertEqual(self.invoke("unregister")["removed"], ["registration"])
        self.assertIsNone(self.hive.data)
        self.assertEqual(self.invoke("unregister")["status"], "absent")
        self.original()
        self.dialog.assert_not_called()

    def test_uninstall_requires_interactive_consent_and_leaves_every_other_component(self):
        self.invoke("register")
        protected = [self.python, self.install, self.home / app.SCRIPT]
        for file in ("memory.sqlite", "memory.sqlite-wal", "learn.json", "weights/model.gguf",
                     "scripts/config.yaml", "plugins/skyuse/codex.json", "pipeline-venv/user.py"):
            path = self.home / file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"keep")
            protected.append(path)
        other = self.link.with_name("Other.lnk")
        other.write_bytes(b"other launcher")
        protected.append(other)
        originals = {p: p.read_bytes() for p in protected}
        self.assertTrue(self.invoke("uninstall")["cancelled"])
        self.original()
        self.assertIsNotNone(self.hive.data)
        self.dialog.return_value = True
        result = self.invoke("uninstall")
        self.assertEqual(result["status"], "absent")
        self.assertIn("databases", result["kept"])
        self.assertEqual([call.args[0] for call in self.dialog.call_args_list], ["ask", "ask", "done"])
        self.assertIsNone(self.hive.data)
        for file in self.assets:
            self.assertFalse(file.exists())
        for file, raw in originals.items():
            self.assertEqual(file.read_bytes(), raw)
        self.assertEqual(list(self.root.rglob(".skyuse-launcher-*.tmp")), [])

    def test_modified_link_and_rewritten_receipt_are_never_adopted(self):
        self.invoke("register")
        self.link.write_bytes(b"different shortcut")
        receipt = json.loads(self.marker.read_text(encoding="utf-8"))
        receipt["files"]["entry"] = hashlib.sha256(self.link.read_bytes()).hexdigest()
        self.marker.write_text(json.dumps(receipt), encoding="utf-8")
        self.assertEqual(self.invoke("status")["status"], "changed")
        self.assertEqual(self.invoke("register", code=1)["reason"], "changed")
        self.assertEqual(self.invoke("uninstall", code=1)["reason"], "changed")
        self.assertEqual(self.link.read_bytes(), b"different shortcut")
        self.dialog.assert_called_once_with("error", "changed")
        self.assertFalse(self.invoke("unregister")["registered"])
        self.assertEqual(self.link.read_bytes(), b"different shortcut")

    def test_altered_manifest_target_and_forged_file_list_are_refused(self):
        original = self.marker.read_bytes()
        outside = self.root / "outside.sqlite"
        outside.write_bytes(b"keep")
        receipt = json.loads(original)
        receipt["files"][str(outside)] = hashlib.sha256(b"keep").hexdigest()
        self.marker.write_text(json.dumps(receipt), encoding="utf-8")
        self.assertEqual(self.invoke("register", code=1)["reason"], "receipt")
        self.marker.write_bytes(original)
        (self.home / app.SCRIPT).write_bytes(b"# unexpected replacement")
        self.assertEqual(self.invoke("register", code=1)["reason"], "receipt")
        self.assertIsNone(self.hive.data)
        self.assertEqual(outside.read_bytes(), b"keep")

    def test_legacy_and_foreign_paths_are_not_managed(self):
        other = self.base / "SkydiveLocal"
        other.mkdir()
        (other / "install.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.invoke("register", home=other, code=1)["reason"], "location")
        for action in ("register", "unregister", "uninstall"):
            self.assertEqual(self.invoke(action, code=1)["reason"], "legacy")
        self.original()
        self.assertEqual(self.hive.ops, [])

    def test_no_registration_when_link_is_missing_or_hardlinked(self):
        self.link.unlink()
        self.assertEqual(self.invoke("register", code=1)["reason"], "receipt")
        self.link.write_bytes(self.assets[self.link])
        alias = self.root / "untouched.lnk"
        os.link(self.link, alias)
        self.assertEqual(self.invoke("register", code=1)["reason"], "location")
        self.assertEqual(self.hive.ops, [])
        self.assertEqual(alias.read_bytes(), self.assets[self.link])

    def test_non_windows_status_does_not_read_the_registry(self):
        with patch.object(sys, "platform", "linux"), patch.object(app, "_Registry", side_effect=AssertionError()):
            self.assertEqual(self.invoke("status")["status"], "unsupported")
            self.assertEqual(self.invoke("register", code=1)["reason"], "platform")
        self.original()

    def test_existing_unowned_or_modified_registry_keys_are_never_overwritten(self):
        self.invoke("register")
        original = self.hive.data.copy()
        for change in (
            {"UninstallString": ("not a SkyUse command", self.hive.REG_SZ)},
            {"NoRepair": ("1", self.hive.REG_SZ)},
            {"Unknown": ("other value", self.hive.REG_SZ)},
            {"DisplayVersion": ("4.2.0", self.hive.REG_SZ)},
        ):
            self.hive.data = original | change
            for action in ("register", "unregister", "uninstall"):
                self.assertEqual(self.invoke(action, code=1)["reason"], "registry")
            self.assertEqual(self.hive.data, original | change)
        self.hive.data = original
        self.hive.child_keys = 1
        self.assertEqual(self.invoke("unregister", code=1)["reason"], "registry")
        self.original()

    def test_exclusive_creation_refuses_another_installation_winning_a_race(self):
        def race(*_):
            self.hive.data = {"Foreign": ("keep", self.hive.REG_SZ)}
            return self.hive, False
        with patch.object(app, "_exclusive_key", race):
            self.assertEqual(self.invoke("register", code=1)["reason"], "registry")
        self.assertEqual(self.hive.data, {"Foreign": ("keep", self.hive.REG_SZ)})
        self.original()

    def test_write_failure_rolls_back_only_the_partial_registration(self):
        self.hive.fail_at = "Comments"
        self.assertEqual(self.invoke("register", code=1)["reason"], "access")
        self.assertIsNone(self.hive.data)
        self.original()

    def test_changed_during_confirmation_aborts_before_modifying_any_asset(self):
        self.invoke("register")

        def confirm(stage, *_):
            if stage == "ask":
                self.icon.write_bytes(b"edited")
            return True

        self.dialog.side_effect = confirm
        self.assertEqual(self.invoke("uninstall", code=1)["reason"], "receipt")
        self.assertEqual(self.icon.read_bytes(), b"edited")
        self.assertEqual(self.link.read_bytes(), self.assets[self.link])
        self.assertEqual(self.marker.read_bytes(), self.assets[self.marker])
        self.assertIsNotNone(self.hive.data)

    def test_access_denied_at_registry_removal_restores_owned_assets(self):
        self.invoke("register")
        self.dialog.return_value = True
        self.hive.fail_at = "delete"
        self.assertEqual(self.invoke("uninstall", code=1)["reason"], "access")
        self.assertIsNotNone(self.hive.data)
        self.original()
        self.assertEqual(list(self.root.rglob(".skyuse-launcher-*.tmp")), [])

    def test_invalid_quiet_flags_cannot_skip_the_prompt(self):
        self.invoke("register")
        self.assertEqual(self.invoke("uninstall", "--quiet", code=1)["reason"], "access")
        self.assertIsNotNone(self.hive.data)
        self.original()
        self.dialog.assert_not_called()

    def release(self, version):
        manifest = json.loads(self.install.read_bytes())
        manifest["version"] = version
        self.install.write_text(json.dumps(manifest), encoding="utf-8")

    def test_explicit_registration_refreshes_only_verified_release_metadata(self):
        self.invoke("register")
        previous = self.hive.data.copy()
        operations = self.hive.ops.copy()
        self.release("4.2.0")
        self.assertEqual(self.invoke("status")["version"], "4.1.0")
        self.assertEqual(self.hive.ops, operations)
        self.assertEqual(self.invoke("register")["version"], "4.2.0")
        changed = {k for k, v in self.hive.data.items() if previous[k] != v}
        self.assertEqual(changed, {"DisplayVersion", "SkyUseRecord"})
        self.assertEqual(self.invoke("status")["version"], "4.2.0")
        self.original()

    def test_failed_version_update_rolls_back_old_component(self):
        self.invoke("register")
        previous = self.hive.data.copy()
        self.release("4.2.0")
        self.hive.fail_at = "SkyUseRecord"
        self.assertEqual(self.invoke("register", code=1)["reason"], "access")
        self.assertEqual(self.hive.data, previous)
        self.original()

    def test_failed_cleanup_restores_and_reports_remaining_launcher_files(self):
        self.invoke("register")
        self.dialog.return_value = True
        unlink = Path.unlink

        def deny(path, *args, **kwargs):
            if path.name.startswith(".skyuse-launcher-") and path.parent == self.home:
                raise PermissionError()
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", deny):
            result = self.invoke("uninstall", code=1)
        self.assertEqual(result["reason"], "cleanup")
        self.assertCountEqual(result["leftovers"], ["studio.ico", ".studio-shortcut.json"])
        self.dialog.assert_called_with("error", "cleanup", result["leftovers"])
        self.assertIsNone(self.hive.data)
        self.assertFalse(self.link.exists())
        for path in (self.icon, self.marker):
            self.assertEqual(path.read_bytes(), self.assets[path])
        self.assertEqual(list(self.root.rglob(".skyuse-launcher-*.tmp")), [])

    def test_partial_registration_never_deletes_foreign_writes(self):
        write = self.hive.SetValueEx

        def different_value(*args):
            write(*args)
            self.hive.data["Other"] = ("preserve", self.hive.REG_SZ)
            raise PermissionError()

        with patch.object(self.hive, "SetValueEx", different_value):
            self.assertEqual(self.invoke("register", code=1)["reason"], "changed")
        self.assertEqual(self.hive.data["Other"][0], "preserve")
        self.assertNotIn("delete", self.hive.ops)
        self.original()

    def test_disappeared_shortcut_disables_uninstall_but_allows_removing_the_listing(self):
        self.invoke("register")
        self.link.unlink()
        self.assertFalse(self.invoke("status")["can_uninstall"])
        self.assertEqual(self.invoke("uninstall", code=1)["reason"], "receipt")
        self.assertEqual(self.invoke("unregister")["removed"], ["registration"])
        self.assertIsNone(self.hive.data)
        for path in (self.marker, self.icon):
            self.assertEqual(path.read_bytes(), self.assets[path])

    def test_help_cannot_start_the_uninstaller(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(app.cli(self.home, ["--help"]), 0)
        self.assertIn("launcher [status|register|unregister]", out.getvalue())
        self.assertEqual(self.hive.ops, [])
        self.dialog.assert_not_called()

    def test_redirected_parent_aborts_before_registry_access(self):
        original = Path.lstat
        directory = self.link.parent

        def redirected(path):
            if path == directory:
                return Mock(st_mode=0o040755, st_file_attributes=0x400)
            return original(path)

        with patch.object(Path, "lstat", redirected), patch.object(app, "_Registry", side_effect=AssertionError()):
            self.assertEqual(self.invoke("register", code=1)["reason"], "location")
        self.original()


class NativeCallsTests(unittest.TestCase):
    def test_create_key_disposition_is_checked_without_touching_a_registry(self):
        for disposition, created in [(1, True), (2, False)]:
            library = Mock()

            def create(parent, name, reserved, label, options, access, security, handle, state):
                self.assertEqual((parent, name, options, access), (123, app.KEY, 0, 7))
                handle._obj.value = 4242
                state._obj.value = disposition
                return 0

            library.RegCreateKeyExW.side_effect = create
            with patch.object(app.ctypes, "WinDLL", create=True, return_value=library):
                self.assertEqual(app._exclusive_key(123, 7), (4242, created))

    def test_prompt_defaults_to_no_and_lists_preserved_data_in_both_languages(self):
        for language, phrase in [(0x407, "Datenbanken"), (0x409, "databases")]:
            library = Mock()
            library.GetUserDefaultUILanguage.return_value = language
            library.MessageBoxW.return_value = 7
            with patch.object(app.ctypes, "WinDLL", create=True, return_value=library):
                self.assertFalse(app._dialog("ask"))
            _, message, caption, flags = library.MessageBoxW.call_args.args
            self.assertEqual(caption, app.DISPLAY_NAME)
            self.assertTrue(flags & 0x0100)
            self.assertIn(phrase, message)

    def test_cleanup_warning_lists_only_retained_filenames_in_both_languages(self):
        for language, phrase in [(0x407, "teilweise"), (0x409, "incomplete")]:
            library = Mock()
            library.GetUserDefaultUILanguage.return_value = language
            with patch.object(app.ctypes, "WinDLL", create=True, return_value=library):
                app._dialog("error", "cleanup", ["studio.ico", ".studio-shortcut.json"])
            _, message, caption, flags = library.MessageBoxW.call_args.args
            self.assertEqual((flags, caption), (0x0010, app.DISPLAY_NAME))
            self.assertIn(phrase, message)
            self.assertIn("studio.ico\n.studio-shortcut.json", message)


if __name__ == "__main__":
    unittest.main()
