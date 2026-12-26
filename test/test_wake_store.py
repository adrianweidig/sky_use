"""Synthetic wake features and isolated directories only."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import live_voice, wake_store as store


def samples(count=10, frames=8, width=16, value=0):
    return [[[value] * width for _ in range(frames)] for _ in range(count)]


class WakeStore(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "SkyUse"
        self.file = self.root / "wake-pattern.json"
        self.settings = self.root / "live-voice.json"
        self.path = self.enterContext(patch.object(live_voice, "settings_path", return_value=self.settings))
        self.data = samples()

    def rejected(self, operation, *args, **kwargs):
        with self.assertRaises(ValueError) as caught:
            operation(*args, **kwargs)
        self.assertEqual(str(caught.exception), "invalid_wake_profile")
        self.assertIsNone(caught.exception.__context__)

    def blocked(self, root):
        self.rejected(store.load, "Jarvis", root=root)
        self.rejected(store.save, "Jarvis", self.data, root=root)
        self.rejected(store.forget, root=root)
        self.assertFalse(store.has("Jarvis", root=root))
        self.assertFalse(store.exists(root=root))

    def test_short_bank_round_trips_but_partial_sequences_do_not_replace_it(self):
        store.save("Orbit", self.data[:5])
        self.assertEqual(len(store.load("Orbit")), 5)
        for n in (4,6,7,8,9):
            self.rejected(store.save, "Orbit", self.data[:n])
        self.assertEqual(len(store.load("Orbit")), 5)
        self.assertIsNone(store.load("Another word"))

    def test_missing_profile_does_not_create_directories_or_touch_preferences(self):
        self.assertFalse(store.exists())
        self.assertFalse(store.has("Jarvis"))
        self.assertIsNone(store.load("Jarvis"))
        store.forget()
        self.assertFalse(self.root.exists())

    def test_exact_unicode_word_and_immutable_quantized_features_only(self):
        self.data[0][0] = [-127, 127] * 8
        self.data[1] = [[n] * 16 for n in range(128)]
        store.save("Café Straße", self.data)
        self.assertEqual(list(self.root.iterdir()), [self.file])
        obj = json.loads(self.file.read_bytes())
        digest = hashlib.sha256("café strasse".encode()).hexdigest()
        self.assertEqual(obj, {"digest": digest, "samples": self.data})
        self.assertTrue(store.exists())
        self.assertTrue(store.has("CAFE\u0301 STRASSE"))
        self.assertFalse(store.has("Cafe Strasse"))
        self.assertIsNone(store.load("Café  Straße"))
        self.data[0][0][0] = 60
        saved = store.load("Café Straße")
        for item in (saved, saved[0], saved[0][0]):
            self.assertIs(type(item), tuple)
        self.assertEqual(saved[0][0][0], -127)
        self.assertEqual(saved[1][-1], (127,) * 16)
        if os.name == "posix":
            self.assertEqual(self.root.stat().st_mode & 0o077, 0)
            self.assertEqual(self.file.stat().st_mode & 0o077, 0)

    def test_root_override_replaces_and_forgets_only_one_profile(self):
        self.root.mkdir()
        self.settings.write_bytes(b"untouched")
        self.path.side_effect = AssertionError
        self.assertIsNone(store.save("Jarvis", self.data, root=self.root))
        store.save("Nova", samples(frames=128, value=-127), root=str(self.root))
        self.assertTrue(store.exists(root=self.root))
        self.assertLessEqual(self.file.stat().st_size, 128 * 1024)
        self.assertTrue(store.has("Nova", root=self.root))
        self.assertIsNone(store.load("Jarvis", root=self.root))
        self.assertEqual(len(store.load("NOVA", root=self.root)[-1]), 128)
        store.forget(root=self.root)
        store.forget(root=self.root)
        self.assertFalse(store.exists(root=self.root))
        self.assertEqual(list(self.root.iterdir()), [self.settings])
        self.assertEqual(self.settings.read_bytes(), b"untouched")
        self.path.assert_not_called()

    def test_invalid_word_or_feature_never_overwrites_good_profile(self):
        store.save("Jarvis", self.data)
        original = self.file.read_bytes()
        for word in (True, None, "Stop", " Jarvis", "Jarvis.", "A", "A"*41, "Bad\nWord"):
            self.rejected(store.save, word, self.data)
            self.rejected(store.load, word)
            self.assertFalse(store.has(word))
        for bad in (None, b"wave", samples(count=9), samples(count=11), samples(frames=7),
                    samples(frames=129), samples(width=15), samples(width=17), [b"x"*8] * 10):
            self.rejected(store.save, "Nova", bad)
        for bad in (True, False, 1., float("nan"), float("inf"), -128, 128, None, [], {}, "1"):
            self.data[-1][-1][-1] = bad
            self.rejected(store.save, "Nova", self.data)
        self.assertEqual(self.file.read_bytes(), original)

    def test_rejects_malformed_duplicate_extra_or_unbounded_input_without_disclosure(self):
        store.save("Nova", self.data)
        raw = self.file.read_bytes()
        for bad in (b"", b"\xff", b'{"private":', b"[" * 1500 + b"]" * 1500,
                    raw + b" " * (128*1024), raw.replace(b'"digest":"', b'"digest":"X', 1),
                    b'{"digest":"duplicate",' + raw[1:], b'{"grant":true,' + raw[1:],
                    raw.replace(b"[0,", b"[false,", 1), raw.replace(b"[0,", b"[NaN,", 1),
                    raw.replace(b"[0,", b"[128,", 1)):
            self.file.write_bytes(bad)
            # A different requested word does not mask a malformed record.
            self.blocked(self.root)
            self.assertEqual(self.file.read_bytes(), bad)

    def test_relative_parent_and_hardlinked_file_are_blocked(self):
        self.blocked(Path("relative"))
        self.blocked(self.home / ".." / "outside")
        store.save("Jarvis", self.data)
        other = self.home / "other.json"
        os.link(self.file, other)
        self.blocked(self.root)
        self.assertTrue(self.file.samefile(other))

    def test_parent_and_leaf_symlinks_or_windows_reparse_points_are_blocked(self):
        store.save("Jarvis", self.data)
        lstat = Path.lstat
        for node in (self.home, self.root, self.file):
            for reparse in (False, True):
                def redirected(path):
                    actual = lstat(path)
                    if path != node:
                        return actual
                    return SimpleNamespace(st_mode=actual.st_mode if reparse else stat.S_IFLNK,
                                           st_file_attributes=0x400 if reparse else 0,
                                           st_size=actual.st_size, st_nlink=1)

                with patch.object(Path, "lstat", redirected):
                    self.blocked(self.root)
        self.assertTrue(store.has("Jarvis"))

    def test_read_checks_the_open_descriptor_before_accepting_data(self):
        store.save("Jarvis", self.data)
        other = self.home / "other.json"
        other.write_bytes(self.file.read_bytes())
        other.chmod(0o600)
        opened = os.open
        with patch.object(os, "open", side_effect=lambda file, flags: opened(other, flags)):
            self.rejected(store.load, "Jarvis")

    def test_failed_flush_or_replace_preserves_the_original_and_removes_only_the_temp(self):
        store.save("Jarvis", self.data)
        original = self.file.read_bytes()
        for operation in ("fsync", "replace"):
            with patch.object(os, operation, side_effect=PermissionError("private path")) as blocked:
                self.rejected(store.save, "Nova", self.data)
            blocked.assert_called_once()
            if operation == "replace":
                temporary, destination = blocked.call_args.args
                self.assertEqual(destination, self.file)
                self.assertEqual(temporary.parent, self.root)
                self.assertTrue(temporary.match(".wake-pattern-*.tmp"))
            self.assertEqual(self.file.read_bytes(), original)
            self.assertEqual(list(self.root.iterdir()), [self.file])

    def test_concurrent_change_is_not_overwritten(self):
        store.save("Jarvis", self.data)
        with patch.object(os, "fsync", side_effect=lambda _: self.file.write_bytes(b"another writer")):
            self.rejected(store.save, "Nova", self.data)
        self.assertEqual(self.file.read_bytes(), b"another writer")
        self.assertEqual(list(self.root.iterdir()), [self.file])


if __name__ == "__main__":
    unittest.main()
