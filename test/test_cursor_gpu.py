"""Exercise the display bridge with simulated screen, graphics and cursor APIs."""
import ctypes
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from test_indicator_activity import display_module
from skydive_pipeline.cursor_gpu import CursorGPU, plan
from skydive_pipeline.pointer import Mark


class LayerTests(unittest.TestCase):
    def setUp(self):
        self.ui=display_module()
        self.layer=Mock(hwnd=37)
        self.ui.Layer=Mock(return_value=self.layer)
        self.dll=Mock()
        self.dll.sky_cursor_open.return_value=0
        self.dll.sky_cursor_paint.return_value=0
        self.args=(144,"click",2,0,Mark((22,40),"click",1.),.04)
        self.frame=plan(*self.args)

    def start(self,mode="d3d11"):
        with patch.dict(os.environ,SKYUSE_CURSOR_RENDERER=mode):
            cursor=self.ui.CursorLayer(self.dll)
        self.addCleanup(cursor.close)
        cursor.prepare(144)
        return cursor

    def test_one_upload_scoped_buffer_and_reuse(self):
        cursor=self.start()
        self.assertEqual(cursor.mode,"d3d11")
        cursor.draw((-29,-11,self.frame))
        edge,pixels,n,window=self.dll.sky_cursor_open.call_args.args
        self.assertEqual((edge,len(pixels),n,window),(102,102*102*8,102*102*8,None))
        self.assertEqual(ctypes.sizeof(self.layer.paint.call_args.kwargs["premultiplied"]),102*102*4)
        cursor.draw((-28,-11,plan(*self.args)))
        self.ui.position.assert_called_once()
        self.dll.sky_cursor_paint.assert_called_once()
        cursor.prepare(192)
        self.ui.show.assert_called_once_with(37,0)
        self.dll.sky_cursor_close.assert_called_once()
        self.assertEqual(self.dll.sky_cursor_open.call_count,2)

    def test_driver_loss_uses_same_software_frame_and_disposes(self):
        cursor=self.start()
        self.dll.sky_cursor_paint.return_value=-1
        cursor.draw((-29,-11,self.frame))
        self.assertEqual(cursor.mode,"pillow")
        drawn=self.layer.paint.call_args.args[-1]
        self.assertEqual(drawn.tobytes(),self.frame.software().tobytes())
        cursor.draw(None)
        self.ui.show.assert_called_once_with(37,0)
        cursor.close()
        self.dll.sky_cursor_close.assert_called_once()

    def test_old_build_disabled_or_missing_feature_never_blocks_software(self):
        self.dll.sky_cursor_open.return_value=-1
        self.assertEqual(self.start().mode,"pillow")
        self.assertEqual(self.start("pillow").mode,"pillow")
        self.assertEqual(self.dll.sky_cursor_open.call_count,1)
        self.dll.sky_cursor_close.assert_not_called()
        self.dll=object()
        self.assertEqual(self.start().mode,"pillow")

    def test_direct_surface_uses_only_owned_handle_no_readback(self):
        cursor=self.start("directcomposition")
        cursor.draw((-29,-11,self.frame))
        self.assertEqual(self.dll.sky_cursor_open.call_args.args[-1],37)
        self.assertEqual(self.dll.sky_cursor_paint.call_args.args[1:],(112,None,0))
        self.assertIsNone(self.layer.paint.call_args.args[2].getbbox())
        cursor.draw(None)
        cursor.draw((-29,-11,self.frame))
        self.ui.position.assert_called_once()

    def test_bad_thread_cannot_replace_or_paint_a_sprite(self):
        gpu=CursorGPU(self.dll)
        errors=[]
        def attempt():
            for fn in (lambda:gpu.prepare(144),lambda:gpu.draw(self.frame),gpu.close):
                try:
                    fn()
                except RuntimeError as err:
                    errors.append(str(err))
        other=threading.Thread(target=attempt)
        other.start()
        other.join(1)
        self.assertEqual(errors,["cursor_owner_changed"]*3)
        self.assertFalse(self.dll.mock_calls)


if __name__=="__main__":
    unittest.main()
