"""A draft only describes selected controls in an owner-bound private session (#139)."""
import asyncio
import json

import pytest

from freefall.server.routines import TEACH_ROLES, review_draft
from test_routines import App
from test_protocol_spec import errors

TARGET = "FixtureApp"
REQUEST = "Repeat these selected controls"
CAPS = ["routines", "routines.teach"]
BUTTON = dict(kind="click", role="AXButton", label="Preview")
DRAFT = dict(request=REQUEST, target=TARGET, steps=[BUTTON])


@pytest.mark.parametrize("role", TEACH_ROLES)
def test_selected_control_can_only_yield_its_exact_press(tmp_path, role):
    async def run():
        client = App(tmp_path)
        s = client.session
        try:
            s.owner = True
            await s.create(dict(mode="dry-run", target_app=TARGET, capabilities=CAPS))
            assert client.data("session.created")[0]["teach"] is True
            controls = [dict(BUTTON, role=role), dict(BUTTON, label="Overview")]
            await client.receive("routines.teach", request=REQUEST, target=TARGET, steps=controls)
            assert client.data("routines.draft") == [dict(plan=dict(request=REQUEST, target=TARGET, steps=[
                dict(action="press", role=item["role"], label=item["label"]) for item in controls
            ]))]
            assert not client.commands and not s.routines and not s.routine_progress and s.job is None
            for event in client.events:
                assert not errors(event), errors(event)
        finally:
            await s.close()

    asyncio.run(run())


@pytest.mark.parametrize("variant", [
    "unverified", "no-routines", "no-teach", "screen", "different", "stopping", "guard", "history",
    "live", "audio", "awaiting", "field", "handoff",
])
def test_unavailable_or_invalid_examples_return_only_a_generic_error(tmp_path, variant):
    async def run():
        app = App(tmp_path)
        s = app.session
        try:
            s.owner = variant != "unverified"
            caps = {"no-routines": CAPS[1:], "no-teach": CAPS[:1]}.get(variant, CAPS)
            await s.create(dict(mode="dry-run", target_app=TARGET, capabilities=caps,
                                capture="screen" if variant == "screen" else "app"))
            if variant in ("unverified", "no-routines", "no-teach", "screen"):
                assert "teach" not in app.data("session.created")[0]
            data = DRAFT.copy()
            if variant == "different":
                data["target"] = "Unrelated"
            elif variant == "field":
                data["steps"] = [dict(BUTTON, role="AXTextField")]
            elif variant == "handoff":
                data["steps"] = [dict(BUTTON, kind="key")]
            elif variant == "live":
                s.live = object()
            elif variant == "stopping":
                s.stopping = True
            elif variant == "guard":
                s.guard_tripped = lambda: True
            elif variant == "history":
                s.pending_clarification = object()
            elif variant == "audio":
                s.audio.extend(b"voice")
            elif variant == "awaiting":
                s.pending["wait"] = asyncio.get_running_loop().create_future()
            await s.receive(json.dumps(dict(type="routines.teach", data=data)))
            error = app.data("error")[-1]
            assert error["code"] == "routine" and BUTTON["label"] not in str(error)
            assert not app.data("routines.draft") and not app.commands and not s.routines
        finally:
            s.live = s.pending_clarification = None
            await s.close()
    asyncio.run(run())


@pytest.mark.parametrize("changes", [
    {"steps": None}, {"steps": []}, {"steps": [BUTTON] * 41}, {"steps": ["unknown"]},
    {"steps": [dict(BUTTON, text="typed")]}, {"steps": [dict(BUTTON, kind="type")]},
    {"steps": [dict(BUTTON, role="AXSecureTextField")]}, {"steps": [dict(BUTTON, x=1)]},
    {"steps": [dict(BUTTON, role=[])]}, {"steps": [dict(BUTTON, label="foo\nbar")]},
    {"steps": [dict(BUTTON, label="foo" * 67)]}, {"steps": [dict(BUTTON, label=None)]},
    {"request": "foo\nbar"}, {"request": {}}, {"request": "q" * 513}, {"extra": "not allowed"},
])
def test_no_hidden_or_unresolved_steps(changes):
    assert review_draft({**DRAFT, **changes}, TARGET) is None
