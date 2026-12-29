"""Offline contract tests. Mock frames and receipts. No Windows input or model service."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from time import perf_counter as clock
from threading import Lock

from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import risk
from skydive_pipeline import clef_layout as layout, clef_window as window


def panel(pos):
    im = Image.new("RGB",(500,280),"#252525")
    draw=ImageDraw.Draw(im)
    for i,(x,y) in enumerate([(30,22),(330,45),(142,202)]):
        draw.rectangle((x,y,x+72,y+46),fill="blue" if i==pos else "white")
    return im


PLAN=[dict(action="click",via="clef_window",target="menu"),
      dict(action="click",via="clef_window",target="theme",expect="enabled")]


class FakeStream:
    def __init__(self):
        self.current = 1
        self.frame = 0
        self.size = (500,280)
        self.age_ms = 1
        self.screens = [panel(0),panel(1),panel(2)]
        for idx,color in [(1,"orange"),(2,"green")]:
            self.screens[idx].paste(color,[(330,45,403,92),(142,202,215,249)][idx-1])

    def next(self):
        if self.frame>=self.current:
            raise RuntimeError("no effect")
        self.frame=self.current
        return self.screens[self.frame-1].tobytes("raw","BGRX")


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.sent=[]
        self.view=FakeStream()
        self.stopped=False
        self.head=dict(window="123.4",foreground=True,generation=3,dpi=144,bounds=[0,0,500,280])
        self.state=dict(self.head)
        self.host=SimpleNamespace(
            task=SimpleNamespace(settings=None,inference=Lock()),
            dll=SimpleNamespace(sky_watch=lambda _:self.stopped),
            native=self.native,notice=lambda *_:None,timing=lambda t:(clock()-t)*1000,
            U=SimpleNamespace(GetSystemMetrics=lambda k:4,GetDoubleClickTime=lambda:500))
        def locate(task,target,im,boxes,guard):
            guard()
            idx={"menu":0,"theme":1,"enabled":2}[target]
            box=layout.detect(im)[idx]
            if box not in boxes:
                raise ValueError("not a new target")
            return box,dict(confidence=.97,model_calls=1,decision_ms=10)
        mocks=[patch.object(window,"RegionStream",return_value=self.view),
               patch.object(window.visual,"binding",return_value=SimpleNamespace(identity=lambda:"local")),
               patch.object(window.pixels,"move",return_value=1),
               patch.object(layout,"locate",side_effect=locate)]
        self.selection_stub=mocks[-1]
        for item in mocks:
            self.locate=item.start()
            self.addCleanup(item.stop)
        self.flow=window.WindowFlow(self.host,self.head,PLAN)

    def native(self,op,**args):
        if op=="stats":
            return self.state
        if op!="send" or args["kind"]!="click":
            raise AssertionError(op)
        self.sent.append((args["x"],args["y"]))
        self.view.current+=1
        return dict(input_frame=self.view.current-1)

    def test_two_clicks_three_choices(self):
        first,second=[self.flow.step(step,True) for step in PLAN]
        self.assertEqual(self.locate.call_count,3)
        self.assertEqual(first["effect_frame"],second["vision_frame"])
        self.assertEqual(second["effect"],"expected_visual")
        self.assertEqual(self.sent,[(67,46),(367,69)])

    def test_absence_after_input_retains_receipt(self):
        self.view.screens[1]=self.view.screens[0]
        result=self.flow.step(PLAN[0],True)
        self.assertTrue(result["applied"] and result["effect_error"])
        self.assertIsNone(self.flow.pending)
        with self.assertRaises(ValueError):
            self.flow.step(PLAN[1],True)
        self.assertEqual(len(self.sent),1)

    def test_takeover_and_stale_stop(self):
        self.flow.step(PLAN[0],True)
        self.stopped=True
        with self.assertRaises(RuntimeError):
            self.flow.step(PLAN[1],True)
        self.stopped=False
        self.view.age_ms=451
        with self.assertRaises(ValueError):
            self.flow.find("menu")
        self.state["window"]="124.4"
        with self.assertRaises(ValueError):
            self.flow.guard()
        self.assertEqual(len(self.sent),1)

    def test_target_changed_after_movement(self):
        with patch.object(window.pixels,"move",side_effect=lambda *_:self.view.screens.__setitem__(0,panel(2))):
            with self.assertRaises(ValueError):
                self.flow.step(PLAN[0],True)
        self.assertFalse(self.sent)

    def test_preflight_and_preview(self):
        window.check_plan(PLAN,True)
        for plan in [PLAN[:-1],PLAN*2,PLAN+[dict(action="key",key="a")],
                     [dict(PLAN[-1],region=[0,0,20,20])],[dict(PLAN[-1],target="enabled")]]:
            with self.assertRaises(ValueError):
                window.check_plan(plan,True)
        warning=risk.plan_warning([PLAN[0],dict(PLAN[1],target="Senden")],windows=True,apply=True)
        self.assertEqual(warning["critical_steps"],[dict(step=2,effect="send")])
        self.assertEqual(self.flow.step(PLAN[0],False)["deferred_steps"],1)
        self.assertFalse(self.sent)

    def test_duplicate_and_unchanged(self):
        im=panel(0)
        boxes=layout.detect(im)
        self.assertEqual(len(boxes),3)
        self.assertEqual(layout.items(im,boxes,im),[])
        with self.assertRaises(ValueError):
            layout.unique(im,boxes[1],boxes,[])
        with self.assertRaises(ValueError):
            layout.unique(im,boxes[0],boxes,[layout.signature(im,boxes[0])])
        self.assertEqual(layout.size_for(3840,2160),(1280,720))

    def test_two_sheets_veto_blank_ambiguous_and_duplicates(self):
        im=Image.new("RGB",(700,420),"#1c2a33")
        draw=ImageDraw.Draw(im)
        for i in range(12):
            x,y=30+i%4*150,48+i//4*120
            draw.rectangle((x,y,x+94,y+45),fill="orange" if i==10 else "white")
        boxes=layout.detect(im)
        self.assertEqual(len(boxes),12)
        cfg=SimpleNamespace(min_visual_confidence=.85,min_margin=.15)
        def answer(request, key):
            options=[c["value"] for c in request["choices"]]
            self.assertIn(key,options)
            return dict(name=request["name"],choice=key,
                        probabilities={k:.96 if k==key else .04/(len(options)-1) for k in options})
        def service(ep,route,payload,guard):
            self.assertEqual(len(payload["images"]),2)
            q=payload["questions"]
            return dict(answers={k:answer(q[k],key) for k,key in
                        [("position",position),("image",page)]})
        with patch.object(layout,"post",side_effect=service):
            for page,position in [("NONE","TOP_CENTER"),("SECOND","BOTTOM_LEFT"),
                                  ("FIRST","TOP_LEFT"),("FIRST","NONE")]:
                with self.assertRaises(ValueError):
                    layout.two_sheets(cfg,"x",im,boxes,lambda:None)
            page,position="SECOND","TOP_CENTER"
            idx,*_=layout.two_sheets(cfg,"x",im,boxes,lambda:None)
            self.assertEqual(idx,10)

    def test_dense_discovery_keeps_mapping_after_narrowing(self):
        self.selection_stub.stop()
        im=Image.new("RGB",(630,450),"black")
        draw=ImageDraw.Draw(im)
        for i in range(36):
            x,y=26+i%6*104,18+i//6*75
            draw.rectangle((x,y,x+40,y+28),fill="orange")
        boxes=layout.detect(im)
        self.assertEqual(len(boxes),36)
        task=SimpleNamespace(settings=None,call=unittest.mock.Mock(side_effect=[(8,.97),(3,.99)]),
                             caller=SimpleNamespace(elapsed=110))
        selected,meta=layout.locate(task,"item",im,boxes,lambda:None)
        self.assertEqual(selected,boxes[-1])
        self.assertEqual(meta["model_calls"],2)
        self.assertEqual(meta["group_size"],4)
