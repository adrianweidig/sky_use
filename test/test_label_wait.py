"""Neutral multi-step interaction. No OS, foreground, key or model access."""
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import test_adapters
from test_adapters import START, SESSION
import skyportable
from skydive_pipeline import label_wait, feedback

BOX = [20,10,250,130]
STEP = dict(action="wait_label",target="Stage ready",region=BOX,timeout_ms=300)
NEXT = dict(action="key",key="right")
FIRST = dict(action="key",key="left")


class WindowsPlan(unittest.TestCase):
    def setUp(self):
        a = self.fixture = test_adapters.Adapters()
        self.addCleanup(a.doCleanups)
        a.setUp()
        self.d=a.desktop
        a.codex("start",**START)
        self.seq = 3
        self.labels = {4:["pending"],5:[" stage  READY "]}
        self.reads = []
        self.after_scan=lambda:None
        self.d.engine.native = self.native
        self.enterContext(patch.object(label_wait,"RegionStream",return_value=Mock(next=lambda:None)))

    def native(self, kind, **kw):
        if kind == "wait":
            self.assertLessEqual(kw["ms"],50)
            self.seq += 1
        data = self.d.native(kind, **kw)
        if kind in ("wait","stats"):
            data["frames"] = self.seq
        if kind in ("controls","ocr"):
            self.assertEqual(kw["region"],BOX)
            self.reads.append((kind,self.seq))
            data.update(frame=self.seq,targets=[dict(label=s,role="text",box=[40+i*90,30,70,19])
                                               for i,s in enumerate(self.labels.get(self.seq,[]))])
            self.after_scan()
        return data

    def plan(self, *steps, caller=None, **kw):
        args = dict(session=SESSION,apply=True,plan=list(steps))
        return (caller or self.fixture.codex)("run",**dict(args,**kw))

    def test_waits_only_for_new_frames_in_both_clients(self):
        for caller,via in ((self.fixture.codex,"ocr"),(self.fixture.hermes,"uia")):
            self.seq = 3
            self.reads.clear()
            self.d.input.clear()
            data=self.plan(FIRST,dict(STEP,via=via),NEXT,caller=caller)
            self.assertNotIn("error",data)
            self.assertEqual([s["applied"] for s in data["steps"]],[True,False,True])
            gate=data["steps"][1]
            self.assertEqual((gate["frame"],gate["checks"],gate["matched"],gate["source"]),(5,2,True,via))
            self.assertEqual([n for _,n in self.reads],[4,5])
            self.assertEqual(len(self.d.input),2)
            self.assertNotRegex(json.dumps(data).lower(),"ready|pending|jpeg")

    def test_ambiguous_stops_before_next_step_and_retains_first_receipt(self):
        self.labels[4]=["Stage ready","stage ready"]
        data=self.plan(FIRST,STEP,NEXT)
        self.assertEqual((data["code"],data["failed_step"]),("label_ambiguous",2))
        self.assertEqual(len(data["steps"]),1)
        self.assertTrue(data["steps"][0]["applied"] and data["check_effect_before_retry"])
        self.assertEqual(len(self.d.input),1)
        self.assertEqual(self.d.calls[-1],"disarm")

    def test_dry_runs_do_not_read_any_label_or_wait(self):
        data=self.plan(STEP,apply=False)
        self.assertFalse(data["steps"][0]["checked"])
        self.assertFalse(self.d.input or self.reads)

    def test_no_model_no_output_and_empty_critical_text_is_only_read(self):
        self.labels[3]=["Purchase"]
        data=self.plan(dict(STEP,target="Purchase"))
        self.assertTrue(data["steps"][0]["matched"])
        self.assertNotIn("Purchase",json.dumps(data))
        self.assertFalse(self.d.input)

    def test_press_while_scanning_pins_stop(self):
        self.after_scan = lambda:setattr(self.d,"interrupted",True)
        data = self.plan(FIRST,STEP,NEXT)
        self.assertEqual(data["code"],"manual_stop")
        self.assertTrue(data["requires_user_resume"])
        self.assertEqual(len(self.d.input),1)

    def test_no_reuse_across_focus_geometry_or_generation_changes(self):
        self.after_scan=lambda:setattr(self.d,"foreground",False)
        data=self.plan(FIRST,STEP,NEXT)
        self.assertEqual(data["code"],"label_unavailable")
        self.assertEqual(len(self.d.input),1)
        self.assertNotIn("focus_step",data)

    def test_invalid_last_check_blocks_even_first_input(self):
        for extra in (dict(region=[0,0,640,480]),dict(region=[600,10,60,55]),dict(timeout_ms=True),
                      dict(wait_ms=12),dict(region=None),dict(target="  "),dict(via="decision"),
                      dict(anchor="1"*16),dict(via="accessibility"),dict(timeout_ms=5001)):
            self.assertIn("error",self.plan(FIRST,dict(STEP,**extra)))
        self.assertIn("error",self.plan(dict(action="focus",window=START["window"]),STEP,NEXT))
        self.assertFalse(self.d.input or self.reads)
        with self.assertRaises(ValueError):
            feedback.validate_options(dict(apply=True,plan=[STEP],preview_region=BOX))
        with self.assertRaises(ValueError):
            feedback.validate_options(dict(apply=True,plan=[STEP,NEXT],guard_region=BOX))


class PortablePlan(unittest.TestCase):
    def test_skip_only_pixel_identical_misses_and_never_racing_ocr(self):
        for race in (False,True):
            st=dict(window="1.2",generation=1,bounds=[0,0,640,480],foreground=True,frames=1)
            class Live:
                pixels=bytearray(16)
                def next(self):
                    self.frame=st["frames"]
                    if self.frame==5:self.pixels[-1]=1
                    return self.pixels
            def advance(*a):st["frames"]+=1
            def scan(region,source):
                if race and st["frames"]==1:advance()
                return ([dict(label=STEP["target"])] if st["frames"]==5 else []),st["frames"]
            gate=label_wait.LabelGate([STEP],lambda:st,scan,advance,lambda:False,Mock())
            with patch.object(label_wait,"RegionStream",return_value=Live()):
                result=gate.wait(STEP,1,0)
            self.assertEqual((result["frame"],result["checks"],result["ocr_skipped"]),(5,3,1) if race else (5,2,3))

    def test_label_check_in_one_armed_block_and_low_confidence_stops(self):
        for quality in (49,91):
            window=SimpleNamespace(token="1.2")
            state=dict(window=window.token,generation=1,bounds=[0,0,640,480],foreground=True,frames=1)
            app=SimpleNamespace(window=window,guard=Mock(),task=Mock(),check=lambda:None,live=Mock(),
                                stats=lambda:state,dll=Mock(),lookup=Mock())
            app.guard.arm.side_effect=nullcontext
            app.dll.sky_watch.return_value=False
            app.dll.read.side_effect=lambda *a:SimpleNamespace(frame=state["frames"])
            def keyboard(*a):
                state["frames"]+=1
            app.guard.keyboard.side_effect=keyboard
            app.lookup.scan.return_value=([dict(label=STEP["target"],confidence=quality)],SimpleNamespace(frame=2))
            with patch.object(label_wait,"RegionStream",return_value=Mock(next=lambda:None)):
                result = skyportable.Desktop.run(app,[FIRST,STEP,NEXT],True)
            app.guard.arm.assert_called_once()
            app.lookup.scan.assert_called_once_with(BOX,"ocr")
            self.assertEqual(app.guard.keyboard.call_count,1 if quality<50 else 2)
            if quality<50:
                self.assertEqual(result["code"],"label_uncertain")
            else:
                self.assertTrue(result["steps"][1]["matched"])

    def test_missed_deadline_stale_result_or_invalidated_frame_fails_closed(self):
        for issue in ("slow","stale","changed","resized","silent","error"):
            state=dict(window="1.2",generation=1,bounds=[0,0,640,480],foreground=True,frames=2)
            now=[0.]
            def advance(*a):
                now[0]+=0.09
            def scan(region,source):
                if issue=="changed":state["generation"]+=1
                if issue=="resized":state["bounds"][2]+=1
                if issue=="slow":now[0]+=1
                if issue=="error":raise RuntimeError("private content")
                return [dict(label=STEP["target"])], 1 if issue=="stale" else 2
            gate=label_wait.LabelGate([STEP],lambda:state,scan,advance,lambda:False)
            with patch.object(label_wait,"clock",side_effect=lambda:now[0]),self.assertRaises(label_wait.LabelStop) as err:
                gate.wait(STEP,1,2 if issue=="silent" else 1)
            self.assertEqual(err.exception.details["code"],"label_timeout" if issue in ("slow","silent") else "label_unavailable")
            self.assertNotIn("private",str(err.exception))
