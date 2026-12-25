"""Offline provenance and transaction tests. No checkout, network, model or GUI."""
from __future__ import annotations

from argparse import Namespace
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import freefall_upstream as updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.vendor = self.root / updater.VENDOR
        self.vendor.mkdir(parents=True)
        self.first = "a" * 40
        self.next = "b" * 40
        shared = {"src/freefall/ui.py": b"one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\nnine\nten\n",
                  "pyproject.toml": b'[project]\nversion="0.1.0"\n', "LICENSE": b"example"}
        self.old = updater.Source(self.first, shared, [])
        self.new = updater.Source(self.next, {
            **shared, "src/freefall/ui.py": shared["src/freefall/ui.py"].replace(b"one", b"first"),
            "tests/test_more.py": b"new upstream test\n",
        }, [])
        self.files = {**shared, "src/freefall/ui.py": shared["src/freefall/ui.py"].replace(b"ten", b"local"),
                      "LICENSE-Dexter": b"fixture", "SKYUSE.md": self.first.encode(),
                      "src/freefall/decide/skyuse.py": b"adapter without trailing newline"}
        for name, raw in self.files.items():
            dest = self.vendor / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
        (self.vendor / updater.INDEX).write_bytes(updater.encode(self.files, self.first))
        (self.root / "LICENSES.md").write_text(self.first, encoding="utf-8")
        (self.root / "docs").mkdir()
        (self.root / "docs/freefall-coverage.md").write_text(
            self.first + "\n" + updater.coverage(self.old), encoding="utf-8")
        self.enterContext(patch.object(updater, "FIXED", {k: updater.sha(self.files[k])
                                                          for k in ("LICENSE", "LICENSE-Dexter")}))
        self.enterContext(patch.object(updater, "read_source", side_effect=lambda _, commit:
                                       {self.first: self.old, self.next: self.new}[commit]))

    def run_action(self, action, **opts):
        settings = dict(action=action, source=self.root, fetch=False, revision=self.next, resolved=None)
        return updater.execute(self.root, Namespace(**{**settings, **opts}))

    def tree(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_record_replay_preview_and_update(self):
        self.run_action("record")
        initial = self.tree()
        preview = self.run_action("plan")
        self.assertEqual(self.tree(), initial)
        result = self.run_action("apply")
        self.assertEqual(result["snapshot_sha256"], preview["snapshot_sha256"])
        data = (self.vendor / "src/freefall/ui.py").read_bytes()
        self.assertTrue(data.startswith(b"first\n") and data.endswith(b"local\n"))
        self.assertEqual(self.run_action("check")["revision"], self.next)
        self.assertEqual(self.run_action("check", source=None)["verified"], "snapshot")
        self.assertNotIn(self.first, (self.root / "docs/freefall-coverage.md").read_text())
        self.assertIn(self.next.encode(), (self.vendor / "SKYUSE.md").read_bytes())
        self.assertNotIn("tests/test_more.py", json.loads((self.vendor / updater.INDEX).read_bytes())["files"])
        final = self.tree()
        self.run_action("record")
        self.assertEqual(self.tree(), final)

    def test_conflict_requires_review_and_keeps_every_file(self):
        self.run_action("record")
        self.new.files["src/freefall/ui.py"] = self.old.files["src/freefall/ui.py"].replace(b"ten", b"theirs")
        before = self.tree()
        with self.assertRaisesRegex(updater.Review, "Conflicts"):
            self.run_action("apply")
        self.assertEqual(self.tree(), before)
        fix = self.root / "resolved/src/freefall/ui.py"
        fix.parent.mkdir(parents=True)
        fix.write_bytes(b"reviewed\n")
        self.run_action("apply", resolved=self.root / "resolved")
        self.assertEqual((self.vendor / "src/freefall/ui.py").read_bytes(), b"reviewed\n")

    def test_require_the_reviewed_plan_digest(self):
        self.run_action("record")
        before = self.tree()
        expected = self.run_action("plan")["snapshot_sha256"]
        self.new.files["src/freefall/unreviewed.py"] = b"extra\n"
        with self.assertRaisesRegex(updater.Review, "reviewed plan"):
            self.run_action("apply", expect=expected)
        self.assertEqual(self.tree(), before)

    def test_staged_bytes_and_every_live_destination_are_checked_first(self):
        before = self.tree()
        writes = {"new-file.md": (None, b"example"), "LICENSES.md": (b"incorrect", b"new")}
        with self.assertRaisesRegex(updater.Review, "Concurrent"):
            updater.publish(self.root, writes)
        self.assertEqual(self.tree(), before)
        original = Path.write_bytes

        def corrupt(path, data):
            return original(path, b"changed" if path.name == "new-1" else data)

        writes["LICENSES.md"] = (before["LICENSES.md"], b"new")
        with patch.object(Path, "write_bytes", corrupt), self.assertRaisesRegex(updater.Review, "Staged"):
            updater.publish(self.root, writes)
        self.assertEqual(self.tree(), before)

    def test_unrecorded_edits_and_modified_patch_are_preserved(self):
        self.run_action("record")
        path = self.vendor / "src/freefall/ui.py"
        path.write_bytes(b"important local edit\n")
        before = self.tree()
        with self.assertRaisesRegex(updater.Review, "Unrecorded"):
            self.run_action("apply")
        self.assertEqual(self.tree(), before)
        self.run_action("record")
        self.assertIn(path.read_bytes(), (self.root / updater.PATCH).read_bytes())
        (self.root / updater.PATCH).write_bytes(b"unknown edit\n")
        with self.assertRaisesRegex(updater.Review, "patch"):
            self.run_action("check", source=None)

    def test_license_paths_audio_and_assets(self):
        for name in (*updater.AUDIO, "assets/example.png", ".github/workflows/unknown.yml", "docs/robots.txt"):
            self.assertFalse(updater.included(name))
        for bad in ("../file.py", "/unsafe", "src/a/../../file.py", r"src\a.py", ".git/config",
                    "src/CON.py", "tests/fixtures/new.wav", "app/extra.bin"):
            with self.assertRaises(updater.Review):
                updater.included(bad)
        for files in ({"LICENSE": b"changed"}, {"src/p.py": b"\x00"}, {"src/p.py": b"", "src/P.py": b""}):
            with self.assertRaises(updater.Review):
                updater.validate_files(files)
        with self.assertRaises(updater.Review):
            updater.revision("main")

    def test_late_write_failure_restores_modified_and_new_paths(self):
        first = self.root / "LICENSES.md"
        second = self.root / "docs/freefall-coverage.md"
        before = self.tree()
        original = Path.replace

        def replace(path, target):
            if target == second:
                raise PermissionError("locked fixture")
            return original(path, target)

        with patch.object(Path, "replace", replace), self.assertRaises(PermissionError):
            updater.publish(self.root, {"LICENSES.md": (first.read_bytes(), b"updated"),
                                        "new/sub/entry.py": (None, b"example"),
                                        "docs/freefall-coverage.md": (second.read_bytes(), b"new")})
        self.assertEqual(self.tree(), before)
        self.assertFalse((self.root / "new").exists())


if __name__ == "__main__":
    unittest.main()
