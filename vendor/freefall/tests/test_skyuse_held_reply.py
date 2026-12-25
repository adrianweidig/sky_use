"""A complete reply can race the verdict on a previous scroll (#2033)."""

import asyncio
from unittest.mock import patch

import pytest

from freefall.brain.loop import LineParser
from test_brain import make


async def _race(reply, *, score=0.8, stop=False, unfinished=False, timeout=False, truncated=False, interrupt=False):
    brain, provider, _, decider = make(
        ["scroll 30 20 0 32\n", reply, 'say "New screen?"\n'], dry_run=False, app_response_timeout_s=0.01, max_turns=2
    )
    ready = asyncio.Event()
    flush = LineParser.flush
    stream = provider.stream

    def parsed(parser):
        lines = flush(parser)
        if len(provider.calls) == 2:
            ready.set()  # handle() and the clean end marker run before the next await
        return lines

    async def replies(*args, **kwargs):
        async for part in stream(*args, **kwargs):
            yield part
        if len(provider.calls) == 2:
            if unfinished:
                ready.set()
                await asyncio.Future()
            provider.timing.truncated = truncated

    async def judge():
        await asyncio.wait_for(ready.wait(), timeout=2)
        assert not brain.said
        if stop:
            brain.killswitch.trigger("Esc twice")
        if interrupt:
            brain.interrupted.set()
        if timeout:
            brain.cfg.max_seconds = 0
        return score

    with patch.object(LineParser, "flush", parsed), patch.object(provider, "stream", replies), patch.object(
        brain, "_early_done", judge
    ):
        result = await asyncio.wait_for(brain.run("How many entries?"), timeout=4)
    verified_again = sum("step_done" in call["questions"] for call in decider.calls)
    return result, brain.said, verified_again


@pytest.mark.parametrize("score", [0.79, 0.8, 1.0])
@pytest.mark.parametrize("verb", ["answer", "say"])
def test_complete_answer_is_delivered_once(verb, score):
    reply = f'{verb} "Two entries"\ndone "Checked the list"'
    result, said, checked = asyncio.run(_race(reply, score=score))
    assert (result.status, result.summary, said) == ("done", "Checked the list", ["Two entries"])
    assert checked == (1 if score < 0.8 else 0)
    assert result.verified_p == (0.9 if score < 0.8 else score)
    assert [t.command for t in result.timings] == ["scroll 30 20 0 32", *reply.splitlines()]


def test_delivered_question_requires_input():
    result, said, checked = asyncio.run(_race('say "Which list?"\n'))
    assert (result.status, result.summary, said, checked) == ("asked", "Which list?", ["Which list?"], 0)


def test_interrupted_question_is_replanned_instead_of_delivered_or_marked_done():
    result, said, _ = asyncio.run(_race('say "Old screen?"\n', interrupt=True))
    assert (result.status, result.summary, said) == ("asked", "New screen?", ["New screen?"])


@pytest.mark.parametrize(
    ("reply", "flags", "expected"),
    [
        ('say "Which list?"\n', {"stop": True}, "stopped"),
        ('say "Which list?"\n', {"timeout": True}, "timeout"),
        ('say "Which list?"\n', {"unfinished": True}, "done"),
        ('say "Which list?"\n', {"truncated": True}, "done"),
        ('say "Which list?"\nbadverb\n', {}, "done"),
        ('say "Which list?"\nclick 99999 5\n', {}, "done"),
        ('say "Which list?"\n<think>unfinished\n', {}, "done"),
        ('answer "Two"\ndone "Counted"\nclick 10 10\n', {}, "done"),
        ('answer "Two"\nscroll 10 20 0 32\ndone "More"\n', {}, "done"),
        ('scroll 10 20 0 32\ndone "More"\n', {}, "done"),
    ],
)
def test_stop_and_incomplete_or_mixed_replies_never_release_queued_commands(reply, flags, expected):
    result, said, checked = asyncio.run(_race(reply, **flags))
    assert (result.status, said, checked) == (expected, [], 0)
    assert [t.command for t in result.timings] == ["scroll 30 20 0 32"]
