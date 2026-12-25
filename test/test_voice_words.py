"""Private temporary vocabulary and synthetic recognizer output. No audio or user profiles."""
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
import skyuse_dictate as draft
from skydive_pipeline import live_voice, voice_words as words


class Isolated:
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        roots = {name: str(self.home) for name in (
            "HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_STATE_HOME", "XDG_CONFIG_HOME",
        )}
        self.enterContext(patch.dict(os.environ, roots, clear=True))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.file = words.path()
        self.assertTrue(self.file.is_relative_to(self.home))
        self.assertEqual(self.file, live_voice.settings_path().with_name("voice-words.json"))

    def rejected(self, operation, *args):
        with self.assertRaises(ValueError) as caught:
            operation(*args)
        self.assertEqual(str(caught.exception), "invalid_voice_words")
        self.assertIsNone(caught.exception.__context__)


class Preferences(Isolated, unittest.TestCase):
    def test_normalization_and_first_spelling_without_freefall(self):
        values = ["  Cafe\u0301    Nord ", "CAFÉ NORD", "Straße", "STRASSE", "C++", "3D, West", "語彙"]
        expected = ("Café Nord", "Straße", "C++", "3D, West", "語彙")
        with patch.dict(sys.modules, {"freefall": None, "freefall.audio": None}):
            self.assertEqual(words.read(), ())
            self.assertEqual(words.save([]), ())
            self.assertFalse(self.file.exists())
            self.assertEqual(words.validate(values), expected)
            self.assertEqual(words.save(tuple(values)), expected)
            self.assertEqual(words.read(), expected)
        self.assertEqual(json.loads(self.file.read_text("utf-8")), list(expected))
        self.assertIn("Café", self.file.read_text("utf-8"))
        if os.name == "posix":
            self.assertEqual(self.file.stat().st_mode & 0o077, 0)
        other = self.file.with_name("live-voice.json")
        other.write_bytes(b"untouched")
        self.assertEqual(words.save(("Term",)), ("Term",))
        self.assertEqual(words.read(), ("Term",))
        self.assertEqual(words.save(()), ())
        self.assertEqual(list(self.file.parent.iterdir()), [other])
        self.assertEqual(other.read_bytes(), b"untouched")

    def test_bounds_and_unreadable_values_cannot_replace_the_last_good_list(self):
        full = tuple(f"{i:016}" for i in range(64))
        self.assertEqual(words.save(full), full)
        self.assertEqual(words.validate(["x" * 64]), ("x" * 64,))
        invalid = [None, "term", {"term": True}, [None], [False], [{}], ["x" * 65],
                   [*full, "A"], [*full[:-1], "x" * 17]]
        invalid.extend([[value] for value in ("", "   ", "###", "\tTest", "A\nB", "A\rB", "A\0B",
                                               "A\u200bB", "A\u202eB", "A\ud800B", "<voice>")])
        for value in invalid:
            with self.subTest(value=repr(value)[:20]):
                self.rejected(words.save, value)
        self.assertEqual(words.read(), full)

    def test_corruption_blocks_read_overwrite_and_deletion_without_disclosure(self):
        self.file.parent.mkdir(parents=True)
        for raw in (b"", b"\xff", b'["private"', b'{"words":[]}', b'["private",true]', b'["one\\ntwo"]',
                    b"[" * 1500 + b"]" * 1500, b"[]" + b" " * 16384):
            self.file.write_bytes(raw)
            self.rejected(words.read)
            self.rejected(words.save, ["replacement"])
            self.rejected(words.save, [])
            self.assertEqual(self.file.read_bytes(), raw)

    def test_hardlinked_file_is_never_used_or_removed(self):
        words.save(["One"])
        other = self.home / "original.json"
        os.link(self.file, other)
        self.rejected(words.read)
        self.rejected(words.save, [])
        self.rejected(words.save, ["Two"])
        self.assertTrue(self.file.samefile(other))
        self.assertEqual(json.loads(other.read_bytes()), ["One"])

    def test_redirected_parent_and_substituted_file_are_rejected(self):
        words.save(["Term"])
        other = self.home / "other.json"
        other.write_bytes(self.file.read_bytes())
        with patch.object(os, "fstat", return_value=other.stat()):
            self.rejected(words.read)
        original = Path.lstat

        def redirected(path):
            if path == self.file.parent:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
            return original(path)

        with patch.object(Path, "lstat", redirected):
            self.rejected(words.read)
            self.rejected(words.save, ["Other"])
        self.assertEqual(words.read(), ("Term",))

    def test_failed_or_racing_replace_keeps_the_other_file_and_removes_staging(self):
        words.save(["First"])
        with patch.object(os, "replace", side_effect=PermissionError("private path")):
            self.rejected(words.save, ["Second"])
        self.assertEqual(words.read(), ("First",))
        with patch.object(os, "fsync", side_effect=lambda _: self.file.write_bytes(b"broken")):
            self.rejected(words.save, ["New"])
        self.assertEqual(self.file.read_bytes(), b"broken")
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])


class Dictation(Isolated, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        try:
            from freefall.audio import early, local_speech, utterance
        except ModuleNotFoundError as e:
            self.skipTest("Missing optional dependency " + str(e.name))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch.object(local_speech, "problem", return_value=None))
        self.recognize = self.enterContext(patch.object(local_speech, "_run"))
        self.enterContext(patch.object(asyncio, "to_thread", side_effect=lambda fn, *a: fn(*a)))
        self.enterContext(patch.object(utterance, "heard_speech", return_value=True))
        self.enterContext(patch.object(draft, "wav_input", return_value=(b"synthetic", 16000)))
        self.mic = self.enterContext(patch.object(draft, "microphone", side_effect=AssertionError))
        self.early = self.enterContext(patch.object(early, "EarlyTranscriber")).return_value
        self.profile = self.home / ".config" / "freefall" / "config.toml"
        self.profile.parent.mkdir(parents=True)

    async def test_full_lists_remain_independent_with_no_argument_or_environment_export(self):
        profile = [f"Profile{i:02}" for i in range(64)]
        personal = [f"Studio{i:02}" for i in range(64)]
        self.profile.write_text('stt_language="de-AT"\nstt_custom_words=' + json.dumps(profile), encoding="utf-8")
        words.save(personal)
        self.recognize.return_value = "profile00 profile63 studio00 studio63"
        before = dict(os.environ)
        logs = io.StringIO()
        with contextlib.redirect_stdout(logs), contextlib.redirect_stderr(logs):
            self.assertEqual(draft.speech_settings(), ("de", tuple(profile)))
            text = await draft.transcribe("whisper:small", "fixture.wav")
        self.assertEqual(text, "Profile00 Profile63 Studio00 Studio63")
        self.assertNotIn("Studio00", str(self.recognize.call_args))
        self.assertEqual(logs.getvalue(), "")
        self.assertEqual(dict(os.environ), before)
        self.mic.assert_not_called()

    async def test_environment_overrides_profile_and_studio_case_is_local_and_exact(self):
        self.profile.write_text('stt_custom_words=["OnlyProfile"]', encoding="utf-8")
        os.environ["FREEFALL_STT_CUSTOM_WORDS"] = "Example, Skytool"
        words.save(["SkyTool", "Team Blue"])
        self.recognize.return_value = "example onlyprofile skytool TEAM BLUE /skytool skytool.net skytools"
        text = await draft.transcribe("whisper:small", "fixture.wav")
        self.assertEqual(text, "Example onlyprofile SkyTool Team Blue /skytool skytool.net skytools")
        self.assertEqual(os.environ["FREEFALL_STT_CUSTOM_WORDS"], "Example, Skytool")

    async def test_bad_optional_list_does_not_change_the_local_recognizer_or_repair_the_file(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b'["Personal",false]')
        self.profile.write_text('stt_custom_words=["Profile"]', encoding="utf-8")
        self.recognize.return_value = "personal profile"
        self.assertEqual(await draft.transcribe("whisper:small", "fixture.wav"), "personal Profile")
        self.recognize.assert_called_once()
        self.assertEqual(self.file.read_bytes(), b'["Personal",false]')
        self.mic.assert_not_called()

    async def test_same_spelling_for_partial_and_final_does_not_mask_a_changed_raw_result(self):
        words.save(["SkyTool"])
        self.early.peek.return_value = "skytool"
        self.recognize.return_value = "Skytool"
        events = []

        async def sample(*, draft):
            await draft.feed(b"x", [SimpleNamespace(kind="start")], Mock())
            return b"synthetic", 16000

        self.mic.side_effect = sample
        text = await draft.transcribe("whisper:small", on_partial=events.append)
        self.assertEqual(text, "SkyTool")
        self.assertEqual(events, ["SkyTool", None])
        self.early.cancel.assert_called_once()


if __name__ == "__main__":
    unittest.main()
