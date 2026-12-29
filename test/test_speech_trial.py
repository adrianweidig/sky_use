"""One click grants exactly one wake turn, within the already active voice session."""
import asyncio
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import wake_audio, wake_trial, live_listener, companion_live


class Trial(unittest.IsolatedAsyncioTestCase):
    def test_voice_only_wire(self):
        raw = b'{"op":"wake","turn":1}'
        self.assertEqual(companion_live.instruction(raw),("invalid",None))
        self.assertEqual(companion_live.instruction(raw,wake_button=True),("wake",1))
        for obj in [{"op":"wake","turn":True}, {"op":"wake","turn":0},
                    {"op":"wake","turn":2,"text":"unsafe"}]:
            self.assertEqual(companion_live.instruction(json.dumps(obj).encode(),wake_button=True),
                             ("invalid",None))
        box = live_listener.ListenInbox()
        first = box.offer(True)
        box.submit("wake",first)
        box.offer(False)
        second = box.offer(True)
        self.assertNotEqual(first,second)
        box.submit("wake",first)
        self.assertFalse(box.take_wake())
        box.submit("wake",second)
        self.assertTrue(box.take_wake())
        self.assertFalse(box.take_wake())
        box.submit("wake",box.offer(True))
        box.stop("user_stop")
        self.assertFalse(box.take_wake())

    async def test_click_drops_open_microphone_before_the_cue(self):
        for hybrid in (True,False):
            box = live_listener.ListenInbox()
            events = []
            async def mic(rate):
                try:
                    yield bytes(960)
                    box.submit("wake",box.offer(True))
                    yield bytes(960)
                    self.fail("read past manual wake")
                finally:
                    events.append("closed")
            with patch.object(wake_audio.microphone,"pcm16",mic):
                self.assertTrue(await wake_audio.wait(Mock(),events.append,button=box.take_wake,
                                                      verify=(Mock() if hybrid else None)))
            self.assertEqual(events,["listening","closed"])
            self.assertFalse(box.take_wake())

    def test_trial_never_classifies_silence_as_a_word(self):
        with patch.object(wake_trial.wake_models,"keyword") as engine:
            self.assertIn("Sprachsignal",wake_trial.compare(bytes(96000),threading.Event()))
            engine.assert_not_called()
