"""Exercise Studio's recognizer preference in temporary profiles only."""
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
from skydive_pipeline import studio_i18n, studio_recognizer as selection
from skydive_pipeline.studio_commands import BUNDLED_STT


class Preference(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        roots = {name: str(self.home) for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_STATE_HOME")}
        self.enterContext(patch.dict(os.environ, roots, clear=True))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.file = selection.path()
        self.assertTrue(self.file.is_relative_to(self.home))
        self.assertEqual(self.file, studio_i18n._file().with_name("studio-recognizer.json"))

    def rejected(self, spec):
        with self.assertRaises(ValueError) as caught:
            selection.save(spec)
        self.assertEqual(str(caught.exception), "invalid_studio_recognizer")
        self.assertIsNone(caught.exception.__context__)

    def test_explicit_choice_round_trip_and_reset(self):
        self.assertEqual(selection.load(), "")
        self.assertIsNone(selection.save(""))
        self.assertFalse(self.file.parent.exists())
        for spec in BUNDLED_STT:
            self.assertIsNone(selection.save(spec))
            self.assertEqual(selection.load(), spec)
            self.assertEqual(json.loads(self.file.read_bytes()), {"recognizer": spec})
            if os.name == "posix":
                self.assertEqual(self.file.stat().st_mode & 0o077, 0)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])
        language = studio_i18n._file()
        language.write_bytes(b"x" * 129)
        self.assertEqual(selection.load(), BUNDLED_STT[-1])
        selection.save("")
        self.assertEqual(selection.load(), "")
        self.assertFalse(self.file.exists())
        self.assertEqual(language.read_bytes(), b"x" * 129)

    def test_no_aliases_or_external_recognizers(self):
        selection.save(BUNDLED_STT[0])
        for spec in (None, False, [], 0, "auto", " ", "WHISPER:SMALL", "private/path", BUNDLED_STT[0] + " "):
            self.rejected(spec)
        self.assertEqual(selection.load(), BUNDLED_STT[0])

    def test_malformed_or_ambiguous_preferences_do_not_select_or_repair(self):
        self.file.parent.mkdir(parents=True)
        for raw in (b"", b"\xff", b"[]", b'{"recognizer":null}', b'{"recognizer":"remote"}',
                    b'{"recognizer":"whisper:small","other":1}',
                    b'{"recognizer":"whisper:small","recognizer":"parakeet:v3"}',
                    b'{"recognizer":"whisper:small"}' + b" " * 128):
            self.file.write_bytes(raw)
            self.assertEqual(selection.load(), "")
            self.assertEqual(self.file.read_bytes(), raw)

    def test_hardlinked_file_is_never_read_replaced_or_deleted(self):
        selection.save(BUNDLED_STT[0])
        other = self.home / "other.json"
        os.link(self.file, other)
        self.assertEqual(selection.load(), "")
        self.rejected(BUNDLED_STT[1])
        self.rejected("")
        self.assertTrue(self.file.samefile(other))

    def test_reparse_point_and_substituted_file_are_rejected(self):
        selection.save(BUNDLED_STT[0])
        other = self.home / "other.json"
        other.write_bytes(self.file.read_bytes())
        with patch.object(os, "fstat", return_value=other.stat()):
            self.assertEqual(selection.load(), "")
        original = Path.lstat

        def redirected(path):
            if path == self.file.parent:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
            return original(path)

        with patch.object(Path, "lstat", redirected):
            self.assertEqual(selection.load(), "")
            self.rejected(BUNDLED_STT[1])
            self.rejected("")
        self.assertEqual(selection.load(), BUNDLED_STT[0])

    def test_failed_or_racing_replacement_leaves_no_temporary_file(self):
        selection.save(BUNDLED_STT[0])
        with patch.object(os, "replace", side_effect=PermissionError("private path")) as replace:
            self.rejected(BUNDLED_STT[1])
        temp, target = replace.call_args.args
        self.assertTrue(temp.name.startswith(".studio-recognizer-"))
        self.assertEqual(temp.parent, self.file.parent)
        self.assertEqual(target, self.file)
        self.assertEqual(selection.load(), BUNDLED_STT[0])
        with patch.object(os, "fsync", side_effect=lambda _: self.file.write_bytes(b"changed")):
            self.rejected(BUNDLED_STT[1])
        self.assertEqual(self.file.read_bytes(), b"changed")
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])

    def test_cleanup_does_not_remove_a_substituted_file(self):
        other = self.home / "other.json"
        other.write_bytes(b"other")
        real_replace = os.replace

        def substitute(temp, target):
            real_replace(other, temp)
            raise PermissionError("private path")

        with patch.object(os, "replace", side_effect=substitute) as replace:
            self.rejected(BUNDLED_STT[0])
        self.assertFalse(self.file.exists())
        self.assertEqual(replace.call_args.args[0].read_bytes(), b"other")


if __name__ == "__main__":
    unittest.main()
