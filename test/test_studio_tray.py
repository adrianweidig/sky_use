"""Tray behavior and explicit release checks without touching the actual shell."""
from pathlib import Path
import queue
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import studio_about, studio_tray


class StudioTray(unittest.TestCase):
    def setUp(self):
        self.tray = studio_tray.Tray.__new__(studio_tray.Tray)
        self.s = self.tray.studio = Mock(job=None, closing=False)
        self.root = self.tray.root = self.s.root
        self.root.grab_current.return_value = None
        self.s.live.bar = None
        self.tray.visible = self.tray.modern = True
        self.tray.taskbar = 0xc123
        self.tray.restart = self.tray.closed = False
        self.tray.pending = None
        self.tray.retry = 0
        self.tray._notify = Mock(return_value=True)
        self.tray.data = studio_tray.IconData()

    def test_explicit_background_restore_modal_and_no_silent_listening(self):
        self.tray.hide()
        self.root.withdraw.assert_called_once()
        self.root.state.return_value = "withdrawn"
        self.tray._message(0,studio_tray.CALLBACK,0,(1 << 16) | 0x401)
        self.root.deiconify.assert_not_called()
        self.tray._poll()
        self.root.deiconify.assert_called_once()
        self.s.listener.submit.assert_not_called()
        self.root.grab_current.return_value = Mock()
        self.tray.hide()
        self.root.withdraw.assert_called_once()

    def test_failed_registration_restores_access(self):
        self.s.tray = self.tray
        self.root.state.return_value = "withdrawn"
        self.tray._notify.return_value = False
        self.tray._message(0, self.tray.taskbar, 0, 0)
        self.tray._poll()
        self.assertFalse(self.tray.visible)
        self.root.deiconify.assert_called_once()

    def test_indicator_required_to_hide_during_voice_session(self):
        self.s.job, self.s.operation, self.s.listener.bar = Mock(), "listen", None
        self.tray.hide()
        self.root.withdraw.assert_not_called()
        self.s.listener.bar = Mock()
        self.tray.hide()
        self.root.withdraw.assert_called_once()
        self.tray._message(0, studio_tray.CALLBACK, 0, (1 << 16) | 0x7b)
        self.assertEqual(self.tray.pending, "menu")

    def test_release_status_and_failure_never_install(self):
        out = queue.SimpleQueue()
        with patch("skyuse_update.check_update", side_effect=OSError), patch("skyuse_managed_update.perform") as install:
            studio_about._check(out)
            self.assertEqual(studio_about.result_text(out.get())[1], studio_about.WARN)
            install.assert_not_called()
        for status, color in [("available",studio_about.BLUE),("current",studio_about.GREEN),("ahead",studio_about.GREEN)]:
            msg, icon = studio_about.result_text(dict(ok=True, status=status, version="4.7.2"))
            self.assertEqual(icon, color)
            if status != "current":
                self.assertIn("4.7.2", msg)
