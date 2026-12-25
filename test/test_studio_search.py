"""Exercise Studio's in-process search against a temporary synthetic index under Xvfb."""
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import skyuse_studio as studio
from skydive_pipeline import learning


@unittest.skipUnless(sys.platform=="linux" and os.environ.get("SKYUSE_STUDIO_TEST_DISPLAY")=="1",
                     "Requires a dedicated Linux Xvfb display")
class StudioSearchTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(learning,"path",return_value=Path(tmp)/"apps.json"))
        rows = [dict(name=f"App {n:02}",kind="windows_exe",target=fr"C:\Test\App{n:02}.exe",aliases=[])
                for n in reversed(range(23))]
        self.inventory = self.enterContext(patch.object(learning.app_inventory,"inventory",return_value=(rows,[])))
        learning.scan()
        self.root = studio.tk.Tk()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc:self.errors.append(exc)
        self.runner = Mock(side_effect=AssertionError("unexpected child process"))
        self.app = studio.Studio(self.root,platform="win32",runner=self.runner,auto_status=False)
        self.app.go("learn")
        self.wait()
        self.runner.assert_not_called()

    def wait(self):
        end = time.monotonic()+3
        while self.app.job or self.app.search_after is not None or self.app.search_read is not None:
            self.root.update()
            self.assertLess(time.monotonic(),end)
            time.sleep(.002)
        self.root.update()
        self.assertFalse(self.errors,self.errors)

    def test_browse_and_clear_restore_first_page_without_selection(self):
        app = self.app
        self.assertEqual(len(app.tree.get_children()),10)
        self.assertEqual(app.page_range["text"],"1–10 von 23")
        self.assertTrue(app.tree.bbox("9"))
        self.assertFalse(app.current_app())
        self.assertFalse(app.previous.enabled)
        self.assertNotIn("score",app.tree["displaycolumns"])
        app.next_page.invoke()
        self.wait()
        self.assertEqual(app.found[0]["name"],"App 10")
        app.next_page.invoke()
        self.wait()
        self.assertEqual(app.page_range["text"],"21–23 von 23")
        self.assertFalse(app.next_page.enabled)
        app.previous.invoke()
        self.wait()
        self.assertEqual(app.catalog_offset,10)
        app.query.set("App 17")
        self.wait()
        self.assertEqual([row["name"] for row in app.found],["App 17"])
        self.assertFalse(app.current_app())
        self.assertFalse(app.open_btn.enabled)
        self.assertIn("score",app.tree["displaycolumns"])
        app.query.set("")
        self.wait()
        self.assertEqual(app.page_range["text"],"1–10 von 23")
        self.runner.assert_not_called()

    def test_typing_coalesces_and_preserves_caret_focus_and_selection(self):
        app = self.app
        field = app.search_entry
        field.focus_force()
        app.tree.selection_set("0")
        self.root.update()
        self.assertTrue(app.open_btn.enabled)
        with (patch.object(learning,"find",wraps=learning.find) as lookup,
              patch.object(self.root,"after",wraps=self.root.after) as scheduled):
            for letter in "App 16":
                field.insert("end",letter)
                self.assertFalse(app.current_app())
                self.assertFalse(app.open_btn.enabled or app.remember_btn.enabled or app.window_btn.enabled)
            field.icursor(2)
            field.selection_range(1,4)
            self.wait()
            lookup.assert_called_once_with("App 16",limit=10)
            self.assertTrue(any(60<=call.args[0]<=80 for call in scheduled.call_args_list))
        self.assertIs(field,app.search_entry)
        self.assertIs(field,self.root.focus_get())
        self.assertEqual((field.index("insert"),field.index("sel.first"),field.index("sel.last")),(2,1,4))
        self.assertEqual(app.found[0]["name"],"App 16")
        self.runner.assert_not_called()

    def test_late_result_cannot_replace_newer_query(self):
        app = self.app
        started,release = threading.Event(),threading.Event()
        original = learning.find
        def delayed(term,limit):
            if term=="App 03":
                started.set()
                release.wait(2)
            return original(term,limit)
        with patch.object(learning,"find",side_effect=delayed):
            try:
                app.query.set("App 03")
                app.find()
                self.assertTrue(started.wait(1))
                app.query.set("App 22")
                app.find()
                self.assertFalse(app.found)
            finally:
                release.set()
            self.wait()
        self.assertEqual([r["name"] for r in app.found],["App 22"])
        self.assertFalse(app.current_app())
        self.runner.assert_not_called()

    def test_stop_and_page_change_retire_pending_reads(self):
        app = self.app
        with patch.object(learning,"find",wraps=learning.find) as lookup:
            app.query.set("App 04")
            app.stop()
            self.assertIsNone(app.search_after)
            lookup.assert_not_called()
        started,release = threading.Event(),threading.Event()
        def delayed(*_,**kw):
            started.set()
            release.wait(2)
            return dict(enabled=True,matches=[{"name":"old"}])
        with patch.object(learning,"find",side_effect=delayed):
            try:
                app.find()
                self.assertTrue(started.wait(1))
                read = app.search_read
                app.go("task")
            finally:
                release.set()
            read.result(timeout=1)
            self.wait()
        self.assertEqual(app.page,"task")
        self.assertFalse(app.found)
        self.assertIsNone(app.search_after)
        self.runner.assert_not_called()

    def test_scan_and_external_index_update_refresh_the_visible_page(self):
        app = self.app
        learning.clear(confirm=True)
        app.refresh_catalog()
        self.wait()
        self.assertFalse(app.found)
        fake = SimpleNamespace(terminal=False,tty=None,stopping=False,events=queue.SimpleQueue())
        fake.events.put(("out",json.dumps(learning.scan())))
        fake.events.put(("done",0))
        self.runner.side_effect = None
        self.runner.return_value = fake
        app.ask = lambda *_:True
        app.scan()
        self.wait()
        self.runner.assert_called_once_with(["learn","scan"],interactive=False)
        self.assertEqual(len(app.found),10)
        app.turn_page(1)
        self.wait()
        self.assertEqual(app.catalog_offset,10)
        self.inventory.return_value = (self.inventory.return_value[0][:2],[])
        learning.scan()
        app.refresh_catalog()
        self.wait()
        self.assertEqual(app.catalog_offset,0)
        self.assertEqual(len(app.found),2)
        self.assertFalse(app.current_app())

    def test_refresh_after_alias_change_and_invalid_query(self):
        app = self.app
        item = app.found[0]
        app.query.set("Notebook")
        self.wait()
        self.assertFalse(app.found)
        learning.remember(item["id"],"Notebook")
        app.refresh_catalog()
        self.wait()
        self.assertEqual(app.found[0]["id"],item["id"])
        self.assertFalse(app.current_app())
        app.query.set("not/a/name")
        self.wait()
        self.assertFalse(app.found)
        self.assertNotIn("not/a/name",app.status["text"])
        self.runner.assert_not_called()


if __name__=="__main__":
    unittest.main()
