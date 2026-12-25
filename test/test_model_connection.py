"""Offline contract tests for optional vision providers.

Exercise urllib request generation, redirect handling and responses with a
scripted HTTP boundary. Even a regression in the adapter must not reach DNS.
"""
from email.message import Message
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.response import addinfourl
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import transport
from skydive_pipeline.config import CustomDecision, Settings

LOCAL = "http://127.0.0.1:39128"
REMOTE = "https://provider.invalid"
TOKEN_NAME = "SKYUSE_TEST_TOKEN"
FAKE_TOKEN = "synthetic-token-for-offline-tests"
MODEL = "example/custom-vision"
IMAGE = transport.image_url(b"synthetic-image")
VALID = {"choice": "ACT", "confidence": .92, "probabilities": {"ACT": .92, "WAIT": .08}}
PAYLOAD = {
    "state": {"goal": "Öffne die Übersicht", "next_action": "Auswahl prüfen"},
    "images": [IMAGE],
    "questions": {
        "state": {
            "name": "state", "type": "choice", "instructions": "Check the visible selection",
            "choices": [{"value": "ACT", "description": "Selection visible"},
                        {"value": "WAIT", "description": "Wait for the selection"}],
        }
    },
}
REQUEST_ERRORS = (ValueError, RuntimeError, PermissionError)


def endpoint(**options):
    config = dict(url=LOCAL, model=MODEL, protocol="openai", timeout_s=5.)
    return CustomDecision(**{**config, **options})


def remote():
    return endpoint(url=REMOTE, token_env=TOKEN_NAME, allow_remote_images=True)


def chat(answer=VALID):
    content = json.dumps({"answers": {"state": answer}})
    return {"model": MODEL, "choices": [{"message": {"content": content}}]}


class ModelConnection(unittest.TestCase):
    def test_model_defaults_overrides_and_cloud_limits(self):
        from skydive_pipeline.inference import live_schedule
        expected=dict(parallel=16,stagger_ms=35,latency_target_ms=670)
        settings=Settings(decision=endpoint(live=expected))
        self.assertEqual(live_schedule(settings),expected)
        self.assertEqual(live_schedule(settings,expiry=450),dict(expected,latency_target_ms=450))
        self.assertEqual(live_schedule(settings,parallel=8),
                         dict(parallel=8,stagger_ms=0,latency_target_ms=None))
        self.assertEqual(live_schedule(Settings(decision=remote(),live=expected))["parallel"],1)
        for item in ({"parallel":True},{"parallel":17},{"parallel":0},{"latency_target_ms":1},{"stagger_ms":-1}):
            with self.assertRaises(ValueError):endpoint(live=item)
        with self.assertRaises(ValueError):endpoint(url=REMOTE,allow_remote_images=True,live=expected)
        with self.assertRaises(ValueError):live_schedule(settings,latency_target_ms=900,expiry=550)

    def test_parallel_cli_check_never_contacts_an_external_service(self):
        import setup_model
        with patch.object(setup_model.Settings,"load",return_value=Settings(decision=remote())), \
                patch.object(setup_model,"verify") as verify, patch.object(setup_model,"post") as post:
            with self.assertRaisesRegex(RuntimeError,"lokale Dienste"):setup_model.check(8)
            verify.assert_not_called()
            post.assert_not_called()

    def test_local_cli_settings_round_trip(self):
        import setup_model
        from skydive_pipeline.inference import live_schedule
        flags=["setup_model.py","model","--protocol","openai","--url",LOCAL,"--name",MODEL,
               "--parallel","8","--stagger-ms","90","--latency-target-ms","750"]
        with tempfile.TemporaryDirectory() as temp,patch.dict(os.environ,SKYUSE_MODEL_CONFIG=str(Path(temp)/"model.json")), \
                patch.object(sys,"argv",flags),patch("builtins.print"):
            setup_model.main()
            cfg=Settings.load()
            self.assertNotIn("manage_live_model",cfg.model_dump())
            self.assertEqual(live_schedule(cfg),dict(parallel=8,stagger_ms=90,latency_target_ms=750))
            self.assertEqual(cfg.decision.model,MODEL)

    def setUp(self):
        # urllib initializes SSL even for an HTTP fixture. Windows needs SystemRoot.
        env = {k: os.environ[k] for k in ("SystemRoot", "TEMP", "TMP") if k in os.environ}
        self.enterContext(patch.dict(os.environ, {**env, TOKEN_NAME: FAKE_TOKEN}, clear=True))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS lookup")))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("Unexpected socket")))
        self.requests = []
        self.reply = chat()
        self.status = 200
        self.enterContext(patch("urllib.request.AbstractHTTPHandler.do_open",
                                autospec=True, side_effect=self.respond))

    def respond(self, handler, connection, request, **kwargs):
        self.requests.append(request)
        headers = Message()
        headers["Content-Type"] = "application/json"
        if self.status in (301, 302, 307, 308):
            headers["Location"] = "https://other.invalid/new-destination"
        if urlsplit(request.full_url).path.endswith("/openapi.json"):
            body = {"components": {"schemas": {"QuestionSpec": {"properties": {"choices": {}}}}}}
        else:
            body = self.reply
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        response = addinfourl(io.BytesIO(raw), headers, request.full_url, self.status)
        response.msg = "Fixture"
        return response

    def send(self, provider):
        return transport.post(provider, "/v1/systemone", PAYLOAD)

    def test_selected_configuration_is_loaded_without_managing_a_service(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "provider.json"
            path.write_text(json.dumps({"url": LOCAL + "/v1", "model": MODEL, "protocol": "openai",
                                        "token_env": TOKEN_NAME, "timeout_s": 5}), encoding="utf-8")
            os.environ["SKYUSE_MODEL_CONFIG"] = str(path)
            cfg = Settings.load()
        self.assertIsInstance(cfg.decision, CustomDecision)
        self.assertEqual(cfg.decision.model, MODEL)
        self.assertEqual(cfg.decision.timeout_s, 5)
        self.assertNotIn("manage_live_model",cfg.model_dump())
        self.assertNotIn(FAKE_TOKEN, cfg.model_dump_json())
        self.assertFalse(self.requests)

    def test_invalid_configuration_does_not_silently_switch_models(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.json"
            path.write_text(json.dumps({"model": MODEL, "url": REMOTE, "protocol": "openai"}),
                            encoding="utf-8")
            os.environ["SKYUSE_MODEL_CONFIG"] = str(path)
            with self.assertRaises(REQUEST_ERRORS):
                Settings.load()
        self.assertFalse(self.requests)

    def test_endpoint_boundaries(self):
        for bad in ({"url": REMOTE}, {"url": "http://provider.invalid", "allow_remote_images": True},
                    {"url": "http://127.0.0.1.example.invalid:9999"},
                    {"url": "http://user:pass@127.0.0.1:39128"},
                    {"url": "https://127.0.0.1@provider.invalid", "allow_remote_images": True},
                    {"url": LOCAL + "/v1?token=redacted"}, {"url": LOCAL + "#fragment"},
                    {"url": "file:///provider"}, {"protocol": "other"},
                    {"timeout_s": 0}, {"model": ""}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                endpoint(**bad)
        self.assertFalse(self.requests)

    def test_only_environment_variable_names_are_allowed_for_credentials(self):
        for bad in ({"token": FAKE_TOKEN}, {"api_key": FAKE_TOKEN}, {"token_env": "key with spaces"},
                    {"token_env": "Authorization: Bearer " + FAKE_TOKEN}):
            with self.subTest(field=next(iter(bad))), self.assertRaises(ValueError):
                endpoint(**bad)
        self.assertFalse(self.requests)

    def test_compact_cli_is_local_only_and_off_by_default(self):
        import setup_model
        flags = ["setup_model.py", "model", "--protocol", "openai", "--url", LOCAL, "--name", MODEL]
        with tempfile.TemporaryDirectory() as temp, patch("builtins.print"):
            path = Path(temp) / "model.json"
            with patch.dict(os.environ, SKYUSE_MODEL_CONFIG=str(path)):
                for enabled in (True, False):
                    with patch.object(sys, "argv", flags + (["--compact-vision"] if enabled else [])):
                        setup_model.main()
                    self.assertIs(Settings.load().decision.compact_vision, enabled)
                    self.assertEqual("compact_vision" in json.loads(path.read_bytes()), enabled)
        for invalid in (dict(url=REMOTE, token_env=TOKEN_NAME, allow_remote_images=True),
                        dict(url="http://localhost:9000"), dict(url="http://127.0.0.1"),
                        dict(protocol="systemone"), dict(compact_vision="yes")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                endpoint(**{"compact_vision": True, **invalid})
        self.assertTrue(endpoint(url="http://[::1]:8000/v1", compact_vision=True).compact_vision)
        self.assertFalse(self.requests)

    def test_compact_advice_cannot_complete_a_goal_or_change_an_action_check(self):
        from skydive_pipeline.task import Task, model_status
        if __package__:
            from .test_compact_vision import response
        else:
            from test_compact_vision import response
        settings = Settings(decision=endpoint(compact_vision=True))
        task = Task("Complete the form", settings, success_label="Saved")
        self.reply = {**response((.01, .96, .01, .01, .01)), "model": MODEL}
        advice = task.assess(b"image", "Check the banner")
        self.assertEqual(advice["state"], "DONE")
        self.assertTrue(advice["advisory_only"])
        self.assertEqual(advice["score_kind"], "token_probability")
        self.assertFalse(task.describe()["goal_reached"])
        self.assertTrue(json.loads(self.requests[0].data)["logprobs"])
        self.reply = chat({**VALID, "probabilities": {
            "ACT": .92, "WAIT": .02, "REPLAN": .02, "DONE": .02, "SAFETY_BLOCK": .02}})
        state, _ = task.decision().assess(task.goal, "Confirm choice", b"image")
        self.assertEqual(state, "ACT")
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn("logprobs", json.loads(self.requests[1].data))
        with patch("skydive_pipeline.task.verify"):
            self.assertTrue(model_status(settings)["decision"]["compact_vision"])

    def test_compact_advice_fails_once_without_retry(self):
        from skydive_pipeline.task import Task
        task = Task("Check ready", Settings(decision=endpoint(compact_vision=True)))
        # A normal JSON chat answer is invalid here even if it would otherwise be actionable.
        with self.assertRaises(ValueError):
            task.assess(b"image", "Click ready")
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(task.describe()["goal_reached"])
        self.assertEqual(task.describe()["actions"], 0)
        for other in (endpoint(), remote()):
            with self.assertRaises(ValueError):
                transport.post(other, "/v1/systemone", PAYLOAD, compact=True)
        self.assertEqual(len(self.requests), 1)

    def test_local_openai_translates_answers_and_keeps_version_prefix_once(self):
        for base in (LOCAL, LOCAL + "/v1"):
            with self.subTest(base=base):
                self.requests.clear()
                response = self.send(endpoint(url=base))
                self.assertEqual(response["answers"]["state"]["choice"], "ACT")
                self.assertEqual(response["answers"]["state"]["probabilities"], VALID["probabilities"])
                self.assertEqual(len(self.requests), 1)
                request = self.requests[0]
                self.assertEqual(request.full_url, LOCAL + "/v1/chat/completions")
                self.assertEqual(request.get_method(), "POST")
                self.assertFalse(request.has_header("Authorization"))
                body = json.loads(request.data)
                self.assertEqual(body["model"], MODEL)
                messages = json.dumps(body["messages"], ensure_ascii=False)
                self.assertIn(PAYLOAD["state"]["goal"], messages)
                self.assertIn(IMAGE, messages)
                self.assertIn("WAIT", messages)

    def test_local_systemone_preserves_choices_and_route(self):
        self.reply = {"model": MODEL, "answers": {"state": VALID}}
        response = self.send(endpoint(url=LOCAL + "/v1", protocol="systemone"))
        self.assertEqual(response["answers"]["state"], VALID)
        posted = [r for r in self.requests if r.get_method() == "POST"]
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0].full_url, LOCAL + "/v1/systemone")
        body = json.loads(posted[0].data)
        self.assertEqual(body["images"], [IMAGE])
        self.assertEqual(body["state"], PAYLOAD["state"])
        self.assertIn("state", body["questions"])

    def test_cloud_requires_region_and_never_puts_token_in_body_or_url(self):
        provider = remote()
        with self.assertRaises(REQUEST_ERRORS):
            self.send(provider)
        self.assertFalse(self.requests)
        with transport.remote_region():
            answer = self.send(provider)
        self.assertEqual(answer["answers"]["state"]["choice"], "ACT")
        with self.assertRaises(REQUEST_ERRORS):
            self.send(provider)
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request.full_url, REMOTE + "/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer " + FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, request.data.decode())
        self.assertNotIn(TOKEN_NAME, request.data.decode())

    def test_missing_configured_key_fails_before_network(self):
        provider = remote()
        os.environ.pop(TOKEN_NAME)
        with transport.remote_region(), self.assertRaises(REQUEST_ERRORS):
            self.send(provider)
        self.assertFalse(self.requests)

    def test_redirect_is_not_followed_and_region_scope_closes_on_error(self):
        self.status = 302
        self.reply = {"error": {"message": "moved"}}
        provider = remote()
        with self.assertRaises(REQUEST_ERRORS), transport.remote_region():
            self.send(provider)
        with self.assertRaises(REQUEST_ERRORS):
            self.send(provider)
        self.assertEqual([r.full_url for r in self.requests], [REMOTE + "/v1/chat/completions"])

    def test_remote_errors_do_not_echo_secret_or_image(self):
        self.status = 400
        self.reply = {"error": {"message": "Bad request " + FAKE_TOKEN + " " + IMAGE}}
        with transport.remote_region(), self.assertRaises(REQUEST_ERRORS) as caught:
            self.send(remote())
        self.assertNotIn(FAKE_TOKEN, str(caught.exception))
        self.assertNotIn(IMAGE, str(caught.exception))
        self.assertEqual(len(self.requests), 1)

    def test_reject_incomplete_nonfinite_or_inconsistent_distributions(self):
        for result in ({"choice": "ACT", "confidence": .99},
                       dict(VALID, probabilities={"ACT": 1}),
                       dict(VALID, probabilities={"ACT": .92, "OTHER": .08}),
                       dict(VALID, probabilities={"ACT": .92, "WAIT": .88}),
                       dict(VALID, probabilities={"ACT": float("nan"), "WAIT": .08}),
                       dict(VALID, probabilities={"ACT": 1.1, "WAIT": -.1}),
                       dict(VALID, choice="OTHER")):
            with self.subTest(result=result), self.assertRaises(REQUEST_ERRORS):
                self.reply = chat(result)
                self.send(endpoint())

    def test_malformed_provider_response_never_becomes_an_action(self):
        for value in (b"not-json", {}, {"model": MODEL, "choices": []},
                      {"model": MODEL, "choices": [{"message": {"content": "ACT"}}]},
                      {"model": MODEL, "choices": [{"message": {"content": '{"answers":{}}'}}]}):
            with self.subTest(value=value), self.assertRaises(REQUEST_ERRORS):
                self.reply = value
                self.send(endpoint())


if __name__ == "__main__":
    unittest.main()
