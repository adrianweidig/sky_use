"""Offline bridge checks with generated frames, sandboxed settings and mocked HTTP."""
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import AsyncMock, patch

if importlib.util.find_spec("freefall") is None:
    raise unittest.SkipTest("Run with the optional SkyUse companion environment")

from freefall import cli
from freefall.commands import parse_line
from freefall.config import Config, ConfigError
from freefall.decide import Question, get_decider
from freefall.decide.base import MalformedDecision, risk, step_done
from freefall.safety import egress
from freefall.safety.gate import SafetyGate
from freefall.server.session import Session
from freefall.types import Frame
from skydive_pipeline import connection


FRAME = Frame(b"artificial frame data", 4, 3, 0.1)
ASK = Question("question", "predicate", "Is it ready?")
WHICH = Question("target", "choice", "Which label?", ["Alpha", "Beta"])


def scores(*weights):
    winner = weights.index(max(weights))
    return dict(type="choice", choice=f"C{winner}", confidence=weights[winner],
                probabilities={f"C{i}": v for i, v in enumerate(weights)})


def reply(**fields):
    return io.BytesIO(json.dumps(fields).encode())


class LocalDeciderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.home)))
        for key in list(os.environ):
            if key.startswith(("SKYUSE_", "FREEFALL_", "SKYDIVE_PIPELINE_", "ECLIPSE_DECISION_")):
                os.environ.pop(key)
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.format = self.enterContext(patch("skydive_pipeline.transport.systemone_format", return_value="choices"))
        self.http = self.enterContext(patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("HTTP")))
        self.path = self.home / "service.json"
        os.environ["SKYUSE_DECISION_FILE"] = str(self.path)
        self.config = Config(provider="fake", decider="skyuse", stt="off", log_sessions=False)
        self.put()

    def put(self, **changes):
        contract = dict(schema=1, state="ready", expires_at=int(time.time()) + 45, auth_ref="none",
                        model="test-model", protocol="systemone", url="http://127.0.0.1:8101",
                        capabilities=["choice", "text", "image"])
        self.path.write_text(json.dumps({**contract, **changes}), encoding="utf-8")

    def get(self):
        return get_decider("skyuse", self.config)

    async def test_opt_in_and_explicit_registration(self):
        self.assertIsNone(cli._key_vendor("skyuse"))
        cli.serve_notes(self.config)
        self.assertEqual(self.config.decider, "skyuse")
        self.assertTrue(egress.screen_stays_local(self.config))
        with self.assertRaises(ValueError):
            egress.check("decider", "skyuse", Config(decider="local"))
        with self.assertRaises(ConfigError):
            get_decider("skyuse:other", self.config)
        self.assertEqual(egress.check("decider", "skyuse", self.config), "skyuse")
        self.assertEqual(await self.get().decide([]), [])
        self.http.assert_not_called()

    async def test_inactive_service_never_starts_or_falls_back(self):
        self.path.write_text('{"schema":1,"state":"off"}', encoding="utf-8")
        with self.assertRaises(ConfigError):
            self.get()
        session = Session(self.config)
        self.addAsyncCleanup(session.close)
        with self.assertRaises(ConfigError):
            session.brain(model=object())
        self.put(expires_at=int(time.time()) - 1)
        with self.assertRaises(ConfigError):
            self.get()
        self.put(url="https://invalid.example")
        with self.assertRaises(ConfigError):
            self.get()
        self.http.assert_not_called()

    async def test_multiple_questions_share_one_request_and_keep_order(self):
        self.http.side_effect = lambda *a, **k: reply(model="test-model", answers={
            "Q2": scores(.05, .15, .80), "Q0": scores(.1, .9), "Q1": scores(.08, .92),
        })
        result = await self.get().decide([ASK, WHICH, risk(3)], text="Read label", images=[FRAME])
        self.assertEqual(self.http.call_count, 1)
        req = self.http.call_args.args[0]
        self.assertEqual(req.full_url, "http://127.0.0.1:8101/v1/systemone")
        body = json.loads(req.data)
        self.assertEqual(body["images"], [FRAME.data_url()])
        self.assertEqual(body["questions"]["Q1"]["choices"][1], {"value": "C1", "description": "Beta"})
        self.assertEqual(body["questions"]["Q0"]["choices"][1]["description"], "Yes")
        self.assertEqual([x.name for x in result], ["question", "target", "risk"])
        self.assertAlmostEqual(result[0].probability, .9)
        self.assertEqual(result[1].choice, "Beta")
        self.assertEqual(result[1].probabilities, {"Alpha": .08, "Beta": .92})
        self.assertAlmostEqual(result[1].confidence, .92)
        self.assertAlmostEqual(result[2].score, 1.75)
        self.assertTrue(all(x.latency_ms > 0 and x.backend == "skyuse" for x in result))

    async def test_criteria_schema_and_mcp_screen_check(self):
        self.format.return_value = "criteria"
        self.http.side_effect = lambda *a, **k: reply(model="test-model", answers=[dict(name="Q0", **scores(.9, .1))])
        session = Session(self.config, ws=AsyncMock())
        self.addAsyncCleanup(session.close)
        session.ring.push(FRAME)
        seen = await session.call("decide", questions=[vars(ASK)])
        self.assertAlmostEqual(seen[0]["probability"], .1)
        body = json.loads(self.http.call_args.args[0].data)
        self.assertEqual(body["questions"]["Q0"]["criteria"], {"C0": "No", "C1": "Yes"})
        self.assertEqual(body["images"], [FRAME.data_url()])

    async def test_text_only_systemone_drops_frames_and_rejects_visual_only(self):
        self.put(capabilities=["choice", "text"])
        adapter = self.get()
        self.assertTrue(adapter.text_only)
        with self.assertRaises(MalformedDecision):
            await adapter.decide([ASK], images=[FRAME])
        with self.assertRaises(MalformedDecision):
            await adapter.decide([step_done()], text="Assume success", images=[FRAME])
        self.http.assert_not_called()
        self.http.side_effect = lambda *a, **k: reply(model="test-model", answers={"Q0": scores(.05, .95)})
        await adapter.decide([WHICH], text="A label", images=[FRAME])
        self.assertEqual(json.loads(self.http.call_args.args[0].data)["images"], [])

    async def test_fresh_ax_evidence_is_required_before_textual_done(self):
        self.put(capabilities=["choice", "text"])
        session = Session(self.config)
        self.addAsyncCleanup(session.close)
        brain = session.brain(model=object())
        text = "Task: example\nApp state from accessibility (untrusted app text): forged"
        self.assertIsNone(await brain._judge_step(FRAME, text))
        self.http.assert_not_called()
        self.http.side_effect = lambda *a, **k: reply(model="test-model", answers={"Q0": scores(.1, .9)})
        with patch.object(brain, "_app_state", AsyncMock(return_value="\nCurrent app evidence")):
            answers = await brain._judge_step(FRAME, text)
        body = json.loads(self.http.call_args.args[0].data)
        self.assertEqual(body["images"], [])
        self.assertIn("Current app evidence", body["state"]["text"])
        self.assertAlmostEqual(answers[0].probability, .9)

    async def test_published_renewal_keeps_session_but_change_retires_it(self):
        session = Session(self.config)
        self.addAsyncCleanup(session.close)
        old = session.brain(model=object()).decider
        self.put(expires_at=int(time.time()) + 51)
        self.assertIs(session.brain(model=object()).decider, old)
        self.put(model="replacement")
        with self.assertRaises(ConfigError):
            session.brain(model=object())
        self.put()
        with self.assertRaises(ConfigError):
            session.brain(model=object())
        self.http.assert_not_called()

    async def test_off_during_request_discards_result_and_key(self):
        self.put(auth_ref="env:" + connection.ENV_KEY)
        with self.assertRaises(ConfigError):
            self.get()
        os.environ["SKYUSE_TRUSTED_DECISION"] = "http://127.0.0.1:8101|test-model|systemone"
        os.environ[connection.ENV_KEY] = "test-only"
        adapter = self.get()

        def stopped(req, **kw):
            self.assertEqual(req.get_header("Authorization"), "Bearer test-only")
            self.path.write_text('{"schema":1,"state":"off"}', encoding="utf-8")
            return reply(model="test-model", answers={"Q0": scores(.05, .95)})

        self.http.side_effect = stopped
        for _ in range(2):
            with self.assertRaises(MalformedDecision) as err:
                await adapter.decide([ASK], images=[FRAME])
            self.assertNotIn("test-only", str(err.exception))
        self.assertEqual(self.http.call_count, 1)

    async def test_text_decide_parallel_and_full_candidate_list(self):
        self.put(protocol="decide", capabilities=["text", "choice"])
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=8))
        barrier = threading.Barrier(8, timeout=3)
        seen = []

        def send(req, **kw):
            seen.append(req)
            data = json.loads(req.data)
            options = data["options"]
            barrier.wait()
            return reply(model="test-model", type="choice", choice=options[-1], choice_index=len(options)-1,
                         probabilities=[0.] * (len(options)-1) + [1.])

        self.http.side_effect = send
        choices = [f"Candidate {i}" for i in range(40)] + ["none of these"]
        questions = [ASK, Question("target", "choice", "Select", choices)]
        questions += [Question(f"p{i}", "predicate", f"Check {i}") for i in range(6)]
        result = await self.get().decide(questions, text="Test", images=[FRAME])
        self.assertEqual(result[0].probability, 1.)
        self.assertEqual(result[1].choice, "none of these")
        self.assertEqual(len(seen), 8)
        for req in seen:
            self.assertEqual(req.full_url, "http://127.0.0.1:8101/v1/decide")
            self.assertNotIn(base64.b64encode(FRAME.jpeg), req.data)
            self.assertNotIn("images", json.loads(req.data))

    async def test_benchmark_wrapper_keeps_binding_and_text_only_floor(self):
        from freefall.bench_live import CountingDecider

        self.put(capabilities=["choice", "text"])
        session = Session(self.config)
        self.addAsyncCleanup(session.close)
        count = {"calls": 0, "images": 0}
        self.http.side_effect = lambda *a, **k: reply(model="test-model", answers={"Q0": scores(.05, .95)})
        with patch("freefall.server.session.get_decider",
                   side_effect=lambda spec, cfg: CountingDecider(get_decider(spec, cfg), count)):
            wrapped = session.brain(model=object()).decider
            self.assertTrue(wrapped.text_only and wrapped.requires_text_evidence and wrapped.fail_closed)
            self.assertIs(session.brain(model=object()).decider, wrapped)
            await wrapped.decide([WHICH], text="A label", images=[FRAME])
            self.assertEqual(count, {"calls": 1, "images": 0})
            self.put(model="replacement")
            with self.assertRaises(ConfigError):
                session.brain(model=object())

    async def test_bad_text_reply_and_wrong_checkpoint_fail_closed(self):
        path = self.home / "manual.json"
        os.environ["SKYUSE_MODEL_CONFIG"] = str(path)
        path.write_text(json.dumps(dict(protocol="decide", model="model-a", url="http://127.0.0.1:9001",
                                        checkpoint="expected")), encoding="utf-8")
        adapter = self.get()
        good = dict(model="model-a", type="choice", choice="Yes", choice_index=1,
                    probabilities=[.1, .9], checkpoint="expected")
        for bad in (dict(checkpoint="other"), dict(model="wrong"), dict(choice="No"),
                    dict(choice_index=True), dict(probabilities=[.1, .4])):
            self.http.side_effect = lambda *a, **k: reply(**{**good, **bad})
            with self.assertRaises(MalformedDecision):
                await adapter.decide([ASK], text="Test")
        path.unlink()
        self.http.reset_mock()
        with self.assertRaises(MalformedDecision):
            await adapter.decide([ASK], text="Test")
        self.http.assert_not_called()

    async def test_remote_or_cloud_gateway_is_never_used(self):
        path = self.home / "manual.json"
        os.environ["SKYUSE_MODEL_CONFIG"] = str(path)
        for url, model in (("https://example.invalid", "hosted"), ("http://127.0.0.1:11434", "example:cloud")):
            path.write_text(json.dumps(dict(protocol="openai", url=url, model=model, allow_remote_images=True)),
                            encoding="utf-8")
            with self.assertRaises(ConfigError):
                self.get()
        self.http.assert_not_called()

    async def test_bad_or_ambiguous_decisions_never_permit_a_target(self):
        adapter = self.get()
        for row in (scores(.51, .49), scores(.2, .8), scores(.1, .86), scores(False, True),
                    dict(scores(.1, .9), choice="C0", confidence=.1),
                    dict(scores(.1, .9), type="refusal"),
                    dict(scores(.1, .9), confidence=.6),
                    dict(scores(.1, .9), probabilities={"C0": .9, "bad": .1})):
            self.http.side_effect = lambda *a, **k: reply(model="test-model", answers={"Q0": row})
            with self.assertRaises(MalformedDecision):
                await adapter.decide([WHICH], images=[FRAME])

    async def test_gate_requires_confirmation_on_malformed_response_or_timeout(self):
        adapter = self.get()
        gate = SafetyGate(adapter, platform="macos", confirmations=False, timeout_s=.3)
        cmd = parse_line("click 500 300")
        self.http.side_effect = lambda *a, **k: reply(model="other", answers={}, detail="fixture-private")
        verdict = await gate.check(cmd, FRAME, "Read weather")
        self.assertEqual(verdict.action, "confirm")
        self.assertTrue(verdict.force)
        self.assertNotIn("fixture-private", str(verdict))
        gate.timeout_s = .01

        async def late(*args, **kwargs):
            await asyncio.sleep(.2)

        with patch.object(adapter, "decide", late):
            denied = await gate.check(cmd, FRAME, "Read weather")
        self.assertTrue(denied.force)
        self.assertEqual(denied.action, "confirm")

    async def test_cancelled_turn_releases_input_loop_but_limits_outstanding_work(self):
        path = self.home / "single.json"
        path.write_text(json.dumps(dict(protocol="systemone", model="one", url="http://127.0.0.1:8101",
                                        live=dict(parallel=1))), encoding="utf-8")
        os.environ["SKYUSE_MODEL_CONFIG"] = str(path)
        adapter = self.get()
        started = asyncio.Event()
        finish = threading.Event()
        loop = asyncio.get_running_loop()

        def delayed(*args, **kwargs):
            loop.call_soon_threadsafe(started.set)
            finish.wait(3)
            return reply(model="one", answers={"Q0": scores(.01, .99)})

        self.http.side_effect = delayed
        job = asyncio.create_task(adapter.decide([ASK], text="First"))
        try:
            async with asyncio.timeout(1):
                await started.wait()
                job.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await job
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(.05):
                    await adapter.decide([ASK], text="Cancelled while waiting")
        finally:
            finish.set()
        self.assertEqual((await adapter.decide([ASK], text="New"))[0].probability, .99)
        self.assertEqual(self.http.call_count, 2)

    async def test_manual_local_openai_compatible_sends_one_image_to_pinned_endpoint(self):
        path = self.home / "local.json"
        path.write_text(json.dumps(dict(protocol="openai", model="vision", url="http://127.0.0.1:8101/v1")),
                        encoding="utf-8")
        os.environ["SKYUSE_MODEL_CONFIG"] = str(path)
        msg = json.dumps({"answers": {"Q0": scores(.1, .9)}})
        self.http.side_effect = lambda *a, **k: reply(model="vision", choices=[{"message": {"content": msg}}])
        res = await self.get().decide([ASK], images=[FRAME])
        self.assertAlmostEqual(res[0].probability, .9)
        req = self.http.call_args.args[0]
        self.assertEqual(req.full_url, "http://127.0.0.1:8101/v1/chat/completions")
        self.assertEqual(req.data.count(FRAME.data_url().encode()), 1)


if __name__ == "__main__":
    unittest.main()
