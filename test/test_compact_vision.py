"""Offline contract checks for one-image, one-letter local decisions."""
import json
import math
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "scripts"), *sys.path]):
    from skydive_pipeline.compact_vision import build, decode


IMAGE = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lE"
         "QVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
OPTIONS = ("WAIT", "ACT", "BACK", "STOP", "HOLD", "NEXT", "CHECK", "DONE")


def payload(values=OPTIONS[:2]):
    question = {"name": "state", "type": "choice", "instructions": "Check the visible selection",
                "choices": [{"value": v, "description": f"Option {v}"} for v in values]}
    return {"state": {"goal": "Check selection"}, "images": [IMAGE], "questions": {"state": question}}


def token(letter, probability):
    return {"token": letter, "logprob": math.log(probability), "bytes": list(letter.encode())}


def response(scores=(.03, .96), letter="B"):
    top = [token(c, p) for c, p in zip("ABCDEFGH", scores)]
    top.sort(key=lambda t: -t["logprob"])
    chosen = next((t for t in top if t["token"] == letter), token(letter, .01))
    choice = {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": letter},
              "logprobs": {"content": [{**chosen, "top_logprobs": top}]}}
    return {"model": "local-vision", "choices": [choice]}


class CompactVisionTests(unittest.TestCase):
    def test_build_uses_one_inline_image_and_letter_codes(self):
        body = build(payload(OPTIONS))
        self.assertIs(body["logprobs"], True)
        self.assertEqual((body["top_logprobs"], body["max_tokens"]), (20, 112))
        self.assertNotIn("response_format", body)
        messages = json.dumps(body["messages"]).replace("\\n", "\n")
        self.assertEqual(messages.count(IMAGE), 1)
        self.assertTrue(set("ABCDEFGHX") <= set(re.findall(r"\b[A-HX]\b", messages)))

    def test_one_question_one_inline_image_two_to_eight_distinct_choices(self):
        request = payload()
        q = request["questions"]["state"]
        for invalid in ({"images": []}, {"images": [IMAGE, IMAGE]}, {"images": ["https://example.invalid/x"]},
                        {"questions": {}}, {"questions": {"state": q, "other": dict(q, name="other")}},
                        payload(("WAIT",)), payload(("ACT", "ACT")), payload((*OPTIONS, "MORE"))):
            with self.subTest(fields=list(invalid)), self.assertRaises(ValueError):
                build({**request, **invalid})

    def test_decoded_order_and_raw_probabilities_without_renormalizing_or_requiring_x(self):
        for values, scores, winner in [(OPTIONS[:2], (.03, .96), "B"), (OPTIONS[:2], (.085, .9), "B"),
                                       (OPTIONS, (.005,) * 7 + (.96,), "H")]:
            with self.subTest(winner=winner):
                data = decode(response(scores, winner), payload(values)["questions"])
                self.assertEqual(set(data), {"model", "answers"})
                self.assertEqual(data["model"], "local-vision")
                self.assertEqual(set(data["answers"]), {"state"})
                result = data["answers"]["state"]
                self.assertEqual(result["choice"], values[-1])
                self.assertEqual(set(result["probabilities"]), set(values))
                for value, score in zip(values, scores):
                    self.assertAlmostEqual(result["probabilities"][value], score)
                self.assertEqual(result["confidence"], result["probabilities"][values[-1]])

    def test_hidden_prefix_and_separate_eos_do_not_replace_visible_scores(self):
        data = response()
        records = data["choices"][0]["logprobs"]["content"]
        for pos, text in [(0, "<think>"), (2, "</s>")]:
            records.insert(pos, {**token(text, .99), "top_logprobs": [token(text, .99)]})
        self.assertEqual(decode(data, payload()["questions"]), decode(response(), payload()["questions"]))

    def test_uncertain_wrong_or_abstaining_answer_is_rejected(self):
        for case, data in [("winner", response((.10, .89))), ("mass", response((.034, .95))),
                           ("loser", response(letter="A")), ("abstention", response(letter="X"))]:
            with self.subTest(case=case), self.assertRaises(ValueError):
                decode(data, payload()["questions"])

    def test_low_ranked_alternative_is_required_within_top_twenty(self):
        data = response((1e-8, .999))
        top = data["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        top[1:1] = [token(str(i), 1e-6) for i in range(18)]
        result = decode(data, payload()["questions"])
        self.assertAlmostEqual(result["answers"]["state"]["probabilities"]["WAIT"], 1e-8, places=14)
        top.insert(1, token("extra", 1e-6))
        with self.assertRaises(ValueError):
            decode(data, payload()["questions"])

    def test_incomplete_or_conflicting_token_evidence_is_rejected(self):
        with self.assertRaises(ValueError):
            decode(response(), payload(("WAIT", "WAIT"))["questions"])
        for case in ("missing", "no scores", "missing letter", "duplicate", "mismatch", "empty"):
            data = response((.001, .995))
            choice = data["choices"][0]
            record = choice["logprobs"]["content"][0]
            if case == "missing":
                del choice["logprobs"]
            elif case == "no scores":
                del record["top_logprobs"]
            elif case == "missing letter":
                record["top_logprobs"].pop()
            elif case == "duplicate":
                record["top_logprobs"].append(token("A", .001))
            elif case == "mismatch":
                choice["message"]["content"] = "A"
            else:
                choice["logprobs"]["content"].clear()
            with self.subTest(case=case), self.assertRaises(ValueError):
                decode(data, payload()["questions"])

    def test_bad_logprobs_on_visible_or_alternative_tokens_are_rejected(self):
        for target in ("visible", "alternative"):
            for value in (float("nan"), float("inf"), float("-inf"), True, False):
                data = response()
                record = data["choices"][0]["logprobs"]["content"][0]
                score = record if target == "visible" else record["top_logprobs"][1]
                score["logprob"] = value
                with self.subTest(target=target, value=value), self.assertRaises(ValueError):
                    decode(data, payload()["questions"])

    def test_refused_truncated_tool_or_multi_response_is_rejected(self):
        for case in ("length", "tool_calls", "refusal", "content", "multiple"):
            data = response()
            choice = data["choices"][0]
            if case == "length":
                choice["finish_reason"] = "length"
            elif case == "multiple":
                data["choices"].append(dict(choice, index=1))
            else:
                choice["message"][case] = {"content": "B because", "tool_calls": [{"id": "test"}],
                                           "refusal": "Unavailable"}[case]
            with self.subTest(case=case), self.assertRaises(ValueError):
                decode(data, payload()["questions"])
