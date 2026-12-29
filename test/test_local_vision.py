"""Image questions are read-only and use the exact user-shared view."""
import asyncio
import base64
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).absolute().parent))
from test_companion_live import Fixture, mod, options
from skydive_pipeline import live_questions as q, wake_decision, live_voice
from skydive_pipeline import local_vision as vision, studio_live, studio_choices

REGION = [10, 20, 360, 200]
QUESTION = "Was siehst du?"
ANSWER = "Das Dreieck ist grün."


class VisionAdapter(unittest.TestCase):
    def setUp(self):
        self.target = Mock(spec=vision.planner.Checked, model="test")
        self.opts = {"region": REGION, "assess": "Vision: " + QUESTION}
        self.state = dict(foreground=True, window="11.22", generation=3, bounds=[5, 6, 500, 300])
        self.reply = dict(stream=self.state, _preview_jpeg=base64.b64encode(b"crop").decode(),
                          preview=dict(frame=3, region=REGION, mimeType="image/jpeg"))
        self.sky = Mock()
        self.sky.client.side_effect = [self.reply, self.state]
        self.saved = self.enterContext(patch.object(vision, "saved", return_value=self.target))
        self.model = self.enterContext(patch.object(vision, "_companion", return_value=ANSWER))

    def test_scoped_unmarked_preview_never_in_result(self):
        out = vision.observe(self.sky, "session", self.opts)
        self.model.assert_called_once_with(self.target, b"crop", QUESTION)
        self.assertEqual(self.sky.client.call_args_list[0].args[1], dict(op="observe", region=REGION, preview=True))
        self.assertEqual(set(out), {"stream", "visual_answer"})
        self.assertEqual(out["visual_answer"]["text"], ANSWER)
        self.assertIs(out["visual_answer"]["advisory"], True)

    def test_no_capture_for_an_unbound_service_or_bad_scope(self):
        for bad in (dict(region=None), dict(region=[0,0,0,8]), dict(marks=True), dict(preview=True),
                    dict(assess="Vision: "), dict(assess="Vision: PIN 123456")):
            with self.assertRaises(ValueError):
                vision.observe(self.sky, "session", dict(self.opts, **bad))
        self.saved.side_effect = ValueError()
        with self.assertRaises(ValueError):
            vision.observe(self.sky, "session", self.opts)
        self.sky.client.assert_not_called()
        self.model.assert_not_called()

    def test_no_model_on_stale_larger_or_tagged_frame(self):
        for bad in (dict(timed_out=True), dict(stream={}), dict(_preview_jpeg=""),
                    dict(preview=dict(self.reply["preview"], marks=[])),
                    dict(preview=dict(self.reply["preview"], region=[0,0,600,300]))):
            with self.assertRaises(ValueError):
                vision.crop(dict(self.reply, **bad), REGION)

    def test_reject_result_after_focus_or_scope_or_binding_changes(self):
        for change in (dict(generation=4), dict(window="11.23"), dict(bounds=[]), dict(foreground=False),
                       dict(stopped=True), dict()):
            self.sky.client.side_effect = [self.reply, dict(self.state, **change)]
            self.saved.side_effect = [self.target, self.target if change else object()]
            with self.assertRaises(ValueError):
                vision.observe(self.sky, "session", self.opts)

    def test_clean(self):
        for bad in ("", "user@example.com", "PIN 1999", "https://example.com", "x"*600, "x\x00y"):
            with self.assertRaises(ValueError):
                vision.clean(bad)
        self.assertEqual(vision.clean("Das Dreieck\nist grün."), ANSWER)

    def test_german_visual_questions_dont_grant_input(self):
        for phrase in (QUESTION, "Was ist das rote Symbol oben rechts", "Wo ist der Knopf zum Schließen",
                       "Gibt es eine Fehlermeldung", "Wie heißt diese Schaltfläche", "Was zeigt dieses Bild",
                       "Wo finde ich das Symbol für Hilfe", "Bildfrage: Klicke danach auf Weiter",
                       "Mit Vollzugriff, was siehst du? Öffne Outlook"):
            with self.subTest(phrase=phrase):
                self.assertTrue(q.is_question(phrase) and q.visual_question(phrase))
                self.assertFalse(studio_live.live_request(phrase)[0])
                plan = studio_live.live_plan(platform="win32", companion={"enabled": True},
                    window=Fixture().target, size=(500, 300), region=REGION, text=phrase,
                    activate=True, apply=True, full_access=True, provider="vllm:model")
                self.assertFalse({"--activate", "--apply", "--full-access"}.intersection(plan.args))
                self.assertIn("vllm:model", plan.args)
        for text in ('Wo ist die Schaltfläche „Speichern“?', 'Tippe "Was siehst du?"', "Öffne Outlook"):
            self.assertFalse(q.visual_question(text))

    def test_offline_saved_binding_allows_only_direct_requests(self):
        s = SimpleNamespace(saved_planner=self.target, preview_planner=None)
        with patch.object(studio_choices, "planner_problem", return_value=True):
            self.assertTrue(studio_choices.direct_live(s, "Öffne Outlook", False))
            self.assertTrue(studio_choices.direct_live(s, "", True))
            self.assertFalse(studio_choices.direct_live(s, QUESTION, False))
            self.assertFalse(studio_choices.direct_live(s, "Plane eine Reise", False))


class SharedImage(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.events = []
        self.win = f = Fixture()
        self.live = l = mod.Live(f, options(), f.target, self.events.append,
                                  config=SimpleNamespace(_skyuse_checked=object()))
        l.token = f.invoke("skyuse_start", window=l.opts.window)["session"]
        l.lease = f._input_owner
        l.hud = Mock()
        l.bind(f.state)
        l._answer_image = AsyncMock(return_value=ANSWER)
        l.refocus = AsyncMock(side_effect=AssertionError("automatic focus"))
        self.enterContext(patch.object(mod,"Portal",side_effect=AssertionError("action")))

    async def waiting(self):
        self.win.state["foreground"] = False
        self.live.inbox.submit("ask", QUESTION)
        await self.live.tick()
        self.live._answer_image.assert_not_awaited()
        self.assertEqual(self.events[-1]["reason"], "vision_waiting_view")

    async def test_wait_for_shared_window_then_one_answer(self):
        l = self.live
        await self.waiting()
        await l.tick()
        self.win.state["foreground"] = True
        await l.tick()
        await l.job
        await l.tick()
        l._answer_image.assert_awaited_once_with(QUESTION)
        self.assertEqual([e["visual_answer"] for e in self.events if "visual_answer" in e], [ANSWER])
        self.assertFalse(l.inbox.active or l.portal or self.win.applied)

    async def test_never_replay_on_conflict(self):
        await self.waiting()
        self.live.inbox.submit("ask", "Öffne Outlook")
        self.win.state["foreground"] = True
        await self.live.tick()
        self.assertEqual(self.events[-1]["reason"], "vision_wait_expired")
        self.assertFalse(self.live.inbox.active or self.win.applied or self.live.job)

    async def test_expired_image_question_cannot_run(self):
        await self.waiting()
        with patch.object(mod, "monotonic", return_value=mod.monotonic()+16):
            await self.live.tick()
        self.assertIsNone(self.live.waiting_view)
        self.assertFalse(self.live.inbox.active or self.live.job)

    async def test_wake_and_answer_are_separate_from_commands(self):
        voice = live_voice.Voice(word="Sternlicht", hear="de", mode="replies")
        self.assertEqual(wake_decision.verified_phrase("Sternlicht, was siehst du?", voice), (True,"was siehst du?"))
        l = self.live
        l.speech.voice = voice
        l.opts.mic = True
        await l.accept("mic", "Was siehst du? Öffne Outlook.")
        await l.job
        l.settle()
        self.assertEqual(l.speech.queued, ANSWER)
        self.assertFalse(l.portal or self.win.applied)


class SingleLaunch(unittest.TestCase):
    def setUp(self):
        from skydive_pipeline import learning
        self.s = Mock(platform="win32", job=None)
        self.s.ask.return_value = True
        self.row = dict(name="Outlook (classic)", id="1234567890abcdef", launchable=True, score=100)
        self.find = self.enterContext(patch.object(learning, "find", return_value=dict(unique=True, matches=[self.row])))

    def test_only_exact_and_confirmed_not_a_live_grant(self):
        offer = studio_live.offer_app
        s = self.s
        self.assertTrue(offer(s, "Öffne Outlook", lambda: "Öffne Outlook"))
        s.ask.assert_called_once()
        s.run.assert_called_once()
        args, _, callback = s.run.call_args.args
        self.assertEqual(args, ["learn", "open", self.row["id"], "--apply", "--wait-window-ms", "5000"])
        callback(dict(launched=True, windows=[]))
        s.run.assert_called_once()

    def test_cancel_changed_selection_and_ambiguous_request_never_launch(self):
        offer = studio_live.offer_app
        s = self.s
        text = "Öffne Outlook"
        self.assertTrue(offer(s, text, lambda: "Öffne Chrome"))
        s.ask.return_value = False
        self.assertTrue(offer(s, text, lambda: text))
        s.ask.return_value = True
        self.find.return_value = dict(unique=False, matches=[self.row]*2)
        self.assertFalse(offer(s, text, lambda: text))
        self.find.return_value = dict(unique=True, matches=[dict(self.row, score=95)])
        self.assertFalse(offer(s, text, lambda: text))
        for bad in ("Öffne Outlook und lösche etwas", "Tippe Öffne Outlook", "Öffne eine E-Mail", QUESTION):
            self.assertFalse(offer(s, bad, lambda:bad))
        s.run.assert_not_called()
