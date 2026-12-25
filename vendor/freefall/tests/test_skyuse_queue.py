"""Follow-up requests require the original context and a private owner connection."""
import asyncio
import os

import pytest

from freefall.config import Config
from freefall.server.session import Session
from freefall.tasks.queue import follow_up, open_queue_store
from test_protocol_spec import FakeWS
from test_task_queue import session


def test_no_queue_key_without_owner(tmp_path):
    async def run():
        s = Session(Config(data_dir=str(tmp_path)), FakeWS())
        try:
            with pytest.raises(ValueError, match="queue unavailable"):
                await s.create(dict(mode="dry-run", modes=[], capabilities=["task.queue"], queue_key="c"*32))
            assert s.queue is None and not (tmp_path/"queues").exists()
        finally:
            await s.close()

    asyncio.run(run())


@pytest.mark.parametrize("word", ["after that,", "dann", "ensuite", "después", "depois", "然后，"])
def test_explicit_followups_in_studio_languages(word):
    assert follow_up(word + " browse") == "browse"
    assert follow_up("document " + word + " browse") is None


@pytest.mark.skipif(os.name != "posix", reason="POSIX modes")
def test_private_queue_permissions_and_no_link(tmp_path):
    queue = open_queue_store(str(tmp_path), "c" * 32)
    queue.close()
    folder = tmp_path / "queues"
    target, = folder.glob("*.sqlite")
    assert folder.stat().st_mode & 0o777 == 0o700
    assert target.stat().st_mode & 0o777 == 0o600
    target.rename(tmp_path / "other")
    target.symlink_to(tmp_path / "other")
    with pytest.raises(PermissionError):
        open_queue_store(str(tmp_path), "c" * 32)


@pytest.mark.parametrize("change", ["url", "fallback", "permission", "display", "guard", "wait"])
def test_explicit_resume_cannot_cross_the_original_scope(monkeypatch, change):
    async def run():
        async with session(monkeypatch) as (s, models):
            s.queue_control(s.queue, "queue.add", {"text":"review the summary"})
            assert s.queue.paused
            original = s.queue.pending()
            if change == "url":
                monkeypatch.setenv("FREEFALL_OPENAI_BASE_URL", "https://example.invalid")
            elif change == "fallback":
                s.cfg.fallback = ["fake:offline"]
            elif change == "permission":
                s.confirmations = not s.confirmations
            elif change == "display":
                s.display += 1
            elif change == "guard":
                s.note_frames_held("hold")
            elif change == "wait":
                s.acting = True
            try:
                s.resume_queue()
            except ValueError:
                pass
            finally:
                s.acting = False
            assert not models and s.job is None and s.queue.paused and s.queue.pending() == original

    asyncio.run(run())
