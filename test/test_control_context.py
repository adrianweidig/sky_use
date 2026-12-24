"""Two visual questions share one image. No real network, desktop or keyboard."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"benchmarks"))
from context_ab import scene,guarded
from skydive_pipeline.control_context import (alignment_request, gate_state,
                                               supports_alignment, visual_facts)
from skydive_pipeline.control import authorized_keys,classify,decision_summary
from skydive_pipeline.control_context import direction_names,directed_choice


class Context(unittest.TestCase):
    def setUp(self):
        self.endpoint=SimpleNamespace(model="Cloudflare/clef-flash")
        self.cfg=SimpleNamespace(decision_mode="model",decision=self.endpoint,
                                 min_confidence=.65,min_margin=.15)
        self.task,self.labels,self.chords,self.jpeg,self.servo,_=scene(
            55,"positive","horizontal",False,self.cfg,"confirm")
        self.reply={"choice":"A1","probabilities":{"A0":.029,"A1":.95,"WAIT":.015,"STOP":.006}}

    def test_routing_is_narrow(self):
        def match():return supports_alignment(self.task,self.servo,self.chords)
        self.assertTrue(match())
        with patch.object(self.endpoint,"model","another-systemone-model"):
            self.assertTrue(match())
        for field,value in (("protocol","openai"),("remote",True),("protocol","decide")):
            with patch.object(self.endpoint,field,value,create=True):
                self.assertFalse(match())
        with patch.object(self.servo,"axis","angle"):self.assertFalse(match())
        self.assertFalse(supports_alignment(self.task,self.servo,{"A0":("j","k")}))
        self.assertFalse(supports_alignment(self.task,None,self.chords))
        self.task.success=None
        self.assertFalse(match())

    def test_directions_keep_original_order_and_block_opposite_vote(self):
        opts=dict(reversed(list(self.labels.items())))
        names=direction_names(self.servo,self.chords)
        self.assertEqual(names,{"A0":"LEFT","A1":"RIGHT"})
        self.assertIsNone(direction_names(self.servo,{"A0":("j","k")}))
        facts=visual_facts(self.servo)
        def reply(direction="RIGHT"):
            scores={k:(.97 if k==direction else .01) for k in ("RIGHT","LEFT","WAIT","STOP")}
            return dict(choice=direction,confidence=.97,probabilities=scores)
        answers=dict(control=reply())
        def ask(image=None):
            return directed_choice(self.task,opts,image,facts,names,self.endpoint)
        with patch("skydive_pipeline.control_context.post",return_value=dict(answers=answers)) as send:
            self.assertEqual(authorized_keys(ask(),self.chords,{"j","k"},0),("k",))
            self.assertEqual(send.call_args.args[2]["images"],[])
            self.assertNotIn("recent_actions",send.call_args.args[2]["state"])
            answers["control"]=reply("LEFT")
            self.assertFalse(authorized_keys(ask(),self.chords,{"j","k"},0))
            answers["control"]=reply()
            answers["gate"]=dict(choice="STOP",probabilities=dict(OPEN=.01,STOP=.99))
            self.assertEqual(ask(self.jpeg)["choice"],"STOP")
            self.assertEqual(len(send.call_args.args[2]["images"]),1)
            with self.assertRaises(ValueError):ask()
            del answers["gate"]
            answers["control"]["probabilities"]["RIGHT"]=True
            with self.assertRaises(ValueError):ask()
            with patch.object(self.endpoint,"remote",True,create=True):
                with self.assertRaises(ValueError):ask()

    def test_same_question_and_image_as_study(self):
        for phase in ("confirm","dev"):
            for axis in ("horizontal","vertical"):
                for case in ("negative","positive","aligned","missing","dialog","complete"):
                    task,labels,_,jpeg,servo,_=scene(999,case,axis,True,self.cfg,phase)
                    facts=visual_facts(servo)
                    body=alignment_request(task,labels,jpeg,facts)
                    self.assertEqual(body,guarded(task,labels,jpeg,facts,"checkpoint"))
                    self.assertEqual(list(body["questions"]),["gate","control"])
                    self.assertEqual(len(body["images"]),1)

    def test_only_one_combined_option_on_the_angular_route(self):
        from visibility import dial
        (task,labels,chords,jpeg,servo,_),_=dial(19765,"dim",self.cfg)
        self.assertTrue(supports_alignment(task,servo,chords))
        self.assertFalse(supports_alignment(task,servo,{"A0":("j",)}))
        self.assertFalse(supports_alignment(task,servo,{"A0":("j","k"),"A1":("j",)}))
        facts=visual_facts(servo)
        self.assertEqual(alignment_request(task,labels,jpeg,facts),
                         guarded(task,labels,jpeg,facts,"checkpoint"))
        with patch.object(self.endpoint,"remote",True,create=True):
            self.assertFalse(supports_alignment(task,servo,chords))

    def test_a_delayed_decision_from_a_hidden_marker_cannot_be_applied_later(self):
        from visibility import dial
        (task,labels,chords,jpeg,servo,_),_=dial(19770,"hidden",self.cfg)
        reply=dict(choice="A0",probabilities=dict(A0=.98,WAIT=.01,STOP=.01))
        for selected in ("OPEN","STOP"):
            p=.99 if selected=="OPEN" else .01
            gate=dict(choice=selected,probabilities=dict(OPEN=p,STOP=1-p))
            with patch("skydive_pipeline.control.post",return_value=dict(
                    answers=dict(gate=gate,control=reply))):
                result=classify(task,labels,jpeg,visual_facts(servo))
            self.assertEqual(authorized_keys(result,chords,{"j","k"},85),())
            if selected=="STOP":self.assertEqual(result["choice"],"STOP")

    def test_unrelated_fields_and_text_never_copy_to_state(self):
        self.task.progress([{"action":"type","applied":True,"text":"not-for-model"}])
        facts=dict(visual_facts(self.servo),window="private",_relation=(23,34,1))
        state=alignment_request(self.task,self.labels,self.jpeg,facts)["state"]
        self.assertEqual(set(state),{"motion","goal","success_label","recent_actions"})
        self.assertEqual(state["recent_actions"],["type"])
        self.assertNotIn("not-for-model",str(state))
        self.assertIn("RIGHT",state["motion"])

    def test_only_confirmed_open_allows_an_action(self):
        for p,expected in ((.91,("k",)),(.55,()),(.23,())):
            gate={"choice":"OPEN" if p>.5 else "STOP","probabilities":{"OPEN":p,"STOP":1-p}}
            answers={"control":self.reply,"gate":gate}
            with patch("skydive_pipeline.control.post",return_value={"answers":answers}) as api:
                ans=classify(self.task,self.labels,self.jpeg,visual_facts(self.servo))
                api.assert_called_once()
            keys=authorized_keys(ans,self.chords,{"j","k"},20)
            self.assertEqual(keys,expected)
            if p==.55:
                self.assertEqual(decision_summary(ans,self.chords,keys,20,900,self.cfg)["decision"],"gate_wait")
            if p==.23:self.assertEqual(ans["choice"],"STOP")
            self.assertEqual(authorized_keys(ans,self.chords,{"j","k"},1001),())

    def test_incomplete_or_inconsistent_gate_is_rejected(self):
        for reply in (dict(choice="OPEN",probabilities=dict(OPEN=.8,other=.2)),
                      dict(choice="OPEN",probabilities=dict(OPEN=.8,STOP=.1)),
                      dict(choice="OPEN",probabilities=dict(OPEN=.8,STOP=.2),confidence=.98)):
            with self.assertRaises(ValueError):gate_state(reply,self.cfg)
        with patch("skydive_pipeline.control.post",return_value={"answers":{"control":self.reply}}):
            with self.assertRaises(ValueError):
                classify(self.task,self.labels,self.jpeg,visual_facts(self.servo))
            self.assertEqual(classify(self.task,self.labels,self.jpeg),self.reply)


if __name__=="__main__":
    unittest.main()
