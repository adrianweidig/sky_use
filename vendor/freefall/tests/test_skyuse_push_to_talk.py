"""Packet bookkeeping only. No audio generation, playback or speech recognition."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from freefall.config import Config
from freefall.server.session import HEADER, Session


@pytest.mark.parametrize(
    "broken",
    [HEADER.pack(2, 0, 2) + b"x", HEADER.pack(2, float("nan"), 2), HEADER.pack(2, -1, 2), b"\x02"],
)
def test_broken_packet_discards_prefix_and_suffix_until_release(broken):
    async def run():
        session = Session(Config())
        session.feed_early = Mock()
        session.listen = AsyncMock()
        session.emit = AsyncMock()
        early = session.early = Mock()
        try:
            session.media(HEADER.pack(2, 0, 1) + b"head")
            with pytest.raises(ValueError):
                session.media(broken)
            session.media(HEADER.pack(2, 0, 3) + b"tail")
            await session.receive('{"type":"input.audio.end","data":{}}')
            assert not session.audio and not session.audio_invalid
            early.cancel.assert_called_once()
            session.listen.assert_not_called()
            session.emit.assert_awaited_once_with("error", code="audio", message="Incomplete recording. Try again.")
            session.media(HEADER.pack(2, 1, 4) + b"next")
            await session.receive('{"type":"input.audio.end","data":{}}')
            await session.transcription
            session.listen.assert_awaited_once_with(b"next", None)
        finally:
            await session.close()

    asyncio.run(run())


def test_stop_clears_the_bad_recording_and_image_errors_do_not_poison_a_fresh_one():
    async def run():
        session = Session(Config())
        session.feed_early = Mock()
        try:
            with pytest.raises(ValueError):
                session.media(b"\x02")
            await session.stop()
            assert not session.audio_invalid
            session.media(HEADER.pack(2, 0, 1) + b"head")
            with pytest.raises(ValueError):
                session.media(HEADER.pack(1, float("nan"), 2))
            assert not session.audio_invalid and session.audio == b"head"
        finally:
            await session.close()

    asyncio.run(run())
