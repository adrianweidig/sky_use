"""Direction, identity and approval checks using synthetic BGRA observations."""
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline.steering import VisualServo


LIGHT = ("#fff2d6", "#281f6c", "#982836")
DARK = ("#172435", "#faca4d", "#8ce1ca")
NEUTRAL = ("#242424", "#f7f7f7", "#b2b2b2")


class Scene:
    def __init__(self, size, origin, palette, marker="circle"):
        self.size = size
        self.origin = origin
        self.center = tuple(round(n*p/1000) for n, p in zip(size, origin))
        self.bg, self.accent, self.target = palette
        self.marker = marker

    def image(self, delta, visible=True):
        x, y = self.center
        image = Image.new("RGBA", self.size, self.bg)
        draw = ImageDraw.Draw(image)
        if visible:
            if self.marker == "circle":
                draw.ellipse((x-13, y-13, x+13, y+13), fill=self.accent)
            else:
                # The pointer remains horizontally oriented, facing right.
                arrow = [(22, 0), (-13, -13), (-7, 0), (-13, 13)]
                draw.polygon([(x+u, y+v) for u, v in arrow], fill=self.accent)
        if delta is not None:
            tx, ty = x + delta[0], y + delta[1]
            draw.rounded_rectangle((tx-11, ty-11, tx+11, ty+11), 4, fill=self.target)
        return bytearray(image.tobytes("raw", "BGRA"))


def servo(scene, axis, keys, **options):
    profile = dict(origin=list(scene.origin), axis=axis, negative=keys[0],
                   positive=keys[1], **options)
    return VisualServo(scene.size, profile, set(keys) | set(options.values()))


class ServoTests(unittest.TestCase):
    def sample(self, controller, scene, i, offset, allowed, visible=True):
        t = i/30
        controller.observe(scene.image(offset, visible), t)
        held = controller.act(allowed, t)
        self.assertIsInstance(held, tuple)
        self.assertTrue(set(held).issubset(allowed), (held, allowed))
        self.assertEqual(len(set(held)), len(held))
        return held

    def check_reversal(self, scene, axis, keys, path):
        controller = servo(scene, axis, keys)
        states = []
        # A continuous sweep avoids jumping across the reference point. The
        # target is offset from the marker so their silhouettes stay separate.
        for i in range(41):
            held = self.sample(controller, scene, i, path(-100+5*i), keys)
            self.assertFalse(set(keys).issubset(held), "Opposing commands issued together")
            states.append(held)
        controller.release()
        # Disregard warm-up and the transition through the middle.
        for window, wanted, opposite in ((states[5:14], keys[0], keys[1]),
                                         (states[-9:], keys[1], keys[0])):
            hits = sum(wanted in held for held in window)
            self.assertGreaterEqual(hits, 2, (axis, window, wanted))
            self.assertGreater(hits, sum(opposite in held for held in window), (axis, window))

    def test_horizontal_reversal_on_light_surface(self):
        scene = Scene((400, 300), (420, 560), LIGHT)
        self.check_reversal(scene, "horizontal", ("j", "k"), lambda d: (d, -50))

    def test_vertical_reversal_on_dark_surface(self):
        scene = Scene((320, 400), (500, 450), DARK)
        self.check_reversal(scene, "vertical", ("r", "f"), lambda d: (54, d))

    def test_pointer_rotation_in_grayscale(self):
        scene = Scene((480, 320), (500, 500), NEUTRAL, marker="arrow")
        self.check_reversal(scene, "angle", ("v", "z"), lambda d: (76, d))

    def test_occluded_pointer_cannot_jump_to_a_similar_round_symbol(self):
        scene=Scene((480,320),(500,500),LIGHT,marker="arrow")
        ctrl=servo(scene,"angle",("u","i"))
        for i in range(23):
            image=Image.frombytes("RGBA",scene.size,bytes(scene.image(None,i<3)),"raw","BGRA")
            draw=ImageDraw.Draw(image)
            x,y=120+i*2,65
            draw.ellipse((x-15,y-14,x+15,y+14),fill=scene.accent)
            if i>=18:
                # The original handle reappears elsewhere, under dimmer light.
                draw.polygon([(412,188),(377,175),(383,188),(377,201)],fill="#201955")
            state=ctrl.observe(bytearray(image.tobytes("raw","BGRA")),i/30)
            if 3<=i<18:
                self.assertFalse(state["marker_visible"])
                self.assertEqual(ctrl.act(("u","i"),i/30),())
            elif i>=18:
                self.assertTrue(state["marker_visible"])
                self.assertGreater(ctrl.current.x,370)

    def test_dim_first_frame_then_full_brightness(self):
        palette=("#141819","#566140","#d35877")
        scene=Scene((480,320),(500,500),palette,marker="arrow")
        ctrl=servo(scene,"angle",("u","i"))
        for i in range(18):
            if i==3:scene.accent="#d8f4a1"
            state=ctrl.observe(scene.image((65,-90+4*i)),i/30)
            self.assertTrue(state["marker_visible"])
            self.assertLess(abs(ctrl.current.x-240),6)
            self.assertLess(abs(ctrl.current.y-160),6)
        self.assertEqual(ctrl.act(("u","i"),17/30),("u",))

    def test_outgoing_visual_feedback_is_not_a_target_and_reversal_still_triggers_risk(self):
        scene = Scene((480, 320), (500, 500), DARK, marker="arrow")
        ctrl = servo(scene, "angle", ("j", "k"), separate="n")
        ctrl.observe(scene.image(None), 0.)
        m = ctrl.current
        self.assertIsNotNone(m)
        obj = SimpleNamespace(id=150, seen=6, edge=False, settled=False, scale=.6*m.scale, travel=20,
                              w=18, h=12, anisotropy=.32, x=m.x+35, y=m.y, vx=600., vy=0.)
        ctrl._aim(m, [m,obj], 0.)
        self.assertIs(ctrl.target, obj)
        ctrl.inspect_ids.append(obj.id)
        ctrl._aim(m, [m,obj], 0.)
        self.assertIsNone(ctrl.target)
        self.assertEqual(ctrl.report()["feedback_excluded"], 1)
        obj.vx=-600.
        obj.anisotropy=.98
        obj.h=3
        ctrl._aim(m, [m,obj], 0.)
        self.assertTrue(ctrl.alert)
        self.assertIsNone(ctrl.target)
        self.assertEqual(ctrl.plan(("j","k"),0.), ())
        self.assertEqual(ctrl.plan(("j","k","n"),0.), ("n",))

    def test_feedback_speed_cannot_hide_a_distinct_target(self):
        scene = Scene((480, 320), (500, 500), LIGHT, marker="arrow")
        ctrl = servo(scene, "angle", ("q","e"))
        ctrl.observe(scene.image(None), 0.)
        m=ctrl.current
        ctrl.flow.extend((405.,410.,408.))
        target=SimpleNamespace(id=70, seen=8, edge=False, settled=False, scale=.7*m.scale, travel=10,
                               w=21, h=13, anisotropy=.68,x=m.x+128,y=m.y,vx=410.,vy=0.)
        ctrl._aim(m,[m,target],0.)
        self.assertIsNone(ctrl.target)
        target.anisotropy=.2
        ctrl._aim(m,[m,target],0.)
        self.assertIs(ctrl.target,target)

    def test_no_origin_marker_no_command(self):
        scene = Scene((400, 300), (500, 500), DARK)
        keys = ("a", "b", "c", "d")
        controller = servo(scene, "horizontal", keys[:2], approach="c", separate="d")
        for i in range(14):
            held = self.sample(controller, scene, i, (115-i, 52), keys, visible=False)
            self.assertEqual(held, ())
        controller.release()

    def test_short_overlay_does_not_promote_a_stationary_label(self):
        scene=Scene((400,300),(500,500),LIGHT)
        controller=servo(scene,"horizontal",("j","k"))
        for i in range(34):
            # A brief overlap at the right changes the extracted component center.
            img=scene.image((80,45))
            if i in (16,17):
                view=Image.frombytes("RGBA",scene.size,bytes(img),"raw","BGRA")
                ImageDraw.Draw(view).rectangle((286,190,302,200),fill=scene.target)
                img=bytearray(view.tobytes("raw","BGRA"))
            controller.observe(img,i/30)
            if i>=12:
                self.assertIsNone(controller.target)
                self.assertEqual(controller.act(("j","k"),i/30),())
        self.assertGreater(controller.report()["stationary_excluded"],10)
        # Motion that actually persists must be acquired again.
        for i in range(34,46):
            controller.observe(scene.image((80+3*(i-33),45)),i/30)
        self.assertIsNotNone(controller.target)
        self.assertEqual(controller.act(("j","k"),45/30),("k",))

    def test_revocation_and_release_clear_commands(self):
        scene = Scene((400, 300), (500, 500), LIGHT)
        keys = ("h", "l")
        controller = servo(scene, "horizontal", keys, approach="u", separate="n")
        issued = []
        for i in range(12):
            issued.append(self.sample(controller, scene, i, (100+i, 45), keys))
        self.assertIn("l", {key for step in issued for key in step})
        # The target does not move to the other side. Only approval changes.
        for i in range(12, 16):
            self.sample(controller, scene, i, (100+i, 45), ("h",))
        for i in range(16, 20):
            self.assertEqual(self.sample(controller, scene, i, (100+i, 45), ()), ())
        for i in range(20, 28):
            self.sample(controller, scene, i, (100+i, 45), keys)
        controller.release()
        self.assertEqual(controller.act(keys, 27/30), ())


if __name__ == "__main__":
    unittest.main()
