"""Exercise the local index with synthetic registrations and a fake launcher."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "scripts"))
from skydive_pipeline import learning as learn
import skytools
start_process = learn._launch


def app(name, target="", *aliases):
    return dict(name=name, target=target, kind="windows_exe" if target else "installed",
                source="synthetic", aliases=list(aliases))


class TestLearning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {k: str(self.root) for k in ("USERPROFILE", "HOME", "LOCALAPPDATA", "XDG_STATE_HOME")})
        env.start()
        self.addCleanup(env.stop)
        self.rows = [app("Table Éditor", "A.exe", "Tables.exe"), app("Table Player", "B.exe"),
                     app("Archived Package")]
        for attr, obj, name, result in [
            ("inventory", learn.app_inventory, "inventory", (self.rows, [])),
            ("valid", learn.app_inventory, "valid_target", True),
            ("identity", learn.app_inventory, "matches_window", True),
            ("launch", learn, "_launch", None),
            ("reserve", learn.ownership, "reserve", None),
        ]:
            p = patch.object(obj, name, return_value=result)
            setattr(self, attr, p.start())
            self.addCleanup(p.stop)
        self.addCleanup(learn._load.cache_clear)

    def test_explicit_opt_in(self):
        self.assertFalse(learn.status()["enabled"])
        self.assertEqual(learn.find("Tables")["matches"], [])
        self.inventory.assert_not_called()
        self.assertFalse(learn.path().parent.exists())

    def test_alphabetical_pages_require_no_scan_or_start(self):
        self.assertEqual(learn.browse()["matches"], [])
        self.inventory.assert_not_called()
        learn.scan()
        first = learn.browse(limit=2)
        last = learn.browse(offset=2, limit=2)
        self.assertTrue(first["more"])
        self.assertFalse(last["more"])
        self.assertEqual(last["offset"], 2)
        page = first["matches"] + last["matches"]
        self.assertEqual([r["name"] for r in page], ["Archived Package", "Table Éditor", "Table Player"])
        self.assertEqual([r["launchable"] for r in page], [False, True, True])
        self.assertTrue(all(set(r) == {"name","id","launchable"} for r in page))
        self.assertEqual(learn.browse(50)["matches"], [])
        for offset, limit in ((-1, 1), (False, 1), (0, 0), (0, 51), (0, True)):
            with self.assertRaises(ValueError):
                learn.browse(offset, limit)
        self.inventory.assert_called_once()
        self.launch.assert_not_called()

    def test_nickname_controls_only_change_selected_app(self):
        learn.scan()
        a = learn.find("tables")["matches"][0]["id"]
        b = learn.find("player")["matches"][0]["id"]
        learn.remember(a, "Zeichnen")
        learn.remember(a, "Meine Daten")
        learn.remember(b, "Wiedergabe")
        detail = learn.nicknames(a)
        self.assertEqual(detail, dict(id=a, name="Table Éditor", nicknames=["Zeichnen", "Meine Daten"]))
        detail["nicknames"].clear()
        for alias in ("Tables.exe", "Wiedergabe", "Meine", None):
            with self.assertRaises(ValueError):
                learn.forget(a, alias)
        with patch.object(learn, "_save", side_effect=OSError), self.assertRaises(OSError):
            learn.forget(a, "Zeichnen")
        self.assertEqual(learn.nicknames(a)["nicknames"], ["Zeichnen", "Meine Daten"])
        self.assertEqual(learn.forget(a, "ZEICHNEN")["aliases"], 2)
        self.assertFalse(learn.find("Zeichnen")["matches"])
        self.assertEqual(learn.find("tables")["matches"][0]["id"], a)
        self.assertEqual(learn.nicknames(a)["nicknames"], ["Meine Daten"])
        self.assertEqual(learn.nicknames(b)["nicknames"], ["Wiedergabe"])
        self.launch.assert_not_called()

    def test_search_rank_alias_typo_and_ambiguity(self):
        self.assertEqual(learn.scan()["launchable"], 2)
        for q in ["table editor", "TABLE EDITOR.exe", "Tables", "tableeditor"]:
            self.assertTrue(learn.find(q)["unique"])
        self.assertEqual(learn.find("te")["matches"][0]["name"], "Table Éditor")
        self.assertFalse(learn.find("table", limit=1)["unique"])
        self.assertFalse(learn.find("edtor")["unique"])
        self.assertEqual(len(learn.find("edtor")["matches"]), 1)
        self.inventory.assert_called_once()
        self.launch.assert_not_called()

    def test_rescan_retains_alias_only_for_same_app(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        learn.remember(key, "Schreiben")
        self.assertEqual(learn.find("schreiben")["matches"][0]["id"], key)
        with self.assertRaises(ValueError):
            learn.remember(key, "Table Player")
        learn.scan()
        self.assertEqual(learn.status()["aliases"], 1)
        self.rows[0] = app("Same Label", "Z.exe")
        self.assertEqual(learn.scan()["removed"], 1)
        self.assertEqual(learn.find("Schreiben")["matches"], [])
        with self.assertRaises(ValueError):
            learn.open_app(key, True)
        self.launch.assert_not_called()

    def test_legacy_desktop_entry_is_searchable_but_needs_a_new_binding(self):
        row = dict(name="Fixture Panel", kind="linux_desktop", target="/menu/panel.desktop",
                   aliases=["panel"], learned=["Pencil"], uses=2)
        old = learn._id(row["kind"], row["target"], row["name"])
        with learn._edit() as file:
            learn._save(file, dict(schema=1, platform=sys.platform, updated_at="2025-01-01",
                                   items={old: row}, warnings=[]))
        found = learn.find("Pencil")
        self.assertIn("linux_rescan_required", found["warnings"])
        self.assertEqual(found["matches"][0]["id"], old)
        self.assertFalse(found["matches"][0]["launchable"])
        self.assertFalse(learn.open_app(old)["launchable"])
        with self.assertRaisesRegex(ValueError, "Registration changed"):
            learn.open_app(old, True)
        self.launch.assert_not_called()
        self.rows[:] = [dict(row, exec_id="a" * 64)]
        fresh = learn.scan()
        self.assertEqual((fresh["launchable"], fresh["aliases"], fresh["warnings"]), (1, 0, []))
        item = learn.find("Fixture Panel")["matches"][0]["id"]
        self.assertNotEqual(item, old)
        self.assertNotIn("exec_id", json.dumps(learn.find("Fixture Panel")))
        with self.assertRaises(ValueError):
            learn.open_app(old, True)
        self.assertTrue(learn.open_app(item, True)["launched"])
        self.valid.assert_called_once_with(row["kind"], row["target"], row["name"], exec_id="a" * 64)
        self.assertEqual(learn._index()[0]["items"][item]["uses"], 1)

    def test_alias_never_binds_an_ambiguous_executable_name(self):
        self.rows.append(app("Another Tool", r"C:\Second\A.exe"))
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        learn.remember(key, "Schreiben")
        hit = learn.window_hint({"windows":[]}, "Schreiben", lambda **k:self.fail("ambiguous app"))
        self.assertEqual(hit["windows"], [])
        self.assertEqual(hit["installed_matches"][0]["id"],key)
        self.assertNotIn("Second",json.dumps(hit))

    def test_exact_alias_finds_existing_process_before_suggesting_a_launch(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        learn.remember(key, "Schreiben")
        def lookup(titles):
            self.assertFalse(titles)
            return [dict(app="Other",window="100.1"),dict(app="a.exe",window="101.2")]
        hit = learn.window_hint({"windows":[]}, "Schreiben", lookup)
        self.assertEqual(hit, dict(windows=[dict(app="a.exe",window="101.2")], matched_by="local_app_index"))
        hints = learn.window_hint({"windows":[]}, "Schreiben", lambda **k:[])
        self.assertEqual(hints["installed_matches"][0]["id"],key)
        self.assertNotIn("A.exe",json.dumps(hints))
        for value in ({"windows":[dict(app="Visible")]}, {"windows":[],"error":"locked"}):
            self.assertIs(learn.window_hint(value,"Schreiben",lookup),value)
        self.launch.assert_not_called()

    def test_no_launch_without_apply_and_fresh_binding(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        self.assertFalse(learn.open_app(key)["launched"])
        self.valid.assert_not_called()
        self.valid.return_value = False
        with self.assertRaisesRegex(ValueError, "Registration"):
            learn.open_app(key, True)
        self.valid.assert_called_once_with("windows_exe", "A.exe", "Table Éditor")
        self.launch.assert_not_called()
        self.valid.return_value = True
        self.reserve.side_effect = RuntimeError("busy")
        with self.assertRaisesRegex(RuntimeError, "busy"):
            learn.open_app(key, True)
        self.launch.assert_not_called()
        self.reserve.side_effect = None
        result = learn.open_app(key, True)
        self.launch.assert_called_once_with("windows_exe", "A.exe")
        self.assertTrue(result["launched"])
        self.assertFalse(result["verified"])
        self.assertEqual(learn._index()[0]["items"][key]["uses"], 1)

    def test_search_does_not_expose_internal_metadata_or_launchers(self):
        learn.scan()
        result = skytools.invoke("skydive_apps", {"query": "table"})
        self.assertFalse(result["unique"])
        self.assertTrue(all(set(m) == {"name", "id", "score", "launchable"} for m in result["matches"]))
        key = result["matches"][0]["id"]
        self.assertNotIn(".exe", json.dumps(result))
        self.assertFalse(skytools.invoke("skydive_apps", {"id": key})["launched"])
        for bad in [{}, {"query": "x", "apply": True}, {"query": ""}, {"query": "a", "id": key},
                    {"id": "A.exe", "apply": True}, {"id": key, "apply": "true"}, {"scan": True}]:
            with self.assertRaises(ValueError):
                skytools.invoke("skydive_apps", bad)
        archived = learn.find("Archived")["matches"][0]
        self.assertFalse(learn.open_app(archived["id"], True)["launchable"])
        self.launch.assert_not_called()
        self.assertTrue(skytools.invoke("skydive_apps", {"id": key, "apply": True})["launched"])

    def test_no_secret_env_shell_or_cli_arguments(self):
        with patch.dict(os.environ, {"MY_API_KEY": "test", "FREEFALL_OWNER_TOKEN": "fixture"}), \
                patch.object(learn.subprocess, "Popen") as process:
            start_process("linux_desktop", "/apps/Test File.desktop")
            args, kw = process.call_args
            self.assertFalse(kw["shell"])
            self.assertEqual(args[0], ["/usr/bin/gio", "launch", "/apps/Test File.desktop"])
            self.assertNotIn("MY_API_KEY", kw["env"])
            self.assertNotIn("FREEFALL_OWNER_TOKEN", kw["env"])
            self.assertEqual(kw["env"]["PATH"], "/usr/local/bin:/usr/bin")

    def test_wait_window_reduces_the_round_trip_without_exposing_other_windows(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        rows = [dict(app=name,title="Private",window=f"100.{i}",bounds=[0,0,320,240])
                for i,name in enumerate(("A.exe","B.exe","A.exe"),1)]
        local = Mock()
        local.windows.side_effect = [[],rows]
        local.invoke.side_effect = [{"windows":[]},{"windows":rows}]
        args = dict(id=key,apply=True,wait_window_ms=500)
        with patch("skyuse_windows.time") as timer:
            timer.monotonic.side_effect = [0, .05, .06]
            result = skytools.invoke("skydive_apps",args,local=local)
        self.assertEqual(result["window_wait_ms"],60)
        timer.sleep.assert_called_once_with(.010)
        self.assertEqual(args,dict(id=key,apply=True,wait_window_ms=500))
        self.assertTrue(result["launched"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["window_state"],"multiple")
        self.assertEqual([w["window"] for w in result["windows"]],["100.1","100.3"])
        self.assertNotIn("Private",json.dumps(result))
        self.assertNotIn("B.exe",json.dumps(result))
        self.launch.assert_called_once_with("windows_exe","A.exe")

    def test_window_budget_validated_before_any_launch_and_failed_lookup_keeps_receipt(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        for bad in (0,-1,5001,True,"1500"):
            with self.assertRaises(ValueError):
                skytools.invoke("skydive_apps",dict(id=key,apply=True,wait_window_ms=bad))
        for bad in (dict(id=key),dict(query="editor"),dict(id=key,apply=False)):
            with self.assertRaises(ValueError):
                skytools.invoke("skydive_apps",dict(**bad,wait_window_ms=1000))
        with self.assertRaises(ValueError):
            learn.open_app(key,False,50)
        self.launch.assert_not_called()
        local = Mock()
        local.invoke.side_effect = local.windows.side_effect = OSError("personal information")
        result = skytools.invoke("skydive_apps",dict(id=key,apply=True,wait_window_ms=100),local=local)
        self.assertEqual(result["window_state"],"lookup_failed")
        self.assertTrue(result["launched"])
        self.assertNotIn("personal information",json.dumps(result))
        self.launch.assert_called_once()

    def test_wait_window_respects_lost_session_and_manual_stop(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        request = dict(id=key,session="5"*24,apply=True,wait_window_ms=500)
        rows = [dict(app="A.exe",window="100.1",bounds=[0,0,320,240])]
        receipt = dict(launched=True,id=key,verified=False)
        local = Mock()
        stop = dict(error="stopped",stopped=True,requires_user_resume=True)
        local.client.side_effect = [receipt,stop,dict(error="no session")]
        local.windows.return_value = rows
        local.invoke.side_effect = [receipt,dict(windows=rows),stop,dict(error="no session")]
        result = skytools.invoke("skydive_apps", request, local=local)
        self.assertTrue(result["launched"] and result["requires_user_resume"])
        self.assertEqual(result["window_state"],"interrupted")
        self.assertEqual(result["windows"],[])
        self.assertEqual(skytools.invoke("skydive_apps",request,local=local)["error"],"no session")
        self.launch.assert_not_called()
        self.reserve.assert_not_called()

    def test_wait_window_timeout_cannot_retry_the_launch(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        local = Mock()
        local.windows.return_value = []
        local.invoke.return_value = dict(windows=[])
        result = skytools.invoke("skydive_apps",dict(id=key,apply=True,wait_window_ms=1),local=local)
        self.assertEqual(result["window_state"],"not_visible")
        self.assertTrue(result["launched"])
        self.assertEqual(result["windows"],[])
        self.launch.assert_called_once()

    def test_select_windows_by_id_hides_titles_and_never_opens(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        rows = [dict(app=n, title="Private", window=f"100.{i}", bounds=[0,0,320,240])
                for i,n in enumerate(("A.exe","B.exe"), 1)]
        local = Mock()
        local.windows.return_value = rows
        local.invoke.return_value = {"windows":rows}
        result = skytools.invoke("skydive_windows", {"app_id":key}, local=local)
        self.assertEqual(result["windows"],[dict(app="A.exe",window="100.1",bounds=[0,0,320,240])])
        for bad in ({"app_id":key,"titles":True},{"app_id":key,"query":"a"},{"app_id":"a.exe"}):
            with self.assertRaises(ValueError):
                skytools.invoke("skydive_windows", bad, local=local)
        self.launch.assert_not_called()

    def test_pilot_targets_exact_nickname_and_one_visible_window_only(self):
        import skyuse_pilot as pilot
        args = ["--region","8","8","90","90","--text","scroll down"]
        row = dict(window="71.44",app="A.exe",bounds=[0,0,320,240])
        desktop = Mock()
        def choose(option, value):
            return pilot.select_window(pilot.arguments([option,value,*args]),desktop)
        with self.assertRaisesRegex(pilot.Halt,"learning_not_enabled"):
            choose("--app","Schreiben")
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        learn.remember(key,"Schreiben")
        for name in ("Schrei","Schrieben","Table"):
            with self.assertRaisesRegex(pilot.Halt,"select_an_exact_learned_app"):
                choose("--app",name)
        desktop.invoke.assert_not_called()
        for value in ([],[row,row]):
            desktop.invoke.return_value = dict(windows=value,matched_by="local_app_index")
            with self.assertRaisesRegex(pilot.Halt,"select_one_app_window_by_id"):
                choose("--app","Schreiben")
        desktop.invoke.return_value = dict(windows=[row],matched_by="local_app_index")
        self.assertEqual(choose("--app","Schreiben"),row)
        self.assertEqual(choose("--app-id",key),row)
        self.assertTrue(all(c.args==("skydive_windows",) and c.kwargs=={"app_id":key}
                            for c in desktop.invoke.call_args_list))
        desktop.invoke.return_value = dict(windows=[row])
        self.assertEqual(choose("--window",row["window"]),row)
        self.launch.assert_not_called()

    def test_live_launch_routes_only_to_owner_and_does_not_retry(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        local = Mock()
        token = "5" * 24
        local.client.return_value = local.invoke.return_value = {"error":"closed"}
        request = dict(id=key,session=token,apply=True)
        self.assertEqual(skytools.invoke("skydive_apps",request,local=local)["error"],"closed")
        if skytools.PORTABLE:
            local.invoke.assert_called_once_with("skydive_apps",request)
        else:
            local.client.assert_called_once_with(token,dict(op="apps",id=key,apply=True))
        for bad in (dict(session=token,query="test"), dict(session=token,id=key),
                    dict(session=token,id=key,apply=False), dict(session=token,id="A.exe",apply=True)):
            with self.assertRaises(ValueError):
                skytools.invoke("skydive_apps",bad,local=local)
        self.launch.assert_not_called()
        self.reserve.assert_not_called()

    def test_live_launcher_rechecks_stop_after_lookup_and_accounts_once(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        task = Mock()
        req = dict(id=key,apply=True)
        check = Mock(side_effect=[None,ValueError("stopped")])
        with self.assertRaisesRegex(ValueError, "stopped"):
            learn.session_launch(req,task,check)
        self.valid.assert_called_once()
        task.progress.assert_not_called()
        self.launch.assert_not_called()
        with self.assertRaises(ValueError):
            learn.session_launch(dict(id=key),task,Mock())
        self.assertTrue(learn.session_launch(req,task,Mock())["launched"])
        self.reserve.assert_not_called()
        self.launch.assert_called_once_with("windows_exe","A.exe")
        task.progress.assert_called_once_with([dict(action="open_app",applied=True)])
        task.before_input.side_effect = ValueError("complete")
        with self.assertRaisesRegex(ValueError, "complete"):
            learn.session_launch(req,task,Mock())
        self.assertEqual(self.launch.call_count,1)

    def test_corruption_and_explicit_deletion(self):
        learn.scan()
        with self.assertRaises(ValueError):
            learn.clear()
        if os.name == "posix":
            self.assertEqual(learn.path().stat().st_mode & 0o777, 0o600)
        learn.path().write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "invalid"):
            learn.status()
        learn.clear(True)
        self.assertFalse(learn.path().exists())
        self.assertFalse(learn.status()["enabled"])

    def test_tampering_and_concurrent_writer(self):
        learn.scan()
        with learn._edit(), self.assertRaises(RuntimeError):
            learn.scan()
        file = learn.path()
        file.write_text(file.read_text("utf-8").replace("A.exe", "Other.exe"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "invalid"):
            learn.find("Other")

    def test_failed_write_keeps_previous_view(self):
        learn.scan()
        key = learn.find("tables")["matches"][0]["id"]
        with patch.object(learn, "_save", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                learn.remember(key, "Writer")
            self.assertEqual(learn.status()["aliases"], 0)
            self.assertIn("warning", learn.open_app(key, True))
        self.launch.assert_called_once()
        self.inventory.return_value = ([], ["registry_partial"])
        with self.assertRaises(RuntimeError):
            learn.scan()
        self.assertEqual(learn.status()["apps"], 3)


if __name__ == "__main__":
    unittest.main()
