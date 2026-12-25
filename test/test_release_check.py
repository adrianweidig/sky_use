import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from release_check import CHECKS, REPO, WORKFLOW, validate


class ReleaseGate(unittest.TestCase):
    def setUp(self):
        self.rev = "4" * 40
        self.run = dict(head_sha=self.rev, head_branch="main", event="push", path=WORKFLOW,
                        status="completed", conclusion="success", repository=dict(full_name=REPO))
        self.jobs = [dict(head_sha=self.rev, name=name, status="completed", conclusion="success")
                     for name in CHECKS]

    def test_exact_matrix_passed(self):
        validate(self.rev, self.run, self.jobs, self.rev)

    def test_new_source_or_different_event_cannot_reuse_success(self):
        with self.assertRaises(ValueError):
            validate(self.rev, self.run, self.jobs, "a" * 40)
        for changed in [dict(head_sha="1" * 40), dict(head_branch="dev"), dict(event="pull_request"),
                        dict(path="other.yml"), dict(conclusion=None), dict(status="in_progress"),
                        dict(repository=dict(full_name="other/repo"))]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                validate(self.rev, {**self.run, **changed}, self.jobs, self.rev)

    def test_missing_duplicate_skipped_and_failed_jobs(self):
        variants = [self.jobs[1:], self.jobs[1:] + self.jobs[1:2]]
        for delta in [dict(head_sha="0" * 40), dict(status="queued"), dict(conclusion="failure"),
                      dict(conclusion="cancelled"), dict(conclusion="skipped")]:
            variants.append([{**self.jobs[0], **delta}] + self.jobs[1:])
        for rows in variants:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                validate(self.rev, self.run, rows, self.rev)
