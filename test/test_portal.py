"""Portal scope checks. No system portal or real screen is used."""
from pathlib import Path
from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
import json
import os
import subprocess
import sys
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(SCRIPTS))
import desktop_portal as portal


class Selection(unittest.TestCase):
    def test_silent_portal_after_grant_frees_pipeline_and_does_not_wait_for_picker_timeout(self):
        source = object.__new__(portal.Subscription)
        source.stop, source.ready = Event(), Event()
        source.reason, source.session, source.feed, source.fd = "", None, None, None
        source.glib = Mock()
        source.glib.MainContext.new.return_value.pending.return_value = False
        source.gio = Mock()
        source.gst = SimpleNamespace(MessageType=SimpleNamespace(ERROR=1, EOS=2),
                                     State=SimpleNamespace(NULL=0))
        source.prepare = Mock()
        source.pipeline = Mock()
        source.pipeline.get_bus.return_value.pop_filtered.return_value = None
        source.sink = Mock()
        source.sink.emit.side_effect = [None, None, AssertionError("waited past deadline")]
        source.thread = Mock()
        with patch.object(portal, "clock", side_effect=[100, 100.05, 100+portal.FIRST_FRAME_TIMEOUT]):
            source.worker()
        self.assertTrue(source.ready.is_set())
        self.assertIn("PipeWire-Bild", source.reason)
        source.pipeline.set_state.assert_called_once_with(0)
        source.context.pop_thread_default.assert_called_once()
        driver = portal.Driver()
        source.attached = Event()
        with patch.object(portal, "Subscription", return_value=source):
            with self.assertRaisesRegex(RuntimeError, "PipeWire-Bild"):
                driver.select(portal.PICK)
        self.assertIsNone(driver.source)
        self.assertTrue(source.stop.is_set())

    def test_borrowed_and_direct_video_caps_release_before_mapping(self):
        events = []
        data = bytes((0, 0, 255, 255)) * 64 * 32
        info = SimpleNamespace(get_value={"width": 64, "height": 32}.__getitem__,
                               get_string={"format": "BGRA"}.__getitem__)
        mapping = SimpleNamespace(data=data)

        @contextmanager
        def borrowed():
            events.append("enter")
            try:
                yield info
            finally:
                events.append("release")

        def read(flags):
            events.append("map")
            return True, mapping

        gst = SimpleNamespace(MapFlags=SimpleNamespace(READ=1))
        buf = SimpleNamespace(map=read, unmap=lambda ref: events.append("unmap"))
        for wrapped in (False, True):
            events.clear()
            caps = SimpleNamespace(get_structure=lambda index: borrowed() if wrapped else info)
            sample = SimpleNamespace(get_caps=lambda: caps, get_buffer=lambda: buf)
            self.assertEqual(portal.unpack(sample, gst), ((64,32),data))
            self.assertEqual(events, (["enter", "release"] if wrapped else []) + ["map", "unmap"])

        events.clear()
        info.get_string = lambda key: "RGB"
        with self.assertRaises(RuntimeError):
            portal.unpack(sample, gst)
        self.assertEqual(events, ["enter", "release"])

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
