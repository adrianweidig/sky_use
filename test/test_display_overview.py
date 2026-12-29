"""Synthetic displays and colors. Never start a session, enumerate screens or capture."""
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.desktop_source import DesktopSource, _choices
from skydive_pipeline.display_overview import compose

MONITORS=[("testB",False,(-120,-20,120,240)),("testA",True,(0,0,320,180))]
DESKTOP,MAIN,SIDE=_choices(MONITORS)


def pixels():
    row=bytes((17,35,206,0))*120+bytes((19,205,15,0))*320
    return row*240


class LayoutTests(unittest.TestCase):
    def compose(self,**kwargs):
        return compose(pixels(),(440,240),DESKTOP["bounds"],[MAIN["bounds"],SIDE["bounds"]],
                       frame=17,generation=3,size=(600,360),**kwargs)

    def test_strip_uses_one_snapshot_and_ignores_voids(self):
        view=self.compose()
        self.assertEqual(view.active.size,(320,180))
        self.assertEqual(view.image.getpixel((300,135)),(15,205,19))
        primary,side=view.strip
        for n,tile in enumerate((primary,side)):
            x,y,w,h=tile.rect
            self.assertEqual(view.choose(x+w//2,y+h//2),n)
            self.assertEqual(view.image.getpixel((x+w//2,y+h//2)),((15,205,19),(206,35,17))[n])
        self.assertIsNone(view.choose(0,0))
        self.assertIsNone(view.active.local(0,30))
        self.assertIsNone(view.choose(0,355))
        self.assertNotIn("Image",repr(view))
        self.assertEqual(self.compose(active=1).active.size,(120,240))

    def test_rotation_and_inverse_with_negative_screen_origin(self):
        for deg,expected in [(0,(0,0)),(90,(0,239)),(180,(119,239)),(270,(119,0))]:
            active=self.compose(active=1,rotations=[0,deg]).active
            x,y,w,h=active.rect
            self.assertEqual(active.local(x,y),expected)
            self.assertIsNone(active.local(x+w,y))
            self.assertIsNone(active.local(x,y+h))
            self.assertEqual((w,h),(120,240) if deg%180==0 else (240,120))

    def test_unknown_display_and_overlapping_tiles(self):
        for opts in (dict(active=-1),dict(rotations=[0,45]),dict(active=True),dict(rotations=[0])):
            with self.assertRaises(ValueError):
                self.compose(**opts)
        with self.assertRaises(ValueError):
            compose(pixels(),(440,240),DESKTOP["bounds"],[MAIN["bounds"]]*2,generation=3,frame=17)

    def host(self,selection):
        owner=DesktopSource.__new__(DesktopSource)
        owner._io=threading.RLock()
        owner._target,owner._bounds=selection,tuple(selection["bounds"])
        owner.backend=Mock()
        owner.check=Mock()
        owner.backend.monitors.return_value=MONITORS
        owner._read=Mock(return_value=(18,pixels(),.5))
        owner.generation=3
        return owner

    def test_one_monitor_scope_never_includes_other_sources(self):
        owner=self.host(SIDE)
        owner._read.return_value=(19,bytes((44,66,100,0))*120*240,0.)
        with self.assertRaises(ValueError):
            owner.overview(active=1)
        owner._read.assert_not_called()
        view=owner.overview()
        self.assertEqual(view.strip,())
        owner.backend.monitors.assert_not_called()
        owner._read.assert_called_once_with((120,240),overview=True)

    def test_guard_after_composition_and_no_cross_frame_read(self):
        owner=self.host(DESKTOP)
        owner.check.side_effect=[None,RuntimeError("revoked")]
        with self.assertRaisesRegex(RuntimeError,"revoked"):
            owner.overview(active=1)
        owner._read.assert_called_once_with((440,240),overview=True)
        owner=self.host(DESKTOP)
        owner.backend.monitors.return_value=MONITORS[1:]
        owner._stop=Mock()
        with self.assertRaisesRegex(RuntimeError,"screen_changed"):
            owner.overview()
        owner._stop.assert_called_once()
        owner._read.assert_not_called()


if __name__=="__main__":
    unittest.main()
