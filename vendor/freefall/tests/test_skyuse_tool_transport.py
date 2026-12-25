"""Transport, approval and queue binding on synthetic-only MCP examples."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from freefall.config import Config, _checked_mcp_servers
from freefall.safety.egress import screen_stays_local
from freefall.tool_lane import ToolLane
from test_task_queue import session


def tool_spec(url="http://127.0.0.1:8137/tools", read=True):
    return _checked_mcp_servers({"notes": dict(
        url=url, enabled_tools=["lookup"], read_only_tools=["lookup"] if read else [],
        bearer_token_env_var="SKYUSE_TEST_NOTES",
    )})


def test_redirect_is_not_followed_and_no_query_secret_is_accepted(monkeypatch):
    from mcp.client import streamable_http

    seen = []
    real_client = httpx.AsyncClient

    def fake(request):
        seen.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(307, headers={"location": "https://example.invalid/next"})

    def client(**kwargs):
        assert kwargs["trust_env"] is False
        return real_client(transport=httpx.MockTransport(fake), **kwargs)

    @asynccontextmanager
    async def transport(url, *, http_client):
        response = await http_client.post(url, json={"fixture": 1})
        assert response.status_code == 307
        raise RuntimeError("redirect declined")
        yield

    monkeypatch.setattr(httpx, "AsyncClient", client)
    monkeypatch.setattr(streamable_http, "streamable_http_client", transport)
    monkeypatch.setenv("SKYUSE_TEST_NOTES", "synthetic-only")
    lane = ToolLane(tool_spec())
    assert asyncio.run(lane.ready()) and lane.lines() == []
    assert seen == [("http://127.0.0.1:8137/tools", "Bearer synthetic-only")]
    with pytest.raises(ValueError):
        tool_spec("https://example.invalid/tools?query=fixture")


@pytest.mark.parametrize("read", [True, False])
@pytest.mark.parametrize("change", ["annotation", "schema", "tail", "duplicate", "missing"])
def test_reconnect_rechecks_the_tool_the_user_saw(read, change):
    lane = ToolLane(tool_spec(read=read))
    offered = SimpleNamespace(
        name="lookup", description="A" * 250,
        inputSchema={"type": "object", "properties": {"key": {"type": "string"}}},
        annotations=SimpleNamespace(readOnlyHint=True, destructiveHint=False),
    )
    items = [offered]
    calls = []

    class Service:
        async def list_tools(self, cursor):
            return SimpleNamespace(nextCursor=None, tools=items)

        async def call_tool(self, name, args):
            calls.append(name)

    @asynccontextmanager
    async def connect(server):
        yield Service()

    lane._session = connect

    async def run():
        assert await lane.ready() == []
        tool = lane.get("notes", "lookup")
        assert tool.read_only is read
        if change == "annotation":
            offered.annotations.destructiveHint = True
        if change == "schema":
            offered.inputSchema["properties"]["key"]["maxLength"] = 20
        if change == "tail":
            offered.description += "a change outside the displayed excerpt"
        if change == "duplicate":
            items.append(offered)
        if change == "missing":
            items.clear()
        text, failed = await lane.call(tool, {"key": "fixture"})
        assert failed and "metadata changed" in text
        assert not calls

    asyncio.run(run())


def test_no_local_only_disclosure_when_a_tool_can_make_its_own_connections():
    cfg = Config(provider="fake", decider="local", pointer="")
    assert screen_stays_local(cfg)
    cfg.mcp_servers = tool_spec()
    assert not screen_stays_local(cfg)


@pytest.mark.parametrize("changed", ["model", "tools", "scope", "risk", "order"])
def test_queue_respects_the_original_model_tool_and_display_binding(monkeypatch, changed):
    async def run():
        async with session(monkeypatch) as (s, models):
            s.cfg.mcp_servers = tool_spec()
            s.queue_control(s.queue, "queue.add", {"text": "open the notes"})
            request = s.queue.pending()[0]
            assert s.queue_compatible(request)
            if changed == "tools":
                s.cfg.mcp_servers = tool_spec("http://127.0.0.1:8138/tools")
            if changed == "model":
                s.cfg.provider = "fake:other"
            if changed == "scope":
                s.cfg.mcp_servers = tool_spec(read=False)
            if changed == "risk":
                s.cfg.risk_confirm_on_failure = not s.cfg.risk_confirm_on_failure
            if changed == "order":
                s.display_all, s._screen_ids = True, (2, 1)
            assert not s.queue_compatible(request) and not models

    asyncio.run(run())
