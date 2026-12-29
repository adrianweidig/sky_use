"""Synthetic input regression tests. No desktop, service or model is opened."""
import ctypes
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import struct
import sys
import threading
from types import SimpleNamespace as Record
import unittest
from unittest.mock import Mock, call, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0,str(SCRIPTS))
import desktop_atspi
import portable_input
from portable_stream import Window
from portable_targets import Lookup

try:
    import desktop_x11
except ImportError:
    desktop_x11 = None


class _WindowsFixture(unittest.TestCase):
    def setUp(self):
        spec = spec_from_file_location("offline_input_engine", SCRIPTS / "engine.py")
        self.e = module_from_spec(spec)
        # Intercept every WinDLL request, including the native stream and foreground APIs.
        with patch.object(ctypes, "WinDLL", create=True, side_effect=lambda *a, **k: Mock()), \
                patch("skydive_pipeline.motion.library",return_value=Mock()):
            spec.loader.exec_module(self.e)


class WindowsBridge(_WindowsFixture):
    def test_denied_capture_keeps_error_number_and_explains_permissions(self):
        from skydive_pipeline.native import Native
        pipeline=Native.__new__(Native)
        pipeline.dll=self.e.dll
        for hr in (-2147024891,0x80070005):
            self.e.dll.sky_call.return_value = json.dumps({"error":"denied","hresult":hr})
            with self.assertRaisesRegex(RuntimeError, r"0x80070005.*Datenschutzeinstellungen"):
                self.e.native("open")
            with self.assertRaisesRegex(RuntimeError, r"0x80070005.*Datenschutzeinstellungen"):
                pipeline.call("switch")
            with self.assertRaisesRegex(RuntimeError, "^denied$"):
                self.e.native("keyboard")

    def test_window_enumeration_uses_calling_thread_coordinates_then_restores_them(self):
        e = self.e
        e.native = Mock(return_value={"desktop":"interactive"})
        e.U.SetThreadDpiAwarenessContext.reset_mock()
        e.U.SetThreadDpiAwarenessContext.return_value = 17
        e.U.EnumWindows.return_value = 0
        with patch.object(ctypes, "WINFUNCTYPE", create=True, new=ctypes.CFUNCTYPE):
            with self.assertRaisesRegex(ValueError, "sichtbaren Fenster"):
                e.windows()
        calls = e.U.SetThreadDpiAwarenessContext.call_args_list
        self.assertEqual(calls[0].args[0].value,ctypes.c_void_p(-4).value)
        self.assertEqual(calls[1].args,(17,))

    def test_action_receipt_uses_dispatch_fence_for_text_click_and_drag(self):
        e = self.e
        # Every timed drag sample consults the real bridge's integer stop flag.
        e.dll.sky_watch.return_value = 0
        e.U.GetWindowThreadProcessId.side_effect = lambda _, p:setattr(p._obj,"value",45)
        def app(_,flags,buffer,size):
            buffer.value = "fixture.exe"
            return True
        e.K.QueryFullProcessImageNameW.side_effect = app
        e.locate = Mock(side_effect=lambda step: ((4,10),{}))
        def fake(cmd,**args):
            if cmd == "stats":return dict(frames=8,window="22.45",bounds=[-100,0,320,240])
            if cmd == "compare":return dict(frame=9,change=0,contrast=30)
            if cmd == "keyboard":return dict(input_frame=13)
            if cmd == "send":return dict(input_frame=25 if args["kind"]=="up" else 15)
            self.fail(cmd)
        e.native = fake
        for action, expected in ((dict(action="type",text="Neutral"),13),
                                 (dict(action="click",target="Next"),15),
                                 (dict(action="drag",target="Next",to=[12,11],duration_ms=60),25)):
            with self.subTest(action=action["action"]):
                receipt=e.execute_step(action,True)
                self.assertEqual(receipt["input_frame"],expected)
                self.assertNotIn("Neutral",str(receipt))
                if action["action"]=="drag":
                    self.assertGreater(e.dll.sky_watch.call_count,1)
        self.assertEqual(e.input_boundary({},17),17)
        self.assertEqual(e.input_boundary({"input_frame":11},17),17)

    def test_packaged_stream_images_match_process_abi_without_loading_them(self):
        for arch,machine in (("",0xAA64),("x64",0x8664),("x86",0x14c)):
            raw=(SCRIPTS/arch/"stream-31.dll").read_bytes()
            offset=struct.unpack_from("<I",raw,0x3c)[0]
            self.assertEqual(raw[offset:offset+4],b"PE\x00\x00")
            self.assertEqual(struct.unpack_from("<H",raw,offset+4)[0],machine)
            self.assertIn(b"sky_call",raw)
            self.assertIn(b"sky_watch",raw)
            self.assertIn("DPI-Skalierung".encode("utf-16le"),raw)


class MoveReceipts(_WindowsFixture):
    """Run the actual dispatcher with fake process, pointer, capture and clock."""
    def setUp(self):
        super().setUp()
        e=self.e
        self.state=dict(window="22.45",generation=3,foreground=True,frames=8,dpi=96,bounds=[0,0,320,240])
        self.events=[]
        self.now=0.
        self.end=dict(frames=17,input_frame=17)
        e.clock=lambda:self.now
        e.dll.sky_watch.return_value=0
        e.U.GetWindowThreadProcessId.side_effect=lambda _,p:setattr(p._obj,"value",45)
        e.K.QueryFullProcessImageNameW.side_effect=lambda _,f,b,n:setattr(b,"value","fixture.exe") or True
        e.locate=lambda step:((40,10),{})
        e.native=self.native

    def native(self,cmd,**args):
        if cmd=="stats":
            if not args:return dict(self.state)
            self.assertEqual(args,dict(after_move=True,generation=3,x=40,y=10))
            self.events.append("finish")
            if isinstance(self.end,Exception):raise self.end
            return dict(self.state,**self.end)
        if cmd=="motion_origin":return dict(local=[4,10])
        if cmd=="compare":return dict(frame=8,change=0,contrast=30)
        if cmd=="send":
            self.assertEqual(args["kind"],"move")
            self.events.append((args["x"],args["y"]))
            return {}
        if cmd=="color":
            return dict(box=[34+self.state["frames"]-8,5,10,10],
                        frame=self.state["frames"],timestamp=self.now*1000)
        if cmd=="wait":
            self.events.append("frame")
            self.now+=.010
            self.state["frames"]+=1
            return dict(self.state)
        self.fail(cmd)

    def test_direct_and_legacy_stats(self):
        step=dict(action="move",target="Test")
        self.e.execute_step(step,False)
        self.assertFalse(self.events)
        self.end=dict(frames=16)
        self.assertEqual(self.e.execute_step(step,True)["input_frame"],16)
        self.assertEqual(self.events,[(40,10),"finish"])

    def test_timed_samples_only_fence_the_destination(self):
        self.state.update(timed_pointer=True,motion_samples=True)
        def sample(gen,x,y,out):
            self.assertEqual(gen,3)
            self.events.append((x,y))
            out[0],out[1]=x,y
            return 1
        self.e.dll.sky_move_sample.side_effect=sample
        def play(send,check):
            check();send(20,10)
            check();send(40,10)
            return 2
        with patch.object(self.e.Flight,"plan",return_value=Record(seconds=.015,play=play)):
            result=self.e.execute_step(dict(action="move",target="Test"),True)
        self.assertEqual(result["input_frame"],17)
        self.assertEqual(self.events,[(20,10),(40,10),"finish"])

    def test_follow_keeps_intermediate_frames(self):
        step=dict(action="move",target="Test",via="color",colors={"Test":"#101010"},follow_ms=15)
        self.assertEqual(self.e.execute_step(step,True)["input_frame"],17)
        self.assertEqual(self.events,[(39,10),"frame",(40,10),"frame","finish"])

    def test_failed_or_stale_completion_never_replays(self):
        for self.end in (RuntimeError("stopped"),dict(generation=4),dict(foreground=False),
                         dict(frames=2),dict(frames=17,input_frame=18)):
            self.events.clear()
            with self.subTest(end=self.end),self.assertRaises(RuntimeError):
                self.e.execute_step(dict(action="move",target="Test"),True)
            self.assertEqual(self.events,[(40,10),"finish"])

    def test_stop_after_dispatch_prevents_completion(self):
        self.e.dll.sky_watch.return_value=1
        with self.assertRaisesRegex(ValueError,"Stopp"):
            self.e.execute_step(dict(action="move",target="Test"),True)
        self.assertEqual(self.events,[(40,10)])


class PortableGuard(unittest.TestCase):
    def setUp(self):
        self.target=Window(11,42,"Sample","Window",(-960,60,960,600))
        self.feed=Mock(closed=threading.Event())
        def close(reason="closed"):
            self.feed.reason=reason
            self.feed.closed.set()
        self.feed.close.side_effect=close
        self.io=Mock(input=True,read_only=False)
        self.io.states.return_value=((-500,100),set(),False,False)
        self.io.foreground.return_value=11
        self.io.current.return_value=self.target
        self.io.hit.return_value=True
        with patch.object(portable_input.threading,"Thread"):
            self.guard=portable_input.Guard(self.io,self.target,self.feed,lambda:float("inf"))

    def test_second_lease_cannot_disarm_held_controls(self):
        with self.guard.arm():
            self.guard.keys(("left","space"),300)
            with self.assertRaisesRegex(ValueError,"bereits"):
                with self.guard.arm():self.fail()
            self.assertTrue(self.guard.armed)
            self.assertEqual(self.guard.down,("left","space"))
        self.assertEqual(self.io.key.call_args_list[-2:],[call("space",False),call("left",False)])

    def test_scoped_stop_releases_drag_and_preserves_surrounding_owner(self):
        from skydive_pipeline.input_review import Stop
        stop=Stop()
        self.io.button.side_effect=lambda *event: stop.set() if event[1] else None
        with self.assertRaisesRegex(ValueError,"stopped"), stop.scope(lambda:1,20,lambda:True):
            with self.guard.arm():
                self.guard.mouse({"action":"drag","to":[471,72],"duration_ms":60},(460,40))
        self.assertEqual(self.io.button.call_args_list,[call(1,True,1),call(1,False)])
        self.assertFalse(self.guard.armed or self.guard.pressed or self.feed.closed.is_set())

    def test_scoped_stop_releases_keys_before_duration_and_preserves_owner(self):
        from skydive_pipeline.input_review import Stop
        stop=Stop()
        self.io.access.return_value=("control","sample")
        self.io.key.side_effect=lambda key,down: stop.set() if down else None
        with self.assertRaisesRegex(ValueError,"stopped"), stop.scope(lambda:1,20,lambda:True):
            with self.guard.arm():
                self.guard.keyboard(dict(action="hold",keys=["a"],duration_ms=2500))
        self.assertEqual(self.io.key.call_args_list,[call("a",True),call("a",False)])
        self.assertFalse(self.guard.armed or self.guard.down or self.feed.closed.is_set())

    def test_one_failed_release_does_not_skip_other_keys_or_mouse_up(self):
        with self.assertRaisesRegex(RuntimeError,"freigegeben"):
            with self.guard.arm():
                self.guard.down=("shift","tab")
                self.guard.pressed.add(1)
                self.io.key.side_effect=[OSError(),None]
        self.assertTrue(self.feed.closed.is_set())
        self.assertFalse(self.guard.armed)
        self.assertEqual(self.guard.down,("tab",))
        self.assertEqual(self.io.key.call_args_list,[call("tab",False),call("shift",False)])
        self.io.button.assert_called_once_with(1,False)
        self.io.key.side_effect=None
        self.guard.release()
        self.assertFalse(self.guard.down)
        self.io.button.assert_called_once()

    def test_no_type_after_focus_change_missing_identity_or_unknown_role(self):
        self.io.text_units.return_value="ab"
        self.io.access.side_effect=[("edit","one"),("edit","one"),("edit","two")]
        with self.assertRaisesRegex(RuntimeError,"Eingabefeld"):
            with self.guard.arm():
                self.guard.keyboard(dict(action="type",text="ab"))
        self.io.type_unit.assert_called_once_with("a")
        for value in (("edit",None),("unknown","id"),("private","id")):
            self.io.access.side_effect=None
            self.io.access.return_value=value
            with self.assertRaisesRegex(RuntimeError,"Tastaturziel"):
                self.guard.field("navigate")

    def test_unmapped_text_rechecks_focus_before_insertion(self):
        self.io.text_units.return_value = None
        self.io.access.side_effect = [("edit", "entry"), ("edit", "new")]
        inserted = Mock()

        def direct(window, field, text, guard):
            guard()
            inserted(text)

        self.io.insert_text.side_effect = direct
        with self.assertRaisesRegex(RuntimeError, "Eingabefeld"):
            with self.guard.arm():
                self.guard.keyboard(dict(action="type", text="abc🌍"))
        inserted.assert_not_called()
        self.io.type_unit.assert_not_called()

    def test_unarmed_motion_and_occluded_scroll_never_deliver_input(self):
        with self.assertRaisesRegex(ValueError,"Maussteuerung"):
            self.guard.move((460,40))
        self.io.motion.assert_not_called()
        self.io.hit.side_effect=[True,False]
        with self.assertRaisesRegex(ValueError,"Scrollziel"):
            with self.guard.arm():
                self.guard.mouse({"action":"wheel","ticks":1},(460,40))
        self.io.scroll.assert_not_called()

    def test_takeover_and_foreground_change_stop_before_a_press(self):
        self.io.foreground.return_value=14
        with self.assertRaisesRegex(RuntimeError,"Fokuswechsel"):
            with self.guard.arm():self.fail()
        self.io.button.assert_not_called()
        self.assertTrue(self.feed.closed.is_set())


class LinuxAccessibility(unittest.TestCase):
    def setUp(self):
        self.window=Window(77,42,"Sample","Window",(55,27,501,641))
        self.coord=Record(SCREEN=0,WINDOW=1)

    def test_direct_text_preserves_neighbours_and_uses_utf8_length(self):
        reader = desktop_atspi.Accessibility.__new__(desktop_atspi.Accessibility)
        node = Mock()
        node.get_editable_text_iface.return_value = node.get_text_iface.return_value = node
        reader.read = Mock(return_value=((42, "/entry"), node))
        value = "“🌍“"
        node.get_character_count.side_effect = [5, 5 + len(value)]
        node.get_caret_offset.side_effect = [2, 2 + len(value)]
        node.get_n_selections.return_value = 0
        guard = Mock()
        reader.insert_text(self.window, (42, "/entry"), value, guard)
        guard.assert_called_once_with()
        node.insert_text.assert_called_once_with(2, value, len(value.encode("utf-8")))
        node.get_text.assert_not_called()
        node.set_text_contents.assert_not_called()
        node.delete_text.assert_not_called()

    def test_unconfirmed_text_is_not_replayed_or_included_in_the_error(self):
        for outcome in (TimeoutError("fixture-🌍"), False, True):
            reader = desktop_atspi.Accessibility.__new__(desktop_atspi.Accessibility)
            node = Mock()
            node.get_editable_text_iface.return_value = node.get_text_iface.return_value = node
            reader.read = Mock(return_value=((42, "/entry"), node))
            node.get_character_count.return_value = node.get_caret_offset.return_value = 3
            node.get_n_selections.return_value = 0
            node.insert_text.side_effect = [outcome]
            with self.assertRaisesRegex(RuntimeError, "unbestätigt") as error:
                reader.insert_text(self.window, (42, "/entry"), "fixture-🌍", Mock())
            self.assertNotIn("fixture", str(error.exception))
            node.insert_text.assert_called_once()

    @staticmethod
    def box(x,y,w,h):
        return Record(x=x,y=y,width=w,height=h)

    def test_gtk4_control_lookup_agrees_with_inspect_and_crop(self):
        api=Record(CoordType=self.coord,StateType=Record(SHOWING=1,DEFUNCT=2,EDITABLE=3,
                    FOCUSED=4,ENABLED=5), Role=Record(ENTRY=1,COMBO_BOX=2,SPIN_BUTTON=3,PASSWORD_TEXT=4))
        def node(name,screen,local,*children):
            item=Mock(path="/example")
            item.get_name.return_value=name
            item.get_role.return_value=10
            item.get_role_name.return_value="button"
            item.get_child_count.return_value=len(children)
            item.get_child_at_index.side_effect=children.__getitem__
            item.get_process_id.return_value=42
            item.get_state_set.return_value.contains.side_effect=lambda state:state in (1,5)
            item.get_extents.side_effect=lambda which:local if which==self.coord.WINDOW else screen
            return item
        # The SCREEN origins are all (0,0), but the WINDOW positions are distinct.
        upper=node("Next",self.box(0,0,65,44),self.box(16,305,65,44))
        lower=node("Next",self.box(0,0,65,44),self.box(16,401,65,44))
        root=node("Window",self.box(*self.window.bounds),None,upper,lower)
        api.get_desktop=lambda _:node("",None,None,node("",None,None,root))
        reader=desktop_atspi.Accessibility.__new__(desktop_atspi.Accessibility)
        reader.api=api
        driver=Record(access=lambda target:reader.read(target,False))
        lookup=Lookup(driver,self.window,Record(size=(501,641),read=lambda:Record(frame=23)),None)
        rows,frame,source=lookup.search({"target":"Next","via":"accessibility","region":[10,398,80,54]},exact=True)
        self.assertEqual([row["box"] for row in rows],[[16,401,65,44]])
        partial=lookup.search({"match":"Next","ocr":False,"region":[10,398,80,54]})[0]
        self.assertEqual(rows,partial)
        self.assertEqual((frame.frame,source),(23,"accessibility"))
        root.get_extents.side_effect=lambda _:self.box(55,27,250,320)
        with self.assertRaisesRegex(RuntimeError,"OCR"):
            reader.read(self.window,False)
        # An inaccessible duplicate invalidates the table. Auto can ask OCR
        # for evidence rather than treating a partial candidate set as unique.
        lookup.feed.read=lambda:Record(frame=24,crop=lambda _:None)
        with patch("portable_targets.ocr",return_value=rows):
            fallback=lookup.search({"target":"Next","via":"auto","region":[10,398,80,54]},exact=True)
            self.assertEqual((fallback[2],fallback[0]),("ocr",rows))

    def test_signed_monitor_geometry_and_mismatched_fallback(self):
        window=Window(77,42,"Sample","Window",(-800,-200,800,600))
        control=Mock()
        control.get_extents.return_value=self.box(-785,-180,70,42)
        self.assertEqual(desktop_atspi.element_box(control,window,self.coord,None),[15,20,70,42])
        control.get_extents.side_effect=[self.box(0,0,70,42),self.box(15,20,140,84)]
        with self.assertRaisesRegex(RuntimeError,"Skalierung"):
            desktop_atspi.element_box(control,window,self.coord,lambda:True)


@unittest.skipUnless(desktop_x11,"python-xlib required")
class LinuxDriver(unittest.TestCase):
    def setUp(self):
        self.driver = desktop_x11.Driver.__new__(desktop_x11.Driver)
        self.driver.display_lock=threading.RLock()
        self.driver.root=Mock()
        self.driver._emit=Mock()
        self.driver.sent={}

    def test_unmapped_character_switches_before_the_first_key(self):
        self.driver.d = Mock()
        self.driver.root.query_pointer.return_value.mask = 0
        self.driver.d.keysym_to_keycodes.side_effect = [[(41, 0)], [(42, 1)], [(41, 0)], []]
        self.assertEqual(self.driver.text_units("aB"), [(41, 0), (42, 1)])
        self.assertIsNone(self.driver.text_units("a🌍"))
        self.driver._emit.assert_not_called()

    def test_fresh_monitor_geometry_rejects_gaps_and_removed_screens(self):
        root=self.driver.root
        root.get_geometry.return_value=Record(width=2400,height=1000)
        left=Record(x=0,y=0,width_in_pixels=1200,height_in_pixels=800)
        right=Record(x=1200,y=200,width_in_pixels=1200,height_in_pixels=800)
        root.xrandr_get_monitors.return_value=Record(monitors=[left,right])
        self.driver.motion(2399,999)
        with self.assertRaises(ValueError):self.driver.motion(1300,50)
        root.xrandr_get_monitors.return_value=Record(monitors=[left])
        with self.assertRaises(ValueError):self.driver.motion(2399,999)
        root.get_geometry.return_value=Record(width=800,height=600)
        with self.assertRaises(ValueError):self.driver.motion(901,100)
        self.driver._emit.assert_called_once()

    def test_shift_is_released_even_when_character_release_fails(self):
        self.driver.code=Mock(return_value=50)
        self.driver._emit.side_effect=[None,None,OSError(),None]
        with self.assertRaises(OSError):self.driver.type_unit((41,1))
        self.assertEqual(self.driver._emit.call_args,call(desktop_x11.X.KeyRelease,50))
        self.assertFalse(self.driver.sent)
        self.driver.sent["a"]=34
        self.driver._emit.side_effect=OSError()
        with self.assertRaises(OSError):self.driver.key("a",False)
        self.assertEqual(self.driver.sent,{"a":34})


if __name__=="__main__":
    unittest.main()
