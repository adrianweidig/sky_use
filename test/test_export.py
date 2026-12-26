import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_export import check_content, reject_path


class ExportBoundaries(unittest.TestCase):
    def test_device_state_does_not_ship(self):
        for name in (".env", ".env.local", "profiles/a.DB-journal", "skyuse.sqlite3-shm",
                     "old.sqlite3.bak", "skyuse.db-wal", "data/managed-install.json",
                     "learning/apps.json", "decision.json", "plugins/../outside", "logs/usage.log",
                     "SkyUse/live-voice.json", "tmp/.live-voice-child.tmp",
                     "SkyUse/diagnostics/live-20260101-152400-945012-abcdef012345.json",
                     "SkyUse/diagnostics/.live-inprogress", "diagnostics/live.off",
                     "SkyUse/voice-words.json", "tmp/.voice-words-current",
                     "SkyUse/studio-recognizer.json", "SkyUse/.studio-recognizer-unsaved",
                     "SkyUse/studio-planner.json", "SkyUse/.studio-planner-unsaved",
                     "SkyUse/wake-pattern.json", "SkyUse/.wake-pattern-unsaved.tmp"):
            with self.subTest(name=name):
                self.assertTrue(reject_path(name))
        self.assertFalse(reject_path("scripts/skydive_pipeline/memory_store.py"))

    def test_binary_and_private_headers_without_showing_content(self):
        self.assertEqual(check_content(b"SQLite format " + b"3\x00"), "database header")
        marker = b"-----BEGIN " + b"PRIVATE KEY-----"
        self.assertEqual(check_content(b"prefix\n" + marker), "private key")

    def test_long_line_and_late_marker(self):
        document = b'["' + (b"a" * 800_000) + b'"]'
        self.assertIsNone(check_content(document))
        trace = b"codex-clipboard-" + b"00000000-" + b"0000-" * 3 + b"000000000000.png"
        self.assertEqual(check_content(document + trace), "a local clipboard reference")
