"""Exercise the Copilot SDK v2 boundary without installing an SDK or contacting an account."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace as Record
from unittest.mock import AsyncMock

import pytest

from freefall.cli import _key_vendor
from freefall.providers import Frame, Message, ProviderError, get_provider
from freefall.providers import github_copilot as copilot

SPEC = "github-copilot:vision-test"
MESSAGES = [Message("system", "test context"), Message("user", "fixture task")]
FRAME = Frame(b"fixture", 4, 3, 0)
ANSWER = 'done "fixture"\n'


async def collect(**kwargs):
    provider = get_provider(SPEC)
    return [chunk async for chunk in provider.stream(MESSAGES, images=[FRAME], **kwargs)]


def event(kind, **fields):
    return Record(type=Record(value=kind), data=Record(**fields))


@pytest.fixture
def peer(tmp_path, monkeypatch):
    def no_process(*args, **kwargs):
        pytest.fail("no external CLI may run in this test")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    monkeypatch.setattr(copilot, "ownership_issue", lambda: None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for variable, name in (("FREEFALL_COPILOT_BIN", "copilot"), ("FREEFALL_GH_BIN", "gh")):
        monkeypatch.setenv(variable, str(tmp_path / name))
    monkeypatch.setattr(copilot, "trusted_executable", lambda p: p if Path(p).parent == tmp_path else None)
    for key in ("GITHUB_TOKEN", "COPILOT_GITHUB_TOKEN", "GH_TOKEN", "XAI_API_KEY", "COPILOT_CLI_PATH", "NODE_OPTIONS"):
        monkeypatch.setenv(key, "fixture-secret")
    model = Record(
        id="vision-test",
        policy=None,
        provider=Record(kind=Record(value="copilot"), id="native"),
        capabilities=Record(supports=Record(vision=True)),
    )
    rpc = Record(
        model=Record(get_current=AsyncMock(return_value=Record(model_id=model.id, provider_id="native"))),
        mcp=Record(list=AsyncMock(return_value=Record(servers=[]))),
        tools=Record(get_current_metadata=AsyncMock(return_value=Record(tools=None))),
    )
    reply = event("assistant.message", model=model.id, provider_id="native", content=ANSWER,
                  tool_requests=[], server_tools=None)
    session = Record(rpc=rpc, send_and_wait=AsyncMock(return_value=reply))
    client = Record(
        start=AsyncMock(),
        get_auth_status=AsyncMock(return_value=Record(is_authenticated=True, host="github.com")),
        list_models=AsyncMock(return_value=[model]),
        create_session=AsyncMock(return_value=session),
        stop=AsyncMock(),
        force_stop=AsyncMock(),
    )
    state = Record(model=model, client=client, session=session, reply=reply, rpc=rpc, work=None)

    def runtime(**options):
        state.work = Path(options["working_directory"])
        state.base = Path(options["base_directory"])
        assert state.work != state.base and state.work.is_dir() and state.base.is_dir()
        assert options["path"] == str(tmp_path / "copilot")
        assert "fixture-secret" not in repr(options)
        assert options["env"]["COPILOT_SKIP_CLI_DOWNLOAD"] == "1"
        assert options["env"]["PATH"] == str(tmp_path)
        return "owned-stdio"

    def start(**options):
        assert options == {"mode": "empty", "runtime": "owned-stdio", "github": {"use_logged_in_user": True}}
        return client

    monkeypatch.setattr(
        copilot, "_sdk", lambda: (start, Record(for_spawned_stdio=runtime), lambda: "reject", lambda x: f"agent-{x}")
    )
    return state


def test_copilot_preflight_and_one_checked_reply(peer):
    assert _key_vendor(SPEC) is None
    assert asyncio.run(collect()) == [ANSWER]
    opts = peer.client.create_session.await_args.kwargs
    assert opts["enable_config_discovery"] is False
    assert opts["tools"]["available_tools"] == []
    assert set(opts["tools"]["excluded_tools"]) == {"mcp:*", "builtin:*", "custom:*"}
    assert opts["mcp"]["servers"] == {} and opts["skills"]["enabled"] is False
    assert opts["hooks"]["enable_host_hooks"] is opts["hooks"]["enable_repository_hooks"] is False
    assert "fixture task" not in str(opts)
    args = peer.session.send_and_wait.await_args
    assert "fixture task" in args.args[0]
    assert args.kwargs["attachments"] == [{"type": "blob", "mimeType": "image/jpeg", "data": FRAME.b64()}]
    assert args.kwargs["max_tool_turns"] == 1 and args.kwargs["source"] == "agent-skyuse"
    assert peer.session.send_and_wait.await_count == 1
    assert peer.rpc.model.get_current.await_count == 2
    peer.client.stop.assert_awaited_once()
    assert not peer.work.exists() and not peer.base.exists()


@pytest.mark.parametrize("reason", ["login", "host", "model", "multiple", "policy", "vision", "byok", "mcp", "tools", "switch"])
def test_no_task_or_image_sent_until_all_checks_pass(peer, reason):
    if reason == "login":
        peer.client.get_auth_status.return_value.is_authenticated = False
    elif reason == "host":
        peer.client.get_auth_status.return_value.host = "other.invalid"
    elif reason == "model":
        peer.client.list_models.return_value = []
    elif reason == "multiple":
        peer.client.list_models.return_value *= 2
    elif reason == "policy":
        peer.model.policy = Record(state=Record(value="disabled"))
    elif reason == "vision":
        peer.model.capabilities.supports.vision = False
    elif reason == "byok":
        peer.model.provider.kind.value = "other"
    elif reason == "mcp":
        peer.rpc.mcp.list.return_value.servers = [Record(status=Record(value="connected"))]
    elif reason == "tools":
        peer.rpc.tools.get_current_metadata.return_value.tools = ["shell"]
    elif reason == "switch":
        peer.rpc.model.get_current.return_value.model_id = "other"
    with pytest.raises(ProviderError):
        asyncio.run(collect())
    peer.session.send_and_wait.assert_not_awaited()
    peer.client.stop.assert_awaited_once()
    assert not peer.work.exists()


@pytest.mark.parametrize("reason", ["callback", "permission", "tool", "subagent", "mcp", "swap", "bad_reply", "wrong_model"])
def test_no_output_from_a_turn_with_unexpected_authority_or_route(peer, reason):
    async def turn(*args, **kwargs):
        opts = peer.client.create_session.await_args.kwargs
        notify = opts["events"]["on_event"]
        if reason == "callback":
            denied = opts["hooks"]["handlers"]["on_pre_tool_use"]({}, {})
            assert denied["permissionDecision"] == "deny"
        elif reason == "permission":
            assert opts["permissions"]["on_request"]({}, {}) == "reject"
        elif reason == "tool":
            notify(event("tool.execution_start"))
        elif reason == "subagent":
            notify(event("subagent.started"))
        elif reason == "mcp":
            notify(event("session.mcp_server_status_changed", status=Record(value="pending")))
        elif reason == "swap":
            notify(event("session.model_change", new_model="different", provider_id="native"))
        elif reason == "bad_reply":
            peer.reply.data.tool_requests = ["tool"]
        elif reason == "wrong_model":
            peer.reply.data.model = "other"
        return peer.reply

    peer.session.send_and_wait.side_effect = turn
    with pytest.raises(ProviderError, match="tool-free"):
        asyncio.run(collect())
    assert not peer.work.exists()


@pytest.mark.parametrize("variable", ["FREEFALL_COPILOT_BIN", "FREEFALL_GH_BIN"])
def test_no_implicit_cli_discovery_or_download(peer, monkeypatch, variable):
    monkeypatch.delenv(variable)
    with pytest.raises(ProviderError, match=variable):
        asyncio.run(collect())
    monkeypatch.setenv(variable, "./gh")
    with pytest.raises(ProviderError, match=variable):
        asyncio.run(collect())
    peer.client.start.assert_not_awaited()


def test_no_untrusted_cli_or_unknown_platform(peer, monkeypatch):
    monkeypatch.setattr(copilot, "trusted_executable", lambda _: None)
    with pytest.raises(ProviderError, match="trusted"):
        asyncio.run(collect())
    monkeypatch.setattr(copilot, "ownership_issue", lambda: "unsupported")
    with pytest.raises(ProviderError, match="ownership"):
        asyncio.run(collect())
    peer.client.start.assert_not_awaited()


@pytest.mark.parametrize("model", ["auto", "fusion", "a:b", "safe\nvalue", "--help"])
def test_never_select_an_automatic_or_malformed_model(model):
    with pytest.raises(ProviderError, match="explicit"):
        get_provider(f"github-copilot:{model}")


def test_sdk_version_and_namespace_are_checked_before_import(monkeypatch, tmp_path):
    dist = Record(version="0.0.0", locate_file=lambda name: tmp_path / name)
    monkeypatch.setattr(copilot.metadata, "distribution", lambda _: dist)
    monkeypatch.setattr(copilot.util, "find_spec", lambda _: Record(origin=str(tmp_path / "other.py")))
    with pytest.raises(ProviderError, match="microsoft-copilot-sdk"):
        copilot._sdk()
    dist.version = copilot.SDK_VERSION
    with pytest.raises(ProviderError, match="microsoft-copilot-sdk"):
        copilot._sdk()


def test_copilot_report_hides_runtime_details_and_denies_host_tools(peer):
    with pytest.raises(ProviderError, match="disabled"):
        asyncio.run(collect(tools=[object()]))
    peer.client.start.assert_not_awaited()
    peer.session.send_and_wait.side_effect = RuntimeError("private diagnostic fixture")
    with pytest.raises(ProviderError, match="planning failed") as info:
        asyncio.run(collect())
    assert "private diagnostic" not in str(info.value)
    peer.client.stop.assert_awaited_once()


def test_cancel_stops_the_owned_runtime_and_cleans_up(peer):
    async def run():
        started = asyncio.Event()

        async def hold(*args, **kwargs):
            started.set()
            await asyncio.Event().wait()

        peer.session.send_and_wait.side_effect = hold
        task = asyncio.create_task(collect())
        await asyncio.wait_for(started.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    peer.client.stop.side_effect = TimeoutError
    asyncio.run(run())
    peer.client.force_stop.assert_awaited_once()
    assert not peer.work.exists() and not peer.base.exists()
