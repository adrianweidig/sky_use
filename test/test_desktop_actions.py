"""Synthetic Live sessions only. All launches, directories, COM and desktop calls are doubles."""
import ctypes
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skyuse_pilot import Halt
from skydive_pipeline import desktop_actions as actions, desktop_actions_outlook as outlook
from skydive_pipeline.desktop_commands import DesktopCommand, parse


class Desktop:
    def __init__(self):
        self.token = "a" * 24
        self.session = SimpleNamespace(access="control", _input_owner=object())
        self.state = dict(window="11.12", bounds=[0, 0, 800, 600], generation=1, foreground=True)
        self.app = dict(name="Editor", id="b" * 16, score=100, launchable=True)
        self.unique = True
        self.target = dict(app="editor.exe", window="13.14", bounds=[3, 5, 600, 400])
        self.rows = [self.target]
        self.calls = []
        self.launch = dict(launched=True, window_state="not_visible", windows=[])
        self.on_windows = self.on_focus = None

    def invoke(self, name, **args):
        self.calls.append((name, args))
        if name == "skyuse_status":
            return dict(self.state)
        if name == "skyuse_apps":
            if "query" in args:
                return dict(matches=[self.app], unique=self.unique)
            self.rows = self.launch.get("windows", [])
            return self.launch
        if name == "skyuse_windows":
            if self.on_windows:
                self.on_windows()
            return dict(windows=self.rows, matched_by="local_app_index")
        if name == "skyuse_run":
            self.state.update(window=self.target["window"], bounds=self.target["bounds"],
                              foreground=True, generation=2)
            if self.on_focus:
                self.on_focus()
            return dict(steps=[dict(**args["plan"][0], applied=True)])
        raise AssertionError(name)

    def effects(self):
        return [(name, args) for name, args in self.calls if args.get("apply")]


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.d = Desktop()
        self.kw = dict(token=self.d.token, lease=self.d.session._input_owner, full_access=True, check=Mock())
        self.start = self.enterContext(patch.object(actions.os, "startfile", create=True))
        self.spawn = self.enterContext(patch.object(actions.subprocess, "Popen"))

    def action(self, request, **overrides):
        cmd = parse(request) if isinstance(request, str) else request
        return actions.execute(cmd, self.d, **{**self.kw, **overrides})


class Windows(SessionTests):
    def test_strict_grant_lease_token_real_window_and_no_planner_data(self):
        for value in (False, None, 1, "true"):
            self.assertEqual(self.action("Open Editor", full_access=value)["reason"], "full_access_required")
        for change in (dict(token="other"), dict(lease=None), dict(lease=object()), dict(check=None)):
            self.assertEqual(self.action("Open Editor", **change)["reason"], "input_ownership_lost")
        for cmd in ({"kind": "open_app", "target": "Editor"}, parse('Type the following text "Editor"')):
            self.assertEqual(self.action(cmd)["reason"], "unsupported_request")
        self.d.session.access = "observe"
        self.assertEqual(self.action("Open Editor")["reason"], "read_only_desktop")
        self.d.is_screen = True
        self.assertEqual(self.action("Open Editor")["reason"], "input_ownership_lost")
        self.assertEqual(self.d.calls, [])

    def test_control_status_must_still_allow_input(self):
        for change in (dict(input=False), dict(read_only=True), dict(access="observe"),
                       dict(task={"goal_reached": True}), dict(foreground=False), dict(is_screen=True)):
            with patch.dict(self.d.state, change):
                self.assertFalse(self.action("Open Editor")["applied"])
        self.assertTrue(all(name == "skyuse_status" for name, _ in self.d.calls))

    def test_stop_or_changed_lease_during_lookup_blocks_launch(self):
        self.d.rows = []
        self.d.on_windows = lambda: setattr(self.d.session, "_input_owner", None)
        self.assertEqual(self.action("Open Editor")["reason"], "input_ownership_lost")
        self.d.session._input_owner = self.kw["lease"]
        self.d.on_windows = lambda: setattr(self.kw["check"], "side_effect", Halt("manual_stop"))
        with self.assertRaisesRegex(Halt, "manual_stop"):
            self.action("Open Editor")
        self.assertFalse(self.d.effects())

    def test_existing_process_binding_is_refocused_once_and_verified(self):
        result = self.action("Open Editor")
        self.assertEqual(result, dict(reason="window_focused", window="13.14", bounds=[3, 5, 600, 400],
                                      verified=True, applied=True, check_effect_before_retry=False))
        self.assertEqual(self.d.effects(), [("skyuse_run", dict(session=self.d.token, apply=True,
                                                                plan=[dict(action="focus", window="13.14")]))])
        self.assertFalse(self.action("Open Editor")["applied"])
        self.assertEqual(len(self.d.effects()), 1)

    def test_no_guessing_from_typo_duplicates_or_system_apps(self):
        for change in (dict(score=94), dict(launchable=False), dict(name="Terminal"), dict(name="cmd.exe")):
            with patch.dict(self.d.app, change):
                self.assertEqual(self.action("Open Editor")["reason"], "app_not_found")
        self.d.unique = False
        self.assertEqual(self.action("Open Editor")["reason"], "ambiguous_target")
        self.d.unique = True
        self.d.rows *= 2
        self.assertEqual(self.action("Open Editor")["reason"], "ambiguous_window")
        self.d.rows = [dict(self.d.target, app="cmd.exe")]
        self.assertEqual(self.action("Open Editor")["reason"], "window_not_found")
        self.assertFalse(self.d.effects())

    def test_switch_exact_title_only_no_launch_and_no_title_in_receipt(self):
        self.d.app["score"] = 70
        self.d.target["title"] = "Example - Editor"
        self.assertFalse(self.action("Switch to Example")["applied"])
        result = self.action("Switch to Example - Editor")
        self.assertTrue(result["verified"])
        self.assertNotIn("Example", str(result))
        self.assertEqual([k for k, _ in self.d.effects()], ["skyuse_run"])

    def test_silent_launch_has_no_success_claim_no_focus_and_no_retry(self):
        self.d.rows = []
        self.assertEqual(self.action("Switch to Editor")["reason"], "window_not_found")
        result = self.action("Open Editor")
        self.assertEqual(result, dict(applied=True, verified=False, reason="app_requested",
                                      check_effect_before_retry=True))
        self.assertEqual(self.d.effects(), [("skyuse_apps", dict(id=self.d.app["id"], session=self.d.token,
                                                                 apply=True, wait_window_ms=2200))])

    def test_screen_late_arrival_is_verified_without_a_second_launch(self):
        self.d.rows = []
        def late():
            if self.d.effects():
                self.d.rows = [dict(self.d.target, active=True)]
        self.d.on_windows = late
        with patch("time.sleep"):
            result = self.action("Open Editor", screen=True)
        self.assertTrue(result["verified"])
        self.assertEqual(len(self.d.effects()), 1)

    def test_visible_launch_binds_only_the_window_confirmed_by_index_and_stream(self):
        self.d.rows = []
        self.d.launch.update(window_state="visible", matched_by="local_app_index", windows=[self.d.target])
        self.assertTrue(self.action("Open Editor")["verified"])
        self.assertEqual([k for k, _ in self.d.effects()], ["skyuse_apps", "skyuse_run"])

    def test_process_change_after_focus_is_never_success(self):
        self.d.on_focus = lambda: setattr(self.d, "rows", [dict(self.d.target, window="15.16")])
        result = self.action("Open Editor")
        self.assertTrue(result["check_effect_before_retry"])
        self.assertFalse(result["verified"])
        self.assertNotIn("window", result)
        self.assertEqual(len(self.d.effects()), 1)


class Folders(SessionTests):
    def setUp(self):
        super().setUp()
        self.home = Path("C:/Sample") if sys.platform == "win32" else Path("/sample")
        self.enterContext(patch.object(actions.Path, "home", return_value=self.home))
        self.local = self.enterContext(patch.object(actions.app_inventory, "_local", return_value=True))
        self.enterContext(patch.object(actions.app_inventory, "_remote_mounts", return_value=()))
        self.is_dir = self.enterContext(patch.object(actions.Path, "is_dir", return_value=True))
        self.scan = self.enterContext(patch.object(actions.os, "scandir"))
        self.enterContext(patch.object(actions.os, "access", return_value=True))
        self.platform = self.enterContext(patch.object(actions, "sys", SimpleNamespace(platform="win32")))
        self.enterContext(patch.dict(sys.modules, {"win32api": None}))

    def test_home_subfolder_uses_directory_handle_and_never_reads_entries(self):
        result = self.action("Öffne den Unterordner Entwürfe in Dokumente")
        self.assertEqual(result, dict(reason="folder_requested", applied=True, verified=False,
                                      check_effect_before_retry=True))
        folder = self.home / "Documents" / "Entwürfe"
        self.start.assert_called_once_with(str(folder), "explore")
        self.scan.assert_called_once_with(folder)
        self.scan.return_value.__enter__.return_value.__iter__.assert_not_called()
        self.spawn.assert_not_called()

    def test_missing_inaccessible_remote_or_unsafe_folder_rejected(self):
        for value in ("../sample", "//server/share", "~/../Reports", "file:///sample"):
            self.assertFalse(self.action(DesktopCommand("open_folder", value))["applied"])
        self.local.assert_not_called()
        self.local.return_value = False
        self.assertFalse(self.action("Open Documents")["applied"])
        self.is_dir.assert_not_called()
        self.local.return_value, self.is_dir.return_value = True, False
        self.assertFalse(self.action("Open Documents")["applied"])
        self.scan.assert_not_called()
        self.is_dir.return_value = True
        self.scan.side_effect = PermissionError("private-path")
        result = self.action("Open Documents")
        self.assertEqual(result["reason"], "folder_unavailable")
        self.assertNotIn("private-path", str(result))
        self.start.assert_not_called()
        self.spawn.assert_not_called()

    def test_portable_folder_opener_has_fixed_arguments_no_shell(self):
        for platform, expected in (("linux", ["/usr/bin/gio", "open"]),
                                   ("darwin", ["/usr/bin/open", "-b", "com.apple.finder"])):
            self.platform.platform = platform
            self.assertTrue(self.action("Open folder Documents/Sample Folder")["applied"])
            self.assertEqual(self.spawn.call_args.args[0], [*expected, str(self.home / "Documents/Sample Folder")])
            self.assertFalse(self.spawn.call_args.kwargs["shell"])
        self.start.assert_not_called()

    def explorer(self):
        self.shell, self.com = MagicMock(), MagicMock()
        self.com.com_error = OSError
        client = SimpleNamespace(Dispatch=Mock(return_value=self.shell))
        api = SimpleNamespace(GetWindowsDirectory=lambda: "C:/Windows")
        self.enterContext(patch.dict(sys.modules, {"pythoncom": self.com, "win32api": api,
                                                  "win32com": SimpleNamespace(client=client),
                                                  "win32com.client": client}))
        self.matches = self.enterContext(patch.object(actions.app_inventory, "matches_window", return_value=True))
        self.view = MagicMock(HWND=13)
        self.view.Document.Folder.Self.Path = str(self.home / "Documents")
        self.shell.Windows.return_value = [self.view]
        self.d.target.update(active=True, app="explorer.exe")
        self.d.rows = []
        self.start.side_effect = lambda *_: setattr(self.d, "rows", [self.d.target])

    def test_follow_new_active_folder_with_equal_shell_location(self):
        self.explorer()
        result = self.action("Open Documents")
        self.assertEqual(result, dict(reason="folder_verified", applied=True, verified=True,
                                      check_effect_before_retry=False, window="13.14", bounds=[3, 5, 600, 400]))
        self.matches.assert_called_with("13.14", "windows_exe", r"C:\Windows\explorer.exe")
        self.assertTrue(all(args == {"titles": False} for name, args in self.d.calls if name == "skyuse_windows"))
        self.assertEqual([name for name, args in self.d.effects()], ["skyuse_run"])
        self.com.CoUninitialize.assert_called_once()

    def test_wrong_folder_tab_ambiguity_and_reused_hwnd_stay_unverified(self):
        self.explorer()
        self.shell.Windows.return_value = [self.view, self.view]
        self.assertEqual(self.action("Open Documents")["reason"], "folder_requested")
        self.d.rows = []
        self.shell.Windows.return_value = [self.view]
        self.assertEqual(self.action("Open Pictures")["reason"], "folder_requested")
        self.assertFalse(self.action("Open Documents")["verified"])
        self.assertFalse(self.d.effects())

    def test_unrelated_foreground_process_is_never_inspected_or_focused(self):
        self.explorer()
        self.matches.return_value = False
        self.assertFalse(self.action("Open Documents")["verified"])
        self.shell.Windows.assert_not_called()
        self.assertFalse(self.d.effects())


_REQUEST = ('Open Outlook and compose a new email to team+test@example.org '
            'with subject "Änderung & Planung" and body "Hello! &bcc=literal? #1"')


class Outlook(SessionTests):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(outlook, "sys", SimpleNamespace(platform="win32")))
        self.classic = self.enterContext(patch.object(outlook, "_classic_path", return_value="C:/Test/OUTLOOK.EXE"))
        self.packaged = self.enterContext(patch.object(outlook.app_inventory, "_package_name", return_value=""))
        self.matches = self.enterContext(patch.object(outlook.app_inventory, "matches_window", return_value=False))
        self.com = MagicMock()
        self.com.com_error = OSError
        self.matches.side_effect = lambda window, *_: window == "13.14"
        self.d.target.update(app="OUTLOOK.EXE", active=True)
        self.item = MagicMock(EntryID="", Sent=False, Saved=False)
        self.item.GetInspector.CurrentItem = self.item
        self.item.GetInspector.HWND = 13
        self.item.Save.side_effect = lambda: self.item.configure_mock(EntryID="new-id", Saved=True)
        self.app = MagicMock()
        self.app.CreateItem.return_value = self.item
        self.dispatch = Mock(return_value=self.app)
        client = SimpleNamespace(Dispatch=self.dispatch)
        self.enterContext(patch.dict(sys.modules, {"pythoncom": self.com,
                                                  "win32com": SimpleNamespace(client=client),
                                                  "win32com.client": client}))
        self.dll = self.enterContext(patch.object(outlook.ctypes, "WinDLL", create=True,
                                                 side_effect=AssertionError("unexpected native call")))

    def test_new_unsent_saved_editable_message_with_literal_fields(self):
        result = self.action(_REQUEST)
        self.assertEqual(result, dict(reason="draft_verified", applied=True, verified=True,
                                      check_effect_before_retry=False, window="13.14", bounds=[3, 5, 600, 400]))
        self.com.CoCreateInstance.assert_called_once_with(outlook._CLASSIC, None,
                                                         self.com.CLSCTX_LOCAL_SERVER, self.com.IID_IDispatch)
        self.app.CreateItem.assert_called_once_with(0)
        self.assertEqual((self.item.To, self.item.Subject, self.item.Body),
                         ("team+test@example.org", "Änderung & Planung", "Hello! &bcc=literal? #1"))
        self.item.Save.assert_called_once_with()
        self.item.Display.assert_called_once_with(False)
        self.item.Send.assert_not_called()
        self.com.CoUninitialize.assert_called_once()
        self.start.assert_not_called()
        self.spawn.assert_not_called()
        self.assertEqual(self.d.effects(), [("skyuse_run", dict(session=self.d.token, apply=True,
                                                                plan=[dict(action="focus", window="13.14")]))])

    def test_other_outlook_window_or_changed_inspector_never_bound(self):
        self.item.GetInspector.HWND = 99
        self.assertEqual(self.action(_REQUEST)["reason"], "draft_requested")
        self.item.GetInspector.HWND, self.item.EntryID = 13, ""
        self.item.GetInspector.CurrentItem = SimpleNamespace(EntryID="other")
        self.assertEqual(self.action(_REQUEST)["reason"], "draft_requested")
        self.assertFalse(self.d.effects())

    def test_classic_inspector_without_hwnd_can_offer_ole_window(self):
        del self.item.GetInspector.HWND
        shell = SimpleNamespace(IID_IOleWindow="olewindow")
        query = self.item.GetInspector._oleobj_.QueryInterface
        query.return_value.GetWindow.return_value = 13
        with patch.dict(sys.modules, {"win32com.shell": SimpleNamespace(shell=shell)}):
            self.assertTrue(self.action(_REQUEST)["verified"])
        query.assert_called_with("olewindow")

    def test_existing_or_already_sent_item_never_modified(self):
        for existing, sent in (("saved-id", False), ("", True)):
            self.item.EntryID, self.item.Sent = existing, sent
            self.item.Body, self.item.Subject, self.item.To = "untouched", "untouched", "untouched"
            self.assertFalse(self.action(_REQUEST)["verified"])
            self.assertEqual((self.item.Body, self.item.Subject, self.item.To), ("untouched",) * 3)
        self.item.Save.assert_not_called()
        self.item.Display.assert_not_called()
        self.item.Send.assert_not_called()

    def test_incomplete_or_changed_readback_does_not_repeat_or_claim_verification(self):
        self.item.Display.side_effect = lambda _: setattr(self.item, "Subject", "changed")
        self.assertEqual(self.action(_REQUEST), dict(reason="draft_requested", applied=True, verified=False,
                                                     check_effect_before_retry=True))
        self.app.CreateItem.assert_called_once()
        self.item.Display.assert_called_once()
        self.item.Save.assert_called_once()
        self.item.Send.assert_not_called()

    def test_stop_after_save_prevents_display_or_fallback(self):
        self.item.Save.side_effect = lambda: setattr(self.d.session, "_input_owner", None)
        result = self.action(_REQUEST)
        self.assertEqual(result["reason"], "input_ownership_lost")
        self.assertTrue(result["check_effect_before_retry"])
        self.item.Display.assert_not_called()
        self.start.assert_not_called()
        self.com.CoUninitialize.assert_called_once()

    def test_private_provider_error_never_leaves_receipt(self):
        self.item.Save.side_effect = RuntimeError("team+test@example.org and private draft")
        result = self.action(_REQUEST)
        self.assertEqual(result, dict(reason="check_effect_before_retry", applied=False,
                                      verified=False, check_effect_before_retry=True))
        self.app.CreateItem.assert_called_once()
        self.item.Display.assert_not_called()
        self.com.CoUninitialize.assert_called_once()

    def test_no_inferred_mail_handler_or_guess_between_outlook_versions(self):
        self.assertEqual(self.action("New mail")["reason"], "outlook_unavailable")
        self.packaged.return_value = "Outlook"
        self.assertEqual(self.action(_REQUEST)["reason"], "ambiguous_target")
        self.dispatch.assert_not_called()
        self.matches.side_effect = lambda _, kind, target: kind == "windows_exe"
        self.assertTrue(self.action("New mail")["verified"])
        self.assertEqual((self.item.To, self.item.Subject, self.item.Body), ("", "", ""))
        self.assertEqual([name for name, _ in self.d.effects()], ["skyuse_run"])

    def test_bad_header_unbound_app_or_non_windows_platform_is_refused(self):
        for command in (DesktopCommand("draft_mail", "Browser", "team@example.org"),
                        DesktopCommand("draft_mail", "Outlook", "first@example.org,second@example.org"),
                        DesktopCommand("draft_mail", "Outlook", "team@example.org", "Line\r\nBcc: extra")):
            self.assertEqual(self.action(command)["reason"], "unsupported_request")
        outlook.sys.platform = "linux"
        self.assertEqual(self.action(_REQUEST)["reason"], "outlook_unavailable")
        self.classic.assert_not_called()
        self.com.CoCreateInstance.assert_not_called()
        self.start.assert_not_called()

    def test_package_specific_protocol_plain_data_and_no_generic_handler(self):
        self.classic.return_value = None
        self.packaged.return_value = "Outlook"
        ole, shell = MagicMock(), MagicMock()
        self.dll.side_effect = [ole, shell]
        ole.CoInitializeEx.return_value = 0
        def pointer(value):
            def create(*args):
                args[-1]._obj.value = value
                return 0
            return create
        ole.CoCreateInstance.side_effect = pointer(10)
        shell.SHCreateItemFromParsingName.side_effect = pointer(20)
        shell.SHCreateShellItemArrayFromShellItem.side_effect = pointer(30)
        release, activate = Mock(), Mock(return_value=0)
        # All COM slots and pointers below are fabricated Python objects.
        table = SimpleNamespace(contents={2: release, 5: activate})
        with patch.object(ctypes, "cast", return_value=table), \
                patch.object(ctypes, "WINFUNCTYPE", create=True, return_value=lambda fn: fn):
            result = self.action(_REQUEST)
        self.assertEqual(result, dict(reason="draft_requested", applied=True, verified=False,
                                      check_effect_before_retry=True))
        self.assertEqual(activate.call_args.args[1], outlook._PACKAGE)
        self.assertEqual(activate.call_count, 1)
        uri = urlsplit(shell.SHCreateItemFromParsingName.call_args.args[0])
        self.assertEqual((uri.scheme, unquote(uri.path)), ("mailto", "team+test@example.org"))
        self.assertEqual(parse_qs(uri.query), dict(subject=["Änderung & Planung"], body=["Hello! &bcc=literal? #1"]))
        self.assertEqual(release.call_count, 3)
        ole.CoUninitialize.assert_called_once()
        self.start.assert_not_called()
        self.spawn.assert_not_called()
        self.dispatch.assert_not_called()


class Registration(unittest.TestCase):
    def test_com_executable_and_local_registration_must_match(self):
        reg = MagicMock(REG_SZ=1)
        path = r"C:\Program Files\Sample\OUTLOOK.EXE"
        reg.QueryValueEx.return_value = ('"' + path + '" /automation', 1)
        with patch.dict(sys.modules, dict(winreg=reg)), \
                patch.object(outlook.app_inventory, "_exe", return_value=path), \
                patch.object(outlook.app_inventory, "_registry") as registry:
            registry.side_effect = lambda rows, *_a, **_kw: rows.append(dict(target=path))
            self.assertEqual(outlook._classic_path(), path)
            registry.side_effect = lambda rows, *_a, **_kw: rows.append(dict(target="C:/Other/OUTLOOK.EXE"))
            self.assertIsNone(outlook._classic_path())
            reg.QueryValueEx.return_value = ('"' + path + '" /untrusted', 1)
            self.assertIsNone(outlook._classic_path())
