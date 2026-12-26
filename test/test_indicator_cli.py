"""Standby CLI and host lifecycle in a private profile with inert renderers."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import skyuse_indicator as cli


class IndicatorCommands(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = self.home / "user"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.profile)))
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.enterContext(patch.object(cli, "POLL", .02))
        self.owned = threading.Event()
        self.helper = threading.Event()
        self.ui = SimpleNamespace(standby_owner=self.owned.is_set, standby_helper=self.helper.is_set, standby=Mock())
        self.enterContext(patch.dict(sys.modules, indicator=self.ui))

    def command(self, *args, expected=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = cli.cli(args)
        self.assertEqual(result, expected, err.getvalue())
        self.assertNotIn(str(self.home), out.getvalue() + err.getvalue())
        return json.loads(out.getvalue()) if not result else None

    def test_explicit_and_idempotent_per_profile(self):
        self.assertEqual(self.command("status"), {"enabled": False, "owner": False, "standalone": False})
        self.assertFalse(self.profile.exists())
        with patch.object(subprocess, "Popen", side_effect=AssertionError):
            for command, expected in (("on", True), ("off", False)):
                self.assertEqual(self.command(command)["enabled"], expected)
                before = cli._path().read_bytes()
                self.assertEqual(self.command(command)["enabled"], expected)
                self.assertEqual(cli._path().read_bytes(), before)
                with patch.dict(os.environ, LOCALAPPDATA=str(self.home / "other")):
                    self.assertFalse(self.command("status")["enabled"])
        self.assertEqual([p.name for p in (self.profile / "SkyUse").iterdir()], ["indicator.json"])

    def test_invalid_or_unavailable_preference_never_enables_a_host(self):
        self.command("on")
        path = cli._path()
        for value in (b"{}", b"true", b"broken", path.read_bytes() + b" " * 256):
            path.write_bytes(value)
            self.assertFalse(self.command("status")["enabled"])
        with patch.dict(os.environ, LOCALAPPDATA=""):
            self.command("status", expected=1)
        self.command("bad", expected=2)
        with patch.object(sys, "platform", "linux"):
            self.command("show", expected=2)
            cli.watch()()
        self.ui.standby.assert_not_called()

    def test_failed_replace_preserves_last_good_state(self):
        self.command("on")
        with patch.object(Path, "replace", side_effect=PermissionError):
            self.command("off", expected=1)
        self.assertTrue(self.command("status")["enabled"])
        self.assertEqual(list(cli._path().parent.iterdir()), [cli._path()])

    def test_short_lived_read_lock_retries_the_atomic_replace(self):
        replace = Path.replace
        names = []

        def eventually(source, target):
            names.append(target)
            if len(names) == 1:
                raise PermissionError
            return replace(source, target)

        with patch.object(Path, "replace", eventually):
            self.assertTrue(self.command("on")["enabled"])
        self.assertEqual(names, [cli._path(), cli._path()])
        self.assertEqual(list(cli._path().parent.iterdir()), [cli._path()])

    def test_cli_and_mcp_host_hooks_use_the_same_preference_module(self):
        import skytools
        import skyuse_companion

        with patch.object(cli, "cli", return_value=5) as run:
            self.assertEqual(skyuse_companion.command(self.home, "indicator", ["status"]), 5)
            run.assert_called_once_with(["status"])
        stop = Mock()
        with (
            patch.object(cli, "watch", return_value=stop) as watch,
            patch.object(skytools, "serve_stdio", side_effect=EOFError),
            patch.object(sys, "path", sys.path.copy()),
            self.assertRaises(EOFError),
        ):
            skytools.main()
        watch.assert_called_once_with()
        stop.assert_called_once_with()

    def test_running_host_picks_up_changes_without_blocking_start(self):
        threads = []
        first, release, off = threading.Event(), threading.Event(), threading.Event()
        read = cli._read

        def create(**options):
            thread = threading.Thread(**options)
            threads.append(thread)
            return thread

        def checked():
            if threading.current_thread() in threads:
                first.set()
                if not release.wait(1):
                    raise AssertionError("MCP start blocked on preferences")
            return read()

        def renderer(enabled):
            if enabled:
                self.owned.set()
            else:
                self.owned.clear()
                off.set()

        self.ui.standby.side_effect = renderer
        factory = SimpleNamespace(Thread=create, Event=threading.Event)
        with patch.object(cli, "threading", factory), patch.object(cli, "_read", checked):
            stop = cli.watch()
            try:
                self.assertTrue(first.wait(1))
                self.ui.standby.assert_not_called()
                release.set()
                self.command("on")
                self.assertTrue(self.owned.wait(1))
                self.command("off")
                self.assertTrue(off.wait(1))
                self.assertFalse(self.owned.is_set())
            finally:
                stop()
                threads[0].join(1)
        self.assertFalse(threads[0].is_alive())

    def test_one_existing_watcher_can_retire_workers_with_badge_off(self):
        class Limited:
            count = 0

            def wait(self, _):
                self.count += 1

            def is_set(self):
                return self.count >= 4

        idle = Mock()
        with patch.object(cli, "time", SimpleNamespace(monotonic=iter([10, 10, 11, 14, 15, 15]).__next__)):
            cli._observe(Limited(), idle)
        self.assertEqual(idle.call_count, 2)
        self.ui.standby.assert_not_called()

    def test_duplicate_show_does_not_launch_a_second_host(self):
        self.owned.set()
        with patch.object(subprocess, "Popen", side_effect=AssertionError):
            self.assertEqual(self.command("show"), {"enabled": False, "owner": True})
        self.assertFalse(self.profile.exists())

    def test_explicit_show_survives_the_last_connected_client(self):
        self.command("on")
        self.owned.set()  # a connected host already owns the display slot
        def claim(revision, ready):
            self.assertFalse(ready())
            self.helper.set()
            self.assertTrue(ready())
        with patch.object(cli, "_show", side_effect=claim) as start:
            self.command("show")
            self.command("show")
            self.owned.clear()
            status = self.command("status")
            self.assertTrue(status["standalone"])
            self.assertFalse(status["owner"])
            start.assert_called_once()

    def test_competing_explicit_helpers_do_not_allocate_another_renderer(self):
        self.ui.reserve_standby_helper = Mock(return_value=None)
        self.ui.closeSlot = Mock()
        with patch.object(cli, "_display") as display:
            self.assertEqual(cli._worker("unused"), 0)
            display.assert_not_called()
        self.ui.reserve_standby_helper.return_value = 31
        with patch.object(cli, "_display", side_effect=OSError), self.assertRaises(OSError):
            cli._worker("unused")
        self.ui.closeSlot.assert_called_once_with(31)

    def test_temporary_child_lifetime_without_real_desktop_or_other_processes(self):
        # The child installs only a synthetic marker in place of the renderer
        # before running the production CLI, even on a Windows machine.
        marker = self.home / "own-fixture"
        wrapper = self.home / "fixture_worker.py"
        wrapper.write_text("""
import runpy, sys, threading
from pathlib import Path
from types import SimpleNamespace
class Fake(threading.Thread):
    def __init__(self, *, retry):
        assert 0 < retry < 1
        super().__init__(daemon=True)
        self.closed = threading.Event()

    def run(self):
        marker = Path(__file__).parent / "own-fixture"
        with marker.open("x"):
            self.closed.wait(8)
        marker.unlink()
        self.closed.set()
sys.modules["indicator"] = SimpleNamespace(_Standby=Fake, reserve_standby_helper=lambda: 1, closeSlot=lambda h: None)
runpy.run_path(""" + repr(str(SCRIPTS / "skyuse_indicator.py")) + """, run_name="__main__")
""", encoding="utf-8")
        self.ui.standby_owner = marker.is_file
        self.ui.standby_helper = marker.is_file
        children = []
        popen = subprocess.Popen

        def launch(args, **kwargs):
            self.assertEqual(args[3], str(wrapper))
            self.assertTrue(kwargs["close_fds"])
            for stream in ("stdin", "stdout", "stderr"):
                self.assertEqual(kwargs[stream], subprocess.DEVNULL)
            child = popen(args, **kwargs)
            children.append(child)
            return child

        with patch.object(cli, "__file__", str(wrapper)), patch.object(subprocess, "Popen", launch), \
                patch.object(subprocess, "CREATE_NO_WINDOW", getattr(subprocess, "CREATE_NO_WINDOW", 0), create=True):
            try:
                self.assertEqual(self.command("show"), {"enabled": False, "owner": True})
                self.assertFalse(self.profile.exists())
                self.command("show")
                self.assertEqual(len(children), 1)
                self.command("off")
                self.assertEqual(children[0].wait(timeout=3), 0)
                self.assertEqual(self.command("status"), {"enabled": False, "owner": False, "standalone": False})
            finally:
                for child in children:
                    if child.poll() is None:
                        child.terminate()
                        child.wait(timeout=2)
