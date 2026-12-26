"""Use fixed labels and simulated local replies. No profile, service or desktop is needed."""
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from itertools import permutations
import json
import os
from pathlib import Path
from statistics import median
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import connection, decision_benchmark as bench, text_choice
from skydive_pipeline.config import CustomDecision, Settings


def invoke(*args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = bench.cli(list(args))
    return code, out.getvalue(), err.getvalue()


def answer(ep, goal, question, options):
    case = next(c for c in bench.CASES if c.goal == goal)
    index = options.index(case.expected or bench.NONE)
    return dict(model=ep.model, choice=options[index], choice_index=index, private="private-reply",
                probabilities=[float(i == index) for i in range(len(options))])


class DecisionBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        for path in ("socket.getaddrinfo", "urllib.request.OpenerDirector.open", "subprocess.Popen"):
            blocked = self.enterContext(patch(path, side_effect=AssertionError(path)))
            self.addCleanup(blocked.assert_not_called)
        self.ep = CustomDecision(protocol="decide", url="http://127.0.0.1:39128",
                                 model="private-fixture", token_env="PRIVATE_TOKEN", checkpoint="private-model")
        self.settings = Settings(decision=self.ep)
        self.load = self.enterContext(patch.object(Settings, "load", return_value=self.settings))
        self.discover = self.enterContext(patch.object(connection, "discover", return_value=("missing", None)))
        self.decide = self.enterContext(patch.object(text_choice, "_decide", side_effect=answer))

    def test_fixed_cases_balanced_order_and_independent_requests(self):
        clock = [n for i in range(1, 37) for n in (100_000_000 * i, 101_000_000 * i)]
        with patch.object(bench, "perf_counter_ns", side_effect=clock):
            code, out, err = invoke("--json")
        self.assertEqual((code, err), (0, ""))
        for private in ("private-", "PRIVATE_TOKEN", "39128", "127.0.0.1"):
            self.assertNotIn(private, out)
        report = json.loads(out)
        self.assertEqual(report["method"], "skyuse-decision-text-v1")
        cases, trials = report["cases"], report["trials"]
        self.assertEqual(Counter(c["kind"] for c in cases), dict(exact=4, semantic=4, absent=2, ambiguous=2))
        self.assertEqual(Counter(c["language"] for c in cases), dict(de=6, en=6))
        self.assertEqual([t["elapsed_ms"] for t in trials], list(range(1, 37)))
        self.assertEqual(report["first_inference"], dict(case=1, method="model", elapsed_ms=2))
        orders, repeated = [], []
        requests = [r for r in trials if "model_request" in r]
        self.assertEqual([r["model_request"] for r in requests], list(range(1, 21)))
        for case in cases:
            rows = [r for r in trials if r["case"] == case["case"]]
            orders.append(tuple(r["method"] for r in rows))
            calls = [r for r in rows if "model_request" in r]
            self.assertEqual(len(calls), 1 if case["kind"] == "exact" else 2)
            self.assertFalse(calls[0]["repeated_prompt"])
            if len(calls) == 2:
                self.assertTrue(calls[1]["repeated_prompt"])
                repeated.append(calls[1]["method"])
        self.assertEqual(Counter(orders), {order: 2 for order in permutations(bench.METHODS)})
        self.assertEqual(Counter(repeated), dict(model=4, hybrid=4))
        for row, call in zip(requests, self.decide.call_args_list, strict=True):
            case = cases[row["case"] - 1]
            self.assertEqual(call.args, (self.ep, case["goal"], bench.QUESTION, [*case["labels"], bench.NONE]))
        for method, hits, count in (("exact", 4, 0), ("model", 8, 12), ("hybrid", 8, 8)):
            self.assertEqual(report["summary"][method], dict(
                trials=12, correct=hits + 4, correct_actions=hits, safe_abstentions=4,
                missed_targets=8 - hits, wrong_actions=0, model_calls=count,
                median_ms=median(r["elapsed_ms"] for r in trials if r["method"] == method)))

    def test_wrong_actions_distinct_from_rejections_and_misses(self):
        def replies(ep, goal, question, options):
            result = answer(ep, goal, question, options)
            case = next(c for c in bench.CASES if c.goal == goal)
            if case.kind == "semantic":
                result.update(choice=options[0], choice_index=0, probabilities=[.55, .45, 0, 0])
            if case.kind == "ambiguous":
                result.update(choice=options[0], choice_index=0, probabilities=[1, 0, 0, 0])
            return result
        self.decide.side_effect = replies
        self.settings.min_confidence = .5
        self.settings.min_margin = .2
        report = bench.benchmark()
        for method in ("model", "hybrid"):
            row = report["summary"][method]
            self.assertEqual((row["correct_actions"], row["safe_abstentions"], row["missed_targets"],
                              row["wrong_actions"]), (4, 2, 4, 2))
        self.assertEqual(sum(r.get("threshold_passed") is False for r in report["trials"]), 8)
        duplicate = bench.Case("ambiguous", "en", "Tile", ("Tile", " tile ", "Blue"), None)
        self.assertIsNone(bench._exact(duplicate))

    def test_disabled_remote_cloud_or_incomplete_cannot_send(self):
        endpoints = [
            None, self.ep.model_copy(update={"model": "fixture:cloud"}),
            CustomDecision(model="fixture", protocol="openai", url="https://example.invalid", allow_remote_images=True),
            CustomDecision(model="fixture", protocol="systemone", url="http://localhost:1234"),
        ]
        for caps in (("choice",), ("text",)):
            endpoints.append(connection.PublishedDecision(**self.ep.model_dump(), capabilities=caps, auth_ref="none"))
        for endpoint in endpoints:
            with self.subTest(endpoint=type(endpoint).__name__):
                self.settings.decision = endpoint
                self.discover.return_value = ("ready", endpoint)
                self.assertEqual(invoke("--json")[0], 1)
        self.settings.decision = self.ep
        self.settings.decision_mode = "events"
        self.assertEqual(invoke()[0], 1)
        self.decide.assert_not_called()

    def test_systemone_text_and_renewed_eclipse_publication(self):
        ep = connection.PublishedDecision(model="Cloudflare/clef-flash", url="http://127.0.0.1:39128",
                                          protocol="systemone", capabilities=("choice", "text"), auth_ref="none")
        self.settings.decision = ep
        self.discover.side_effect = lambda schedule: ("ready", ep.model_copy())
        def local(endpoint, route, payload):
            self.assertIs(endpoint, ep)
            self.assertEqual(route, "/v1/systemone")
            self.assertEqual(payload["images"], [])
            return dict(model=ep.model, answers={"control": dict(choice="NONE", confidence=1,
                        probabilities=dict(A=0, B=0, C=0, NONE=1))})
        with patch.object(text_choice, "post", side_effect=local) as post:
            code, out, err = invoke()
        self.assertEqual((code, err, post.call_count), (0, "", 20))
        self.assertIn("Cloudflare/clef-flash", out)
        self.assertIn("First model request", out)
        self.assertIn("Cache", out)
        self.decide.assert_not_called()

    def test_changed_manual_binding_before_or_during_request_aborts(self):
        changed = Settings(decision=self.ep.model_copy(update={"url": "http://127.0.0.1:39129"}))
        for expected in (0, 1):
            self.decide.reset_mock()
            self.load.side_effect = [self.settings] * (1 + expected) + [changed]
            with self.assertRaises(connection.BindingChanged):
                bench.benchmark()
            self.assertEqual(self.decide.call_count, expected)

    def test_expired_eclipse_binding_after_first_reply_aborts(self):
        ep = connection.PublishedDecision(**self.ep.model_dump(), capabilities=("choice", "text"), auth_ref="none")
        self.settings.decision = ep
        self.discover.side_effect = lambda schedule: ("expired", None) if self.decide.called else ("ready", ep)
        with self.assertRaises(connection.BindingChanged):
            bench.benchmark()
        self.decide.assert_called_once()

    def test_invalid_or_failed_reply_aborts_without_leak_or_retry(self):
        for failure in (RuntimeError("private-error"), lambda *args: {"model": "private-other"}):
            self.decide.reset_mock()
            self.decide.side_effect = failure
            code, out, err = invoke("--json")
            self.assertEqual((code, err), (1, ""))
            self.assertEqual(set(json.loads(out)), {"error"})
            self.assertNotIn("private", out)
            self.decide.assert_called_once()


if __name__ == "__main__":
    unittest.main()
