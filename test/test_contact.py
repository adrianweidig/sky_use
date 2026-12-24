"""Motion cues for a generic control handle on an instrument panel."""
from pathlib import Path
import sys
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.steering import VisualServo


class ContactTests(unittest.TestCase):
    def controller(self):
        return VisualServo((480,360),dict(axis="angle",origin=[500,500],
            negative="j",positive="k",separate="r"),("j","k","r"))

    def step(self,servo,i,x,radius,ring=False,y=180,color="#b8421e"):
        image=Image.new("RGBA",(480,360),"#f3f0e2")
        draw=ImageDraw.Draw(image)
        rect=(x-radius,y-radius,x+radius,y+radius)
        if ring:draw.ellipse(rect,outline=color,width=3)
        else:draw.ellipse(rect,fill=color)
        draw.polygon([(260,180),(229,169),(234,180),(229,191)],fill="#204180")
        status=servo.observe(bytearray(image.tobytes("raw","BGRA")),i/40)
        self.assertTrue(status["marker_visible"])
        self.assertNotIn("r",servo.plan(("k","j"),i/40))
        keys=servo.act(("k","j","r"),i/40)
        self.assertEqual(status["overlap_risk"],"r" in keys)
        return bool("r" in keys)

    def test_handle_halo_does_not_initiate_separation(self):
        s=self.controller()
        alerts=[self.step(s,i,249-i,33+i,True) for i in range(10)]
        self.assertFalse(any(alerts))
        self.assertIsNone(s.target)

    def test_expanding_selection_cue_is_not_a_translation(self):
        s=self.controller()
        alerts=[self.step(s,i,341-i*3,11+5*i,True) for i in range(9)]
        self.assertFalse(any(alerts))
        self.assertIsNone(s.target)

    def test_incoming_control_detected_before_overlap(self):
        for size in (5,13,22):
            with self.subTest(size=size):
                s=self.controller()
                alerts=[i for i in range(15) if self.step(s,i,371-6*i,size)]
                self.assertTrue(alerts)
                self.assertGreater(371-6*min(alerts)-240,20+size)
                self.assertTrue(s.report()["risk_frames"]>0)

    def test_offset_motion_is_not_a_collision(self):
        s=self.controller()
        alerts=[self.step(s,i,364-6*i,14,y=108) for i in range(28)]
        self.assertFalse(any(alerts))
        self.assertIsNotNone(s.target)

    def test_isolated_echoes_are_not_one_incoming_track(self):
        s=self.controller()
        alerts=[]
        for i in range(10):
            image=Image.new("RGBA",(480,360),"#f3f0e2")
            draw=ImageDraw.Draw(image)
            if i%3==0:
                # Identical indicator strokes blink at separate locations.
                x=322-5*i
                draw.rectangle((x-7,178,x+7,182),fill="#8d294e")
            draw.polygon([(260,180),(229,169),(234,180),(229,191)],fill="#204180")
            status=s.observe(bytearray(image.tobytes("raw","BGRA")),i/40)
            alerts.append(status["overlap_risk"])
        self.assertFalse(any(alerts))

    def test_established_line_keeps_identity_after_short_dropout(self):
        s=self.controller()
        alerts=[]
        for i in range(14):
            image=Image.new("RGBA",(480,360),"#f3f0e2")
            draw=ImageDraw.Draw(image)
            if i not in (7,8):
                x=355-6*i
                draw.rectangle((x-7,178,x+7,182),fill="#8d294e")
            draw.polygon([(260,180),(229,169),(234,180),(229,191)],fill="#204180")
            status=s.observe(bytearray(image.tobytes("raw","BGRA")),i/40)
            if i==6:
                obj_id=max(s.tracker.items,key=lambda o:o.x).id
            if i>=9:
                self.assertEqual(max(s.tracker.items,key=lambda o:o.x).id,obj_id)
            alerts.append(status["overlap_risk"])
        self.assertTrue(any(alerts[9:]))

    def test_returning_indicator_style_is_learned_from_the_active_view(self):
        for color in ("#452e8d","#b64322"):
            s=self.controller()
            def sample(i,offset,stroke):
                image=Image.new("RGBA",(480,360),"#f3f0e2")
                draw=ImageDraw.Draw(image)
                if offset:
                    x=240+offset
                    draw.rectangle((x-7,178,x+7,182),fill=stroke)
                draw.polygon([(260,180),(229,169),(234,180),(229,191)],fill="#204180")
                return s.observe(bytearray(image.tobytes("raw","BGRA")),i/40)
            for i in range(108):
                j=i%18
                sample(i,32+6*j if j<13 else 0,color)
            self.assertGreaterEqual(len(s.flow),5)
            # A matching periodic indicator reappears across the panel.
            echoes=[sample(108+i,-113+6*i,color) for i in range(14)]
            self.assertFalse(any(o["overlap_risk"] for o in echoes))
            for i in range(122,134):sample(i,0,color)
            # Same motion, distinct appearance. Retain the risk channel.
            other=[sample(134+i,-113+6*i,"#006d46") for i in range(14)]
            self.assertTrue(any(o["overlap_risk"] for o in other))

    def test_slow_axis_begins_turn_before_an_incoming_control_overlaps(self):
        s=self.controller()
        # A local response calibration measures half a turn per second.
        s.model.gains.append(3.14)
        choices=[]
        for i in range(10):
            image=Image.new("RGBA",(480,360),"#f3f0e2")
            draw=ImageDraw.Draw(image)
            # The previously selected control moves away along the pointer.
            x=316+2*i
            draw.ellipse((x-14,166,x+14,194),fill="#0b7672")
            # A second control arrives from the opposite direction.
            if i>=3:
                x=62+4*i
                draw.ellipse((x-14,166,x+14,194),fill="#902960")
            draw.polygon([(260,180),(229,169),(234,180),(229,191)],fill="#204180")
            s.observe(bytearray(image.tobytes("raw","BGRA")),i/40)
            if i==3:self.assertGreater(s.target.x,240)
            choices.append(s.plan(("j","k","r"),i/40))
        self.assertLess(s.target.x,240)
        self.assertFalse(s.alert)
        self.assertEqual(len(choices[-1]),1)
        self.assertNotIn("r",choices[-1])


if __name__=="__main__":unittest.main()
