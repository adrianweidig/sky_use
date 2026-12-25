"""Portal scope checks. No system portal or real screen is used."""
from pathlib import Path
import json
import os
import subprocess
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(SCRIPTS))
import desktop_portal as portal


class Selection(unittest.TestCase):
    def test_limit_to_a_single_confirmed_window(self):
        for streams in ([],[(1,{})],[(1,{"source_type":1})],[(1,{"source_type":4})],
                        [(1,{"source_type":2}),(2,{"source_type":2})]):
            with self.assertRaises(RuntimeError):
                portal.selected(streams)

    def test_serial_is_preferred_over_legacy_node(self):
        old = [(52,{"source_type":2})]
        self.assertEqual(portal.selected(old),("path","52"))
        self.assertEqual(portal.selected([(50,{"source_type":2,"pipewire-serial":9076535952})]),
                         ("target-object","9076535952"))
        for bad in (0,-3,"2",True):
            with self.assertRaises(ValueError):
                portal.selected([(52,{"source_type":2,"pipewire-serial":bad})])

    def test_wayland_discovery_rejects_input_even_if_xwayland_is_present(self):
        env=dict(os.environ,XDG_SESSION_TYPE="wayland",WAYLAND_DISPLAY="wayland-7",DISPLAY=":96")
        code=f"""
import sys,json
sys.path.insert(0,{str(SCRIPTS)!r})
sys.platform="linux"
import skytools
print(json.dumps([t["name"] for t in skytools.TOOLS]))
"""
        result=subprocess.run([sys.executable,"-I","-B","-c",code],capture_output=True,env=env,check=True)
        self.assertEqual(set(json.loads(result.stdout)),{"skyuse_"+s for s in
                        ("windows","start","observe","inspect","status","memory","stop")})

    @unittest.skipUnless(sys.platform=="linux","Linux pipeline check")
    def test_real_gstreamer_sample_and_closed_session(self):
        try:
            import gi
            gi.require_version("Gst","1.0")
            from gi.repository import Gst
        except (ValueError,ImportError):
            self.skipTest("GStreamer not installed")
        Gst.init(None)
        src=Gst.ElementFactory.make("pipewiresrc")
        self.assertIsNotNone(src)
        self.assertIn("fd",{prop.name for prop in src.list_properties()})
        pipeline=Gst.parse_launch("videotestsrc num-buffers=1 pattern=red ! videoconvert "
                               "! video/x-raw,format=BGRA,width=64,height=32 ! appsink name=latest")
        try:
            pipeline.set_state(Gst.State.PLAYING)
            sample=pipeline.get_by_name("latest").emit("try-pull-sample",1_000_000_000)
            size,data=portal.unpack(sample,Gst)
            self.assertEqual(size,(64,32))
            self.assertEqual(data[:4],bytes((0,0,255,255)))
            self.assertEqual(len(data),64*32*4)
        finally:
            pipeline.set_state(Gst.State.NULL)


if __name__=="__main__":
    unittest.main()
