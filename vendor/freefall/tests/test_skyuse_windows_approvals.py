"""#2394 / #2997. A fake input hook, fake foreground IDs, and a recording executor only."""

import asyncio
import ctypes
import time
from ctypes import wintypes
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from brain_host import as_brain_host
from freefall import cli
from freefall.act import confirm_win as win
from freefall.act import focus
from freefall.act.interrupt import UserInputMonitor
from freefall.brain import loop
from freefall.commands import parse_line
from freefall.decide.fake import FakeDecider
from freefall.safety.gate import Verdict, confirm_prompt
from test_brain import make


@pytest.fixture(autouse=True)
def neutral_windows(monkeypatch):
    """No call to a system window API, even when running on real Windows."""
    user = Mock()
    user.GetForegroundWindow.return_value = 120
    user.IsWindowVisible.return_value = True
    user.IsIconic.return_value = False
    user.pid = 42

    def lookup(_, out):
        out._obj.value = user.pid
        return 2

    user.GetWindowThreadProcessId.side_effect = lookup
    api = SimpleNamespace(user32=user, ctypes=ctypes, wintypes=wintypes)
    monkeypatch.setattr(focus, "_win32", lambda: api)
    monkeypatch.setattr(loop, "CONFIRM_TIMEOUT_S", 0.15)
    as_brain_host(monkeypatch, "windows")
    return user


def run(script, keys, **options):
    brain, _, backend, _ = make(
        script,
        decider=FakeDecider({"risk": 0, "step_done": 0.01}),
        **dict(
            dry_run=False, platform="windows", app_response_timeout_s=0.01, early_done_threshold=None,
            max_turns=3, confirm_keys=True, verify_done=False, replan_check=False,
        ) | options,
    )
    brain.gate.live = True
    brain.gate.confirm = AsyncMock(return_value=False)
    brain.front_app = focus.WindowsFrontApp()
    output = []
    answers = iter(keys)

    async def go():
        monitor = UserInputMonitor(
            brain.killswitch,
            on_user_input=cli.watch_user_input(brain, brain.executor, asyncio.get_running_loop()),
        )

        def emit(text):
            if "[confirm]" in text:
                output.append(text)
                answer = next(answers, None)
                if answer is not None:
                    def respond():
                        if callable(answer):
                            answer(brain, monitor)
                        else:
                            monitor.handle("key_down", answer, tagged=False)

                    asyncio.get_running_loop().call_later(0.005, respond)

        brain.print = emit
        return await brain.run("perform the requested step")

    result = asyncio.run(go())
    return result, brain, backend.posted, output


def returns(events):
    return sum(event.kind == "key_down" and event.key == "return" for event in events)


def test_f8_approves_one_visible_question_without_focusing_the_terminal(neutral_windows):
    result, brain, events, prompts = run("press return\n", [win.F8], max_turns=1)
    assert returns(events) == 1 and len(prompts) == 1
    assert "F8" in prompts[0] and "F9" in prompts[0] and "[y/N]" not in prompts[0]
    assert result.timings[0].extra["verdict"] == "allow"
    assert brain.takeovers == 0
    brain.gate.confirm.assert_not_awaited()
    neutral_windows.SetForegroundWindow.assert_not_called()


@pytest.mark.parametrize("answer", [win.F9, None, lambda b, m: m.handle("key_down", win.F8, True)])
def test_f9_timeout_and_tagged_events_post_nothing(answer):
    result, brain, events, prompts = run("press return\n", [answer], max_turns=1)
    assert not events and len(prompts) == 1
    assert result.timings[0].extra["verdict"] == "deny"
    assert brain.takeovers == 0 and brain._key_prompt.pending is None
    brain.gate.confirm.assert_not_awaited()


@pytest.mark.parametrize("key", [None, win.F8, 0x41])
def test_unrelated_or_pre_prompt_input_is_a_takeover(key):
    def answer(brain, monitor):
        monitor.handle("mouse_down" if key is None else "key_down", key, False, brain._key_prompt.opened - 0.01)
        monitor.handle("key_down", win.F8, False)

    _, brain, events, _ = run("press return\n", [answer], max_turns=1)
    assert not events and brain.takeovers >= 1


@pytest.mark.parametrize("changed", ["hwnd", "pid", "hidden"])
def test_a_changed_or_hidden_window_never_receives_the_approved_key(neutral_windows, changed):
    def answer(_brain, monitor):
        if changed == "hwnd":
            neutral_windows.GetForegroundWindow.return_value = 121
        elif changed == "pid":
            neutral_windows.pid = 43
        else:
            neutral_windows.IsWindowVisible.return_value = False
        monitor.handle("key_down", win.F8, False)

    _, _, events, prompts = run("press return\n", [answer], max_turns=1)
    assert not events and len(prompts) == 1
    neutral_windows.SetForegroundWindow.assert_not_called()


def test_unknown_window_refuses_without_prompt_or_input(neutral_windows):
    neutral_windows.GetForegroundWindow.return_value = 0
    _, _, events, prompts = run("press return\n", [win.F8], max_turns=1)
    assert not events and not prompts


def test_window_switch_between_answer_and_dispatch_is_caught(monkeypatch, neutral_windows):
    previous = win.KeyPrompt.still_in_front

    def late_switch(prompt):
        assert prompt.approved == (120, 42)
        neutral_windows.GetForegroundWindow.return_value = 123
        return previous(prompt)

    monkeypatch.setattr(win.KeyPrompt, "still_in_front", late_switch)
    result, _, events, _ = run("press return\n", [win.F8], max_turns=1)
    assert not events and result.timings[0].extra.get("error")


def test_kill_switch_wins_even_with_f8_in_the_queue():
    def answer(brain, monitor):
        monitor.handle("key_down", win.F8, False)
        brain.killswitch.trigger("test stop")

    result, brain, events, _ = run("press return\n", [answer])
    assert not events and result.status == "stopped"
    assert brain._key_prompt.pending is None


@pytest.mark.parametrize("again", ["press return", "press enter", "press ret", "hold return", 'type "\\n"'])
def test_unidentified_return_is_never_replayed_or_reconfirmed_across_turns(again):
    result, _, events, prompts = run(["press return\n", again + "\n"], [win.F8, win.F8], max_turns=2)
    assert returns(events) == 1 and len(prompts) == 1
    assert result.status == "stopped" and "Check the app" in result.summary
    assert result.timings[-1].extra["repeat_skipped"] is True


def test_duplicate_return_inside_one_reply_stops_before_following_actions():
    result, _, events, prompts = run("press return\npress enter\nclick 30 40\n", [win.F8, win.F8])
    assert returns(events) == 1 and len(prompts) == 1
    assert result.status == "stopped" and not any(event.kind == "mouse_down" for event in events)


def test_new_text_makes_a_new_submit_possible_with_a_new_confirmation():
    _, _, events, prompts = run('press return\ntype "abc"\npress enter\n', [win.F8, win.F8], max_turns=1)
    assert returns(events) == 2 and len(prompts) == 2
    assert "".join(e.text for e in events if e.kind == "unicode") == "abc"


def test_key_prompt_is_inactive_outside_an_interactive_windows_live_console(monkeypatch):
    stdout = Mock()
    stdout.isatty.return_value = True
    args = SimpleNamespace(live=True, no_tap=False, terminal_confirm=False)
    platform = SimpleNamespace(stdout=stdout, platform="win32")
    monkeypatch.setattr(cli, "sys", platform)
    assert cli._windows_confirm_keys(args)
    for name in ("live", "no_tap", "terminal_confirm"):
        setattr(args, name, not getattr(args, name))
        assert not cli._windows_confirm_keys(args)
        setattr(args, name, not getattr(args, name))
    assert not cli._windows_confirm_keys(args, guide=True)
    platform.platform = "linux"
    assert not cli._windows_confirm_keys(args)
    platform.platform = "win32"
    stdout.isatty.return_value = False
    assert not cli._windows_confirm_keys(args)
    platform.stdout = None
    assert not cli._windows_confirm_keys(args)


@pytest.mark.parametrize("option", [{"platform": "macos"}, {"app_client": True}, {"guide": True}, {"dry_run": True}])
def test_config_does_not_redirect_other_clients_answers(monkeypatch, option):
    as_brain_host(monkeypatch, option.get("platform", "windows"))
    brain, *_ = make("", **({"dry_run": False, "confirm_keys": True, "platform": "windows"} | option))
    assert brain._key_prompt is None
    prompt = confirm_prompt(parse_line("press return"), Verdict("confirm", "a reason"))
    assert "[y/N]" in prompt and "F8" not in prompt


def test_same_key_cannot_confirm_twice_and_injection_cannot_rearm_it():
    held = {win.F8}
    f = win.KeyFilter(lambda key: 0x8000 if key in held else 0)
    held.clear()
    assert not f.fresh(win.F8, 0, up=False)
    assert not f.fresh(win.F8, 0x10, up=True)
    assert not f.fresh(win.F8, 0, up=False)
    f.fresh(win.F8, 0, up=True)
    assert f.fresh(win.F8, 0, up=False)
    assert not f.fresh(win.F8, 0, up=False)
    for mask in (0x02, 0x10, 0x20):
        f.fresh(win.F8, 0, up=True)
        assert not f.fresh(win.F8, mask, up=False)
    held.add(0x10)
    assert not f.fresh(win.F9, 0, up=False)


def test_fake_low_level_hook_forwards_to_windows_but_cannot_approve_with_injected_or_held_keys(monkeypatch):
    # On a POSIX host this module is ordinarily never imported. Replace the
    # callback type and ALL native entry points before constructing the hook.
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    from freefall.act import interrupt_win as hook

    user, kernel = Mock(), Mock()
    monkeypatch.setattr(hook, "_api", lambda: (user, kernel))
    user.GetAsyncKeyState.return_value = 0
    user.SetWindowsHookExW.return_value = 5
    user.CallNextHookEx.return_value = 1
    kernel.GetCurrentThreadId.return_value = 123
    kernel.GetTickCount64.return_value = 10000
    events = []
    monitor = UserInputMonitor(loop.KillSwitch(), on_user_input=lambda k, key, at: events.append((k, key, at)))
    monitor.confirm_keys = True

    def emulate(*_):
        callback = user.SetWindowsHookExW.call_args_list[0].args[1]
        for msg, flags, tag, stamp in [
            (hook.WM_KEYDOWN, 0x10, hook.OUR_TAG, 9950),
            (hook.WM_KEYDOWN, 0x10, 0, 9950),
            (hook.WM_KEYDOWN, 0, 0, 9950),
            (hook.WM_KEYDOWN, 0, 0, 9950),
            (hook.WM_KEYUP, 0, 0, 9950),
            (hook.WM_KEYDOWN, 0, 0, 7000),
        ]:
            info = hook.KBDLLHOOKSTRUCT(win.F8, 0, flags, stamp, tag)
            assert callback(0, msg, ctypes.addressof(info)) == 1
        return 0

    user.GetMessageW.side_effect = emulate
    hook.run_hook(monitor)
    assert [key for _, key, _ in events] == [None, win.F8, None, win.F8]
    assert time.monotonic() - events[-1][2] >= 3
    assert user.CallNextHookEx.call_count == 6 and user.UnhookWindowsHookEx.call_count == 2


def test_cli_attaches_the_existing_monitor_and_stops_before_duplicate_return(tmp_path, monkeypatch, capsys):
    """Run the actual argument parser and session wiring. No desktop, microphone, input, or network."""
    from freefall.act.quartz import DryRunBackend
    from freefall.config import Config
    from freefall.providers.fake import FakeProvider
    from test_voice_local import _fake_capture

    parser = cli.build_parser()
    assert parser.parse_args(["run", "--terminal-confirm"]).terminal_confirm
    args = parser.parse_args(["run", "--live", "--text", "submit this once"])
    cfg = Config(provider="fake:fixture", decider="fake", data_dir=str(tmp_path), runs_dir=str(tmp_path / "runs"))
    _fake_capture(monkeypatch)
    recording = DryRunBackend()
    monitor = []
    cleanup = Mock()
    console = Mock()
    console.stdout.isatty.return_value = True
    console.stdin.isatty.return_value = False
    console.platform = "win32"
    monkeypatch.setattr(cli, "sys", console)
    monkeypatch.setattr(focus, "make_front_app", focus.WindowsFrontApp)
    monkeypatch.setattr("freefall.act.backend.make_input_backend", lambda live: recording)
    monkeypatch.setattr("freefall.providers.get_provider", lambda *_: FakeProvider(script="press return\npress ret\n"))
    monkeypatch.setattr("freefall.decide.get_decider", lambda *_: FakeDecider({"risk": 0, "step_done": 0.01}))
    typed = AsyncMock(return_value=False)
    monkeypatch.setattr("freefall.safety.terminal_confirm", typed)
    monkeypatch.setattr(UserInputMonitor, "start", lambda m: monitor.append(m) or m)
    monkeypatch.setattr(UserInputMonitor, "stop", cleanup)
    ask = win.KeyPrompt.ask

    async def receive(self, *a, **kw):
        assert len(monitor) == 1 and monitor[0].confirm_keys
        asyncio.get_running_loop().call_later(0.005, monitor[0].handle, "key_down", win.F8, False)
        return await ask(self, *a, **kw)

    monkeypatch.setattr(win.KeyPrompt, "ask", receive)
    code = asyncio.run(cli._run_async(args, cfg))
    out = capsys.readouterr().out
    assert code == 1 and "result: stopped" in out
    assert out.count("[confirm]") == 1 and "F8 to run once" in out and "F9 to skip" in out
    assert "Check the app" in out and returns(recording.posted) == 1
    typed.assert_not_awaited()
    cleanup.assert_called_once()


def test_window_identity_without_authority_cannot_open_an_approval(neutral_windows):
    neutral_windows.pid = 0
    assert win.foreground_target() is None
    neutral_windows.pid = 42
    neutral_windows.GetWindowThreadProcessId.side_effect = PermissionError()
    assert win.foreground_target() is None


def test_pending_question_cannot_be_answered_after_cancellation():
    async def go():
        question = win.KeyPrompt()
        task = asyncio.create_task(question.ask("question", lambda _: None, lambda: False, 60))
        await asyncio.sleep(0)
        assert question.pending is not None
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert question.pending is None and question.approved is None
        assert not question.answer("user key_down", win.F8, time.monotonic())

    asyncio.run(go())
