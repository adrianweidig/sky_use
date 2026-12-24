"""Releasing a partially opened stream is independent of the actual desktop."""
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from portable_stream import Window
from skyportable import Desktop


class Lifetime(unittest.TestCase):
    def driver(self):
        d=Mock(input=True,read_only=False)
        d.windows.return_value=[Window(i,2,"Widget","Demo",(0,0,20,20)) for i in (1,2)]
        d.states.return_value=((3,1),set(),False,False)
        d.current.side_effect=lambda w:w
        d.foreground.return_value=1
        self.streams=[]
        def capture(w,feed):
            self.streams.append(feed)
            if w.xid==2:raise RuntimeError("Capture permission missing")
            feed.push(bytes(20*20*4))
            sub=Mock()
            sub.close.side_effect=feed.close
            return sub
        d.capture.side_effect=capture
        return d

    def test_partial_second_stream_releases_everything(self):
        with patch("skyportable.lease",return_value=None), Desktop() as app:
            io=app.driver=self.driver()
            app.start("1.2","Focus a neutral panel")
            reply=app.run([dict(action="focus",window="2.2")],True)
            self.assertIn("permission",reply["error"])
            self.assertIsNone(app.token)
            self.assertIsNone(app.dll)
            self.assertEqual(len(self.streams),2)
            self.assertTrue(all(x.closed.is_set() for x in self.streams))
            io.close.assert_called_once()
            io.key.assert_not_called()

    def test_initial_watchdog_has_deadline_without_invoke(self):
        with patch("skyportable.lease",return_value=None), Desktop() as app:
            app.driver=self.driver()
            def initialize(*args):
                self.assertGreater(args[-1](),time.perf_counter()+14)
                return Mock()
            with patch("skyportable.Guard",side_effect=initialize):
                app.start("1.2","Inspect a neutral panel",idle_seconds=15)

    def test_subthreshold_stream_respects_deadline_even_when_frames_are_ready(self):
        app=Desktop()
        app.dll=Mock(size=(20,20))
        app.stats=Mock(return_value={"foreground":True})
        old,new=Mock(frame=3),Mock(frame=4)
        # A fresh frame is always ready, even for read(timeout=0).
        app.dll.read.side_effect=[new,AssertionError("read continued after deadline")]
        with patch("skyportable.clock",side_effect=[1.0,1.001,1.012,1.013]), \
                patch("skyportable.difference",return_value=.001):
            reply=app.observe(dict(timeout_ms=10,threshold=.1),old)
        self.assertTrue(reply["timed_out"])
        self.assertIsNone(reply["event"])
        self.assertEqual(app.dll.read.call_count,1)

if __name__=="__main__":unittest.main()
