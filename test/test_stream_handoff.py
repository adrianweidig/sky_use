"""Control lifecycle tests without windows, mouse, keys, microphone or network."""
from collections import deque
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import continuous
import skytools
from skydive_pipeline import owned_dialog


class StreamTests(unittest.TestCase):
    def test_idle_window_keeps_history_but_reports_no_recent_processing(self):
        encoder = continuous.NativeEncoder.__new__(continuous.NativeEncoder)
        encoder.condition = threading.Condition()
        encoder.info = {}
        encoder.state = "live"
        encoder.generation = 1
        encoder.serial = encoder.count = 21
        encoder.skipped = 0
        encoder.since,encoder.latest = 1.,2.
        encoder.costs = deque([(1,1)])
        encoder.arrivals = deque([1.,1.99,2.])
        with patch.object(continuous,"clock",return_value=5.):
            result = encoder.report()
        self.assertEqual((result["frames_per_second"],result["last_ms"],result["processed_last_second"]),
                         (20.,3000.,0))

    def test_modal_never_recommends_focus_in_any_process(self):
        self.assertTrue(owned_dialog.related(("A/app.exe",1),("A/app.exe",2)))
        self.assertFalse(owned_dialog.related(("A/app.exe",1),("B/app.exe",2)))
        for state in ("owner_disabled","unverified_dialog","owned_dialog"):
            stream = dict(window="11.19",foreground=False,modal=dict(state=state))
            answer = skytools.explain(dict(stream=stream,focus_step={"action":"focus"}))
            self.assertNotIn("focus_step",answer)
            self.assertEqual(answer["input_state"],"dialog_pending")

    @unittest.skipUnless(sys.platform=="win32","Windows worker")
    def test_cleanup_keeps_exclusive_handle_until_input_lease_is_released(self):
        import sky
        import engine
        timeline = []
        session = sky.Session()
        session.event = 17
        def fail():
            timeline.append("hud")
            raise RuntimeError("indicator")
        hud = Mock()
        hud.stop.side_effect = fail
        with patch.object(sky,"K") as api, patch.object(engine,"indicator",hud), \
             patch.object(sky,"native",side_effect=lambda cmd: timeline.append(cmd)), \
             patch.object(sky.ownership,"release",side_effect=lambda obj: timeline.append("lease")):
            api.CloseHandle.side_effect = lambda handle: timeline.append(handle)
            with self.assertRaisesRegex(RuntimeError,"indicator"):
                session.close()
            session.close()
        self.assertIsNone(session.event)
        self.assertEqual(timeline,["close","hud","lease",17])

    @unittest.skipUnless(sys.platform=="win32","Windows worker")
    def test_repaint_during_first_action_satisfies_wait(self):
        import engine
        calls = []
        def native(cmd,**args):
            calls.append((cmd,args))
            return {"foreground":True,"window":"1.2","frames":12}
        def step(action,*args,**kwargs):
            return dict(action=action["action"],input_frame=11,applied=True)
        with patch.object(engine,"native",side_effect=native), patch.object(engine,"dll") as dll, \
             patch.object(engine,"execute_step",side_effect=step):
            dll.sky_watch.return_value=0
            result = engine.run([dict(action="click",target="Next"),dict(action="type",text="A")],True)
        self.assertNotIn("error",result)
        self.assertIn(("wait",dict(after=11,ms=22)),calls)
