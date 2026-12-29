"""Offline. No model, native calls, screenshots or real input."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from types import SimpleNamespace
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import clef_vision as v, connection
from skydive_pipeline.config import CustomDecision

class Clef(unittest.TestCase):
    def setUp(self):
        self.click=dict(action="click",via="clef",region=[0,0,320,160],target="blue",choices=["A","B"])
        self.wait=dict(action="wait_label",via="uia",region=[10,10,120,45],target="Done")
        self.ep=connection.PublishedDecision(model=v.MODEL,url="http://127.0.0.1:8101",
            protocol="systemone",auth_ref="none",capabilities=("choice","text","image"))
        self.cfg=SimpleNamespace(decision_mode="model",decision=self.ep)

    def test_only_live_eclipse_image_lease(self):
        with patch.object(connection,"discover",return_value=("ready",self.ep)) as discover:
            self.assertIs(v.binding(self.cfg),self.ep)
            discover.return_value=("off",None)
            with self.assertRaises(RuntimeError):v.binding(self.cfg)
            for change in (dict(model="other"),dict(protocol="decide"),dict(capabilities=("choice","text"))):
                ep=self.ep.model_copy(update=change)
                self.cfg.decision=ep
                discover.return_value=("ready",ep)
                with self.assertRaises(ValueError):v.binding(self.cfg)
            self.cfg.decision=CustomDecision(url=self.ep.url,model=v.MODEL,protocol="systemone")
            with self.assertRaises(ValueError):v.binding(self.cfg)

    def test_consecutive_singles_refresh_only_the_repeated_crop(self):
        region=self.click["region"]
        state=dict(window="10.2",bounds=region,generation=3,foreground=True,frames=8,age_ms=1)
        last=("10.2",3,(50,60),(tuple(region),hash(b"A")),10.5)
        self.assertEqual(v.repeat_deadline(last,state,(51,61),(4,4)),10.5)
        self.assertFalse(v.repeat_deadline(last,state,(110,61),(4,4)))
        self.assertFalse(v.repeat_deadline(last,dict(state,generation=4)))
        raw=dict(box=region,frame=8)
        with patch.object(v,"clock",return_value=10),patch.object(v,"wait_until") as pause:
            read=Mock(side_effect=[(b"A",raw),(b"B",raw)])
            sample=v.sample(last,read,lambda:state,lambda:False,region)
            self.assertEqual(sample[2],b"B")
            pause.assert_called_once()
            pause.reset_mock()
            v.sample(last,lambda:(b"C",raw),lambda:state,lambda:False,region)
            pause.assert_not_called()
            with self.assertRaises(RuntimeError):
                v.sample(last,lambda:(b"A",raw),lambda:state,lambda:True,region)

    def test_guard_motion_and_change(self):
        v.check_plan([self.click,self.wait],True)
        with self.assertRaises(ValueError):v.check_plan([self.click],True)
        before=dict(window="10.2",bounds=[0,0,320,160],generation=1,foreground=True)
        for state,stop,age in [(before,True,0),(dict(before,generation=2),False,0),
                               (dict(before,foreground=False),False,0),(before,False,.5)]:
            with self.assertRaises(RuntimeError):v.current(before,state,v.clock()-age,stop)
        move=Mock()
        with patch.object(v,"sleep"),self.assertRaises(RuntimeError):
            v.motion((0,0),(320,20),move,Mock(side_effect=[None,RuntimeError()]))
        self.assertEqual(move.call_count,1)
        self.assertEqual(list(v.trajectory((12,2),(320,180)))[-1][1],(320,180))
        a=Image.new("RGB",(162,90))
        self.assertIsNone(v.changed_tiles(a,a))
        b=a.copy()
        b.putpixel((160,80),(1,0,0))
        self.assertEqual(v.changed_tiles(a,b),(128,64,162,90))

    @unittest.skipUnless(sys.platform=="win32","Windows engine")
    def test_real_route_with_mocked_native_and_model(self):
        import engine as e
        rows=[dict(label=k,box=[i*150+30,50,80,40],role="button") for i,k in enumerate("AB")]
        stats=dict(window="10.2",bounds=[0,0,320,160],generation=1,foreground=True,frames=4,age_ms=2)
        def native(cmd,**args):
            if cmd=="controls":return dict(targets=rows)
            if cmd=="compare":return dict(frame=4,contrast=55,change=0)
            if cmd=="stats":return stats
            if cmd=="vision":return dict(frame=4,box=self.click["region"],jpeg="YWJj")
            raise AssertionError(cmd)
        import threading
        task=SimpleNamespace(settings=self.cfg,inference=threading.Lock(),
            choose=Mock(return_value=(1,dict(model=v.MODEL))))
        with patch.object(connection,"discover",return_value=("ready",self.ep)), \
             patch.object(e,"native",side_effect=native),patch.object(e,"notice"), \
             patch.object(e,"dll",SimpleNamespace(sky_watch=lambda _:0)),patch.object(e,"task",task):
            e.validate(self.click)
            point,info=e.locate(self.click)
            self.assertEqual(point,(220,70))
            self.assertEqual(info["model_input"],"image")
            self.assertEqual(task.choose.call_args.args[0],b"abc")
            stats["age_ms"]=480
            with self.assertRaises(RuntimeError):e.locate(self.click)
            task.choose.assert_called_once()

    @unittest.skipUnless(sys.platform=="win32","Windows engine")
    def test_closed_loop_uses_one_vote_and_a_new_result(self):
        import engine as e
        import threading
        events=[]
        rows=[dict(label=k,box=[i*150+30,50,80,40],role="button") for i,k in enumerate("AB")]
        done=dict(label="Done",box=[20,20,60,30],role="text")
        stats=dict(window="10.2",bounds=[0,0,320,160],generation=1,foreground=True,frames=4,age_ms=1)
        def native(cmd,**args):
            if cmd=="controls":return dict(targets=rows+([done] if "click" in events else []))
            if cmd=="compare":return dict(frame=4,contrast=55,change=0)
            if cmd=="stats":return dict(stats)
            if cmd=="vision":return dict(frame=4,box=self.click["region"],jpeg="YWJj")
            if cmd=="send":
                events.append(args["kind"])
                if args["kind"]=="click":stats["frames"]+=1
                return dict(input_frame=4)
            if cmd in {"arm","disarm","forget","wait"}:return {}
            raise AssertionError(cmd)
        task=SimpleNamespace(settings=self.cfg,inference=threading.Lock(),progress=Mock(),
                             choose=Mock(return_value=(1,dict(model=v.MODEL))))
        user=Mock()
        user.GetDoubleClickTime.return_value=500
        user.GetWindowThreadProcessId.side_effect=lambda h,p:setattr(p._obj,"value",2)
        kernel=Mock()
        kernel.QueryFullProcessImageNameW.side_effect=lambda h,k,s,n:setattr(s,"value","panel.exe") or True
        with patch.object(connection,"discover",return_value=("ready",self.ep)), \
             patch.multiple(e,native=native,U=user,K=kernel,dll=SimpleNamespace(sky_watch=lambda _:0),
                            task=task,notice=Mock(),describe=lambda:dict(stats)),patch.object(v,"sleep"):
            result=e.run([self.click,self.wait],True)
            self.assertNotIn("error",result,result)
            self.assertEqual(events.count("click"),1)
            self.assertGreater(events.count("move"),1)
            self.assertTrue(result["steps"][1]["matched"])
            self.assertIn("vision_to_confirmation_ms",result["steps"][1])
            self.assertIn("error",e.run([self.click,self.wait],True))
            self.assertEqual(events.count("click"),1)
            task.choose.assert_called_once()
