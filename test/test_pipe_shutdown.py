"""Stop a disposable Windows session without any desktop access or input."""
from __future__ import annotations

import secrets
import sys
import threading
import unittest
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))


@unittest.skipUnless(sys.platform=="win32","Windows named pipes")
class PipeShutdown(unittest.TestCase):
    @contextmanager
    def server(self,waiting=None,*,access="control"):
        import sky
        key="Local\\SkyUse.Test."+secrets.token_hex(10)
        token=secrets.token_hex(12)
        ready=threading.Event()
        entered=threading.Event()
        errors=[]
        worker=sky.Session()
        def run():
            try:
                worker.serve(token,{})
            except Exception as exc:
                errors.append(exc)
            finally:
                worker.close()
        with ExitStack() as stack:
            def replace(obj,name,value):
                stack.enter_context(patch.object(obj,name,value))
            replace(sky,"STOP",key+".c")
            replace(sky,"OBSERVERS_STOP",key+".r")
            replace(sky,"sys",Mock())
            replace(sky,"emit",lambda data:ready.set())
            replace(sky,"native",Mock(return_value={}))
            replace(sky,"dll",Mock(sky_watch=lambda stop:stop))
            replace(sky.ownership,"reserve",lambda:None)
            def respond(req, *, observer):
                return {"ok":True, "observer":observer, "data":"a"*req.get("size",1)}
            replace(sky,"request",respond)
            if waiting:
                original=getattr(sky.K,waiting)
                def traced(*args):
                    entered.set()
                    return original(*args)
                replace(sky.K,waiting,traced)
            worker.acquire(access)
            worker.monitor=threading.Thread(target=worker.watch,daemon=True)
            server=threading.Thread(target=run,daemon=True)
            worker.monitor.start()
            server.start()
            try:
                self.assertTrue(ready.wait(3))
                yield sky,token,entered,server
            finally:
                if server.is_alive():
                    sky.stop()
                    server.join(3)
                self.assertFalse(server.is_alive())
                if errors:raise errors[0]
                self.assertFalse(sky.desktop_access()["controller_active"])

    def test_incomplete_exchange_releases_control_without_waiting_for_client(self):
        for api in ("ConnectNamedPipe","ReadFile","WriteFile","FlushFileBuffers"):
            with self.subTest(waiting=api),self.server(api) as (s,token,entered,server),ExitStack() as peers:
                if api!="ConnectNamedPipe":
                    client=peers.enter_context(open(s.pipe_name(token),"r+b",buffering=0))
                    if api!="ReadFile":
                        client.write(s.pack(dict(op="observe",preview=True,size=262144 if api=="WriteFile" else 1)))
                self.assertTrue(entered.wait(2))
                self.assertTrue(s.stop()["stop_requested"])
                server.join(2)
                self.assertFalse(server.is_alive(),f"stop blocked in {api}")
                self.assertFalse(s.desktop_access()["controller_active"])

    def test_abandoned_reply_expires_without_manual_stop(self):
        for op in ("observe","stop"):
            with self.subTest(op=op),self.server("FlushFileBuffers") as (s,token,entered,server):
                with patch.object(s,"PIPE_REPLY_SECONDS",.12),open(s.pipe_name(token),"r+b",buffering=0) as client:
                    client.write(s.pack(dict(op=op)))
                    self.assertTrue(entered.wait(2))
                    server.join(2)
                    self.assertFalse(server.is_alive())
                    self.assertFalse(s.desktop_access()["controller_active"])

    def test_observer_flag_comes_from_worker_even_if_request_disagrees(self):
        for mode in ("observe", "control"):
            with self.subTest(mode=mode), self.server(access=mode) as (s,token,_,server):
                reply=s.client(token,dict(op="observe",observer=mode!="observe"))
                self.assertIs(reply["observer"], mode=="observe")
                self.assertEqual(reply["access"], mode)
                self.assertEqual(s.client(token,dict(op="stop")),dict(stopped=True))
                server.join(2)
                self.assertFalse(server.is_alive())

    def test_completed_replies_and_scoped_stop(self):
        with self.server() as (s,token,_,server):
            for size in (1,262144,17):
                reply=s.client(token,dict(op="observe",preview=True,size=size))
                self.assertTrue(reply["ok"])
                self.assertIs(reply["observer"],False)
                self.assertEqual(len(reply["data"]),size)
            self.assertEqual(s.client(token,dict(op="stop")),dict(stopped=True))
            server.join(2)
            self.assertFalse(server.is_alive())


if __name__=="__main__":
    unittest.main()
