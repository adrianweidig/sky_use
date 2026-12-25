"""Windows control channel: loopback TCP port + per-run token.

The token server and the endpoint reader are plain asyncio TCP, so they are
tested on every platform; the end-to-end serve test runs only on Windows.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from freefall import server
from freefall.config import Config
from freefall.mcp import Bridge


async def ask(port, payload):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write((json.dumps(payload) + "\n").encode())
        await writer.drain()
        return json.loads(await reader.readline())
    finally:
        writer.close()


def test_control_port_needs_the_run_token_and_removes_its_endpoint(tmp_path, monkeypatch):
    offloaded = []
    real_to_thread = asyncio.to_thread

    async def tracking_to_thread(func, /, *args, **kwargs):
        offloaded.append(func)
        return await real_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", tracking_to_thread)

    async def run():
        path = tmp_path / "control-1.json"
        control = await server._start_windows_control(server.Hub(Config()), path)
        async with control:
            endpoint = json.loads(path.read_text(encoding="utf-8"))
            assert set(endpoint) == {"port", "token"} and len(endpoint["token"]) == 64
            port = endpoint["port"]
            assert await ask(port, {"op": "tasks"}) == {"error": "unauthorized"}
            assert await ask(port, {"op": "tasks", "token": "wrong"}) == {"error": "unauthorized"}
            assert await ask(port, {"op": "tasks", "token": endpoint["token"]}) == {"offline": True}
        assert not path.exists()

    asyncio.run(run())
    # Endpoint write and removal stay off the event loop (#1955).
    assert len(offloaded) == 2


def test_bridge_reads_the_endpoint_or_falls_back(tmp_path):
    async def run():
        async def handler(reader, writer):
            writer.close()

        listener = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = listener.sockets[0].getsockname()[1]
        good = tmp_path / "good.json"
        good.write_text(json.dumps({"port": port, "token": "tok-123"}), encoding="utf-8")
        reader, writer, token = await Bridge._open_windows(good)
        assert token == "tok-123"
        writer.close()
        for bad in ({"port": port}, {"port": "x", "token": "t"}, {"port": port, "token": 5}, []):
            (tmp_path / "bad.json").write_text(json.dumps(bad), encoding="utf-8")
            assert await Bridge._open_windows(tmp_path / "bad.json") is None, bad
        assert await Bridge._open_windows(tmp_path / "missing.json") is None
        listener.close()
        await asyncio.wait_for(listener.wait_closed(), 5)

    asyncio.run(run())


def test_bridge_can_cancel_a_slow_endpoint_read_before_connecting(monkeypatch, tmp_path):
    loop_thread = threading.get_ident()
    release = threading.Event()
    connect = AsyncMock(side_effect=AssertionError("a cancelled lookup must not open a socket"))
    monkeypatch.setattr(asyncio, "open_connection", connect)

    async def run():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()

        def delayed_read(path, *, encoding):
            loop.call_soon_threadsafe(started.set)
            assert threading.get_ident() != loop_thread
            assert encoding == "utf-8"
            assert release.wait(5)
            return '{"port": 8765, "token": "sample"}'

        monkeypatch.setattr(Path, "read_text", delayed_read)
        task = asyncio.create_task(Bridge._open_windows(tmp_path / "sample.json"))
        try:
            await asyncio.wait_for(started.wait(), 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()

    asyncio.run(run())
    connect.assert_not_awaited()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only end to end")
def test_windows_serve_and_bridge_end_to_end(monkeypatch, tmp_path):
    import freefall.mcp as mcp

    async def run():
        ready = asyncio.get_running_loop().create_future()

        real_listen = server.listen

        @asynccontextmanager
        async def capture_port(*args, **kwargs):
            async with real_listen(*args, **kwargs) as listener:
                ready.set_result(listener.sockets[0].getsockname()[1])
                yield listener

        control = tmp_path / "control.json"
        monkeypatch.setattr(server, "listen", capture_port)
        monkeypatch.setattr(server, "socket_path", lambda port: control)
        monkeypatch.setattr(mcp, "socket_path", lambda port: control)
        task = asyncio.create_task(server.serve("127.0.0.1", 0, Config()))
        try:
            await asyncio.wait_for(ready, 5)
            for _ in range(100):
                if control.exists():
                    break
                await asyncio.sleep(0.01)
            bridge = Bridge()
            # No app connected: the brain answers offline and the bridge uses
            # its local dry-run session.
            assert isinstance(await bridge.call("tasks"), list)
            await bridge.close()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert not control.exists()

    asyncio.run(run())


def test_previous_instance_leaves_replaced_endpoint_alone(tmp_path):
    import freefall.server as server
    path = tmp_path / "test.json"
    server._write_windows_control_file(path, 123, "original")
    server._write_windows_control_file(path, 456, "new")
    server._unlink_windows_control_file(path, "original")
    assert json.loads(path.read_bytes())["port"] == 456


def test_cancellation_during_handoff_cleans_up_the_completed_write(monkeypatch, tmp_path):
    import freefall.server as server
    path = tmp_path / "test.json"
    started, resume = threading.Event(), threading.Event()
    real = server._write_windows_control_file

    def write(*args):
        started.set()
        assert resume.wait(4)
        real(*args)

    async def cancel():
        monkeypatch.setattr(server, "_write_windows_control_file", write)
        task = asyncio.create_task(server._start_windows_control(object(), path))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        resume.set()
        result = await asyncio.gather(task, return_exceptions=True)
        assert isinstance(result[0], asyncio.CancelledError)
        assert not path.exists()

    asyncio.run(cancel())
