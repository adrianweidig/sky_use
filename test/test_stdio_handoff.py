"""A disposable stdio process, with no plugin installation, display or network."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import skytools
import skyuse_stdio as bridge

WORKER = """
import json, os, sys
assert sys.argv[1:] == ["--managed-stdio-child"]
for line in sys.stdin.buffer:
    msg=json.loads(line)
    action=msg['method']
    with open('counts.txt','a',encoding='ascii') as count:
        count.write(action+'\\n')
    if action=='eof':
        break
    ident=msg['id'] if action!='wrong-id' else 'someone-else'
    print(json.dumps(dict(jsonrpc="2.0",id=ident,result=[BUILD,os.getpid()])),flush=True)
"""


class Handoff(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.entry=self.home/"scripts/skytools.py"
        self.entry.parent.mkdir()
        self.install(1)
        self.connection=bridge.Connection(self.home)
        self.addCleanup(self.connection.close)
        self.active=self.enterContext(patch.object(bridge.session_access,"event_exists",return_value=False))

    def install(self,n):
        self.entry.write_text(f"BUILD={n}\n"+WORKER,encoding="utf8")
        digest=hashlib.sha256(self.entry.read_bytes()).hexdigest().upper()
        tmp=self.home/"next"
        tmp.write_text(json.dumps({str(self.entry):digest}),encoding="utf8")
        tmp.replace(self.home/"managed-install.json")

    def exchange(self,method,identifier=1):
        wire=json.dumps(dict(id=identifier,method=method,jsonrpc="2.0")).encode()+b"\n"
        data=self.connection.forward(wire,identifier)
        if data is not None:return json.loads(data)

    def test_idle_receipt_change_hands_off_once_then_replaces_the_leaf(self):
        with patch.object(subprocess,"Popen",side_effect=AssertionError):
            self.assertIsNone(self.exchange("tools/list"))
        self.install(2)
        two=self.exchange("tools/call")["result"]
        child=self.connection.process
        # A Windows venv can launch a redirector with a different process ID.
        self.assertEqual(two[0],2)
        self.assertGreater(two[1],0)
        self.assertEqual(self.exchange("ping","request-2")["result"],two)
        self.assertIs(self.connection.process,child)
        self.install(3)
        three=self.exchange("tools/list")["result"]
        self.assertIsNot(self.connection.process,child)
        self.assertEqual(child.poll(),0)
        self.assertEqual(three[0],3)
        self.assertGreater(three[1],0)
        self.assertEqual((self.home/"counts.txt").read_text().splitlines(),["tools/call","ping","tools/list"])

    def test_lost_or_misaddressed_reply_is_not_replayed(self):
        self.install(2)
        for action in ("eof","wrong-id"):
            result=self.exchange(action)
            self.assertTrue(result["error"]["data"]["check_effect_before_retry"])
            self.assertIsNone(self.connection.process)
        self.assertEqual((self.home/"counts.txt").read_text().splitlines(),["eof","wrong-id"])

    def test_locked_or_uncommitted_entry_cannot_receive_an_input(self):
        self.install(2)
        self.active.return_value=True
        with patch.object(subprocess,"Popen",side_effect=AssertionError):
            self.assertFalse(self.exchange("tools/call")["error"]["data"]["check_effect_before_retry"])
            self.active.return_value=False
            self.entry.write_text("# interrupted installer",encoding="ascii")
            self.assertFalse(self.exchange("tools/call")["error"]["data"]["check_effect_before_retry"])
        self.assertFalse((self.home/"counts.txt").exists())
        self.install(3)
        self.assertEqual(self.exchange("ping")["result"][0],3)

    def test_child_cannot_create_a_chain_of_servers(self):
        with patch.object(sys,"platform","win32"),patch.object(sys,"argv",["test",bridge.CHILD]):
            self.assertIsNone(bridge.connect(self.home))
            with patch("skyuse_indicator.watch",side_effect=AssertionError), patch.object(skytools,"serve_stdio") as run:
                skytools.main()
            run.assert_called_once_with()

    def test_idle_maintenance_preserves_the_connection_and_never_replays_a_call(self):
        self.install(2)
        self.assertEqual(self.exchange("tools/call")["result"][0],2)
        child=self.connection.process
        self.connection.retire_outdated()
        self.assertIsNone(child.poll())
        self.install(3)
        # A request already holds this lock from the first write through the
        # last byte of the reply. The periodic check must never wait for it.
        with self.connection._io:
            self.connection.retire_outdated()
        for marker in (bridge.session_access.UPDATE_EVENT,bridge.session_access.CONTROL_EVENT,
                       bridge.session_access.OBSERVERS_EVENT,bridge.session_access.VOICE_EVENT):
            self.active.side_effect=lambda name: name==marker
            self.connection.retire_outdated()
            self.assertIsNone(child.poll())
        self.active.side_effect=None
        self.entry.write_text("# interrupted installer",encoding="ascii")
        self.connection.retire_outdated()
        self.assertIsNone(child.poll())
        self.install(4)
        with patch.object(subprocess,"Popen",side_effect=AssertionError):
            self.connection.retire_outdated()
        self.assertEqual(child.poll(),0)
        self.assertIsNone(self.connection.process)
        self.assertEqual(self.exchange("tools/list")["result"][0],4)
        self.assertEqual((self.home/"counts.txt").read_text().splitlines(),["tools/call","tools/list"])

    def test_host_forwards_the_already_buffered_next_request_once(self):
        self.install(2)
        data=[{"method":"notifications/initialized"},{"id":7,"method":"ping"},{"id":8,"method":"tools/list"}]
        source=io.BytesIO(b"\n".join(json.dumps(m).encode() for m in data))
        sink=io.BytesIO()
        with patch.object(sys,"stdin",SimpleNamespace(buffer=source)), \
                patch.object(sys,"stdout",SimpleNamespace(buffer=sink)), \
                patch.object(skytools,"reply",side_effect=AssertionError):
            skytools._serve_messages(self.connection)
        result=[json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([msg["id"] for msg in result],[7,8])
        self.assertEqual([msg["result"][0] for msg in result],[2,2])
        self.assertEqual((self.home/"counts.txt").read_text().splitlines(),["ping","tools/list"])


if __name__=="__main__":
    unittest.main()
