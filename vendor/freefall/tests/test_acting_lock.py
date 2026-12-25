"""One agent acts on this computer at a time (safety/acting.py, public #63
follow-up): a second live run refuses while another one holds the lock,
however it was started."""

import asyncio
import subprocess
import sys
import time
from pathlib import Path

import pytest

from freefall import cli
from freefall.safety import acting
from freefall.safety.acting import AgentActing

real_lock_path = acting.lock_path  # before the per-test fixture swaps it

HOLDER = """
import os
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from freefall.safety import acting
assert acting.lock_path() == Path(sys.argv[2])
with acting.acting():
    print("held", os.getpid(), flush=True)
    sys.stdin.read()
"""


def test_a_second_holder_is_refused_and_the_lock_is_let_go():
    with acting.acting():
        with pytest.raises(AgentActing, match="Another Freefall agent is acting"):
            with acting.acting():
                pass
    with acting.acting():
        pass


def _check_released_after_exit(*, windows, pause=time.sleep):
    """Only our child is known to have exited. Never retry a live start."""
    for delay in ((0.01, 0.02, 0.04, 0.08, 0.10) if windows else ()):
        try:
            with acting.acting():
                return
        except acting.LockUnavailable:
            raise
        except AgentActing:
            pause(delay)
    with acting.acting():
        pass


def test_another_process_holds_it_until_it_dies(tmp_path, monkeypatch):
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path))
    path = tmp_path / ".freefall" / acting.FILE_NAME
    assert real_lock_path() == path
    monkeypatch.setattr(acting, "lock_path", lambda: path)
    # A Windows venv launcher may own a different PID. Start the interpreter
    # directly and stop only the subprocess for which we have a live handle.
    python = getattr(sys, "_base_executable", None) or sys.executable
    src = str(Path(__file__).resolve().parents[1] / "src")
    with subprocess.Popen(
        [python, "-I", "-B", "-S", "-c", HOLDER, src, str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as holder:
        try:
            assert holder.stdout.readline().split() == ["held", str(holder.pid)]
            with pytest.raises(AgentActing, match="Another Freefall agent"):
                with acting.acting():
                    pass
        finally:
            holder.kill()
            holder.wait(10)
    _check_released_after_exit(windows=sys.platform == "win32")


@pytest.mark.parametrize(("windows", "blocked", "attempts"), [(True, 2, 3), (True, 99, 6), (False, 1, 1)])
def test_post_exit_check_only_waits_briefly_on_windows(monkeypatch, windows, blocked, attempts):
    calls = []
    delays = []
    acquire = acting._try_lock

    def delayed(fd):
        calls.append(fd)
        return len(calls) > blocked and acquire(fd)

    monkeypatch.setattr(acting, "_try_lock", delayed)
    if attempts <= blocked:
        with pytest.raises(AgentActing):
            _check_released_after_exit(windows=windows, pause=delays.append)
    else:
        _check_released_after_exit(windows=windows, pause=delays.append)
    assert len(calls) == attempts
    assert len(delays) == attempts - 1 and sum(delays) <= 0.25


def test_post_exit_check_never_retries_an_unavailable_lock(tmp_path, monkeypatch):
    blocked = tmp_path / "not-a-directory"
    blocked.touch()
    monkeypatch.setattr(acting, "lock_path", lambda: blocked / acting.FILE_NAME)
    with pytest.raises(acting.LockUnavailable):
        _check_released_after_exit(windows=True, pause=lambda _: pytest.fail("unexpected retry"))


def test_the_lock_is_fixed_per_user_not_per_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert real_lock_path() == tmp_path / ".freefall" / "acting.lock"


def test_a_live_run_refuses_while_another_agent_acts():
    from test_brain import make

    brain, _, backend, _ = make('click 10 10\ndone "x"\n', dry_run=False, app_response_timeout_s=0.01)
    with acting.acting():
        with pytest.raises(AgentActing):
            asyncio.run(brain.run("click it"))
    assert backend.posted == []


def test_a_live_run_holds_the_lock_while_it_acts():
    from test_brain import make

    seen = []
    brain, _, _, _ = make('click 10 10\ndone "x"\n', dry_run=False, app_response_timeout_s=0.01)
    execute = brain.executor.execute

    async def check_then_execute(cmd, frame):
        try:
            with acting.acting():
                seen.append("free")
        except AgentActing:
            seen.append("held")
        return await execute(cmd, frame)

    brain.executor.execute = check_then_execute
    asyncio.run(brain.run("click it"))
    assert seen and set(seen) == {"held"}, seen
    with acting.acting():
        pass  # let go once the run ended


@pytest.mark.parametrize("cfg", [{"dry_run": True}, {"dry_run": False, "guide": True}])
def test_dry_run_and_guide_do_not_take_it(cfg):
    from test_brain import make

    brain, _, _, _ = make('done "x"\n', app_response_timeout_s=0.01, **cfg)
    with acting.acting():
        asyncio.run(brain.run("look"))


def test_an_unwritable_home_refuses_with_a_plain_message(tmp_path, monkeypatch, capsys):
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("a file where the lock folder would go")
    monkeypatch.setattr(acting, "lock_path", lambda: blocked / acting.FILE_NAME)
    with pytest.raises(acting.LockUnavailable, match="cannot create its acting lock"):
        with acting.acting():
            pass

    async def refused(args, cfg):
        with acting.acting():
            pass

    monkeypatch.setattr(cli, "_run_async", refused)
    args = cli.build_parser().parse_args(["run", "--text", "x", "--provider", "fake:s"])
    assert cli.cmd_run(args) == 2
    err = capsys.readouterr().err
    assert "home folder is writable" in err and "Traceback" not in err


def test_insert_says_another_agent_is_acting():
    from test_server import client, send, until

    async def run():
        async with client("background") as (ws, s):
            with acting.acting():
                await send(ws, "answer.insert", text="hello")
                assert "acting on this computer" in (await until(ws, "error", code="agent_acting"))["message"]
                # The app still gets the insert error that closes its "Inserting" note.
                await until(ws, "error", code="insert")
                assert await asyncio.wait_for(s.job, 3) == []
                assert not s.acted

    asyncio.run(run())


def test_a_routine_replay_takes_it_before_it_dispatches():
    # A saved routine's replay dispatches lines itself, outside Brain.run.
    from types import SimpleNamespace

    from freefall.server import routines

    dispatched = []

    async def dispatch(*a):
        dispatched.append(a)

    brain = SimpleNamespace(acting=acting.acting, _dispatch=dispatch)
    with acting.acting():
        with pytest.raises(AgentActing):
            asyncio.run(routines.replay(brain, SimpleNamespace(request="x", steps=[])))
    assert dispatched == []


def test_the_cli_says_why_it_refused(monkeypatch, capsys):
    async def refused(args, cfg):
        raise AgentActing()

    monkeypatch.setattr(cli, "_run_async", refused)
    args = cli.build_parser().parse_args(["run", "--text", "x", "--provider", "fake:s"])
    assert cli.cmd_run(args) == 2
    assert "Another Freefall agent is acting" in capsys.readouterr().err
