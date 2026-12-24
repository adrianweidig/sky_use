"""Synthetic plan-boundary tests. No desktop, local model or network access."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import test_adapters
from test_feedback import View, Boundary, REGION, WINDOW, SESSION
import test_portable_lifetime
from skyportable import Desktop
from skydive_pipeline import feedback


STEP = dict(action="click",via="uia",target="Öffnen")
ARGS = dict(session=SESSION,apply=True,guard_region=[190,100,123,89],
            plan=[STEP,dict(action="key",key="tab"),STEP])


class SceneGuardTests(unittest.TestCase):
    def setUp(self):
        tester = self.client = test_adapters.Adapters()
        self.addCleanup(tester.doCleanups)
        with patch.object(test_adapters, "DesktopBoundary", Boundary):
            tester.setUp()
        self.d = tester.desktop
        self.d.start(window=WINDOW,goal="Use a neutral window")
        self.factory = self.enterContext(patch("skydive_pipeline.frames.RegionStream",side_effect=View))
        self.enterContext(patch.object(feedback,"sleep"))

    def run_plan(self, **kw):
        return self.client.codex("run",**dict(ARGS,**kw))

    def test_change_keeps_receipts_and_blocks_third_input(self):
        with patch.object(self.d.engine,"locate",wraps=self.d.engine.locate) as locate:
            data = self.run_plan(preview_region=REGION)
        self.assertEqual(locate.call_count,1)
        self.assertEqual(data.get("code"),"scene_changed",data)
        self.assertEqual(data["guard"],dict(checks=2,frame=5))
        self.assertEqual([s["action"] for s in data["steps"]],["click","key"])
        self.assertEqual(len(self.d.input),2)
        self.assertTrue(data["stopped"] and data["check_effect_before_retry"])
        self.assertNotIn("preview",data)
        self.assertFalse(self.d.captures)
        self.assertEqual(self.factory.call_args.args[2:],(ARGS["guard_region"],(96,64)))

    def test_stable_does_not_send_pixels_to_hermes(self):
        data = self.client.hermes("run",**dict(ARGS,plan=[STEP,STEP]))
        self.assertEqual(data["guard"]["checks"],2)
        self.assertEqual(len(self.d.input),2)
        self.assertFalse(self.d.captures)
        self.assertNotIn("preview",data)

    def test_change_while_resolving_next_target_is_checked_again(self):
        original=self.d.engine.locate
        native=self.d.engine.native
        changed=False
        def locate(*args):
            nonlocal changed
            result=original(*args)
            if self.d.input:changed=True
            return result
        def boundary(cmd,**args):
            data=native(cmd,**args)
            if changed and cmd=="stats":data["frames"]=5
            return data
        with patch.object(self.d.engine,"locate",side_effect=locate), \
                patch.object(self.d.engine,"native",side_effect=boundary):
            result=self.run_plan(plan=[STEP,STEP])
        self.assertEqual(result.get("code"),"scene_changed",result)
        self.assertEqual(len(self.d.input),1)

    def test_stable_with_explicit_cropped_receipt_only(self):
        data=self.run_plan(plan=[STEP,STEP],preview_region=REGION)
        self.assertEqual(data["guard"]["checks"],2)
        self.assertEqual(data["preview"]["region"],REGION)
        self.assertEqual(len(self.d.captures),1)
        self.assertEqual(len(self.d.input),2)

    def test_new_operation_is_required_for_old_worker_including_with_preview(self):
        def old_worker(token, req):
            self.assertEqual(req["op"],"run_guarded")
            raise ValueError("Unbekannter Sitzungsbefehl.")
        with patch.object(self.d,"client",side_effect=old_worker):
            self.assertIn("Unbekannter",self.run_plan(preview_region=REGION)["error"])
        for op in ("run","run_feedback"):
            with self.assertRaises((ValueError,RuntimeError)):
                self.d.engine.request(dict(ARGS,op=op,preview_region=REGION))
        self.assertFalse(self.d.input)

    def test_malformed_and_unsupported_combinations_never_act(self):
        for extra in (dict(guard_region=[1,1,7,8]),dict(guard_region=[0,0,640,480]),
                      dict(guard_region=[621,342,22,55]),dict(guard_region=[True,0,20,20]),
                      dict(guard_region=[1,1,3000,3000]),dict(plan=[STEP]),
                      dict(plan=[STEP,dict(action="wait_change")]),dict(apply=False),
                      dict(plan=[STEP,dict(STEP,follow_ms=100)]),
                      dict(plan=[dict(action="focus",window=WINDOW),STEP]),
                      dict(watch_region=REGION),dict(preview_timeout_ms=300)):
            self.assertIn("error",self.run_plan(**extra),extra)
        self.assertFalse(self.d.input)
        self.assertFalse(self.factory.called)

    def test_no_fresh_frame_never_grants_input(self):
        class Stale(View):
            def next(self):
                return super().next() if self.frame==2 else None
        self.factory.side_effect=Stale
        data=self.run_plan()
        self.assertEqual(data.get("code"),"scene_timeout",data)
        self.assertEqual(len(self.d.input),1)

    def test_manual_takeover_in_sample_is_not_a_retry(self):
        def sample(view):
            view.frame+=1
            if view.frame==4:self.d.interrupted=True
            return view.pixels
        with patch.object(View,"next",sample):
            result=self.run_plan()
        self.assertTrue(result.get("requires_user_resume"),result)
        self.assertEqual(result["code"],"manual_stop")
        self.assertEqual(len(self.d.input),1)

    def test_changed_window_drops_partial_image(self):
        def sample(view):
            view.frame+=1
            if view.frame==4:self.d.foreground=False
            return view.pixels
        with patch.object(View,"next",sample):
            data=self.run_plan(preview_region=REGION)
        self.assertEqual(data.get("code"),"scene_unavailable",data)
        self.assertNotIn("preview",data)
        self.assertEqual(len(self.d.input),1)


class PortableSceneGuard(unittest.TestCase):
    def test_portable_repaint_stops_next_key_before_dispatch(self):
        fixture=test_portable_lifetime.Lifetime()
        with patch("skyportable.lease",return_value=None), Desktop() as app:
            app.driver=fixture.driver()
            app.start("1.2","Check a neutral widget")
            keys=[dict(action="key",key="tab")]*2
            def handle(step):
                app.dll.push(bytes([128])*20*20*4)
            with patch.object(app.guard,"keyboard",side_effect=handle) as keyboard:
                result=app.dispatch("run",dict(ARGS,session=app.token,plan=keys,guard_region=[1,1,12,12]))
            self.assertEqual(result.get("code"),"scene_changed",result)
            self.assertEqual(keyboard.call_count,1)
            self.assertEqual(len(result["steps"]),1)
            self.assertFalse(app.dll.closed.is_set())
            self.assertTrue(app.stats()["foreground"])


if __name__=="__main__":unittest.main()
