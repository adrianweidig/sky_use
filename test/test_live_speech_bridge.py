"""SkyUse Live, local dictation and the real Guide/Pilot transport. No devices or network."""

import asyncio
import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).absolute().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src"), str(ROOT / "test")]
from skydive_pipeline import companion_focus
from skydive_pipeline import companion_live as mod
from skydive_pipeline import companion_overlay as overlay
from test_companion_live import LABEL, options
from test_live_guide import Camera, IMAGE_REQUEST, jpeg


class VoiceBridge(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from freefall import config
            from freefall.audio import local_speech
            from freefall.providers.fake import FakeProvider
            from freefall.server import session
        except ModuleNotFoundError as e:
            self.skipTest("Optional Freefall dependencies not installed: " + e.name)
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "HOME": home, "USERPROFILE": home, "XDG_CONFIG_HOME": home, "FREEFALL_OWNER_TOKEN": "",
            "LOCALAPPDATA": home, "XDG_STATE_HOME": home,
        }))
        self.enterContext(patch.object(overlay, "Overlay"))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch("skydive_pipeline.local_speech_output.speak", return_value=False))
        self.enterContext(patch.object(local_speech, "problem", return_value=None))
        self.enterContext(patch.object(config, "load_config", side_effect=lambda overrides: config.Config(
            **overrides, data_dir=home, runs_dir=home,
            fallback=["hosted:backup"], allowed_deciders=["hosted:other"],
            allowed_providers=["hosted:other"], live_provider="hosted:voice",
        )))
        self.model = FakeProvider()
        self.enterContext(patch.object(session, "get_provider", return_value=self.model))
        self.desktop = Camera()
        self.events = []

    def opts(self, *args, provider="ollama:example"):
        opts = options("--provider", provider, "--mic", "--stt", "whisper:small", *args)
        opts.core_only = False
        return opts

    async def run_voice(self, *args):
        opts = self.opts(*args)
        cfg, _ = mod.prepare(opts)
        self.assertEqual((cfg.stt, cfg.provider, cfg.decider), ("off", "ollama:example", "local"))
        self.assertFalse(any((cfg.fallback, cfg.allowed_providers, cfg.allowed_deciders,
                              cfg.live_provider, cfg.grounder, cfg.pointer)))
        live = mod.Live(self.desktop, opts, self.desktop.target, self.events.append, config=cfg)
        result = await asyncio.wait_for(live.run(), 5)
        self.assertEqual(result["reason"], "voice_stop", self.events)
        self.assertFalse(result["mic"])
        self.assertEqual(self.desktop.calls.count("skyuse_stop"), 1)
        self.assertNotIn("KIỂM", json.dumps(self.events, ensure_ascii=False))
        return result

    def test_cloud_routing_refused_even_when_initial_task_is_local(self):
        with patch("skyuse_dictate.microphone") as mic:
            with self.assertRaisesRegex(mod.Halt, "external_model"):
                mod.prepare(self.opts("--text", 'Show "Test"', provider="ollama:example-cloud"))
            mic.assert_not_called()
        self.assertEqual(self.desktop.calls, [])
        self.assertEqual(self.model.calls, [])

    async def test_personal_gate_reuses_profile_across_live_commands_and_forwards_only_the_request(self):
        from skydive_pipeline import local_speech_output, wake_audio
        from freefall.audio import local_speech
        self.model.scripts = ['say "Here"\npoint 25 40\ndone "shown"\n']
        cached = object()
        with patch.object(wake_audio, "load") as load, patch.object(wake_audio, "wait", return_value=True) as wait, \
                patch.object(local_speech, "preload") as warm, \
                patch.object(local_speech_output, "prepare_reply", return_value=cached) as prep, \
                patch.object(local_speech_output, "play_reply", return_value=True) as play, \
                patch("skyuse_dictate.transcribe", side_effect=[IMAGE_REQUEST, "Stop"]) as stt:
            result = await self.run_voice("--personal-wake", "--wake-word", "Aurora", "--speak", "ack")
        load.assert_called_once_with("Aurora", optional=False)
        warm.assert_called_once_with("whisper:small")
        prep.assert_awaited_once()
        self.assertEqual((wait.await_count, play.await_count, stt.await_count), (2, 2, 2))
        self.assertEqual(result["applied"], 0)
        self.assertEqual(len(self.model.calls), 1)
        self.assertIn(IMAGE_REQUEST, str(self.model.calls[0]["messages"]))
        self.assertNotIn("Aurora", str(self.model.calls))

    async def test_spoken_label_question_uses_local_ocr_without_sending_a_crop(self):
        self.desktop.labels = [dict(LABEL, label="the button")]
        with patch("skyuse_dictate.transcribe", side_effect=["SkyUse, where is the button?", "Stop"]) as stt:
            result = await self.run_voice("--apply")
        self.assertEqual(stt.await_count, 2)
        self.assertEqual((result["requests"], result["applied"]), (1, 0))
        self.assertEqual(self.desktop.calls.count("skyuse_inspect"), 1)
        self.assertTrue(any(event["status"] == "found" for event in self.events), self.events)
        self.assertEqual(self.desktop.counter, 0)
        self.assertEqual(self.model.calls, [])
        self.assertNotIn("skyuse_run", self.desktop.calls)

    async def test_guide_receives_the_crop_at_recognition_time(self):
        frames = []
        latest = jpeg("#967252")
        self.model.scripts = ['say "Here"\npoint 25 40\ndone "shown"\n']
        original = self.model.stream

        async def watch(messages, *, images, **kwargs):
            frames.extend(im.jpeg for im in images)
            async for delta in original(messages, images=images, **kwargs):
                yield delta

        # Stop on the next utterance even if a routing regression skips the provider.
        utterances = iter(("SkyUse, " + IMAGE_REQUEST, "Stop"))
        async def recognize(_):
            self.desktop.picture = latest
            return next(utterances)

        self.model.stream = watch
        with patch("skyuse_dictate.transcribe", side_effect=recognize) as stt:
            result = await self.run_voice()
        self.assertEqual(stt.await_count, 2)
        self.assertEqual(frames, [base64.b64decode(latest)])
        self.assertEqual(result["applied"], 0)
        self.assertIn(IMAGE_REQUEST, str(self.model.calls[0]["messages"]))
        self.assertNotIn("skyuse_run", self.desktop.calls)

    async def test_drive_uses_one_unicode_input_and_stops_before_rearming(self):
        self.model.scripts = ['type "KIỂM TRA"\ndone "Done"\n']
        request = "Gõ KIỂM TRA vào trang TextEdit trống này, rồi dừng."
        voice = AsyncMock(return_value="SkyUse, " + request)
        field = companion_focus.Field("test-entry", (12, 32, 90, 24))
        with patch("skyuse_dictate.transcribe", voice), patch.object(companion_focus, "read", return_value=field) as focus:
            result = await self.run_voice("--apply")
        voice.assert_awaited_once()
        self.assertEqual(focus.call_count, 2)
        self.assertIs(focus.call_args.args[0], self.desktop)
        self.assertNotIn("test-entry", str(self.model.calls))
        self.assertIn(request, str(self.model.calls[0]["messages"]))
        self.assertEqual(self.model.calls[0]["images"], 1)
        self.assertEqual(self.desktop.applied, [{"action": "type", "text": "KIỂM TRA"}])
        self.assertEqual((result["applied"], result["verified"]), (1, False))

    async def test_unknown_focus_never_allows_the_space_to_press_a_control(self):
        self.model.scripts = ['type "KIỂM TRA"\ndone "Done"\n']
        with patch("skyuse_dictate.transcribe", return_value="SkyUse, gõ KIỂM TRA, rồi dừng."), \
                patch.object(companion_focus, "read", return_value=None):
            result = await self.run_voice("--apply")
        self.assertEqual(result["applied"], 0)
        self.assertNotIn("skyuse_run", self.desktop.calls)
        self.assertTrue(any(row["status"] == "needs_input" for row in self.events), self.events)

    async def test_focus_move_in_unchanged_picture_stops_the_planned_input(self):
        self.model.scripts = ['type "Example"\ndone "Done"\n']
        before = companion_focus.Field("original", (12, 32, 90, 24))
        after = companion_focus.Field("other", before.box)
        with patch("skyuse_dictate.transcribe", return_value="SkyUse, type Example, then stop."), \
                patch.object(companion_focus, "read", side_effect=[before, after]) as focus:
            result = await self.run_voice("--apply")
        self.assertEqual(focus.call_count, 2)
        self.assertEqual(result["applied"], 0)
        self.assertNotIn("skyuse_run", self.desktop.calls)
        self.assertTrue(any(row["status"] == "needs_input" for row in self.events), self.events)

    async def test_claimed_typing_without_input_needs_attention(self):
        self.model.scripts = ['done "Typed"\n']
        with patch("skyuse_dictate.transcribe", return_value="SkyUse, type Example, then stop."):
            result = await self.run_voice("--apply")
        self.assertEqual((result["applied"], result["verified"]), (0, False))
        self.assertTrue(any(row["status"] == "needs_input" for row in self.events), self.events)

    async def test_existing_recording_through_vad_local_stt_and_guide(self):
        from freefall.audio import local_speech, sources
        folder = os.getenv("FREEFALL_TEST_VOICE")
        root = Path(folder) if folder else ROOT / "vendor/freefall/tests/fixtures/voice"
        if not folder and not (root / "silence.wav").is_file():
            self.skipTest("Optional speech recordings missing")
        sequence = []

        async def recording(*, rate):
            try:
                for name in ("en_open_type", "silence"):
                    pcm, native = sources.read_wav(root / f"{name}.wav")
                    self.assertEqual(native, rate)
                    for i in range(0, len(pcm), 640):
                        yield pcm[i:i+640], rate
            finally:
                sequence.append("closed")

        async def decode(pcm, rate):
            self.assertTrue(pcm)
            self.assertEqual(rate, 16_000)
            sequence.append("decoded")
            return "SkyUse, find the button" if len(sequence) == 2 else "Stop"

        self.model.scripts = ['point 35 33\ndone "Shown"\n']
        with patch.object(sources, "mic_chunks", recording), \
                patch.object(local_speech, "LocalTranscription") as recognizer:
            recognizer.return_value.transcribe = AsyncMock(side_effect=decode)
            result = await self.run_voice()
        self.assertEqual(sequence, ["closed", "decoded"] * 2)
        self.assertEqual(result["requests"], 1)
        self.assertIn("find the button", str(self.model.calls[0]["messages"]))
        self.assertEqual(self.model.calls[0]["images"], 1)
        self.assertNotIn("skyuse_run", self.desktop.calls)


if __name__ == "__main__":
    unittest.main()
