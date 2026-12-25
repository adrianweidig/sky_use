"""Fixture labels can arrive late in either client. A late read is a miss (#2511)."""

import asyncio
from types import SimpleNamespace

import pytest

from freefall import bench_live as bench


@pytest.mark.parametrize("client", ["headless", "overlay"])
@pytest.mark.parametrize("delay", [None, "result-label", "opened-label"])
def test_only_completed_observations_can_score(client, delay, monkeypatch):
    observed = []
    now = 30.0
    clock = SimpleNamespace(now=lambda: now)
    monkeypatch.setattr(bench, "time", SimpleNamespace(monotonic=clock.now))

    async def read_label(ident):
        nonlocal now
        observed.append(ident)
        now += 1.25 if delay == ident else 0.125
        return {"result-label": bench.EXPECT_SEARCH, "opened-label": bench.EXPECT_OPEN}[ident]

    runner = bench.Bench(None, freefall=None, fixture=None, out_dir=None)
    runner.read_label = read_label
    result = bench.RunResult("planner", 1, client)
    asyncio.run(runner._verify_labels(result, clock, SimpleNamespace(tripped=False), 1.0))
    assert result.ok == (delay is None)
    assert result.search_done == (None if delay == "result-label" else 30.125)
    assert result.verified == (None if delay else 30.25)
    assert observed == (["result-label"] if delay == "result-label" else ["result-label", "opened-label"])
    row, = bench.summary([result])
    assert row["runs"] == 1
    assert row["failed_runs"] == ([1] if delay else [])
    assert row["success_rate"] == (0.0 if delay else 1.0)
