"""Local event categories, receipts and bounded in-memory transfer checks."""
from dataclasses import replace
from io import BytesIO
from pathlib import Path
import sys
import unittest
import wave

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"scripts"),str(Path(__file__).resolve().parent)]
from test_local_interop import Host
from skydive_pipeline.local_events import EVENTS, Receipts, assemble, parts
from skydive_pipeline.task_workspace import TaskQueue


def audio(channels=1):
    sink=BytesIO()
    with wave.open(sink,"wb") as w:
        w.setparams((channels,2,16000,0,"NONE",""))
        w.writeframes(bytes(640))
    return sink.getvalue()


class EventTests(unittest.TestCase):
    def test_owner_lifecycle_reports_every_kind_without_user_payload(self):
        h=Host()
        with h.control() as c:
            queue=c.tasks
            queue.add("internal","FixtureName")
            note="αβγ".encode("utf-8")
            queue.write_parts("internal","a","batch",parts("batch",note,size=3),
                              expected_bytes=len(note),revision=queue.revision)
            self.assertEqual(queue.read("internal","a"),"αβγ")
            seq=queue.attach("internal","user",h.jpeg,caption="Selected picture")
            self.assertEqual(queue.history("internal",kind="image")[0].sequence,seq)
            chunks=queue.attachment("internal",seq,"transfer",size=257)
            self.assertEqual(assemble("transfer",chunks,expected_bytes=len(h.jpeg)),h.jpeg)
            with self.assertRaisesRegex(ValueError,"attachment_unavailable"):
                queue.attachment(None,seq,"wrong")
            h.send("activate",taskID="internal")
            h.outcome="blocked"
            with self.assertRaisesRegex(ValueError,"not_allowed"):
                h.send("press",key="tab")
            h.outcome="allowed"
            c.commit(h.review("text",text="SensitiveExample"))
        log=c.events
        summary=log.summary()
        self.assertTrue(summary["closed"])
        self.assertEqual(len(EVENTS),17)
        self.assertEqual(set(summary["counts"]),EVENTS)
        self.assertEqual(log.read()[0].kind,"created")
        self.assertEqual(log.read()[-1].kind,"closed")
        self.assertEqual(log.read(after=summary["total"]-2)[0].outcome,"dispatched")
        for value in ("internal","FixtureName","SensitiveExample","αβγ","Selected picture","transfer"):
            self.assertNotIn(value,repr(log.read()))

    def test_corrupted_incomplete_and_duplicate_parts_are_atomic(self):
        q=TaskQueue()
        self.addCleanup(q.close)
        rev=q.write(None,"draft","Original",revision=q.revision)
        row=parts("test",b"abcdefghi",size=3)
        for bad in [row[::-1],row[:-1],row[:2]+(row[1],),
                    (replace(row[0],index=False),*row[1:]),
                    (replace(row[0],transfer="wrong"),*row[1:]),
                    (*row[:2],replace(row[2],data=b"q")),
                    (*row[:2],replace(row[2],data=b"\xfeqr"))]:
            with self.assertRaises(ValueError):
                q.write_parts(None,"draft","test",bad,expected_bytes=9,revision=rev)
            self.assertEqual(q.read(None,"draft"),"Original")
            self.assertEqual(q.revision,rev)
        with self.assertRaisesRegex(ValueError,"part_limit"):
            parts("test",b"a"*257,size=1)
        self.assertNotIn("abcdef",repr(row))

    def test_audio_attachment_limits_clear_and_automatic_eviction(self):
        q=TaskQueue()
        self.addCleanup(q.close)
        for bad in [b"oops",audio(2),audio()[:-1],audio()[:4],bytes(2_000_001)]:
            with self.assertRaises(ValueError):
                q.attach(None,"user",bad)
        seq=q.attach(None,"user",audio())
        self.assertEqual(q.history(None)[0].kind,"audio")
        for i in range(256):
            q.remember(None,"assistant","Entry")
        with self.assertRaisesRegex(ValueError,"unavailable"):
            q.attachment(None,seq,"one")
        seq=q.attach(None,"user",audio())
        q.clear_history(None)
        with self.assertRaisesRegex(ValueError,"unavailable"):
            q.attachment(None,seq,"two")

    def test_bounded_counters_and_unknown_outcomes(self):
        journal=Receipts()
        for i in range(320):
            journal.add("frameTelemetry",frame=i+1)
        self.assertEqual(len(journal.read()),256)
        self.assertEqual(journal.summary()["omitted"],65)
        with self.assertRaises(ValueError):
            journal.add("tool",outcome="PrivateText")
        h=Host()
        with h.control() as c:
            h.outcome="UnknownDecision"
            with self.assertRaises(ValueError):
                h.send("press",key="tab")
            self.assertEqual(c.events.read()[-2].outcome,"unavailable")
            self.assertFalse(h.actions)


if __name__=="__main__":
    unittest.main()
