"""Volatile task fixtures. These tests never touch any actual task or file."""
from pathlib import Path
from dataclasses import replace
import sys
import unittest

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from test_local_interop import Host
from skydive_pipeline.task_workspace import TaskQueue


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.q=TaskQueue()
        self.q.add("first","North")
        self.q.add("second","South")
        self.addCleanup(self.q.close)

    def test_isolated_and_shared_notes(self):
        q=self.q
        initial=q.remaining()
        rev=q.write("first","draft/check.md","One",revision=q.revision)
        rev=q.write("second","draft/check.md","Two",revision=rev)
        rev=q.write(None,"draft/check.md","Shared",revision=rev)
        q.write("first","draft/check.md","\nThrée\n",revision=rev,append=True)
        self.assertEqual(q.read("first","draft/check.md",offset=1,limit=1),"Thrée\n")
        self.assertEqual(q.search("first","THRÉE"),(("draft/check.md",2,"Thrée"),))
        self.assertEqual(q.search("second","Thrée"),())
        self.assertEqual(q.read(None,"draft/check.md"),"Shared")
        self.assertEqual(initial["words"]-q.remaining()["words"],4)
        q.patch(None,[("delete","draft/check.md",None)],revision=q.revision)
        self.assertEqual(q.files(None),())
        self.assertEqual(q.files("first"),("draft/check.md",))

    def test_atomic_edits_and_path_rules(self):
        q=self.q
        rev=q.write("first","a","A",revision=q.revision)
        with self.assertRaisesRegex(ValueError,"stale_revision"):
            q.write("first","a","Old",revision=rev-1)
        for path in ["../other","C:/not","a\\b","/f",".","a//b","a.","b:stream","http://example","a/\u202e"]:
            with self.assertRaisesRegex(ValueError,"invalid_note_path"):
                q.patch("first",[("append","a","X"),("write",path,"Bad")],revision=rev)
        for value in ["x"*16385,"y "*2049,"x\u200By","\x00","\x1b"]:
            with self.assertRaises(ValueError):
                q.write("first","a",value,revision=rev)
        self.assertEqual(q.revision,rev)
        self.assertEqual(q.read("first","a"),"A")
        with self.assertRaisesRegex(ValueError,"note_limit"):
            q.patch("first",[("write",str(n),"") for n in range(32)],revision=rev)
        self.assertEqual(q.files("first"),("a",))

    def test_queue_filters_and_terminal_task(self):
        q=self.q
        start=q.revision
        q.apply(dict(type="activate",taskID="first"))
        q.pause("first")
        self.assertIsNone(q.active)
        self.assertEqual(q.list(state="paused",query="NORTH"),({"taskID":"first","state":"paused"},))
        q.queue("first")
        q.title("first","East")
        self.assertEqual(q.title("first"),"East")
        self.assertEqual(q.list(changed_after=start),q.list(limit=1))
        q.apply(dict(type="activate",taskID="first"))
        q.apply(dict(type="finish",taskID="first"))
        for fn in (lambda:q.write("first","a","A",revision=q.revision),lambda:q.queue("first")):
            with self.assertRaisesRegex(ValueError,"inactive_task"):
                fn()

    def test_bounded_history_and_close(self):
        q=self.q
        for n in range(260):
            q.remember("first","user",f"Example {n}")
        self.assertEqual(q.history("first",ascending=True,limit=2)[0].sequence,5)
        self.assertEqual([e.sequence for e in q.history("first",after=52,before=55)],[54,53])
        self.assertEqual(q.history("first",role="assistant"),())
        self.assertNotIn("Example",repr(q.history("first")))
        q.remember("second","assistant","Available")
        q.clear_history("first")
        self.assertFalse(q.history("first"))
        self.assertEqual(q.history("second")[0].body,"Available")
        q.close()
        for f in (q.list,q.remaining,lambda:q.files("second"),lambda:q.history("first")):
            with self.assertRaisesRegex(ValueError,"workspace_unavailable"):
                f()

    def test_host_records_action_kind_without_content(self):
        host=Host()
        with host.control() as bridge:
            q=bridge.tasks
            q.add("one","Example")
            host.send("activate",taskID="one")
            bridge.commit(host.review("text",text="Private fixture"))
            self.assertEqual([e.body for e in q.history("one")],["type","active"])
            self.assertFalse(q.history("one",query="Private"))
        with self.assertRaisesRegex(ValueError,"workspace_unavailable"):
            q.history("one")

    def test_changed_task_during_approval_rejected(self):
        host=Host()
        with host.control() as bridge:
            q=bridge.tasks
            q.add("demo","Example")
            host.send("activate",taskID="demo")
            def change(_):
                q.pause("demo")
                return True
            bridge._approve=change
            with self.assertRaisesRegex(ValueError,"task_changed"):
                bridge.commit(host.review("press",key="tab"))
            self.assertEqual(host.actions,[])

    def test_scoped_snapshot_is_an_explicit_paused_copy_without_history(self):
        q=self.q
        q.write("first","notes/a.md","Original",revision=q.revision)
        q.patch("first",[("touch","notes/a.md",None),("touch","notes/b.md",None)],
                revision=q.revision)
        q.write(None,"shared.md","Shared text",revision=q.revision)
        q.apply(dict(type="activate",taskID="first"))
        q.apply(dict(type="dismiss",taskID="second"))
        q.remember("first","user","Not in checkpoint")
        snap=q.checkpoint()
        self.assertNotIn("Original",repr(snap))
        q.write("first","notes/a.md","Later",revision=q.revision)
        q.close()
        other=TaskQueue()
        self.addCleanup(other.close)
        rev=other.restore(snap,revision=0)
        self.assertGreater(rev,snap.revision)
        self.assertEqual(other.read("first","notes/a.md"),"Original")
        self.assertEqual(other.read("first","notes/b.md"),"")
        self.assertEqual(other.read(None,"shared.md"),"Shared text")
        self.assertEqual(other.history("first"),())
        self.assertEqual([x["state"] for x in other.list()],["paused","dismissed"])
        self.assertIsNone(other.active)
        with self.assertRaisesRegex(ValueError,"not_active"):
            other.require_active()
        with self.assertRaisesRegex(ValueError,"workspace_not_empty"):
            other.restore(snap,revision=rev)
        other.apply(dict(type="activate",taskID="first"))
        other.require_active()

    def test_snapshot_rejects_malformed_or_oversized_content_atomically(self):
        self.q.write("first","file","A",revision=self.q.revision)
        snap=self.q.checkpoint()
        other=TaskQueue()
        self.addCleanup(other.close)
        for damaged in (replace(snap,tasks=snap.tasks*2),replace(snap,notes=snap.notes*2),
                        replace(snap,notes=(("third","file","data"),)),
                        replace(snap,notes=(("first","../test","data"),)),
                        replace(snap,notes=((None,"large","A"*16385),)),
                        replace(snap,revision=True),replace(snap,tasks=(("a","A","active"),("b","B","active")))):
            with self.assertRaises(ValueError):
                other.restore(damaged,revision=0)
            self.assertEqual(other.list(),())
            self.assertEqual(other.revision,0)
            self.assertEqual(other.events.summary()["counts"],{"created":1})
        with self.assertRaisesRegex(ValueError,"stale_revision"):
            other.restore(snap,revision=1)
        with self.assertRaisesRegex(ValueError,"invalid_patch"):
            self.q.patch("first",[("touch","file","overwrite")],revision=self.q.revision)


if __name__=="__main__":
    unittest.main()
