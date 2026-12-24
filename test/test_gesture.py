"""Neutral pointer receipts and fail-closed interruptions. No desktop calls."""
import base64
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_transfer import engine_fixture
from skydive_pipeline.anchors import Anchors
from skytools import explain

HANDOFF="Maus übernommen. Eingabe angehalten."


class Gestures(unittest.TestCase):
    def simulate(self,cut=None,apply=True):
        e=engine_fixture()
        cursor=[]
        controls=[]
        now=[0.0]
        def native(cmd,**args):
            controls.append(cmd)
            if cmd=="stats":
                return dict(window="37.42",bounds=[0,0,450,300],frames=8,generation=1,foreground=True)
            if cmd=="compare":return dict(change=0.,contrast=40,frame=9)
            if cmd=="send":
                if cut==len(cursor):raise RuntimeError(HANDOFF)
                cursor.append((args["kind"],args["x"],args["y"]))
                if args["kind"]=="down":now[0]+=.09
            return {}
        def wait(s):
            now[0]+=s
        def locate(step):
            return (19,45),dict(end_point=[312,189],frame=7,source="preview",label="Tile")
        step=dict(action="drag",target="Tile",to=[312,189],duration_ms=140)
        with patch.object(e,"native",side_effect=native),patch.object(e,"locate",side_effect=locate), \
                patch.object(e,"clock",side_effect=lambda:now[0]),patch.object(e.time,"sleep",side_effect=wait):
            result=explain(e.run([step],apply))
        self.assertEqual(controls[-1],"disarm")
        self.assertEqual(controls.count("compare"),1)  # No pinned preview for ordinary drags.
        return result,cursor

    def preview_drag(self,apply,change=0.,contrast=80):
        e=engine_fixture()
        e.task=SimpleNamespace(anchors=Anchors(),progress=lambda steps:None,describe=lambda:{})
        state=dict(window="37.42",bounds=[0,0,1200,600],frames=11,generation=1,foreground=True)
        region=[40,20,1024,512]
        image=Image.new("RGB",(512,256),"white")
        draw=ImageDraw.Draw(image)
        draw.ellipse([20,116,44,140],fill="black")
        draw.rectangle([273,63,495,193],fill="#05b69b")
        buf=io.BytesIO()
        image.save(buf,format="JPEG",quality=92)
        jpeg=buf.getvalue()
        anchor=e.task.anchors.preview(state,region,jpeg)["anchor"]
        step=dict(action="drag",via="preview",target="Tile",anchor=anchor,point=[32,128],
                  to=[384,128],duration_ms=60)
        probes,sent=[],[]
        def native(cmd,**args):
            if cmd=="stats":return dict(state)
            if cmd=="vision":return dict(frame=10,box=region,jpeg=base64.b64encode(jpeg))
            if cmd=="compare":
                probes.append(args)
                if len(probes)==1:return dict(change=0.,contrast=80,frame=11)
                return dict(change=change,contrast=contrast,frame=12)
            if cmd=="send":
                self.assertEqual(len(probes),2)
                sent.append(args["kind"])
            return {}
        with patch.object(e,"native",side_effect=native):
            result=e.run([step],apply)
        self.assertEqual(probes[0],dict(x=105,y=277,radius=46))
        self.assertEqual(len(probes),2)
        self.assertEqual((probes[1]["x"],probes[1]["y"]),(809,277))
        self.assertGreater(probes[1]["radius"],220)
        return result,sent

    def test_preview_drag_checks_scaled_drop_area_before_press_and_in_dry_run(self):
        for apply in (False,True):
            with self.subTest(apply=apply):
                result,sent=self.preview_drag(apply)
                receipt,=result["steps"]
                self.assertEqual((receipt["checked_frame"],receipt["end_checked_frame"]),(11,12))
                self.assertEqual(receipt["applied"],apply)
                if apply:
                    self.assertEqual((sent[0],sent[-1]),("down","up"))
                    self.assertEqual(receipt["input_frame"],12)
                else:self.assertEqual(sent,[])

    def test_changed_or_missing_drop_target_prevents_even_button_down(self):
        for apply in (False,True):
            for change,contrast in ((.001,80),(0.,5)):
                with self.subTest(apply=apply,change=change,contrast=contrast):
                    result,sent=self.preview_drag(apply,change,contrast)
                    self.assertIn("Ziehziel",result["error"])
                    self.assertEqual((result["steps"],sent),([],[]))
                    self.assertNotIn("partial_input",result)

    def test_missing_preview_target_is_a_pre_input_rejection(self):
        e=engine_fixture()
        calls=[]
        def native(cmd,**args):
            calls.append(cmd)
            return dict(window="37.42",bounds=[0,0,450,300],frames=8,generation=1,foreground=True)
        with patch.object(e,"native",side_effect=native),patch.object(e,"locate",side_effect=e.MissingTarget()):
            result=e.run([dict(action="click",target="Tile")],True)
        self.assertEqual(result["code"],"preview_no_target")
        self.assertFalse(result["check_effect_before_retry"])
        self.assertNotIn("send",calls)

    def test_drag_reaches_both_endpoints_after_press_delay(self):
        result,positions=self.simulate()
        self.assertEqual(positions[0],("down",19,45))
        self.assertEqual(positions[-1],("up",312,189))
        moves=positions[1:-1]
        self.assertEqual(moves[0],("move",19,45))
        self.assertEqual(moves[-1],("move",312,189))
        self.assertGreaterEqual(len(moves),20)
        self.assertEqual(result["steps"][0]["moves"],len(moves))
        self.assertNotIn("partial_input",result)

    def test_handoff_has_no_success_and_never_resumes_a_partial_drag(self):
        for cut,phase in ((0,"press_requested"),(1,"pressed"),(4,"moving")):
            with self.subTest(cut=cut):
                result,positions=self.simulate(cut)
                self.assertEqual(result["code"],"manual_stop")
                self.assertTrue(result["requires_user_resume"] and result["check_effect_before_retry"])
                self.assertFalse(result["steps"])
                part=result["partial_input"]
                self.assertEqual(part["phase"],phase)
                self.assertEqual(len(positions),cut)
                self.assertEqual(part["moves"],max(0,cut-1))
                if cut:self.assertEqual(part["last_sent_point"],list(positions[-1][1:]))
                else:self.assertNotIn("last_sent_point",part)

    def test_preview_has_no_button_receipt(self):
        result,positions=self.simulate(apply=False)
        self.assertEqual(positions,[])
        self.assertFalse(result["steps"][0]["applied"])
        self.assertNotIn("partial_input",result)


if __name__=="__main__":unittest.main()
