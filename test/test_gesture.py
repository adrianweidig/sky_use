"""Neutral pointer receipts and fail-closed interruptions. No desktop calls."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_transfer import engine_fixture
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
        return result,cursor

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
