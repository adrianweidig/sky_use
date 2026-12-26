"""The local Codex preview has a fixed surface and requires no package installer."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import sys
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "distribution"))
import build_codex as preview


class PreviewTests(unittest.TestCase):
    def test_self_contained_preview(self):
        blob = preview.build()
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            names = archive.namelist()
            self.assertEqual(names, sorted([
                "LICENSE", "NOTICE", "assets/skyuse.png", "plugin.json", "mcp.json",
                "server/backend.cjs", "server/contract.cjs", "server/index.cjs", "server/session.cjs",
                "skills/skyuse/SKILL.md",
            ]))
            release = json.loads((preview.ROOT / "package.json").read_bytes())
            self.assertEqual(json.loads(archive.read("plugin.json"))["version"], release["version"])
            self.assertTrue(all(entry.external_attr >> 16 == 0o100644 for entry in archive.infolist()))
            self.assertIn(b"Required Notice: Copyright", archive.read("NOTICE"))
            entry = json.loads(archive.read("mcp.json"))["mcpServers"]["skyuse"]
            self.assertEqual(entry["args"], ["${PLUGIN_ROOT}/server/index.cjs"])
            self.assertEqual(entry["command"], "node")
            self.assertNotIn("env", entry)
            self.assertNotIn("url", entry)
            self.assertIn(b"skyuse_stop", archive.read("skills/skyuse/SKILL.md"))
        self.assertEqual(hashlib.sha256((preview.ROOT / "docs" / preview.VIDEO).read_bytes()).hexdigest(),
                         "aadb031cbc443de024dd37f9e1afbf28b52425b4b6d09d80519428fcb085de43")

    def checkout(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in (*[preview.PACKAGE / p for p in preview.ENTRIES],
                     "package.json", "LICENSE", "LICENSES.md", "COMMERCIAL.md", "docs/" + preview.VIDEO,
                     "docs/media/skyuse-mcp.png", "docs/plugin/index.html", "docs/plugin/privacy.html",
                     "docs/plugin/terms.html", "docs/plugin/support.html"):
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes((preview.ROOT / name).read_bytes())
        return root

    def test_release_mismatch_rejected_before_packaging(self):
        root = self.checkout()
        package = root / "package.json"
        release = json.loads(package.read_bytes())
        release["version"] = "4.6.0"
        package.write_text(json.dumps(release), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"must match package\.json"):
            preview.build(root)

    def test_rebuild_ignores_extra_files_and_refuses_a_link(self):
        root = self.checkout()
        (root / preview.PACKAGE / "personal.txt").write_text("Private", encoding="utf-8")
        self.assertEqual(preview.build(), preview.build(root))
        module = root / preview.PACKAGE / "server/session.cjs"
        module.rename(root / "old.cjs")
        with self.assertRaises(ValueError):
            preview.build(root)
        try:
            module.symlink_to(root / "old.cjs")
        except OSError:
            self.skipTest("Local symlinks unavailable")
        with self.assertRaises(ValueError):
            preview.build(root)

    def test_server_change_and_missing_review_case(self):
        files = preview.payload()
        for key in ("env", "url"):
            spec = json.loads(files["mcp.json"])
            spec["mcpServers"]["skyuse"][key] = "unexpected"
            with self.assertRaises(ValueError):
                preview.validate({**files, "mcp.json": json.dumps(spec).encode()})
        plugin = json.loads(files["plugin.json"])
        plugin["extensions"]["com.openai"]["review"]["test_cases"]["negative"].pop()
        with self.assertRaises(ValueError):
            preview.validate({**files, "plugin.json": json.dumps(plugin).encode()})

    def test_check_modified_archive_and_no_clobber(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Example preview.zip"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            preview.main([str(path)])
            preview.main(["--check", str(path)])
            path.write_bytes(b"keep")
            with self.assertRaises(SystemExit):
                preview.main(["--check", str(path)])
            with self.assertRaises(SystemExit):
                preview.main([str(path)])
        self.assertEqual(path.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
