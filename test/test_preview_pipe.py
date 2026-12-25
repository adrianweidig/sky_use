"""Send a large synthetic payload through SkyUse's actual Windows session pipe."""
from pathlib import Path
import json
import secrets
import subprocess as sp
import sys
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SIZE = 1_760_000


def serve():
    sys.path.insert(0, str(SCRIPTS))
    import sky
    sky.native = lambda cmd: {} if cmd == "stats" else None
    def reply(req, *, observer):
        if observer:
            raise AssertionError("This fixture must use a controller.")
        return {"_preview_jpeg": "A"*SIZE}
    sky.request = reply
    session = sky.Session()
    session.close = lambda: None
    session.event = True
    session.serve(secrets.token_hex(12), {})


@unittest.skipUnless(sys.platform == "win32", "Windows named pipes only")
class PreviewPipe(unittest.TestCase):
    def test_cli_goal_region_uses_live_session_only(self):
        sys.path.insert(0,str(SCRIPTS))
        self.addCleanup(sys.path.remove,str(SCRIPTS))
        import sky
        token="12"*12
        plan=[dict(action="click",target="Settings")]
        cmd=["sky","run",token,"--plan",json.dumps(plan),"--goal-region","23","34","60","50"]
        with patch.object(sky,"client",return_value={}) as send,patch.object(sky,"Session") as start:
            with patch.object(sys,"argv",cmd):
                with self.assertRaises((ValueError,RuntimeError)):sky.main()
            with patch.object(sys,"argv",[cmd[0],"run","42.58",*cmd[3:],"--apply"]):
                with self.assertRaises((ValueError,RuntimeError)):sky.main()
            send.assert_not_called()
            start.assert_not_called()
            with patch.object(sys,"argv",[*cmd,"--apply"]):
                sky.main()
            send.assert_called_once_with(token,dict(op="run_feedback",plan=plan,
                                                    apply=True,goal_region=[23,34,60,50]))

    def test_only_explicit_crop_allows_extended_response(self):
        src = str(SCRIPTS)
        sys.path.insert(0, src)
        self.addCleanup(sys.path.remove, src)
        import sky
        with sp.Popen([sys._base_executable, "-I", "-B", __file__, "--fixture"],
                      creationflags=sp.CREATE_NO_WINDOW, stdout=sp.PIPE) as proc:
            try:
                token = json.loads(proc.stdout.readline())["session"]
                self.assertIn("error", sky.client(token, dict(op="observe")))
                payload = sky.client(token, dict(op="observe", region=[0,0,100,100], preview=True))
                self.assertEqual(len(payload["_preview_jpeg"]), SIZE)
                self.assertIn("error", sky.client(token, dict(op="run", apply=True)))
                payload = sky.client(token, dict(op="run_feedback", apply=True, preview_region=[0,0,100,100]))
                self.assertEqual(len(payload["_preview_jpeg"]), SIZE)
                settled = sky.client(token, dict(op="run_settled",apply=True,preview_region=[0,0,100,100],settle_ms=80))
                self.assertEqual(len(settled["_preview_jpeg"]), SIZE)
                self.assertIn("error",sky.client(token,dict(op="run_settled",apply=True,settle_ms=80)))
                self.assertEqual(sky.client(token, {"op":"stop"}), {"stopped":True})
                self.assertEqual(proc.wait(timeout=3), 0)
            finally:
                if proc.poll() is None:proc.terminate()


if __name__ == "__main__":
    if "--fixture" in sys.argv:serve()
    else:unittest.main()
