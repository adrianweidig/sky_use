"""MCP desktop sessions fail closed and wait for post-action evidence."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from freefall import mcp
from freefall.config import Config
from freefall.server import Session
from freefall.types import Frame


@pytest.mark.parametrize("reply", [None, b'{"offline":true}\n', b'{"error":"unauthorized"}\n'])
def test_required_desktop_never_starts_an_embedded_session(monkeypatch, reply):
    async def run():
        monkeypatch.setenv("FREEFALL_MCP_REQUIRE_CLIENT", "1")
        monkeypatch.setattr(mcp, "sys", SimpleNamespace(platform="win32"))
        monkeypatch.setattr(mcp, "socket_path", lambda port: "fixture")
        start = Mock(side_effect=AssertionError("unexpected fallback"))
        monkeypatch.setattr(mcp, "Session", start)
        endpoint = None
        if reply is not None:
            reader = asyncio.StreamReader()
            reader.feed_data(reply)
            endpoint = reader, Mock(drain=AsyncMock()), "fixture"
        monkeypatch.setattr(mcp.Bridge, "_open_windows", AsyncMock(return_value=endpoint))
        with pytest.raises(ValueError, match="connected desktop client"):
            await mcp.Bridge().call("act", lines=["press #1"])
        start.assert_not_called()

    asyncio.run(run())


def test_invalid_client_requirement_is_not_a_silent_opt_out(monkeypatch):
    monkeypatch.setenv("FREEFALL_MCP_REQUIRE_CLIENT", "strict")
    with pytest.raises(ValueError, match="0 or 1"):
        mcp.Bridge()


def fixture():
    s = Session(Config(provider="fake:demo", decider="local", stt="off"), ws=object())
    s.ring.push(Frame(b"one", 4, 3, 0.1, meta={"captured": 0.1}))
    s._mcp_after = (1, 0.3, 0.4, True)
    return s


def test_previous_pixels_and_buffered_frames_cannot_prove_the_last_action():
    async def run():
        s = fixture()
        # A later arrival and bigger sequence but pixels from before the click.
        s.ring.push(Frame(b"old", 4, 3, 0.6, meta={"captured": 0.25}))
        with pytest.raises(ValueError, match="stale frame"):
            await s.call("observe")
        s.ring.push(Frame(b"new", 4, 3, 0.7, changed=False, meta={"captured": 0.55}))
        assert (await s.call("observe"))["seq"] == 3

    asyncio.run(run())


def test_jpeg_and_metadata_may_arrive_separately():
    async def run():
        s = fixture()
        image = s.ring.push(Frame(b"new", 4, 3, 0.7))
        waiting = asyncio.create_task(s.call("observe"))
        await asyncio.sleep(0)
        assert not waiting.done()
        image.meta["captured"] = 0.6
        s.ring.notify()
        assert (await waiting)["seq"] == 2

    asyncio.run(run())


def test_legacy_client_uses_sequence_and_receive_time_after_ack():
    async def run():
        s = fixture()
        s._mcp_after = (1, 0.3, None, False)
        s.ring.push(Frame(b"new", 4, 3, 0.5))
        assert (await s.call("observe"))["seq"] == 2

    asyncio.run(run())


def test_no_stale_result_when_an_action_finishes_during_the_table_lookup():
    async def run():
        s = fixture()
        s._mcp_after = None
        s.target_app = "Sample"

        async def late_table(*args, **kwargs):
            s._mcp_after = (1, 0.4, 0.45, True)

        s.elements.wait_for = late_table
        with pytest.raises(ValueError, match="stale frame"):
            await s.call("observe")

    asyncio.run(run())
