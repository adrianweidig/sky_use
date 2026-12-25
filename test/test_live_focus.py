"""Metadata-only focus checks. All operating-system calls are replaced."""
import ctypes
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "scripts"))
from skydive_pipeline import companion_focus as focus

IDENTITY = ("11.22", 3, (20, 10, 410, 220))
CROP = (10, 10, 300, 180)


class FocusChecks(unittest.TestCase):
    def setUp(self):
        target = SimpleNamespace(token="11.22", xid=11, bounds=IDENTITY[2])
        io = SimpleNamespace(read_only=False, foreground=Mock(return_value=11),
                             current=Mock(return_value=target), access=Mock())
        self.desktop = SimpleNamespace(window=target, io=io, generation=3)

    def test_atspi_requires_a_visible_complete_editable_target(self):
        io = self.desktop.io
        token, box = (22, "/entry"), [17, 18, 60, 33]
        with patch.object(focus.sys, "platform", "linux"):
            io.access.return_value = ("edit", token, box)
            self.assertEqual(focus.read(self.desktop, IDENTITY, CROP), focus.Field(token, tuple(box)))
            io.access.assert_called_once_with(self.desktop.window, focus="edit_bounds")
            for kind, field, rect in (
                ("private", token, box), ("control", token, box), ("edit", None, box),
                ("edit", token, None), ("edit", token, [1, 15, 100, 20]),
                ("edit", token, [290, 15, 30, 20]), ("edit", token, [15, 30, 40, 0]),
            ):
                io.access.return_value = (kind, field, rect)
                self.assertIsNone(focus.read(self.desktop, IDENTITY, CROP))
            io.access.return_value = ("edit", token, box)
            io.foreground.side_effect = [11, 12]
            self.assertIsNone(focus.read(self.desktop, IDENTITY, CROP))
            io.foreground.side_effect = None
            io.access.side_effect = RuntimeError("AT-SPI unavailable")
            self.assertIsNone(focus.read(self.desktop, IDENTITY, CROP))

    def test_ax_checks_writable_role_without_reading_value(self):
        item = object()
        self.desktop.io.access.return_value = ("edit", item)
        attributes = {"AXRole": "AXTextArea", "AXEnabled": True}
        ax = SimpleNamespace(kAXErrorSuccess=0, AXUIElementIsAttributeSettable=Mock(return_value=(0, True)))
        mac = SimpleNamespace(AX=ax, attribute=Mock(side_effect=lambda _, key: attributes[key]),
                              box=lambda _: (40, 28, 240, 40))
        with patch.object(focus.sys, "platform", "darwin"), patch.dict(sys.modules, {"desktop_macos": mac}):
            self.assertEqual(focus.read(self.desktop, IDENTITY, CROP), focus.Field(item, (20, 18, 240, 40), "AXTextArea"))
            ax.AXUIElementIsAttributeSettable.return_value = (0, False)
            self.assertIsNone(focus.read(self.desktop, IDENTITY, CROP))
            self.desktop.io.access.return_value = ("private", item)
            self.assertIsNone(focus.read(self.desktop, IDENTITY, CROP))
        self.assertEqual({call.args[1] for call in mac.attribute.call_args_list}, {"AXRole", "AXEnabled"})

    def test_windows_class_password_visibility_and_identity(self):
        class Info(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint), ("focus", ctypes.c_void_p)]

        def thread(hwnd, pid):
            pid._obj.value = 22
            return 10

        def current(_, info):
            info._obj.focus = 88
            return True

        def control(_, name, length):
            name.value = cls
            return len(cls)

        def rect(_, box):
            box._obj.left, box._obj.top = 40, 25
            box._obj.right, box._obj.bottom = 100, 60
            return True

        cls = "RichEdit50W"
        u = SimpleNamespace(GetWindowThreadProcessId=thread, GetForegroundWindow=lambda: 11,
                            GetGUIThreadInfo=current, GetAncestor=lambda *_: 11,
                            IsWindowVisible=Mock(return_value=True), IsWindowEnabled=Mock(return_value=True),
                            GetWindowLongW=Mock(return_value=0x40000000), GetWindowRect=rect, GetClassNameW=control)
        with patch.object(focus.sys, "platform", "win32"), patch.object(focus, "_user32", return_value=(u, Info)):
            self.assertEqual(focus.read(None, IDENTITY, CROP), focus.Field((22, 88), (20, 15, 60, 35)))
            cls = "Chrome_RenderWidgetHostHWND"
            self.assertIsNone(focus.read(None, IDENTITY, CROP))
            cls = "Edit"
            for style in (0x20, 0x800, 0):
                u.GetWindowLongW.return_value = style
                self.assertIsNone(focus.read(None, IDENTITY, CROP))
            u.GetWindowLongW.return_value = 0x40000000
            u.IsWindowVisible.return_value = False
            self.assertIsNone(focus.read(None, IDENTITY, CROP))
            u.IsWindowVisible.return_value = True
            u.GetAncestor = lambda *_: 44
            self.assertIsNone(focus.read(None, IDENTITY, CROP))


if __name__ == "__main__":
    unittest.main()
