"""Fake Windows handle, output, stop event and target. No session or display APIs."""
import ctypes as C
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import desktop_source as screen
from skydive_pipeline.desktop_source_windows import _Monitor

DEVICE="13/fixture"
BOUNDS=(-500,-25,500,310)
SIZE=(240,110)
EVENT=493


class Library:
    def __init__(self):
        self.sky_display_open=Mock(side_effect=self.start)
        self.sky_display_read=Mock(side_effect=self.read)
        self.sky_display_close=Mock()
        self.status=1
        self.last=None
        self.bounds=None

    def start(self,monitor,stop,box,token):
        rect=box._obj
        self.bounds=(monitor,stop,rect.left,rect.top,rect.right,rect.bottom)
        token._obj.value=73
        return 1

    def read(self,token,w,h,pixels,n):
        C.memset(pixels,117,n)
        self.last=pixels
        return self.status


class MonitorTests(unittest.TestCase):
    def test_only_overview_uses_separate_pointer_and_never_retries(self):
        dll=Library()
        def marked(token,w,h,data,n):
            C.memset(data,88,n)
            dll.overlay=data
            return dll.status
        dll.sky_display_overview=Mock(side_effect=marked)
        old=Mock()
        channel=_Monitor(dll,EVENT,DEVICE,BOUNDS)
        self.assertEqual(channel.sample(DEVICE,BOUNDS,SIZE,old,overview=True)[0],88)
        self.assertFalse(any(dll.overlay))
        self.assertEqual(channel.sample(DEVICE,BOUNDS,SIZE,old)[0],117)
        dll.status=-1
        with self.assertRaisesRegex(RuntimeError,"capture_failed"):
            channel.sample(DEVICE,BOUNDS,SIZE,old,overview=True)
        self.assertFalse(any(dll.overlay))
        self.assertEqual(dll.sky_display_read.call_count,1)
        self.assertEqual(dll.sky_display_overview.call_count,2)
        dll.sky_display_close.assert_called_once_with(73)
        old.assert_not_called()
        legacy=_Monitor(Library(),EVENT,DEVICE,BOUNDS)
        self.assertEqual(legacy.sample(DEVICE,BOUNDS,SIZE,old,overview=True)[0],117)
        legacy.close()

    def test_exact_identity_and_zeroized_buffer(self):
        dll=Library()
        old=Mock()
        channel=_Monitor(dll,EVENT,DEVICE,BOUNDS)
        self.assertEqual(dll.bounds,(13,EVENT,-500,-25,0,285))
        data=channel.sample(DEVICE,BOUNDS,SIZE,old)
        self.assertEqual(data,bytes([117])*(4*SIZE[0]*SIZE[1]))
        self.assertFalse(any(dll.last))
        self.assertEqual(channel.method,"dxgi")
        with self.assertRaisesRegex(RuntimeError,"changed"):
            channel.sample("15/other",BOUNDS,SIZE,old)
        channel.close()
        dll.sky_display_close.assert_called_once_with(73)
        old.assert_not_called()

    def test_access_denial_no_reopen_or_gdi(self):
        for code in (-1,-2005270527,-2147024891):
            dll=Library()
            dll.sky_display_open.side_effect=None
            dll.sky_display_open.return_value=code
            with self.assertRaisesRegex(RuntimeError,"unavailable"):
                _Monitor(dll,EVENT,DEVICE,BOUNDS)
            dll.sky_display_open.assert_called_once()
            dll.sky_display_read.assert_not_called()
        dll=Library()
        channel=_Monitor(dll,EVENT,DEVICE,BOUNDS)
        dll.status=-1
        legacy=Mock()
        with self.assertRaisesRegex(RuntimeError,"capture_failed"):
            channel.sample(DEVICE,BOUNDS,SIZE,legacy)
        self.assertFalse(any(dll.last))
        with self.assertRaisesRegex(RuntimeError,"changed"):
            channel.sample(DEVICE,BOUNDS,SIZE,legacy)
        dll.sky_display_close.assert_called_once_with(73)
        legacy.assert_not_called()

    def test_only_unsupported_at_start_or_old_library_uses_original_scope(self):
        dll=Library()
        dll.sky_display_open.side_effect=None
        dll.sky_display_open.return_value=0
        for old in (dll,SimpleNamespace()):
            channel=_Monitor(old,EVENT,DEVICE,BOUNDS)
            legacy=Mock(return_value=b"legacy")
            self.assertEqual(channel.sample(DEVICE,BOUNDS,SIZE,legacy),b"legacy")
            legacy.assert_called_once_with(BOUNDS,SIZE)
            self.assertEqual(channel.method,"gdi")
            channel.close()
        for event,device in ((None,DEVICE),(0,DEVICE),(EVENT,"0/test"),(EVENT,"display"),(EVENT,"-1/name")):
            with self.assertRaises(RuntimeError):
                _Monitor(dll,event,device,BOUNDS)
        dll.sky_display_open.assert_called_once()

    def test_dispatch_only_for_one_monitor_with_explicit_grant(self):
        class Backend:
            def monitors(self):
                return [(DEVICE,True,BOUNDS),("45/two",False,(0,0,240,260))]
            def read(self,bounds,size):
                self.seen=("desktop",bounds,size)
                return bytes(size[0]*size[1]*4)
            def read_monitor(self,device,bounds,size):
                self.seen=("monitor",device,bounds,size)
                return bytes(size[0]*size[1]*4)
            def overview_monitor(self,device,bounds,size):
                self.seen=("overview",device,bounds,size)
                return bytes(size[0]*size[1]*4)
        backend=Backend()
        desktop,main,_=screen._choices(backend.monitors())
        with patch.object(screen,"_backend",return_value=backend):
            with self.assertRaisesRegex(ValueError,"consent"):
                screen.DesktopSource(main["id"],share_screen=False)
            selected=screen.DesktopSource(main["id"],share_screen=True)
            with self.assertRaisesRegex(RuntimeError,"stopped"):
                selected._read(SIZE)
            self.assertFalse(hasattr(backend,"seen"))
            selected.check=Mock()
            selected._read(SIZE)
            self.assertEqual(backend.seen,("monitor",DEVICE,BOUNDS,SIZE))
            self.assertEqual(selected.check.call_count,2)
            selected._read(SIZE,overview=True)
            self.assertEqual(backend.seen,("overview",DEVICE,BOUNDS,SIZE))
            self.assertEqual(selected.check.call_count,4)
            desk=screen.DesktopSource(desktop["id"],share_screen=True)
            desk.check=Mock()
            desk._read(SIZE)
            self.assertEqual(backend.seen,("desktop",tuple(desktop["bounds"]),SIZE))
            desk._read(SIZE,overview=True)
            self.assertEqual(backend.seen,("desktop",tuple(desktop["bounds"]),SIZE))


if __name__=="__main__":
    unittest.main()
