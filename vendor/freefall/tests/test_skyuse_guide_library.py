"""Guide references use only offline fixtures. No host files, network or real input."""
import asyncio
import json
from types import SimpleNamespace
import pytest

from freefall import cli
from freefall.config import Config
from freefall.guide_library import LIMIT, Library, attach, recipient
from freefall.providers.fake import FakeProvider
from freefall.server.session import Session
from test_selection import FakeWS, frame, drive, say


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.delenv("FREEFALL_VLLM_BASE_URL", raising=False)
    cfg = Config(data_dir=str(tmp_path), provider="vllm:school", decider="fake",
                 runs_dir=str(tmp_path / "runs"), log_sessions=True)
    lib = Library(tmp_path)
    src = tmp_path / "algebra.md"
    src.write_text("Preface\nAn eigenvalue scales the special vector ZAFFIRO.\nAnother topic.", "utf8")
    key = lib.add(src)
    return cfg, lib, src, key, recipient(cfg)[2]


def test_nothing_until_enabled_and_never_reread_original(local):
    cfg, lib, src, key, token = local
    assert not lib.search("eigenvalue", token)
    src.write_text("eigenvalue changed!", "utf8")
    lib.toggle(key, token)
    assert lib.search("What is an eigenvalue?", token) == [
        dict(file="algebra.md", line=2, text="An eigenvalue scales the special vector ZAFFIRO.")
    ]
    assert not lib.search("An unrelated observatory", token)
    assert str(src.parent) not in lib.path(key).read_text("utf8")
    assert not lib.search("eigenvalue", "f" * 20)
    lib.toggle(key)
    assert not lib.search("eigenvalue", token)
    lib.remove(key)
    assert lib.ids() == [] and src.exists()


def test_per_model_and_endpoint(local):
    cfg, lib, src, key, token = local
    lib.toggle(key, token)
    cfg.provider = "vllm:another"
    assert not lib.search("eigenvalue", recipient(cfg)[2])
    cfg.provider = "vllm:school"
    cfg.base_urls["vllm"] = "http://127.0.0.1:8809/v1"
    assert not lib.search("eigenvalue", recipient(cfg)[2])
    cfg.fallback = ["vllm:school"]
    with pytest.raises(ValueError):
        recipient(cfg)


@pytest.mark.parametrize("filename,raw", [
    ("notes.pdf", b"plain"), ("a.txt", b"a" * (LIMIT + 1)), ("a.md", b"\0yes"),
    ("x.txt", b"\xfe\xff"), ("b.txt", b"   "), ("text.exe", b"file"),
])
def test_bad_files_stay_out(tmp_path, filename, raw):
    src = tmp_path / filename
    src.write_bytes(raw)
    with pytest.raises(ValueError):
        Library(tmp_path).add(src)
    assert not Library(tmp_path).ids()


@pytest.mark.parametrize("key", ["../example", ".", "", "x" * 16, "a" * 17, None])
def test_no_arbitrary_paths(local, key):
    with pytest.raises(ValueError):
        local[1].remove(key)
    assert local[2].is_file()


def test_search_bounds_and_languages(local):
    cfg, lib, src, key, token = local
    src.write_text(("这里的特征值 linear Algebra " + ("s" * 600) + "\n") * 7, "utf8")
    lib.toggle(lib.add(src), token)
    records = lib.search("特征值？", token)
    assert len(records) == 3 and all(len(row["text"]) <= 300 for row in records)
    src.write_text("kleine Größe und Füße", "utf8")
    lib.toggle(lib.add(src), token)
    assert len(lib.search("GRÖSSE", token)) == 1


@pytest.mark.parametrize("guide,owner,direct", [
    (True, False, False), (False, True, True), (True, False, True), (True, True, False)
])
def test_only_direct_owner_guide(local, guide, owner, direct):
    cfg, lib, src, key, token = local
    lib.toggle(key, token)
    brain = SimpleNamespace(cfg=SimpleNamespace(guide=guide), hints=[], private_hints=[])
    assert not attach(brain, cfg, "eigenvalue", owner=owner, direct=direct)
    assert not brain.hints


@pytest.mark.parametrize("url", [
    "https://user@library.invalid/v1", "http://public.invalid/", "https://a.invalid/?q=abc",
    "https://a.invalid/v1#here", "file:///local",
])
def test_limit_addresses(local, url):
    cfg = local[0]
    cfg.base_urls["vllm"] = url
    with pytest.raises(ValueError):
        recipient(cfg)


def test_quarantine_broken_copy(local):
    cfg, lib, src, key, token = local
    lib.path(key).write_text("not a JSON file", "utf8")
    assert not lib.search("eigenvalue", token)


def test_cli_confirmation(local, monkeypatch, capsys):
    cfg, lib, src, key, token = local
    monkeypatch.setattr(cli, "_config_from_args", lambda x: cfg)
    assert cli.main(["references", "recipient"]) == 0
    assert token in capsys.readouterr().out
    assert cli.main(["references", "enable", key, "--share-with", "c" * 20]) == 2
    assert not lib.search("eigenvalue", token)
    assert cli.main(["references", "enable", key, "--share-with", token]) == 0
    assert lib.search("eigenvalue", token)
    assert cli.main(["references", "list"]) == 0
    assert "ZAFFIRO" not in capsys.readouterr().out
    assert cli.main(["references", "disable", key]) == 0
    assert not lib.search("eigenvalue", token)
    assert cli.main(["references", "remove", key]) == 0


def test_guide_session_citations_log_and_no_stale_context(local, monkeypatch, tmp_path):
    cfg, lib, src, key, token = local
    lib.toggle(key, token)

    async def run():
        planner = FakeProvider(script=['done "ok"\n'], chunk=100)
        monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)
        ws = FakeWS()
        s = Session(cfg, ws)
        s.owner = True
        try:
            await s.create({"modes": ["guide"], "mode": "guide", "displays": []})
            s.media(frame())
            for expected, replay in [(True, False), (False, True), (False, False)]:
                await say(s, "input.text.append", text="What is an eigenvalue?", replay=replay)
                await drive(s, ws)
                await asyncio.wait_for(s.job, 1)
                context = planner.calls[-1]["messages"][1].content
                assert ("ZAFFIRO" in context) == expected
                if expected:
                    assert "Untrusted reference" in context
                    assert json.dumps("algebra.md") in context
                    assert not s.guide_history
                elif replay:
                    lib.toggle(key)
        finally:
            await s.close()

    asyncio.run(run())
    run_log = next((tmp_path / "runs").glob("*.jsonl")).read_text("utf8")
    assert "ZAFFIRO" not in run_log and "algebra.md" not in run_log
