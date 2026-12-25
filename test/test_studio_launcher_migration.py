"""Managed Windows shortcut transfers in a disposable tree. No Shell, registry or UI access."""
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "scripts"))
from skydive_pipeline import studio_launcher as launcher


class ManagedShortcutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.base = self.root / "Local"
        self.old = self.base / "SkydiveLocal"
        self.new = self.base / "SkyUse"
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.base),
                                                 "APPDATA": str(self.root / "Roaming")}))
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.image = self.enterContext(patch.object(launcher, "_image", return_value=b"old-icon"))
        self.linker = self.enterContext(patch.object(launcher, "_windows_link", side_effect=self.build))
        self.runtime(self.old, "install.json")
        self.runtime(self.new, "managed-install.json")
        self.invoke(self.old, "install")
        self.image.return_value = b"new-icon"
        self.linker.reset_mock()
        self.entry, _ = launcher._layout(self.new)
        self.assertTrue(self.entry.is_relative_to(self.root))
        self.marker = self.new / ".studio-shortcut.json"
        self.source = self.old / self.marker.name
        self.original = self.entry.read_bytes()

    @staticmethod
    def build(home, argv, icon):
        return json.dumps([str(home),argv,str(icon),launcher.IDENTIFIER]).encode("utf-8")

    def runtime(self, home, name):
        python = home / "pipeline-venv/Scripts/pythonw.exe"
        python.parent.mkdir(parents=True)
        python.write_bytes(b"fixture only")
        python.chmod(0o700)
        script = home / "scripts/skyuse_studio.py"
        script.parent.mkdir()
        script.write_bytes(home.name.encode("ascii"))
        digest = hashlib.sha256(script.read_bytes()).hexdigest().upper()
        (home / name).write_text(json.dumps({str(script): digest}), encoding="utf-8")

    def invoke(self, home, action, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(launcher.cli(home,[action]),code,out.getvalue())
        return json.loads(out.getvalue())

    def test_explicit_canonical_install_replaces_and_retires_old_ownership(self):
        original_record = self.source.read_bytes()
        self.assertEqual(self.invoke(self.new,"status")["status"],"conflict")
        self.invoke(self.new,"remove",1)
        self.linker.assert_not_called()
        self.assertEqual(self.entry.read_bytes(),self.original)
        self.assertTrue(self.invoke(self.new,"install")["installed"])
        target, argv, icon, app = json.loads(self.entry.read_bytes())
        self.assertEqual(target,str(self.new))
        self.assertEqual(argv,[str(self.new / "pipeline-venv/Scripts/pythonw.exe"),
                               "-I","-B","-X","utf8",str(self.new / "scripts/skyuse_studio.py")])
        self.assertEqual((icon,app),(str(self.new / "studio.ico"),launcher.IDENTIFIER))
        self.assertEqual(json.loads(self.marker.read_bytes())["app_id"],app)
        self.assertEqual((self.new / "studio.ico").read_bytes(),b"new-icon")
        self.assertEqual((self.old / "studio.ico").read_bytes(),b"old-icon")
        self.assertEqual(self.source.read_bytes(),original_record)
        self.assertEqual(self.invoke(self.old,"status")["status"],"conflict")
        self.invoke(self.old,"remove",1)
        self.invoke(self.old,"install",1)
        self.assertTrue(self.invoke(self.new,"install")["installed"])
        self.linker.assert_called_once()
        self.assertEqual(list(self.entry.parent.iterdir()),[self.entry])

    def test_pre_appid_receipt_can_transfer_but_unknown_appid_cannot(self):
        record = json.loads(self.source.read_bytes())
        record["app_id"] = "Example.Other"
        self.source.write_text(json.dumps(record),encoding="utf-8")
        self.invoke(self.new,"install",1)
        self.linker.assert_not_called()
        record.pop("app_id")
        self.source.write_text(json.dumps(record),encoding="utf-8")
        self.assertTrue(self.invoke(self.new,"install")["installed"])
        self.assertEqual(json.loads(self.marker.read_bytes())["app_id"],launcher.IDENTIFIER)

    def test_modified_files_or_receipts_are_never_claimed(self):
        for path in (self.old / "install.json", self.new / "managed-install.json", self.source,
                     self.old / "studio.ico", self.old / "scripts/skyuse_studio.py",
                     self.new / "scripts/skyuse_studio.py", self.entry):
            original = path.read_bytes()
            with self.subTest(path=path.name):
                path.write_bytes(b"customized")
                self.invoke(self.new,"install",1)
                self.assertEqual(path.read_bytes(),b"customized")
                self.assertFalse(self.marker.exists())
                path.write_bytes(original)
        self.linker.assert_not_called()
        self.assertEqual(self.entry.read_bytes(),self.original)

    def test_neither_other_locations_nor_regular_installs_can_claim_the_link(self):
        other = self.base / "SkyUse-other"
        self.runtime(other,"managed-install.json")
        self.invoke(other,"install",1)
        for path in (self.new / "install.json", self.new / "studio.ico", self.marker):
            path.write_bytes(b"existing")
            self.invoke(self.new,"install",1)
            self.assertEqual(path.read_bytes(),b"existing")
            path.unlink()
        (self.new / "managed-install.json").unlink()
        self.invoke(self.new,"install",1)
        self.linker.assert_not_called()
        self.assertEqual(self.entry.read_bytes(),self.original)

    def test_ambiguous_mapping_or_hardlink_cannot_prove_ownership(self):
        receipt = self.old / "install.json"
        data = receipt.read_bytes()
        receipt.write_bytes(data[:-1] + b"," + data[1:])
        self.invoke(self.new,"install",1)
        receipt.write_bytes(data)
        os.link(self.entry,self.root / "another.bin")
        self.invoke(self.new,"install",1)
        self.linker.assert_not_called()
        self.assertEqual(self.entry.read_bytes(),self.original)

    def test_race_or_identical_payload_keeps_the_existing_link(self):
        self.linker.side_effect = lambda *_: self.original
        self.invoke(self.new,"install",1)
        self.assertEqual(self.entry.read_bytes(),self.original)
        def change(*_):
            self.entry.write_bytes(b"user modification")
            return b"new payload"
        self.linker.side_effect = change
        self.invoke(self.new,"install",1)
        self.assertEqual(self.entry.read_bytes(),b"user modification")
        self.assertFalse(self.marker.exists())

    def test_revalidates_parked_file_and_restores_last_second_modification(self):
        rename = Path.rename
        def change(path, target):
            result = rename(path, target)
            if path == self.entry:
                target.write_bytes(b"intervening edit")
            return result
        with patch.object(Path,"rename",change):
            self.invoke(self.new,"install",1)
        self.assertEqual(self.entry.read_bytes(),b"intervening edit")
        self.assertFalse(self.marker.exists())
        self.assertEqual(list(self.entry.parent.iterdir()),[self.entry])

    def test_receipt_write_failure_restores_unchanged_source(self):
        open_path = Path.open
        def refuse(path, mode="r", *args, **kwargs):
            if path == self.marker and mode == "xb":
                raise PermissionError
            return open_path(path,mode,*args,**kwargs)
        with patch.object(Path,"open",refuse):
            self.invoke(self.new,"install",1)
        self.assertEqual(self.entry.read_bytes(),self.original)
        self.assertTrue(self.invoke(self.old,"status")["installed"])
        self.assertFalse((self.new / "studio.ico").exists())
        self.assertFalse(self.marker.exists())
        self.assertEqual(list(self.entry.parent.iterdir()),[self.entry])
