"""#2323: the owner can require an answer when the selected risk service fails."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from brain_host import as_brain_host
from freefall import cli, config
from freefall.commands import parse_line
from freefall.config import Config, ConfigError, load_config
from freefall.decide import gemini_decisions, get_decider
from freefall.decide.base import Answer, MalformedDecision, risk
from freefall.decide.local import LocalDecider
from freefall.safety.gate import SafetyGate, TypedLine
from freefall.server.dispatch import WireGate
from test_elements import FIELD
from test_gate_fast_path import assess


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    as_brain_host(monkeypatch, "macos")
    monkeypatch.setattr(config, "CONFIG_PATHS", [])
    monkeypatch.delenv("FREEFALL_RISK_CONFIRM_ON_FAILURE", raising=False)
    monkeypatch.delenv("FREEFALL_DECIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_trusted_config_and_env_only(monkeypatch, tmp_path):
    user = tmp_path / "trusted.toml"
    cwd = tmp_path / "freefall.toml"
    user.write_text("risk_confirm_on_failure = true\n")
    cwd.write_text('risk-confirm-on-failure = false\ndecider = "http:http://127.0.0.1:1234/x"\n')
    assert load_config().risk_confirm_on_failure is False
    monkeypatch.setattr(config, "CWD_CONFIG", cwd)
    monkeypatch.setattr(config, "CONFIG_PATHS", [user, cwd])
    cfg = load_config()
    assert cfg.risk_confirm_on_failure and not cfg.decider.startswith("http:")
    assert not load_config(path=cwd).risk_confirm_on_failure
    monkeypatch.setenv("FREEFALL_RISK_CONFIRM_ON_FAILURE", "off")
    assert not load_config().risk_confirm_on_failure
    monkeypatch.setenv("FREEFALL_RISK_CONFIRM_ON_FAILURE", "yes")
    assert load_config().risk_confirm_on_failure
    monkeypatch.setenv("FREEFALL_RISK_CONFIRM_ON_FAILURE", "typo")
    with pytest.raises(ConfigError):
        load_config()


def test_quoted_boolean_is_never_an_opt_in_or_opt_out(tmp_path):
    source = tmp_path / "settings.toml"
    source.write_text('risk_confirm_on_failure = "false"\n')
    with pytest.raises(ConfigError):
        load_config(path=source)


class Fixture:
    name = "fixture"

    def __init__(self, value):
        self.value = value

    async def decide(self, *args, **kwargs):
        if self.value == "timeout":
            await asyncio.sleep(5)
        if isinstance(self.value, BaseException):
            raise self.value
        return self.value


def check(gate):
    return asyncio.run(gate.check(parse_line("click 4 5"), None, "Task: inspect the weather"))


@pytest.mark.parametrize("failure", [
    "timeout", RuntimeError("sensitive-example"), MalformedDecision("sensitive-example"),
    None, [], 42, [Answer("wrong", "score", score=0)],
    [Answer("risk", "predicate", score=0)], [Answer("risk", "score", score=0)] * 2,
    [Answer("risk", "score", score=float("nan"))], [Answer("risk", "score", score="sensitive-example")],
    [Answer("risk", "score", score=10**1000)],
], ids=["timeout", "down", "malformed", "none", "empty", "wrong-shape", "wrong-name", "wrong-kind",
        "duplicate", "nan", "private-string", "overflow"])
def test_failed_risk_decider_forces_one_question_even_with_other_confirmations_disabled(failure):
    confirm = AsyncMock(return_value=False)
    gate = SafetyGate(Fixture(failure), risk_confirm_on_failure=True, timeout_s=0.01,
                      confirmations=False, confirm=confirm, live=True)
    verdict = check(gate)
    assert verdict.action == "deny" and verdict.force and verdict.risk is None
    assert "sensitive-example" not in verdict.reason and "sensitive-example" not in verdict.backend
    confirm.assert_awaited_once()


@pytest.mark.parametrize("reply,action", [(None, "deny"), (False, "deny"), (True, "allow")])
def test_unanswered_or_declined_requests_are_not_implicitly_approved(reply, action):
    confirm = None if reply is None else AsyncMock(return_value=reply)
    gate = SafetyGate(Fixture(TimeoutError()), risk_confirm_on_failure=True, confirmations=False,
                      confirm=confirm, live=True)
    result = check(gate)
    assert result.action == action and result.confirmed == (reply is True)


def test_dry_run_never_prompts_and_the_offline_checker_remains_available_by_default():
    confirm = AsyncMock(return_value=True)
    strict = SafetyGate(Fixture(TimeoutError()), risk_confirm_on_failure=True, confirmations=False, confirm=confirm)
    assert check(strict).action == "confirm"
    ordinary = SafetyGate(Fixture(TimeoutError()), confirmations=False, confirm=confirm, live=True)
    verdict = check(ordinary)
    assert verdict.action == "allow" and verdict.backend.startswith("local")
    for d in (LocalDecider(), None, Fixture([Answer("risk", "score", score=0)])):
        assert check(SafetyGate(d, risk_confirm_on_failure=True, confirm=confirm, live=True)).action == "allow"
    confirm.assert_not_awaited()


def test_cancellation_and_the_existing_fast_path_are_unchanged():
    confirm = AsyncMock(return_value=True)
    gate = SafetyGate(Fixture(asyncio.CancelledError()), risk_confirm_on_failure=True, confirm=confirm, live=True)
    with pytest.raises(asyncio.CancelledError):
        check(gate)
    verdict, _ = asyncio.run(assess("press #1", FIELD, gate=gate))
    assert verdict.action == "allow" and verdict.fast
    confirm.assert_not_awaited()


def test_session_gate_honors_the_setting_without_ordinary_confirmations():
    session = SimpleNamespace(
        cfg=Config(risk_confirm_on_failure=True), mode="drive", platform="macos",
        confirmations=False, held=set(), typed_line=TypedLine(),
    )
    gate = WireGate(session, Fixture(ConnectionError()))
    assert gate.live and gate.risk_confirm_on_failure and not gate.confirmations
    proposed = asyncio.run(gate.assess(parse_line("click 4 5"), None, "Task: inspect the weather"))
    assert proposed.action == "confirm" and proposed.force


def test_strict_missing_key_prevents_implicit_downgrade_before_capture():
    cfg = Config(decider="openai:gpt-6-luna", risk_confirm_on_failure=True)
    cfg.key_envs["openai"] = []
    assert "no key" in cli.doctor_notes(cfg)[0]
    with pytest.raises(ConfigError):
        cli.serve_notes(cfg)
    assert cfg.decider == "openai:gpt-6-luna"
    with patch("freefall.capture.backends.make_backend", side_effect=AssertionError("capture")):
        with pytest.raises(ConfigError):
            asyncio.run(cli._run_async(SimpleNamespace(live=False), cfg))


def test_gemini_decision_redirect_never_receives_the_key_or_second_request():
    seen = []

    def redirect(request):
        seen.append(str(request.url))
        return httpx.Response(307, headers={"location": "https://other.invalid"})
    d = get_decider("gemini-decision", Config())
    d.api_key = "synthetic-token"

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(redirect), follow_redirects=True) as pool:
            with patch.object(gemini_decisions, "client", return_value=pool):
                with pytest.raises(MalformedDecision):
                    await d.decide([risk(3)], text="read a sample")

    asyncio.run(go())
    assert seen == ["https://generativelanguage.googleapis.com/v1beta/decisions"]
