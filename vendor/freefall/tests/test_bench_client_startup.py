"""The benchmark owns the process and its log until the first frame arrives."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from freefall import bench_live
from freefall.bench_live import Bench
from freefall.config import Config


@pytest.fixture
def bench(tmp_path):
    bench = Bench(Config(), freefall=tmp_path / "client", fixture=tmp_path, out_dir=tmp_path)
    bench.hub = Mock(sessions=set())
    return bench


def test_failed_launch_closes_the_log(bench, tmp_path, monkeypatch):
    launch = AsyncMock(side_effect=FileNotFoundError("missing client"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

    with pytest.raises(FileNotFoundError, match="missing client"):
        asyncio.run(bench.client_up(tmp_path / "client.log"))

    assert launch.call_args.kwargs["stdout"].closed


@pytest.fixture
def connected(bench, monkeypatch):
    proc = Mock(wait=AsyncMock())
    session = Mock()

    async def launch(*args, stdout, **kwargs):
        proc.log = stdout
        bench.hub.sessions.add(session)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    return proc, session


@pytest.mark.parametrize("error", [asyncio.CancelledError, RuntimeError])
def test_interrupted_first_frame_reaps_the_client(bench, connected, tmp_path, error):
    proc, session = connected
    session.ring.wait_first = AsyncMock(side_effect=error("interrupted"))
    with pytest.raises(error, match="interrupted"):
        asyncio.run(bench.client_up(tmp_path / "client.log"))

    proc.kill.assert_called_once_with()
    proc.wait.assert_awaited_once()
    assert proc.log.closed


def test_first_frame_hands_the_running_client_and_log_to_the_caller(bench, connected, tmp_path):
    proc, session = connected
    session.ring.wait_first = AsyncMock(return_value=True)
    child, active, log = asyncio.run(bench.client_up(tmp_path / "client.log"))
    with log:
        assert child is proc and active is session and log is proc.log and not log.closed
        proc.kill.assert_not_called()
        proc.wait.assert_not_awaited()


def _sample_run(bench):
    return bench.run_one(
        "planner", 1, b"", 24000, (0.0, 0.0), live_provider="fake", planner="fake:fixture", timeout_s=1
    )


@pytest.mark.parametrize("phase", ["opening", "failed", "handoff"])
def test_cancelled_log_open_closes_any_handle_and_restores_the_planner(bench, monkeypatch, phase):
    import freefall.server.session as session_mod

    original = session_mod.get_provider, session_mod.get_decider, bench.cfg.provider
    bench.fixture_up = AsyncMock()
    launch = AsyncMock(side_effect=AssertionError("cancelled before launch"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
    closed_by = []
    stream = Mock(close=lambda: closed_by.append(threading.get_ident()))
    release = threading.Event()

    async def run():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        original_to_thread = asyncio.to_thread

        def delayed_open(path, *args, **kwargs):
            if phase != "handoff":
                loop.call_soon_threadsafe(started.set)
                assert release.wait(5)
            if phase == "failed":
                raise OSError("no log")
            return stream

        async def hold_result(fn, *args, **kwargs):
            result = await original_to_thread(fn, *args, **kwargs)
            if phase == "handoff":
                started.set()
                await asyncio.Event().wait()
            return result

        monkeypatch.setattr(Path, "open", delayed_open)
        monkeypatch.setattr(asyncio, "to_thread", hold_result)
        task = asyncio.create_task(_sample_run(bench))
        try:
            await asyncio.wait_for(started.wait(), 3)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()

    asyncio.run(run())
    assert (session_mod.get_provider, session_mod.get_decider, bench.cfg.provider) == original
    launch.assert_not_awaited()
    assert len(closed_by) == (0 if phase == "failed" else 1)
    assert threading.get_ident() not in closed_by


def test_cancellation_cannot_drop_a_queued_log_close():
    stream = Mock()
    release = threading.Event()

    async def run():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        busy = loop.run_in_executor(None, release.wait, 5)
        try:
            task = asyncio.create_task(bench_live._close_client_log(stream))
            await asyncio.sleep(0)
            assert not busy.done()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()
            await busy

    asyncio.run(run())
    stream.close.assert_called_once_with()


@pytest.mark.parametrize("failure", ["stop", "timeout"])
def test_bench_stops_the_client_and_closes_the_log_after_a_guard_stop(bench, monkeypatch, failure):
    bench.fixture_up = AsyncMock()
    stream = Mock()
    session = Mock(live=None, stop=AsyncMock())
    proc = Mock(returncode=None, wait=AsyncMock())
    bench.client_up = AsyncMock(return_value=(proc, session, stream))
    monkeypatch.setattr(bench_live, "assert_private", AsyncMock(side_effect=bench_live.GuardTripped("sample")))
    if failure == "stop":
        session.stop.side_effect = RuntimeError("session stop")
        with pytest.raises(RuntimeError, match="session stop"):
            asyncio.run(_sample_run(bench))
    else:
        proc.wait.side_effect = [TimeoutError, 0]
        assert asyncio.run(_sample_run(bench)).guard_tripped == "sample"
        proc.kill.assert_called_once_with()
        assert proc.wait.await_count == 2
    session.stop.assert_awaited_once_with(False)
    proc.terminate.assert_called_once_with()
    stream.close.assert_called_once_with()
