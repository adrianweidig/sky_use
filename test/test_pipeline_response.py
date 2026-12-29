"""Time the feedback logic against a virtual clock and a simulated input port."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import execution
from skydive_pipeline.config import Settings
from skydive_pipeline.safety import Safety
from skydive_pipeline.types import Action, Element, Snapshot


class ResponseTests(unittest.TestCase):
    def setUp(self):
        self.native = Mock()
        self.observer = Mock()
        self.clock = 0.
        self.observer.snapshot.side_effect = self.snapshot
        self.ground = Mock()
        self.ground.resolve.return_value = Element("Test", (0, 0, 12, 12))
        self.runner = execution.Execution(self.native, self.observer, self.ground,
                                          Safety(), Settings(), "Fixture")

    def snapshot(self, after=0, timeout=1):
        if not after:
            return Snapshot(1, 1, 0.)
        self.clock += timeout
        return None

    def step(self, expect=""):
        with patch.object(execution, "time") as clock:
            clock.monotonic.side_effect = lambda: self.clock
            clock.sleep.side_effect = lambda t: setattr(self, "clock", self.clock+t)
            result = self.runner.run(Action(action="click", target="Test", expect=expect), True)
        self.native.call.assert_called_once()
        return result

    def test_static_frame_returns_unverified_without_retry(self):
        self.assertEqual(self.step(), {"status": "unverified", "verified": False})
        self.assertAlmostEqual(self.clock, .25)

    def test_move_observes_only_after_the_final_sample(self):
        from skydive_pipeline.native import Native
        state=dict(generation=4,window="22.45",foreground=True,frames=8)
        for timed in (False,True):
            with self.subTest(timed=timed):
                native=Native.__new__(Native)
                self.runner.native=native
                native.activity=Mock()
                native.check=Mock()
                native.dll=Mock()
                native.hud=None
                events=[]
                def call(cmd,**args):
                    if cmd=="motion_origin":return dict(local=[0,0])
                    if cmd=="send":
                        events.append((args["x"],args["y"]))
                        return {}
                    self.assertEqual(cmd,"stats")
                    if not args:return dict(state,timed_pointer=timed,dpi=96)
                    self.assertEqual(args,dict(after_move=True,generation=4,x=6,y=6))
                    events.append("finish")
                    return dict(state,frames=12,input_frame=12)
                native.call=call
                self.observer.snapshot.side_effect=[Snapshot(13,4,.9)]
                with patch.object(self.runner,"visible",side_effect=[False,True]) as visible:
                    result=self.runner.run(Action(action="move",target="Test",expect="Ready" if timed else ""),True)
                self.assertEqual(result["status"],"verified" if timed else "changed")
                self.assertEqual(visible.call_count,2 if timed else 0)
                self.assertEqual(self.observer.snapshot.call_args.kwargs["after"],12)
                self.assertEqual(self.observer.snapshot.call_args.kwargs["generation"],4)
                self.assertEqual(events[-2:],[(6,6),"finish"])
                self.assertEqual(events.count((6,6)),1)

    def test_waits_for_new_frames_and_never_treats_a_change_as_proof(self):
        self.observer.snapshot.side_effect = [Snapshot(i, 1, delta)
                                             for i, delta in [(1, 0.), (2, .001), (3, .9)]]
        self.assertEqual(self.step(), {"status": "changed", "verified": False})
        self.assertEqual(self.observer.snapshot.call_args.kwargs["after"], 2)

    def test_explicit_goal_can_still_arrive_late(self):
        self.observer.elements.side_effect = lambda source: (
            [Element("Ready", (0, 0, 12, 12))] if self.clock > 1 else [])
        self.assertEqual(self.step("Ready"), {"status": "verified", "verified": True})
        self.assertGreater(self.clock, 1.)
