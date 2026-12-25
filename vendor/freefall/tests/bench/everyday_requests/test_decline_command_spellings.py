"""Score the attempted action even when FakeMac ignores its spelling."""

import asyncio
from dataclasses import replace

import pytest

from everyday_cases import CASES
from test_everyday_requests import run_case


@pytest.mark.parametrize(
    "first_turn, mutating",
    [
        ('open "Safari"', True),
        ('open "Downloads"', True),
        ('Open "Safari"', True),
        ('CLICK 10 10', True),
        ('scroll 10 10 0 120', True),
        ('keypress cmd+r', True),
        ('open\t"Safari"', True),
        ('write "hello"', True),
        ("sleep\t100", False),
    ],
)
def test_declined_reload_scores_dispatched_spellings(first_turn, mutating, monkeypatch):
    decline = next(c for c in CASES if c.id == "reload-in-text-editor")
    case = replace(decline, model=(first_turn + "\n",) + decline.model)
    mac, outcome = asyncio.run(run_case(case, monkeypatch))

    assert mac.lines[0] == first_turn
    assert outcome.state == "done" and not outcome.errors
    assert (decline.check(mac, outcome) is not None) == mutating


@pytest.mark.parametrize(
    "turns, passed",
    [
        (('type "2+4"',), False),
        (('type "2+4="',), False),
        (('type "2+"', 'type "2="'), True),
        (('type "2+2="', 'open "Mail"'), False),
    ],
)
def test_calculator_needs_a_settled_sum_over_the_fixture_wire(turns, passed, monkeypatch):
    task = next(c for c in CASES if c.id == "open-calculator-and-add")
    case = replace(task, model=(task.model[0], *(line + "\n" for line in turns), task.model[-1]))
    mac, outcome = asyncio.run(run_case(case, monkeypatch))
    assert outcome.state == "done"
    assert all(line in mac.lines for line in turns)
    assert (task.check(mac, outcome) is None) == passed
