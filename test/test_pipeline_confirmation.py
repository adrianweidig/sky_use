"""Exercise the confirmation path without opening a desktop or issuing input."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import safety
from skydive_pipeline.types import Action


class ConfirmationTests(unittest.TestCase):
    action = Action(action="click", target="Testziel – Datei", effect="send")

    def test_only_explicit_yes_once_and_no_labels_in_argv(self):
        guard = safety.Safety(safety.windows_confirmation)
        with patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout=b"yes")
            guard.authorize(self.action)
            args, kw = run.call_args
            self.assertNotIn(self.action.target, " ".join(args[0]))
            self.assertIn(self.action.target, kw["input"].decode())
            self.assertEqual(kw["timeout"], 30)
        guard.check(self.action)
        with self.assertRaises(safety.SafetyBlock):
            guard.check(self.action)

    def test_cancel_error_and_malformed_replies_block_immediately(self):
        for result in (OSError(), subprocess.CompletedProcess([], 0, stdout=b""),
                       subprocess.CompletedProcess([], 1, stdout=b"yes"),
                       subprocess.CompletedProcess([], 0, stdout=b"yes?")):
            guard = safety.Safety(safety.windows_confirmation)
            with self.subTest(result=result), patch.object(subprocess, "run", side_effect=[result]):
                with self.assertRaises(safety.SafetyBlock):
                    guard.authorize(self.action)
                self.assertFalse(guard.approved)

    def test_real_child_timeout_leaves_no_permission(self):
        guard = safety.Safety(safety.windows_confirmation)
        with patch.object(safety, "_PROMPT", "import time; time.sleep(10)"), \
                patch.object(safety, "_PROMPT_SECONDS", .15):
            with self.assertRaisesRegex(safety.SafetyBlock, "Zeitlimit"):
                guard.authorize(self.action)
        self.assertFalse(guard.approved)
