"""#135. Real parser/brain/gate, synthetic local Chrome and app transports only."""

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from brain_host import as_brain_host
from freefall import cli
from freefall.act import browser
from freefall.commands import Command, Rejected, parse_line
from freefall.config import CWD_CONFIG_UNTRUSTED, Config, ConfigError, load_config
from freefall.decide.fake import FakeDecider
from freefall.elements import parse_table
from freefall.providers.fake import FakeProvider
from freefall.server.dispatch import WireSink
from freefall.server.session import Session
from freefall.types import DisplayGeometry, Frame

TAB = "2B" * 16
APP = "FixtureBrowser"
ORIGIN = "http://127.0.0.1:8082"
PORT = 56789
NEXT = dict(role="button", name="Next", box=[50, 50, 70, 28], editable=False, disabled=False)
SEARCH = dict(role="searchbox", name="Search", box=[50, 8, 160, 35], editable=True, disabled=False)


class Page:
    """No browser. This mock understands only the exact static isolated-world protocol."""

    def __init__(self):
        self.methods = []
        self.requests = []
        self.document = dict(width=540, height=222, doc=12345678, rows=[NEXT, SEARCH])
        self.action = {"dispatched": True}
        self.closed = False
        self.response = None
        self.replies = []

    async def send(self, raw):
        msg = json.loads(raw)
        method, args = msg["method"], msg["params"]
        self.methods.append(method)
        if method == "Page.createIsolatedWorld":
            assert args["frameId"] == TAB and set(args) == {"frameId", "worldName"}
            result = {"executionContextId": 15}
        else:
            assert method == "Runtime.callFunctionOn"
            assert args["executionContextId"] == 15
            assert args["functionDeclaration"] == browser._PAGE
            request = args["arguments"][0]["value"]
            self.requests.append(request)
            assert request["origin"] == ORIGIN
            result = {"result": {"value": {
                "read": self.document, "check": {"current": True}
            }.get(request["op"], self.action)}}
        self.response = json.dumps({"id": msg["id"], "result": result})

    async def recv(self):
        return self.replies.pop(0) if self.replies else self.response

    async def close(self):
        self.closed = True


class OwnerApp:
    authorized = True

    def __init__(self):
        self.events = []

    async def send(self, text):
        event = json.loads(text)
        self.events.append(event)
        if event["type"] == "confirm.request":
            self.session.pending[event["data"]["confirm_id"]].set_result(self.authorized)
        assert event["type"] != "computer.commands"


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(browser.tempfile, "gettempdir", lambda: str(tmp_path))
    profile = tmp_path / ("skyuse-browser-" + "a" * 32)
    profile.mkdir(mode=0o700)
    marker = profile / "DevToolsActivePort"
    marker.write_bytes(f"{PORT}\nunsupported-second-line".encode())
    marker.chmod(0o600)
    monkeypatch.setattr(browser, "_socket", AsyncMock(return_value=Page()))
    return dict(profile=str(profile), port=PORT, target_id=TAB, origin=ORIGIN,
                target_app=APP, expires_at=int(time.time()) + 600, allow_input=True)


def session(settings, *, drive=False):
    cfg = Config(provider="ollama:fixture" if drive else "fake", decider="local", stt="off", browser_lane=settings,
                 data_dir=str(Path(settings["profile"]).parent), max_turns=2, app_response_timeout_s=0.01)
    app = OwnerApp()
    s = Session(cfg, ws=app)
    app.session = s
    s.owner, s.capture_mode, s.target_app = True, "app", APP
    s.mode = "drive" if drive else "dry-run"
    s.modes = {"drive", "dry-run"}
    s.consent = drive
    return s


def frame(s):
    f = Frame(b"not-a-real-jpeg", 1024, 640, s.clock.now(), display=DisplayGeometry(1, 0, 0, 1024, 640, 1.0))
    s.ring.push(f)
    return f


def toml(settings):
    return 'provider="fake"\ndecider="local"\n[browser_lane]\n' + "".join(
        f"{k} = {json.dumps(v)}\n" for k, v in settings.items()
    )


def test_trusted_config_no_ambient_grant(tmp_path, monkeypatch, settings):
    assert not Config().browser_lane
    assert "browser_lane" in CWD_CONFIG_UNTRUSTED
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "freefall.toml"
    path.write_text(toml(settings), encoding="utf-8")
    monkeypatch.setenv("FREEFALL_BROWSER_LANE", "127.0.0.1:9222")
    assert not load_config().browser_lane
    monkeypatch.setattr("freefall.config.CONFIG_PATHS", [path])
    with pytest.raises(ConfigError, match="explicitly selected"):
        load_config()
    cfg = load_config(path)
    assert cfg.browser_lane == settings
    assert all(v not in repr(cfg.public_dict()) + repr(cfg) for v in (TAB, ORIGIN, "skyuse-browser-"))
    assert cfg.public_dict()["browser_lane"] is True
    for cmd in ("run", "bench", "mcp"):
        with pytest.raises(ConfigError, match="owner session"):
            cli._config_from_args(SimpleNamespace(config=path, cmd=cmd))
    browser._socket.assert_not_called()


@pytest.mark.parametrize("change", [
    {"profile": "."}, {"profile": "Default"}, {"profile": "/tmp/existing"}, {"port": True}, {"port": 80},
    {"port": 65536}, {"target_id": ""}, {"target_id": TAB + "?a=1"}, {"target_id": 1},
    {"target_app": " "}, {"target_app": "App\nName"}, {"allow_input": "yes"},
    {"expires_at": False}, {"host": "127.0.0.1"}, {"cookie": "invalid"}, {"origin": None},
    {"origin": "http://fixture.invalid"}, {"origin": "https://a@fixture.invalid"},
    {"origin": "https://fixture.invalid/"}, {"origin": "https://fixture.invalid?q"},
    {"origin": "https://fixture.invalid#id"}, {"origin": "https://fixture.invalid:443"},
    {"origin": "http://127.0.0.1.example:7890"}, {"origin": "http://127.0.0.1:65536"},
    {"origin": "data:,fixture"}, {"origin": "file:///test"}, {"origin": "chrome://version"},
])
def test_bad_grant_never_connects(settings, change):
    with pytest.raises(browser.BrowserLaneError, match="Invalid"):
        browser.Grant.parse(settings | change)
    browser._socket.assert_not_called()


def test_explicit_canonical_https_origin_validates_offline(settings):
    grant = browser.Grant.parse(settings | {"origin": "https://fixture.invalid"})
    assert grant.origin == "https://fixture.invalid"
    browser._socket.assert_not_called()


@pytest.mark.parametrize("problem", [
    "not-owner", "wrong-app", "screen", "no-input", "no-consent", "confirmations-off", "background", "guide", "held",
    "live", "expired", "too-long", "missing", "substituted", "external-decider", "external-planner",
])
def test_refuse_before_socket(settings, problem):
    s = session(settings, drive=True)
    marker = Path(settings["profile"]) / "DevToolsActivePort"
    if problem == "not-owner":
        s.owner = False
    elif problem == "wrong-app":
        s.target_app = "Other"
    elif problem == "screen":
        s.capture_mode = "screen"
    elif problem == "no-input":
        del settings["allow_input"]
    elif problem == "no-consent":
        s.consent = False
    elif problem == "confirmations-off":
        s.confirmations = False
    elif problem == "background":
        s.mode = "background"
        s.cfg.provider = "fake:demo"  # scripted actions only belong to a dry run here
    elif problem == "guide":
        s.mode = "guide"
    elif problem == "held":
        s.state["held"] = ["cmd"]
    elif problem == "live":
        s.live = object()
    elif problem == "expired":
        settings["expires_at"] = int(time.time()) - 1
    elif problem == "too-long":
        settings["expires_at"] = int(time.time()) + 3700
    elif problem == "missing":
        marker.unlink()
    elif problem == "substituted":
        marker.write_bytes(b"2000\n")
    elif problem == "external-decider":
        s.cfg.decider = "gemini-decision"
    elif problem == "external-planner":
        s.cfg.provider = "openai:fixture"
    with pytest.raises(browser.BrowserLaneError):
        browser.bind(s)
    browser._socket.assert_not_called()


def test_no_proxy_redirect_or_discovery(settings, monkeypatch):
    original = browser._Direct
    failure = OSError("simulated redirect")
    assert original.process_redirect(None, failure) is failure
    kwargs = {}
    monkeypatch.setattr(browser, "_Direct", lambda u, **kw: kwargs.update(uri=u, **kw))
    _original_socket(browser.Grant.parse(settings))
    assert kwargs["uri"] == f"ws://127.0.0.1:{PORT}/devtools/page/{TAB}"
    assert kwargs["proxy"] is None and kwargs["compression"] is None


_original_socket = browser._socket


def test_native_rows_cannot_claim_page_origin():
    row = dict(n=1, role="AXButton", x=1, y=2, w=6, h=7, source="page")
    genuine = dict(n=2, role="AXButton", title="Visible", x=12, y=2, w=6, h=7)
    t = parse_table(dict(frame_seq=1, table="fixture", frame=[100, 100], elements=[row, genuine], page_only=True))
    # A forged page row must not become an ordinary actionable native button.
    assert not t.page_only and t.get(1) is None
    assert t.get(2)["title"] == "Visible" and "source" not in t.get(2)


def test_only_safe_labels_and_numbers_reach_planner(settings):
    async def run():
        s = session(settings)
        page = browser._socket.return_value
        page.document["rows"] = [
            NEXT | {"value": "hidden", "href": "hidden"},
            NEXT | {"name": "Password"}, NEXT | {"role": "unsupported"},
            SEARCH | {"name": "Se\u200barch"}, NEXT | {"name": "Other", "disabled": True},
        ]
        lane = browser.bind(s)
        table = await lane.read(frame(s), lambda: False)
        assert len(table) == 3 and table.get(2)["title"] == "Search"
        assert not any(word in repr(table) for word in ("Password", "hidden", ORIGIN, TAB))
        assert not table.get(1)["can_type"] and table.get(2)["can_type"]
        assert all("(page)" in line and "@" not in line for line in table.lines())
        for line in ("press #3", "focus #3", 'type #1 "Text"', 'type "Text"', "press enter", "click 1 2",
                     'open "Other"', "scroll down", "inspect menu", "press #4", "point #1", "call x.y {}"):
            assert isinstance(parse_line(line, elements=table, calls=True), Rejected), line
        assert isinstance(parse_line("press #1", elements=table.visible([])), Rejected)
        for line in ("press #1", "focus #2", 'type #2 "Example"'):
            cmd = parse_line(line, elements=table)
            assert isinstance(cmd, Command)
            assert not await lane.act(cmd, s.ring.newest(), lambda: False)
        assert [r["op"] for r in page.requests] == ["read"]
        await lane.close()
        assert page.closed

    asyncio.run(run())


@pytest.mark.parametrize("event", ["stop", "hold", "mode", "expiry", "target", "app", "owner", "model",
                                  "stale", "forged", "changed-profile", "navigation", "wrong-context", "malformed"])
def test_any_binding_loss_stops_without_a_native_retry(settings, event):
    async def run():
        s = session(settings, drive=True)
        page = browser._socket.return_value
        lane = browser.bind(s)
        f = frame(s)
        table = await lane.read(f, lambda: False)
        cmd = parse_line("press #1", elements=table)
        if event == "hold":
            s.note_frames_held("private field")
        elif event == "mode":
            s.mode = "dry-run"
        elif event == "expiry":
            lane.deadline = 0
        elif event == "target":
            settings["target_id"] = "D" * 32
        elif event == "app":
            s.target_app = "Other"
        elif event == "owner":
            s.owner = False
        elif event == "model":
            s.cfg.decider = "fake"
        elif event == "stale":
            cmd.args["table"] = "another"
        elif event == "forged":
            cmd.args["element"] = dict(table.get(1), title="Another")
        elif event == "changed-profile":
            (Path(settings["profile"]) / "DevToolsActivePort").write_bytes(b"8077\n")
        elif event == "navigation":
            page.action = None
        elif event == "wrong-context":
            page.replies.append('{"id": 3,"error":"mocked context lost with sensitive detail"}')
        elif event == "malformed":
            page.replies.append("sensitive detail")
        with pytest.raises(browser.BrowserLaneError) as err:
            await lane.act(cmd, f, lambda: event == "stop")
        assert "sensitive" not in str(err.value)
        assert len(page.requests) == (2 if event in {"navigation", "wrong-context", "malformed"} else 1)
        assert lane.revoked
        with pytest.raises(browser.BrowserLaneError):
            await lane.read(f, lambda: False)
        assert browser._socket.await_count == 1
        await lane.close()
        assert all(e["type"] != "computer.commands" for e in s.ws.events)

    asyncio.run(run())


def test_stop_after_connect_posts_no_request(settings, monkeypatch):
    s = session(settings)
    lane = browser.bind(s)
    page = Page()

    async def connect(grant):
        s.stopping = True
        return page

    monkeypatch.setattr(browser, "_socket", connect)
    with pytest.raises(browser.BrowserLaneError):
        asyncio.run(lane.read(frame(s), lambda: s.stopping))
    asyncio.run(lane.close())
    assert page.closed and not page.methods


def test_reloaded_document_requires_new_session(settings):
    async def run():
        s = session(settings)
        page = browser._socket.return_value
        lane = browser.bind(s)
        await lane.read(frame(s), lambda: False)
        page.document["doc"] += 1
        with pytest.raises(browser.BrowserLaneError):
            await lane.read(frame(s), lambda: False)
        assert lane.revoked
        await lane.close()

    asyncio.run(run())


def test_actions_are_bounded_data_in_a_fixed_world(settings):
    async def run():
        s = session(settings, drive=True)
        page = browser._socket.return_value
        f = frame(s)
        lane = browser.bind(s)
        table = await lane.read(f, lambda: False)
        sink = WireSink(s)
        sink.browser = lane
        s.cmd_id = "c_000000000001"  # normally assigned by SessionBrain._start_cmd
        for line in ("press #1", "focus #2", 'type #2 "Example (text) €"'):
            cmd = parse_line(line, elements=table)
            result = await sink.execute(cmd, f)
            assert result.error is None and result.observed == {"via": "page", "dispatched": True}
        assert [r["op"] for r in page.requests] == ["read", "press", "focus", "type"]
        assert [r["slot"] for r in page.requests[1:]] == [0, 1, 1]
        assert page.requests[-1]["text"] == "Example (text) €"
        assert "Example (text)" not in browser._PAGE
        assert browser._socket.await_count == 1
        assert (await sink.execute(parse_line("click 1 1"), f)).error
        assert (await WireSink(s).execute(parse_line("press #1", elements=table), f)).error
        await lane.close()

    asyncio.run(run())


@pytest.mark.parametrize("mode,allowed", [("drive", True), ("drive", False), ("background", True)])
def test_owner_task_keeps_gate_and_never_uses_screens_or_native_input(settings, monkeypatch, allowed, mode):
    as_brain_host(monkeypatch, "linux")

    async def run():
        s = session(settings, drive=True)
        s.ws.authorized = allowed
        s.cfg.provider = "ollama:fixture"
        s.cfg.fallback = ["openai:fixture"]
        s.cfg.risk_fast_path = False
        page = browser._socket.return_value
        page.document["rows"] = [NEXT | {"name": "Send"}]
        fake = FakeProvider(script=['press #1\ndone "reviewed"\n', 'done "reviewed"\n'])
        detector = FakeDecider({"risk": 1.0})
        detector.decide = AsyncMock(wraps=detector.decide)
        monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: fake)
        monkeypatch.setattr("freefall.server.session.get_decider", lambda *_: detector)
        await s.create(dict(mode=mode, modes=[mode], target_app=APP, capture="app",
                            platform="linux", drive_consent=mode == "drive"))
        assert not browser._socket.called
        frame(s)
        await s.receive(json.dumps(dict(type="input.text.append", data={"text": "Press Send on the fixture."})))
        await asyncio.wait_for(s.job, timeout=4)
        await s.close()
        assert fake.calls and all(call["images"] == 0 for call in fake.calls)
        context = repr(fake.calls[0]["messages"])
        assert "Send" in context and "(page)" in context and TAB not in context and ORIGIN not in context
        assert detector.decide.called and all(not c.kwargs.get("images") for c in detector.decide.call_args_list)
        events = [event["type"] for event in s.ws.events]
        assert events.count("confirm.request") == 1 and "computer.commands" not in events, events
        assert [r["op"] for r in page.requests].count("press") == int(allowed)
        assert any(r["op"] == "check" for r in page.requests) is allowed
        assert page.closed
        errors = [e["data"]["code"] for e in s.ws.events if e["type"] == "error"]
        assert errors == ([] if allowed else ["stopped"])

    asyncio.run(run())


def test_owner_only_no_other_commands_and_no_tools(settings):
    async def run():
        s = session(settings)
        await s.create(dict(mode="dry-run", target_app=APP))
        assert not browser._socket.called
        for operation in ("observe", "act", "decide", "run_task", "set_mode"):
            with pytest.raises(ValueError, match="private"):
                await s.call(operation)
        with pytest.raises(ValueError, match="owner app"):
            await s.start("Task from elsewhere", user=False)
        with pytest.raises(ValueError, match="original local models"):
            s.brain(planning=True, provider="openai:another")
        with pytest.raises(ValueError):
            s.brain()
        with pytest.raises(ValueError):
            await s.live_start()
        for kind in ("watch.control", "answer.insert", "input.audio.end", "routines.teach"):
            with pytest.raises(ValueError):
                await s.receive(json.dumps({"type": kind, "data": {}}))
        b = s.brain(planning=True)
        assert b.elements is None and b.tools is None and b.pointer is None and not b.fallback_providers
        assert not browser._socket.called
        await s.close()

    asyncio.run(run())


def test_tab_changed_before_done_never_reports_a_success(settings):
    async def run():
        s = session(settings)
        f = frame(s)
        sink = WireSink(s)
        sink.browser = browser.bind(s)
        await sink.browser.read(f, lambda: False)
        browser._socket.return_value.replies.append('{"id":3,"result":{"result":{"value":null}}}')
        result = await sink.execute(parse_line('done "Reviewed"'), f)
        assert result.error and sink.browser.revoked and result.posted_t is None
        await sink.browser.close()

    asyncio.run(run())


def test_malformed_page_cannot_fall_back_to_native_actions(settings):
    async def run():
        s = session(settings)
        browser._socket.return_value.document["rows"] = [NEXT | {"box": [1, 2, "3", 4]}]
        lane = browser.bind(s)
        with pytest.raises(browser.BrowserLaneError):
            await lane.read(frame(s), lambda: False)
        assert lane.revoked and lane.table is None
        assert (await WireSink(s).execute(parse_line("click 1 1"), s.ring.newest())).error
        await lane.close()

    asyncio.run(run())


def test_symlink_marker_rejected(settings):
    marker = Path(settings["profile"]) / "DevToolsActivePort"
    original = marker.with_name("fixture")
    marker.rename(original)
    try:
        marker.symlink_to(original)
    except OSError:
        pytest.skip("test account cannot create a symlink")
    with pytest.raises(browser.BrowserLaneError):
        browser.bind(session(settings))
    browser._socket.assert_not_called()
