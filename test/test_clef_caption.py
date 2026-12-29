"""Neutral Windows caption geometry and local handoff checks without real input."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import clef_caption as cc


def strip(mid="square",right="cross"):
    im=Image.new("RGB",(230,54),"#252525")
    draw=ImageDraw.Draw(im)
    for x,kind in [(65,"dash"),(130,mid),(195,right)]:
        if kind=="dash":
            draw.line((x-8,20,x+8,20),fill="white",width=2)
        elif kind=="cross":
            for y in (8,-8):
                draw.line((x-8,20-y,x+8,20+y),fill="white",width=2)
        elif kind=="square":
            draw.rectangle((x-8,12,x+8,28),outline="white",width=2)
    return im


class CaptionTests(unittest.TestCase):
    def test_middle_requires_square_and_distinct_neighbours(self):
        crop,square=cc.title_bounds(strip())
        self.assertEqual(cc.px.center(square),(131,21))
        self.assertEqual(len(cc.px.segments(strip().crop(crop))),3)
        for a,b in [("cross","cross"),("dash","cross"),("square","square"),("square","")]:
            with self.assertRaises(ValueError):
                cc.title_bounds(strip(a,b))

    def test_no_extra_command_or_coordinates(self):
        step=dict(action="click",via="clef_window",window_state="maximized")
        cc.validate(step)
        for change in [dict(action="type"),dict(target="Send"),dict(point=[0,0]),dict(window_state="close")]:
            with self.assertRaises(ValueError):
                cc.validate(dict(step,**change))

    def test_no_reacquisition_after_manual_stop_or_failed_receipt(self):
        import types
        sky=types.SimpleNamespace(desktop_access=lambda:{"controller_active":False})
        engine=Mock()
        engine.U.GetAsyncKeyState.return_value=0
        args=dict(session="initial",apply=True,plan=[dict(action="click",via="clef_window",window_state=s)
                  for s in ("restored","maximized")])
        head=dict(window="1.2",access="control",foreground=True,dpi=96)
        ok=dict(steps=[dict(point=[1,2],window_state="restored",new_size=[100,90],applied=True)],
                restart_capture=True)
        with patch.object(cc,"last_input",return_value=9),patch.dict(sys.modules,{"sky":sky,"engine":engine}), \
                patch.object(cc.px,"cursor",return_value=(1,2)), \
                patch.object(cc.px,"geometry",return_value=(False,(100,90))), \
                patch("skydive_pipeline.config.Settings.load"),patch("skydive_pipeline.clef_vision.binding"):
            for result in [dict(steps=[],error="stop"),ok]:
                invoke=Mock(side_effect=[head,result,dict(stopped=True,code="manual_stop")])
                self.assertIn("error",cc.paired(invoke,args))
                self.assertNotIn("skyuse_start",[c.args[0] for c in invoke.call_args_list])

    def test_scoped_rebind_and_transient_input(self):
        import types
        sky=types.SimpleNamespace(desktop_access=lambda:{"controller_active":False},Session=Mock())
        engine=Mock(task=None,live=None,watcher=None,indicator=None)
        engine.U.GetAsyncKeyState.return_value=0
        args=dict(session="initial",apply=True,plan=[dict(action="click",via="clef_window",window_state=s)
                  for s in ("restored","maximized")])
        head=dict(window="1.2",access="control",foreground=True,dpi=96)
        ok=dict(steps=[dict(point=[1,2],window_state="restored",new_size=[100,90],applied=True)],
                restart_capture=True)
        client=sky.Session.return_value
        client.open.return_value=head
        client.stopped.is_set.return_value=False
        client.dispatch.return_value=dict(steps=[dict(applied=True,window_state="maximized")])
        with patch.dict(sys.modules,{"sky":sky,"engine":engine}),patch.object(cc.px,"cursor",return_value=(1,2)), \
                patch.object(cc.px,"geometry",return_value=(False,(100,90))), \
                patch("skydive_pipeline.config.Settings.load"),patch("skydive_pipeline.clef_vision.binding"):
            def attempt():
                return cc.paired(Mock(side_effect=[head,ok,dict(stopped=True,code="already_stopped")]),args)
            with patch.object(cc,"last_input",side_effect=[11,11,12]):
                self.assertIn("error",attempt())
                sky.Session.assert_not_called()
            with patch.object(cc,"last_input",return_value=11):
                self.assertEqual(len(attempt()["steps"]),2)
                client.dispatch.assert_called_once()
                client.close.assert_called_once()
