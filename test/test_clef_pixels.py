"""Neutral images only. No desktop calls or model starts."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import clef_pixels as p


def panel():
    im=Image.new("RGB",(210,48),"#2c303a")
    d=ImageDraw.Draw(im)
    d.line((27,24,43,24),fill="white",width=2)
    d.rectangle((97,16,113,32),outline="white",width=2)
    for sign in (-1,1):
        d.line((167,24-sign*8,183,24+sign*8),fill="white",width=2)
    return im


class Pixels(unittest.TestCase):
    def setUp(self):
        self.step=dict(action="click",via="clef_pixels",region=[10,20,210,48],
                       within=[90,22,44,40],target="square",effect_region=[5,110,60,30])
        self.cfg=SimpleNamespace(min_visual_confidence=.85,min_margin=.15)

    def test_positions_and_resize_guard(self):
        im=panel()
        boxes=p.segments(im)
        self.assertEqual(list(p.options(boxes,im.size)),["LEFT","MIDDLE","RIGHT"])
        self.assertEqual([p.square_icon(im,b) for b in boxes],[False,True,False])
        soft=Image.new("RGB",(90,90),"#30343A")
        draw=ImageDraw.Draw(soft)
        for i in (0,1):
            draw.line((16,16+i*58,74,74-i*58),fill="white",width=7)
        soft=soft.resize((24,24),Image.Resampling.LANCZOS)
        self.assertFalse(p.square_icon(soft,p.edges(soft).getbbox()))
        moved=im.copy()
        moved.paste("red",(95,18,104,27))
        self.assertFalse(p.same_icon(im,moved,boxes[1]))
        self.assertTrue(p.same_icon(im,im.copy(),boxes[1]))
        with self.assertRaises(ValueError):
            p.segments(Image.new("RGB",im.size))

    def test_static_window_reopens_only_before_arming(self):
        old=dict(window="1.2",bounds=[0,0,500,360],dpi=144,generation=1,age_ms=700,foreground=True)
        new=dict(old,generation=2,age_ms=4)
        calls=[]
        def native(op,**kw):
            calls.append((op,kw))
            return old if op=="stats" else new
        host=SimpleNamespace(native=native,dll=SimpleNamespace(sky_watch=lambda _:0),watcher=None,
            task=SimpleNamespace(settings=self.cfg),window_id=lambda w:dict(hwnd=1,pid=2))
        with patch.object(p,"cursor",return_value=(0,0)),patch.object(p.visual,"binding"), \
                patch("skydive_pipeline.transport.systemone_format"):
            self.assertTrue(p.prepare(host,old))
            self.assertEqual(calls[-1],("switch",dict(activate=False,hwnd=1,pid=2)))
            new["window"]="3.4"
            with self.assertRaises(ValueError):
                p.prepare(host,old)

    def test_scoped_click_only(self):
        p.validate(self.step)
        for kw in [dict(action="type"),dict(effect_region=[2,2,100,100]),
                   dict(region=[0,0,3500,3500]),dict(choices=["A"]),
                   dict(within=[0,0,500,500]),dict(window_state="restored")]:
            with self.assertRaises(ValueError):
                p.validate({**self.step,**kw})

    def test_model_cannot_supply_coordinates_or_authorize_missing_items(self):
        im=panel()
        for choice,scores in [("NONE",[.01,.01,.01,.97]),("LEFT",[.52,.46,.01,.01]),
                              ("X",[.91,.03,.03,.03]),("LEFT",[.96,.21,.03,.01])]:
            ans=dict(choice=choice,probabilities=dict(zip(["LEFT","MIDDLE","RIGHT","NONE"],scores)))
            with patch.object(p.visual,"binding"),patch.object(p,"post",return_value={
                    "answers":{"position":ans}}),self.assertRaises(ValueError):
                p.select(self.cfg,"square",im,p.segments(im),lambda:None)

    def test_no_accessibility_or_stale_input(self):
        before=dict(generation=1,frames=4,bounds=[0,0,500,360],window="1.2",foreground=True)
        sent=[]
        def native(op,**kw):
            if op=="stats":return before
            if op=="send":
                sent.append(kw)
                return dict(input_frame=6)
            raise AssertionError(op)
        import threading
        user=SimpleNamespace(GetSystemMetrics=lambda _:4,GetDoubleClickTime=lambda:500)
        host=SimpleNamespace(dll=SimpleNamespace(sky_watch=lambda _:0),native=native,U=user,
            task=SimpleNamespace(settings=self.cfg,caller=SimpleNamespace(elapsed=1),
                call=lambda *_:(1,.98),inference=threading.Lock()),timing=lambda _:0,
            notice=lambda *_:None)
        im=panel()
        base=Image.new("RGB",(60,30))
        def run(age,after):
            with patch.object(p.visual,"binding"),patch.object(p,"move",return_value=0), \
                 patch.object(p,"read",side_effect=[(base,3,1),(im,4,age),(after,5,0),
                            (base,5,0),(im,6,0)]),patch.object(p,"verify_effect",return_value={"effect_frame":7}):
                return p.execute(host,self.step,True,before)
        with self.assertRaises(ValueError):
            run(500,im)
        with self.assertRaises(ValueError):
            run(0,Image.new("RGB",im.size))
        self.assertFalse(sent)
        result=run(0,im)
        self.assertEqual(result["effect_frame"],7)
        self.assertEqual(sent,[{"kind":"click","x":116,"y":45}])
