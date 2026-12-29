"""Control-channel loss cannot turn an uncertain input into a successful one."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline import session_end as end


class TerminationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(end._workers, clear=True))
        self.worker = Mock()
        end.remember("own",self.worker)

    def test_only_confirmed_exit_can_acknowledge_stop(self):
        self.worker.wait.return_value = end.End.CAPTURE
        for operation in ("run", "observe", "apps", "stop"):
            result = end.unavailable("own",operation,2)
            self.assertTrue(result["already_ended"])
            self.assertEqual(result["code"],"capture_ended")
            self.assertEqual("error" in result,operation!="stop")
        self.assertIn("error",end.unavailable("another","stop",2))
        self.worker.wait.side_effect = subprocess.TimeoutExpired("worker",.25)
        self.assertIn("error",end.unavailable("own","stop",109))

    def test_busy_or_unrecognized_pipe_errors_are_not_success(self):
        for number in (231,5,121):
            result = end.unavailable("own","stop",number)
            self.assertIn("error",result)
            self.assertNotIn("stopped",result)
        self.worker.wait.assert_not_called()

    def test_manual_stop_is_preserved(self):
        for message in ("Maus übernommen. Eingabe angehalten.", "Esc gedrückt."):
            self.worker.wait.return_value = end.classify(message)
            self.assertTrue(end.unavailable("own","observe",2)["requires_user_resume"])
        for message in ("Videostream beendet.", "Fenster verschoben oder skaliert. Sitzung neu starten."):
            self.assertEqual(end.classify(message),end.End.CAPTURE)

    def test_focus_needs_evidence_and_never_overrides_an_explicit_stop(self):
        generic = {"error":"Manuelle Übernahme oder Stopp."}
        self.assertEqual(end.interruption(generic.copy(),end.End.FOCUS)["code"],"input_interrupted")
        self.assertEqual(end.interruption(generic.copy(),end.End.FOCUS,manual=True),generic)
        self.assertEqual(end.interruption(generic.copy(),None),generic)
        direct = {"error":"Esc gedrückt."}
        self.assertEqual(end.interruption(direct.copy(),end.End.FOCUS),direct)
        self.worker.wait.side_effect = subprocess.TimeoutExpired("worker",2)
        result = end.unavailable("own","stop",109)
        self.assertEqual(result["code"],"release_pending")
        self.assertNotIn("stopped",result)
        self.worker.wait.assert_called_once_with(timeout=2)

    def test_worker_handles_are_bounded(self):
        for n in range(32):
            end.remember(str(n),Mock())
        self.assertEqual(len(end._workers),16)
        self.assertIn("error",end.unavailable("own","stop",2))

    def test_only_an_applied_focus_targets_our_own_worker(self):
        req = dict(op="run",apply=True,plan=[dict(action="focus",window="17.19")])
        with patch.object(end,"allow_focus") as grant:
            end.focus_request("unknown",req)
            end.focus_request("own",dict(req,apply=False))
            end.focus_request("own",dict(req,plan=[dict(action="type",text="focus")]))
            end.focus_request("own",dict(req,op="observe"))
            grant.assert_not_called()
            end.focus_request("own",req)
            grant.assert_called_once_with(self.worker,None)

    def test_venv_launcher_is_distinct_from_the_worker(self):
        from io import BytesIO
        self.worker.pid = 129
        self.worker.stdout = BytesIO(b"skyuse-owner 300\r\n")
        end.remember("own",self.worker,end.read_owner(self.worker))
        req = dict(op="run",apply=True,plan=[dict(action="focus",window="17.19")])
        with patch.object(end,"allow_focus") as grant:
            end.focus_request("own",req)
            grant.assert_called_once_with(self.worker,300)
        for invalid in (b"",b"skyuse-owner 4294967295\n",b"skyuse-owner -1\n"):
            self.worker.stdout = BytesIO(invalid)
            with self.assertRaises(RuntimeError):
                end.read_owner(self.worker)

    def test_background_hint_only_for_known_results(self):
        import skytools
        detail = {"error": {"code": 7}}
        self.assertEqual(skytools.explain(detail), {"error": {"code": 7}})
        result = skytools.explain({"window": "1.2", "foreground": False})
        self.assertEqual(result["focus_step"], {"action": "focus", "window": "1.2"})

    def test_focus_denied_does_not_suggest_replaying_a_partial_plan(self):
        import skytools
        result = skytools.explain(dict(error="Fenster nicht sicher aktivierbar. Keine Eingabe.",
                                       focus_step={"action":"focus"}, steps=[dict(action="key",applied=True)]))
        self.assertEqual(result["code"],"focus_denied")
        self.assertTrue(result["check_effect_before_retry"])
        self.assertNotIn("focus_step",result)
        self.assertEqual(len(result["steps"]),1)


if __name__=="__main__":
    unittest.main()
