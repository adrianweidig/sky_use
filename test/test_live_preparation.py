"""Local read-only speech drafts. Synthetic window, no microphone, audio or model."""
import asyncio
import json
import sys
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).absolute().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src"), str(ROOT / "test")]
import skyuse_dictate as dictate
import skyuse_live as cli
from skydive_pipeline import companion_live as mod
from skydive_pipeline import companion_overlay as overlay
from skydive_pipeline.companion_preparation import VoiceDraft
from test_companion_live import ARGS, LABEL, Fixture

BASE = [s for s in ARGS if s != "--core-only"]
MIC = ["--mic", "--stt", "whisper:small", "--prepare-direct"]
CLICK = "SkyUse click Next."
ANCHOR = "a123456789012345"


class Screen(Fixture):
    def __init__(self):
        super().__init__()
        self.labels = [dict(LABEL, anchor=ANCHOR)]
        self.full = bytes(4 * self.region[2] * self.region[3])
        self.lookups = 0
        self.change_at = None
        self.plans = []

    def frames(self, region, size):
        if size != tuple(self.region[2:]):
            return super().frames(region, size)
        assert region == self.region
        self.lookups += 1
        if self.lookups == self.change_at:
            self.full = b"x" + self.full[1:]
        return SimpleNamespace(frame=self.lookups, generation=self.state["generation"],
                               next=lambda: self.full)

    def invoke(self, name, **args):
        if name == "skyuse_run":
            self.plans.append(args["plan"])
        return super().invoke(name, **args)


class Preparation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.screen = Screen()
        self.events = []
        self.enterContext(patch.object(overlay, "Overlay"))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))

    def test_explicit_and_local_only(self):
        self.assertFalse(cli.arguments(BASE + MIC[:-1]).prepare_direct)
        self.assertTrue(cli.arguments(BASE + MIC).prepare_direct)
        with redirect_stderr(StringIO()):
            for bad in (["--core-only"], ["--provider", "ollama:example"], ["--decider", "skyuse"],
                        ["--watch", "advice"], ["--ground", "button"]):
                with self.subTest(bad=bad), self.assertRaises(SystemExit):
                    cli.arguments(BASE + MIC + bad)
            with self.assertRaises(SystemExit):
                cli.arguments(BASE + ["--prepare-direct"])
        self.assertFalse(self.screen.calls)

    async def simulate(self, partial=CLICK, final=None, *, revise=None, apply=True, stop="voice_stop"):
        opts = cli.arguments(BASE + MIC + (["--apply"] if apply else []))
        live = mod.Live(self.screen, opts, self.screen.target, self.events.append)
        first = True

        async def hear(stt, *, on_partial):
            nonlocal first
            if not first:
                return "Stop"
            first = False
            on_partial(partial)
            self.assertNotIn("skyuse_run", self.screen.calls)
            self.assertEqual(live.requests, 0)
            self.assertIsNone(live.point)
            if revise:
                revise(live, on_partial)
            return partial if final is None else final

        with patch.object(dictate, "transcribe", hear):
            result = await live.run()
        self.assertEqual(result["reason"], stop, self.events)
        self.assertFalse(result["effect_unknown"])
        self.assertNotIn("Next", json.dumps(self.events))
        self.assertNotIn(ANCHOR, json.dumps(self.events))
        return result

    async def test_show_uses_the_prepared_pin_after_final_only(self):
        await self.simulate("SkyUse show Next.", apply=False)
        self.assertEqual(self.screen.calls.count("skyuse_inspect"), 1)
        self.assertTrue(any(e["status"] == "found" and e.get("prepared") for e in self.events))
        self.assertFalse(self.screen.plans)

    async def test_click_adds_anchor_to_the_normal_native_lookup_exactly_once(self):
        result = await self.simulate()
        self.assertEqual((result["requests"], result["applied"]), (1, 1))
        self.assertEqual(self.screen.applied, [{"action": "click", "via": "ocr", "region": self.screen.region,
                                               "target": "Next", "anchor": ANCHOR}])

    async def test_preparation_does_not_grant_apply(self):
        result = await self.simulate(apply=False)
        self.assertEqual(result["applied"], 0)
        self.assertEqual(len(self.screen.plans), 1)
        self.assertFalse(self.screen.applied)

    async def test_resumed_speech_discards_even_if_words_repeat(self):
        await self.simulate(revise=lambda live, callback: callback(None))
        self.assertFalse(self.screen.plans)

    async def test_different_transcript_is_not_replayed_as_an_unanchored_click(self):
        await self.simulate(final="SkyUse click Other.")
        self.assertFalse(self.screen.plans)

    async def test_ambiguous_label_does_not_dispatch(self):
        self.screen.labels *= 2
        await self.simulate()
        self.assertFalse(self.screen.plans)

    async def test_pixels_must_match_at_native_handoff_even_when_thumbnail_matches(self):
        self.screen.change_at = 4
        await self.simulate()
        self.assertEqual(self.screen.lookups, 4)
        self.assertTrue(any(e.get("reason") == "prepared_target_changed" for e in self.events))
        self.assertFalse(self.screen.plans)

    async def test_visible_change_then_restore_still_invalidates_draft(self):
        def replace_then_restore(live, callback):
            for value in (b"other", b"data"):
                self.screen.value = value
                live.sample()
        await self.simulate(revise=replace_then_restore)
        self.assertFalse(self.screen.plans)

    async def test_no_current_pixels_no_click(self):
        self.screen.full = None
        await self.simulate()
        self.assertFalse(self.screen.plans)

    async def test_new_stdio_request_wins_and_never_uses_an_old_voice_anchor(self):
        await self.simulate(revise=lambda live, callback: live.inbox.submit("ask", 'Show "Next"'))
        self.assertFalse(self.screen.plans)
        self.assertTrue(any(e["origin"] == "stdio" for e in self.events))

    async def test_stop_wins_before_acceptance(self):
        await self.simulate(revise=lambda live, callback: live.inbox.stop("user_stop"), stop="user_stop")
        self.assertFalse(self.screen.plans)

    async def test_final_stop_overrides_pending_click(self):
        await self.simulate(final="Stop")
        self.assertFalse(self.screen.plans)

    async def test_focus_generation_and_lease_must_survive(self):
        opts = cli.arguments(BASE + MIC)
        live = mod.Live(self.screen, opts, self.screen.target, self.events.append)
        live.token = self.screen.token = "session-sentinel"
        live.lease = self.screen._input_owner
        live.bind(self.screen.state)
        for text in ("click Next", "SkyUse type something", "SkyUse press Enter"):
            draft = VoiceDraft()
            draft.offer(live, text)
            self.assertIsNone(draft.final(text))
        self.assertNotIn("skyuse_inspect", self.screen.calls)
        draft = VoiceDraft()
        draft.offer(live, CLICK)
        task = mod.spoken(CLICK)
        self.assertTrue(draft.final(CLICK).current(live, task))
        self.screen.state["foreground"] = False
        self.assertFalse(draft.current(live, task))
        self.screen.state.update(foreground=True, generation=4)
        with self.assertRaisesRegex(mod.Halt, "target_changed"):
            draft.current(live, task)
        self.screen.state.update(generation=3)
        self.screen._input_owner = object()
        with self.assertRaisesRegex(mod.Halt, "input_ownership_lost"):
            draft.current(live, task)
        self.screen._input_owner = live.lease
        draft.expires = 0
        self.assertFalse(draft.current(live, task))
        self.assertFalse(self.screen.plans)


class PauseRecognition(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from freefall.audio import early, local_speech, sources, utterance, vad
        except ModuleNotFoundError as e:
            self.skipTest("Missing optional dependency " + str(e.name))

        self.events = []
        self.resume = self.stalled = False
        self.final = CLICK

        # Opaque 30 ms packet markers. Both level functions and STT are
        # replaced. No audio codec, hardware, disk or network is involved.
        async def chunks(rate):
            try:
                for kind in "v" * 6 + "q" * 11 + ("v" * 3 if self.resume else "") + "q" * 30:
                    yield kind.encode() * 960, rate
                    await asyncio.sleep(0)
            finally:
                self.events.append("closed")

        async def recognize(markers, rate):
            if "closed" in self.events:
                self.events.append("final")
                return self.final
            self.events.append("early")
            if self.stalled:
                try:
                    await asyncio.Event().wait()
                finally:
                    self.events.append("cancelled")
            return CLICK

        def level(marker):
            return -12. if marker.startswith(b"v") else -90.

        self.enterContext(patch.object(sources, "mic_chunks", chunks))
        self.enterContext(patch.object(vad, "rms_dbfs", level))
        self.enterContext(patch.object(early, "rms_dbfs", level))
        self.enterContext(patch.object(utterance, "heard_speech", return_value=True))
        self.enterContext(patch.object(local_speech, "problem", return_value=None))
        self.enterContext(patch.object(dictate, "speech_settings", return_value=("", ())))
        self.enterContext(patch.object(dictate.voice_words, "read", return_value=()))
        self.enterContext(patch.object(local_speech, "LocalTranscription")).return_value.transcribe = recognize

    async def recognize(self):
        return await asyncio.wait_for(dictate.transcribe("whisper:small", on_partial=self.events.append), 1)

    async def test_only_one_partial_during_quiet_and_whole_final_after_close(self):
        self.assertEqual(await self.recognize(), CLICK)
        self.assertEqual(self.events, ["early", CLICK, "closed", "final"])

    async def test_audio_resumption_revokes_before_final_without_retry(self):
        self.resume = True
        self.assertEqual(await self.recognize(), CLICK)
        self.assertEqual(self.events, ["early", CLICK, None, "closed", "final"])

    async def test_mismatch_before_whitespace_cleanup_is_revoked(self):
        self.final = CLICK + " "
        self.assertEqual(await self.recognize(), CLICK)
        self.assertEqual(self.events, ["early", CLICK, "closed", "final", None])

    async def test_stalled_partial_never_holds_up_final_or_delivers_a_late_hint(self):
        self.stalled = True
        self.assertEqual(await self.recognize(), CLICK)
        await asyncio.sleep(0)  # let the cancelled recognizer unwind after the synchronous fake final
        self.assertEqual(self.events, ["early", "closed", "final", "cancelled"])
