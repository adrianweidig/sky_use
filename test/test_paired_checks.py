"""Reproduce the two archived panel runs without a desktop or either client."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

PAPER = Path(__file__).resolve().parents[1] / "paper"
with patch.object(sys, "path", [str(PAPER), *sys.path]):
    import paired_checks as checks


class PanelChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run44 = checks.archived("data/desktop-4.4.json")

    def test_separate_cli_reports_match_published_measurements(self):
        out, status = StringIO(), StringIO()
        script = str(PAPER / "paired_checks.py")
        # A newer release archive has neither .git nor the original runtime.
        read = Path.read_text

        def archive_only(path, *args, **kwargs):
            if path.name in {Path(name).name for name in checks.SOURCES}:
                raise FileNotFoundError
            return read(path, *args, **kwargs)

        with (patch.object(sys, "argv", [script]), redirect_stdout(out), redirect_stderr(status),
              patch.object(Path, "exists", return_value=False), patch.object(Path, "read_text", archive_only),
              patch.object(checks.subprocess, "run") as git):
            runpy.run_path(script, run_name="__main__")
        git.assert_not_called()
        self.assertIn("dataset SHA-256 verified", status.getvalue())
        self.assertIn("5 recorded source hashes match", status.getvalue())
        self.assertIn("Original sources not verified", status.getvalue())
        reports = json.loads(out.getvalue())
        self.assertEqual(set(reports), {"3.2.0", "4.4.0"})
        old, new = reports["3.2.0"], reports["4.4.0"]
        self.assertEqual(old["pooled"]["sk_median_ms"], 127.7565)
        self.assertEqual(old["pooled"]["cu_median_ms"], 271.522)
        self.assertIsInstance(old["setup_ms"]["cu"], dict)
        self.assertEqual(new, json.loads((PAPER / "summary.json").read_text("utf-8"))["desktop44"])
        self.assertEqual(new["setup_ms"], {"cu": None, "sk": {
            "lookup": 176.801, "activate_session": 1825.742, "inspect": 50.848}})
        self.assertEqual(new["panel_receipts"], 32)
        for key in ("cu_first", "sk_first"):
            self.assertEqual((new[key]["pairs"], new[key]["skyuse_faster"]), (7, 7))
        self.assertEqual(new["cu_first"]["sk_median_ms"], 136.313)
        self.assertEqual(new["sk_first"]["sk_median_ms"], 156.509)
        clicks = new["pooled"]
        self.assertEqual((clicks["pairs"], clicks["skyuse_faster"]), (14, 14))
        self.assertEqual((clicks["sk_median_ms"], clicks["cu_median_ms"]), (152.9875, 288.6385))
        self.assertEqual(round(clicks["ratio_of_medians_cu_over_sk"], 4), 1.8867)
        self.assertEqual(round(clicks["reduction_of_medians_pct"], 4), 46.9968)
        self.assertEqual(clicks["median_paired_saving_ms"], 134.4835)
        self.assertEqual(clicks["median_paired_reduction_pct"], 48.28049)
        self.assertEqual(new["read_after_click"]["skyuse_faster"], 13)
        self.assertEqual(new["text_cycle"]["pairs"], 2)
        self.assertEqual(new["text_cycle"]["sk_median_ms"], 132.6525)

    def test_jointly_relabelled_tasks_are_not_new_pairs(self):
        data = deepcopy(self.run44)
        for i in (0, 8):
            data["receipts"][i]["event"] = "Other"
        for tool in ("cu", "sk"):
            data[tool]["rows"][0]["event"] = "Other"
        with self.assertRaises(ValueError):
            checks.measurements(data)

    def test_rejects_reordering_missing_or_extra_receipts_and_unconfirmed_actions(self):
        for mutate in (
            lambda d: d["order"].reverse(),
            lambda d: d["receipts"].pop(),
            lambda d: d["receipts"].append({"event": "Text B", "ms": 99999999}),
            lambda d: d["receipts"][1].update(ms=d["receipts"][0]["ms"]),
            lambda d: d["receipts"][15].update(event="Text B"),
            lambda d: d["sk"]["rows"].pop(),
            lambda d: d["cu"]["rows"].append(d["cu"]["rows"][-1]),
            lambda d: d["sk"]["rows"][0].update(block=True),
            lambda d: d["cu"]["rows"][2].update(position=2),
            lambda d: d["sk"]["rows"][6].update(kind="type"),
            lambda d: d["cu"]["rows"][7].update(kind="click"),
            lambda d: d["sk"]["rows"][9].update(event="Nord"),
            lambda d: d["cu"]["rows"][12].update(readback=False),
            lambda d: d["sk"]["rows"][15].update(accepted=1),
        ):
            data = deepcopy(self.run44)
            mutate(data)
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                checks.measurements(data)

    def test_every_component_requires_a_finite_positive_time(self):
        for key in ("action_ms", "state_ms"):
            for value in (0, -1, True, "2", None, float("nan"), float("inf")):
                data = deepcopy(self.run44)
                data["sk"]["rows"][7 if key == "action_ms" else 0][key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    checks.measurements(data)

    def test_rejects_generation_or_setup_changes(self):
        with self.assertRaises(ValueError):
            checks.report(self.run44, "3.2.0")
        for mutate in (
            lambda d: d["platform"].update(arch="x64"),
            lambda d: d["cu"].update(version="unknown"),
            lambda d: d["cu"].pop("setup_ms"),
            lambda d: d["cu"].update(setup_ms={"inspect": 12}),
            lambda d: d["sk"]["setup_ms"].pop("lookup"),
            lambda d: d["sk"]["setup_ms"].update(inspect=0),
        ):
            data = deepcopy(self.run44)
            mutate(data)
            with self.subTest(line=mutate.__code__.co_firstlineno), self.assertRaises(ValueError):
                checks.report(data, "4.4.0")

    def test_input_and_five_measured_sources_are_bound(self):
        with patch.object(Path, "read_text", side_effect=["{}", "invalid digest"]):
            with self.assertRaisesRegex(ValueError, "Archive checksum mismatch"):
                checks.archived("data/desktop-4.4.json")
        # Rewriting the manifest alongside different input must not bless it.
        name = "data/desktop-4.4.json"
        line = sha256(b"{}").hexdigest() + "  " + name
        with patch.object(Path, "read_text", side_effect=["{}", line]):
            with self.assertRaisesRegex(ValueError, "Archive checksum mismatch"):
                checks.archived(name)
        sources = self.run44["sources"]
        self.assertEqual(len(sources), 5)
        for name in sources:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "source checksum mismatch"):
                checks.check_sources({**sources, name: "0" * 64})
        with patch.object(Path, "read_text") as read:
            with self.assertRaises(ValueError):
                checks.check_sources({**sources, "../untrusted.py": "0" * 64})
            read.assert_not_called()

    def test_pinned_git_commit_takes_precedence_over_the_current_worktree(self):
        blobs = {name: name.encode() for name in checks.SOURCES}
        hashes = {name: sha256(data).hexdigest() for name, data in blobs.items()}
        commit = "e7f4bb19aa067e451f44dffd2cf17d71b023403b"

        def git(command, **options):
            self.assertEqual(command[:3], ["git", "--git-dir=.git", "cat-file"])
            self.assertEqual(options["env"]["GIT_NO_LAZY_FETCH"], "1")
            self.assertEqual(options["env"]["GIT_ALLOW_PROTOCOL"], "")
            self.assertEqual(options["env"]["GIT_NO_REPLACE_OBJECTS"], "1")
            if command[-2] == "-t":
                self.assertEqual(command[-1], commit)
                return checks.subprocess.CompletedProcess(command, 0, stdout=b"commit\n")
            self.assertEqual(command[-2], "blob")
            rev, path = command[-1].split(":")
            self.assertEqual(rev, commit)
            return checks.subprocess.CompletedProcess(command, 0, stdout=blobs.pop(path))

        with (patch.object(Path, "exists", return_value=True), patch.object(checks, "SOURCES", hashes),
              patch.object(checks.subprocess, "run", side_effect=git), patch.object(Path, "read_text") as read):
            self.assertIn("Verified 5/5", checks.source_status(require_commit=True))
            self.assertFalse(blobs)
            read.assert_not_called()

    def test_partial_history_cannot_hide_a_mismatched_blob(self):
        with (patch.object(Path, "exists", return_value=True),
              patch.object(checks, "_git_object", side_effect=[b"commit\n", None, b"wrong"]),
              self.assertRaisesRegex(ValueError, "Original Git source checksum mismatch")):
            checks.source_status()

    def test_shallow_history_distinguishes_matching_files_from_commit_verification(self):
        hashes = {name: sha256(name.encode()).hexdigest() for name in checks.SOURCES}
        with (patch.object(Path, "exists", return_value=True),
              patch.object(checks.subprocess, "run", side_effect=FileNotFoundError),
              patch.object(checks, "SOURCES", hashes),
              patch.object(Path, "read_text", side_effect=list(hashes)) as read):
            status = checks.source_status()
            self.assertIn("unavailable locally", status)
            self.assertIn("All 5 working-tree files match", status)
            with self.assertRaisesRegex(ValueError, "unavailable locally"):
                checks.source_status(require_commit=True)
            self.assertEqual(read.call_count, 5)


if __name__ == "__main__":
    unittest.main()
