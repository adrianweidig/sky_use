"""MCP discovery and request routing with in-memory workers on both platforms."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SESSION = "ab" * 12
CHOICE = dict(goal="Save", labels=["Save", "Discard"])
OPTIONS = dict(suggest=CHOICE, after_frame=8, timeout_ms=0)
ARGS = dict(session=SESSION, **OPTIONS)


def client(platform):
    spec = importlib.util.spec_from_file_location("_suggestion_client", SCRIPTS / "skytools.py")
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "platform", platform):
        spec.loader.exec_module(module)
    return module


class SuggestionClient(unittest.TestCase):
    clients = (client("win32"), client("darwin"))

    def request(self, tool, args, *, name="skyuse_observe", response=None):
        worker = Mock()
        worker.client.return_value = worker.invoke.return_value = response
        with patch.dict(sys.modules, sky=worker, skyportable=worker):
            reply = tool.reply(dict(method="tools/call", params=dict(name=name, arguments=args)))
        self.assertEqual([item["type"] for item in reply["content"]], ["text"])
        data = json.loads(reply["content"][0]["text"])
        self.assertEqual(reply["isError"], "error" in data)
        if response is None:
            self.assertTrue(reply["isError"])
            self.assertEqual(worker.mock_calls, [])
        else:
            expected = (call.invoke("skyuse_observe", ARGS) if tool.PORTABLE
                        else call.client(SESSION, dict(op="observe", **OPTIONS)))
            self.assertEqual(worker.mock_calls, [expected])
        return data

    def test_only_read_only_observe_advertises_the_optional_object(self):
        self.assertEqual([tool.PORTABLE for tool in self.clients], [False, True])
        for tool in self.clients:
            tools = tool.reply({"method": "tools/list"})["tools"]
            offered = [t for t in tools if "suggest" in t["inputSchema"].get("properties", {})]
            self.assertEqual([t["name"] for t in offered], ["skyuse_observe"])
            self.assertTrue(offered[0]["annotations"]["readOnlyHint"])
            schema = offered[0]["inputSchema"]
            self.assertEqual(schema["required"], ["session"])
            choice = schema["properties"]["suggest"]
            self.assertEqual(choice["type"], "object")
            self.assertFalse(choice["additionalProperties"])
            self.assertEqual(set(choice["required"]), {"goal", "labels"})
            labels = choice["properties"]["labels"]
            self.assertEqual((labels["minItems"], labels["maxItems"], labels["items"]["type"]), (2, 8, "string"))

    def test_single_text_only_dispatch_preserves_advice_and_abstention(self):
        for tool in self.clients:
            for index in (0, None):
                advice = dict(index=index, advisory=True, verified=False)
                response = dict(suggestion=advice, timed_out=False, access="observe", _preview_jpeg="Zg==")
                result = self.request(tool, ARGS, response=response)
                self.assertEqual(result["suggestion"], advice)
                self.assertTrue(result["read_only"])
                self.assertFalse({"error", "assessment", "focus_step", "_preview_jpeg"} & result.keys())

    def test_legacy_worker_is_distinct_from_timeout_and_explicit_error(self):
        for tool in self.clients:
            old = self.request(tool, ARGS, response=dict(timed_out=False, stream={"frames": 9}))
            self.assertIn("error", old)
            timeout = self.request(tool, ARGS, response=dict(timed_out=True, stream={"frames": 8}))
            self.assertTrue(timeout["timed_out"])
            self.assertFalse({"error", "suggestion"} & timeout.keys())
            error = self.request(tool, ARGS, response=dict(error="Test stop"))
            self.assertEqual(error["error"], "Test stop")

    def test_forbidden_combinations_never_reach_a_worker(self):
        for tool in self.clients:
            for extra in (dict(preview=True, region=[0, 0, 20, 20]), dict(marks=True), dict(assess="Wait"),
                          dict(assessments=["Wait"]), dict(facts="Ready"), dict(include_targets=True),
                          dict(match="Save"), dict(ocr=True), dict(threshold=0), dict(verify_goal=False),
                          dict(suggest=dict(CHOICE, apply=True)), dict(suggest=dict(CHOICE, labels=["Save"]))):
                with self.subTest(portable=tool.PORTABLE, extra=extra):
                    self.request(tool, dict(ARGS, **extra))

    def test_session_required_and_no_other_route_accepts_suggest(self):
        for tool in self.clients:
            self.request(tool, OPTIONS)
            args = dict(session=SESSION, suggest=CHOICE)
            self.request(tool, args, name="skyuse_inspect")
            self.request(tool, args, name="skyuse_status")
            self.request(tool, dict(args, plan=[dict(action="key", key="tab")], apply=False), name="skyuse_run")


if __name__ == "__main__":
    unittest.main()
