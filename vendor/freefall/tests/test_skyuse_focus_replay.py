"""Synthetic, fully in-memory command acknowledgements for SkyUse #2210 and #2648."""
import asyncio
import time

import pytest

from brain_host import as_brain_host
from freefall.config import Config
from freefall.providers.fake import FakeProvider
from freefall.server.session import Session
from freefall.types import Frame

FIELD = dict(role="AXTextField", title="Address and search bar")
SAMPLE = 'type "sample"'
CLICK = "click 16 24"


def simulate(
    monkeypatch, replies, *, target=None, front="Editor", mode="drive", field=FIELD, bundle=None,
    reports=True, planning=None, during=None, after=None, last_check=None, task="Use the selected control",
):
    """Drive the real planner and wire gate. The fake client records only synthetic lines."""
    as_brain_host(monkeypatch, "macos")
    monkeypatch.setenv("FREEFALL_FAKE_ANSWERS", '{"risk":0.01,"step_done":1.0}')
    s = Session(Config(provider="ollama:fixture", decider="fake", log_sessions=False))
    s.local, s.platform = False, "macos"
    s.mode, s.consent, s.modes = mode, True, {"dry-run", "background", "drive"}
    s.target_app, s.capture_mode = target, "app" if target else "screen"
    s.ring.push(Frame(b"synthetic", 120, 80, 0))
    sent, asked = [], []

    def report(app, focus=field, command=None):
        if not reports:
            return
        s.state = {"held": []}
        if app:
            s.state["frontmost_app"] = app
            if bundle:
                s.state["frontmost_bundle"] = bundle
        if focus:
            s.state["ax_focus"] = dict(focus)
            if command:
                s.state["ax_focus"]["after_cmd"] = command
        # The next synthetic report has already passed the client's AX lag interval.
        s.state_t = time.monotonic() + 1

    report(front)

    class Planner(FakeProvider):
        async def stream(self, *args, **kwargs):
            if planning:
                planning(report, len(sent), s)
            async for delta in super().stream(*args, **kwargs):
                yield delta

    async def emit(kind, **data):
        if kind == "computer.safety.started" and during:
            during(report, len(sent), s)

    async def label(value, *args, **kwargs):
        if last_check and value == "Working" and s.cmd_id is not None:
            last_check(report, len(sent), s)

    async def request(key, kind, timeout, **data):
        if kind == "confirm.request":
            asked.append(data["summary"])
            return False
        if kind == "ax.query":
            return {"elements": []}
        assert kind == "computer.commands", kind
        line = data["cmds"][0]["line"]
        sent.append(line)
        if after:
            after(report, line, key)
        else:
            report(s.state.get("frontmost_app"), command=key)
        if line.startswith("open "):
            return {"ok": True, "observed": {"open": "app", "opened_app": "Viewer"}}
        return {"ok": True}

    async def run():
        s.emit, s.request, s.label = emit, request, label
        try:
            brain = s.brain(planning=True, model=Planner(script=replies))
            brain.cfg.replan_check = brain.cfg.verify_done = False
            brain.cfg.max_turns = len(replies)
            brain.cfg.app_response_timeout_s = .01
            brain.cfg.early_done_threshold = None
            return await asyncio.wait_for(brain.run(task), 5)
        finally:
            await s.close()

    result = asyncio.run(run())
    return result, [v for v in sent if not v.startswith(("done", "say"))], asked


@pytest.mark.parametrize("when", ["planning", "during", "last_check"])
@pytest.mark.parametrize("new_front", ["Canvas", None])
def test_unexpected_switch_with_pending_action_cannot_edit_another_app(monkeypatch, new_front, when):
    result, sent, _ = simulate(
        monkeypatch, [CLICK + '\ndone "saved"\n'],
        task="Save the neutral sample", **{when: lambda report, count, s: report(new_front)},
    )
    assert sent == []
    assert result.status == "stopped" and "foreground app" in result.summary


def test_same_display_name_with_different_bundle_is_a_switch(monkeypatch):
    def switch(report, count, session):
        session.state["frontmost_bundle"] = "example.other"

    result, sent, _ = simulate(monkeypatch, [CLICK + '\ndone "saved"\n'], bundle="example.editor", during=switch)
    assert sent == []
    assert result.status == "stopped" and "foreground app" in result.summary


@pytest.mark.parametrize("front", ["Editor Preview", None])
def test_private_app_must_match_even_if_the_wrong_app_was_already_in_front(monkeypatch, front):
    result, sent, _ = simulate(monkeypatch, [CLICK + '\ndone "saved"\n'], target="Editor", front=front)
    assert sent == []
    assert result.status == "stopped" and "shared app" in result.summary


def test_private_state_no_longer_names_target_in_the_next_turn(monkeypatch):
    def hide(report, line, key):
        report(None, None, key)

    result, sent, _ = simulate(monkeypatch, [SAMPLE + "\n", CLICK + '\ndone "saved"\n'], target="Editor", after=hide)
    assert sent == [SAMPLE]
    assert result.status == "stopped" and "shared app" in result.summary


def test_authorized_open_can_transfer_an_unbound_session(monkeypatch):
    def follow(report, line, key):
        report("Viewer", command=key)

    result, sent, _ = simulate(
        monkeypatch, ['open "Viewer"\n' + CLICK + '\ndone "shown"\n'],
        after=follow, task="Open Viewer and select the sample",
    )
    # A transport acknowledgment is not visual proof of the effect.
    assert result.status in ("done", "unverified")
    assert sent == ['open "Viewer"', CLICK]


def test_wrong_app_after_a_named_open_is_not_a_valid_target(monkeypatch):
    def unrelated(report, line, key):
        report("Viewer Preview", command=key)

    result, sent, _ = simulate(
        monkeypatch, ['open "Viewer"\n' + CLICK + '\ndone "shown"\n'],
        after=unrelated, task="Open Viewer and select the sample",
    )
    assert sent == ['open "Viewer"']
    assert result.status != "done"


@pytest.mark.parametrize("mode, front", [("background", "Other"), ("dry-run", None), ("drive", None)])
def test_background_and_clients_without_front_reports_keep_their_own_binding(monkeypatch, mode, front):
    # The window-scoped Pilot adapter checks the window directly and does not send client.state.
    result, sent, _ = simulate(
        monkeypatch, [CLICK + '\ndone "selected"\n'], target="Editor", mode=mode, front=front, reports=mode != "drive",
    )
    assert result.status in ("done", "unverified")
    assert sent == [CLICK]


def test_same_address_field_retry_is_not_inserted_twice_or_submitted(monkeypatch):
    result, sent, _ = simulate(
        monkeypatch, [SAMPLE + "\n", SAMPLE + '\npress return\ndone "typed"\n'], task="Enter sample once",
    )
    assert sent == [SAMPLE]
    assert result.status == "stopped" and "already acknowledged" in result.summary
    assert "sample" not in result.summary


@pytest.mark.parametrize("replies, expected", [
    ([SAMPLE + "\n" + SAMPLE + '\ndone "twice"\n'], [SAMPLE, SAMPLE]),
    ([SAMPLE + "\n", "press tab\n" + SAMPLE + '\ndone "two fields"\n'], [SAMPLE, "press tab", SAMPLE]),
    ([SAMPLE + "\n", 'type "more"\ndone "added"\n'], [SAMPLE, 'type "more"']),
])
def test_an_explicit_second_insertion_or_a_new_edit_is_preserved(monkeypatch, replies, expected):
    _, sent, _ = simulate(monkeypatch, replies, task="Fill both entries as directed")
    assert sent == expected


def test_ordinary_editor_keeps_its_normal_repetition_policy(monkeypatch):
    _, sent, _ = simulate(
        monkeypatch, [SAMPLE + "\n", SAMPLE + '\ndone "written"\n'], field={"role": "AXTextArea", "title": "Draft"},
    )
    assert sent == [SAMPLE, SAMPLE]


def test_return_to_the_same_address_bar_still_runs_once(monkeypatch):
    _, sent, asked = simulate(monkeypatch, [SAMPLE + '\npress return\ndone "done"\n'])
    assert sent == [SAMPLE, "press return"]
    assert asked == []


def test_return_with_lost_focus_is_never_sent_silently(monkeypatch):
    def blur(report, line, key):
        report("Editor", None, key)

    _, sent, asked = simulate(monkeypatch, [SAMPLE + '\npress return\ndone "done"\n'], after=blur)
    assert sent == [SAMPLE]
    assert any("focused element is unknown" in prompt for prompt in asked)


@pytest.mark.parametrize("replacement", [None, {"role": "AXTextArea", "title": "Message"}])
def test_focus_loss_during_last_label_cancels_previously_safe_return(monkeypatch, replacement):
    def lose_focus(report, count, session):
        if count == 1:
            report("Editor", replacement)

    result, sent, _ = simulate(monkeypatch, [SAMPLE + '\npress return\ndone "done"\n'], last_check=lose_focus)
    assert sent == [SAMPLE]
    assert result.status == "stopped" and "focused field changed" in result.summary


def test_private_open_cannot_switch_outside_the_bound_app(monkeypatch):
    result, sent, _ = simulate(monkeypatch, ['open "Viewer"\n' + CLICK + '\ndone "selected"\n'], target="Editor")
    assert sent == []
    assert result.status != "done"
