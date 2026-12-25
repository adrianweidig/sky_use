"""Local typed-decision, System One and binding checks. All clients use MockTransport."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import pytest

from freefall import cli
from freefall.config import Config, ConfigError, load_config
from freefall.decide import get_decider, http_decider as adapter
from freefall.decide.base import MalformedDecision, Question, risk, step_done, target
from freefall.decide.http_endpoint import resolve
from freefall.providers import _http
from freefall.safety import egress
from freefall.server.session import Session
from freefall.types import Frame

BASE = "http://127.0.0.1:8787"
URL = BASE + "/decide"
SPEC = "http:" + URL
CLEF = "Cloudflare/clef-flash"
QUESTION = Question("ready", "predicate", "Is it ready?")
QUESTIONS = [QUESTION, target(["a", "b"]), risk(3)]
FRAME = Frame(b"artificial-image-data", 3, 5, 0)
ANSWERS = {"answers": [
    {"name": "risk", "type": "score", "score": 1.75},
    {"name": "ready", "type": "predicate", "probability": 0.9},
    {"name": "target", "type": "choice", "choice": "b", "probabilities": {"a": 0.1, "b": 0.9}},
]}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.delenv("FREEFALL_HTTP_BASE_URL", raising=False)
    monkeypatch.delenv("FREEFALL_DECIDER", raising=False)
    monkeypatch.setattr("freefall.config.CONFIG_PATHS", [])
    monkeypatch.setattr(adapter, "client", Mock(side_effect=AssertionError("unexpected network")))
    monkeypatch.setenv("FREEFALL_ALLOW_CLEARTEXT_BASE_URL", "1")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid")
    monkeypatch.setenv("FREEFALL_HTTP_API_KEY", "synthetic-secret")


def invoke(decider, handler, questions=QUESTIONS, *, text="A synthetic task", state=None, images=()):
    async def go():
        # Exercise the real pool. Replacing the wrapper with an AsyncClient
        # would hide a missing transport method until a real decision request.
        original = httpx.AsyncClient

        def build(**kwargs):
            assert kwargs["trust_env"] is False
            kwargs["headers"]["authorization"] = "never"
            return original(
                **kwargs, transport=httpx.MockTransport(handler), follow_redirects=True,
                cookies={"session": "synthetic-cookie"},
            )

        with patch.object(adapter, "client", _http.client), patch.object(httpx, "AsyncClient", build):
            try:
                return await decider.decide(questions, text=text, state=state, images=images)
            finally:
                await _http.aclose_all()
    return asyncio.run(go())


def test_typed_question_batch_matches_structured_and_sends_no_picture_or_credentials():
    cfg = load_config(overrides={"provider": "fake", "decider": SPEC})
    assert cli._key_vendor(SPEC) is None and egress.is_local("decider", SPEC, cfg)
    assert egress.check("decider", SPEC, cfg) == SPEC
    assert URL not in str(cfg.public_dict())
    d = get_decider(SPEC, cfg)
    assert d.text_only and d.requires_text_evidence
    seen = []

    def respond(request):
        seen.append(str(request.url))
        assert request.method == "POST"
        assert not {"authorization", "cookie", "proxy-authorization", "x-api-key"} & set(request.headers)
        assert FRAME.jpeg not in request.content and FRAME.data_url().encode() not in request.content
        body = json.loads(request.content)
        assert set(body) == {"text", "state", "questions"}
        assert body["state"] == {"context": "panel"} and body["text"] == "A synthetic task"
        assert body["questions"][1]["options"] == ["a", "b"]
        assert body["questions"][2]["levels"] == 3
        assert [q["type"] for q in body["questions"]] == ["predicate", "choice", "score"]
        return httpx.Response(200, json=ANSWERS)

    result = invoke(d, respond, images=[FRAME], state={"context": "panel"})
    assert seen == [URL]
    assert [a.name for a in result] == ["ready", "target", "risk"]
    assert result[0].probability == 0.9 and result[1].choice == "b" and result[2].score == 1.75
    assert all(a.latency_ms > 0 and a.backend == "http:loopback" for a in result)


def test_two_local_decisions_reuse_a_connection_without_replaying_cookies():
    """Run both the adapter and the pool through a real loopback socket."""
    async def verify():
        peers, requests = [], []

        async def service(reader, writer):
            peers.append(writer.get_extra_info("peername"))
            try:
                while await reader.readline() == b"POST /decide HTTP/1.1\r\n":
                    block = await reader.readuntil(b"\r\n\r\n")
                    headers = httpx.Headers(line.split(b":", 1) for line in block[:-4].split(b"\r\n"))
                    body = await reader.readexactly(int(headers["content-length"]))
                    requests.append((headers, body))
                    data = json.dumps(ANSWERS).encode()
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                                 b"Set-Cookie: fixture=unused; Path=/\r\n"
                                 + f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
                    await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        async with await asyncio.start_server(service, "127.0.0.1", 0) as server:
            spec = f"http:http://127.0.0.1:{server.sockets[0].getsockname()[1]}/decide"
            cfg = load_config(overrides={"provider": "fake", "decider": spec})
            decider = get_decider(spec, cfg)
            with patch.object(adapter, "client", _http.client):
                try:
                    for text in ("first", "second"):
                        result = await decider.decide(QUESTIONS, text=text, state={}, images=[FRAME])
                        assert result[1].choice == "b"
                finally:
                    await _http.aclose_all()
        assert len(peers) == 1
        assert [json.loads(body)["text"] for _, body in requests] == ["first", "second"]
        for headers, body in requests:
            assert not {"authorization", "cookie", "proxy-authorization", "x-api-key"} & set(headers)
            assert FRAME.jpeg not in body and FRAME.data_url().encode() not in body

    asyncio.run(asyncio.wait_for(verify(), timeout=8))


def test_pooled_http_client_does_not_inherit_env_proxies():
    async def verify():
        try:
            assert not _http.client(URL).trust_env
        finally:
            await _http.aclose_all()
    asyncio.run(verify())


@pytest.mark.parametrize("address", [
    "https://example.invalid:8000/x", "http://10.1.1.1:8101", "http://localhost.example:8700",
    "http://localhost:9000/../x", "http://localhost:9000/?token=synthetic-secret",
    "http://127.0.0.1:9000/?", "http://127.0.0.1:9000/#", "http://127.0.0.1:9000//remote",
    "http://user:synthetic-secret@127.0.0.1:9000", "http://127.0.0.1:9000/%2e%2e",
    "http://[::1]:0", "http://[::1]:99443", "http://[::ffff:10.1.1.1]:1234",
    "http://[::1%25bad]:9000", "http://127.0.0.1", "file:///synthetic-secret", "https://localhost:1\\@remote",
    "http://127.0.0.1:8900/a\nb", "http://127.0.0.999:8000", "http://127.0.0.1:8700/model-cloud",
])
def test_untrusted_or_ambiguous_urls_never_reach_a_client(address):
    spec = "http:" + address
    with pytest.raises(ConfigError) as err:
        load_config(overrides={"decider": spec})
    assert "synthetic-secret" not in str(err.value)
    with pytest.raises(ConfigError):
        get_decider(spec, Config())
    assert not egress.is_local("decider", spec, Config(decider=spec))
    adapter.client.assert_not_called()


def test_numeric_ipv6_and_localhost_are_pinned_to_numeric_loopback():
    assert resolve("http://localhost:8787/decide", Config()).url == URL
    assert resolve("https://[::1]:8080/v1/check", Config()).url == "https://[::1]:8080/v1/check"


@pytest.mark.parametrize("allowed", [[], ["*"], ["http"], ["http:http://127.0.0.1:8788/decide"]])
def test_an_mcp_caller_cannot_pick_an_arbitrary_loopback_service(allowed):
    cfg = Config(decider="local", allowed_deciders=allowed)
    with pytest.raises(ValueError) as err:
        egress.check("decider", SPEC, cfg)
    assert URL not in str(err.value)
    assert not egress.is_local("decider", SPEC, cfg)


def test_a_session_never_silently_switches_local_destinations():
    second = "http:http://127.0.0.1:8789/decide"
    cfg = Config(decider=SPEC, allowed_deciders=[second])
    session = SimpleNamespace(cfg=cfg, _http_decider=None)
    d = Session._session_decider(session, SPEC)
    assert Session._session_decider(session, SPEC) is d
    assert egress.check("decider", second, cfg) == second
    with pytest.raises(ValueError):
        Session._session_decider(session, second)
    with pytest.raises(ValueError):
        Session._session_decider(session, second + "-changed")
    adapter.client.assert_not_called()


def test_removing_an_existing_grant_permanently_retires_the_decider():
    cfg = Config(decider=SPEC)
    d = get_decider(SPEC, cfg)
    cfg.decider = "local"
    with pytest.raises(ConfigError):
        d.check_binding()
    cfg.decider = SPEC
    with pytest.raises(MalformedDecision):
        asyncio.run(d.decide([QUESTION], text="again"))
    adapter.client.assert_not_called()


def test_configured_environment_binding_does_not_change_before_the_first_request(monkeypatch):
    monkeypatch.setenv("FREEFALL_HTTP_BASE_URL", BASE)
    cfg = load_config(overrides={"decider": "http:" + CLEF})
    assert BASE not in str(cfg.public_dict())
    monkeypatch.setenv("FREEFALL_HTTP_BASE_URL", "http://127.0.0.1:8800")
    with pytest.raises(ConfigError):
        get_decider(cfg.decider, cfg)
    assert not egress.is_local("decider", cfg.decider, cfg)
    adapter.client.assert_not_called()


def categorical(*weights):
    winner = weights.index(max(weights))
    return dict(
        type="choice", choice=f"C{winner}", confidence=weights[winner],
        probabilities={f"C{i}": value for i, value in enumerate(weights)},
    )


@pytest.mark.parametrize("spec,wire", [
    ("http:" + CLEF, "criteria"),
    ("http:choice:local-model", "choices"),
    ("http:criteria:local-model", "criteria"),
])
def test_clef_wire_shares_the_skyuse_choice_mapping_without_an_image(spec, wire):
    model = CLEF if spec == "http:" + CLEF else "local-model"
    cfg = load_config(overrides={"decider": spec, "base_urls": {"http": BASE + "/v1"}})
    d = get_decider(spec, cfg)

    def serve(request):
        assert request.url == BASE + "/v1/systemone"
        body = json.loads(request.content)
        assert not request.headers.get("authorization") and body["images"] == []
        assert body["model"] == model
        assert body["state"]["text"] == "A synthetic task"
        assert body["state"]["context"] == {"open": "sample"}
        questions = body["questions"]
        assert set(questions) == {"Q0", "Q1", "Q2"}
        if wire == "criteria":
            assert questions["Q0"]["criteria"] == {"C0": "No", "C1": "Yes"}
            assert questions["Q1"]["criteria"]["C1"] == "b"
        else:
            assert questions["Q0"]["choices"] == [
                {"value": "C0", "description": "No"}, {"value": "C1", "description": "Yes"},
            ]
        rows = {"Q0": categorical(0.1, 0.9), "Q1": categorical(0.1, 0.9), "Q2": categorical(0.05, 0.15, 0.8)}
        return httpx.Response(200, json={"model": model, "answers": rows})

    result = invoke(d, serve, state={"open": "sample"}, images=[FRAME])
    assert result[0].probability == 0.9 and result[1].choice == "b" and result[2].score == pytest.approx(1.75)


@pytest.mark.parametrize("spec", ["http:laya", "http:jev:local-model"])
def test_jev_predicate_choice_and_score_share_one_local_request(spec):
    cfg = Config(decider=spec, base_urls={"http": BASE})
    model = spec.split(":")[-1]

    def serve(request):
        body = json.loads(request.content)
        assert body["questions"]["ready"]["type"] == "noul"
        assert body["questions"]["target"]["criteria"] == {"a": "a", "b": "b"}
        assert "images" not in body and body["model"] == model
        return httpx.Response(200, json={"model": model, "answers": {
            "ready": {"type": "noul", "noul": 0.83},
            "target": {"type": "choice", "choice": "a"},
            "risk": {"type": "score", "score": 1.5},
        }})

    result = invoke(get_decider(spec, cfg), serve)
    assert result[0].probability == 0.83 and result[1].choice == "a" and result[2].score == 1.5


@pytest.mark.parametrize("mismatch", [None, "another-model"])
def test_system_one_requires_the_selected_model_identity(mismatch):
    cfg = Config(decider="http:" + CLEF, base_urls={"http": BASE})
    with pytest.raises(MalformedDecision):
        invoke(get_decider(cfg.decider, cfg), lambda r: httpx.Response(200, json={
            "model": mismatch, "answers": {"Q0": categorical(0.1, 0.9)},
        }), [QUESTION])


def test_a_named_decider_needs_one_explicit_loopback_base_even_if_cleartext_is_allowed(monkeypatch):
    spec = "http:" + CLEF
    for url in ("", "http://example.invalid:8000", BASE + "/wrong", "https://127.0.0.1:8000/?x"):
        with pytest.raises(ConfigError):
            load_config(overrides={"decider": spec, "base_urls": {"http": url}})
    monkeypatch.setenv("FREEFALL_HTTP_BASE_URL", BASE)
    assert load_config(overrides={"decider": spec}).decider == spec
    with pytest.raises(ConfigError):
        load_config(overrides={"decider": spec, "base_urls": {"http": BASE + "/v1"}})


def test_mid_request_rebinding_discards_the_reply_and_retires_the_adapter(monkeypatch):
    monkeypatch.setenv("FREEFALL_HTTP_BASE_URL", BASE)
    d = get_decider("http:" + CLEF, Config())

    def rebound(request):
        monkeypatch.setenv("FREEFALL_HTTP_BASE_URL", "http://127.0.0.1:9800")
        return httpx.Response(200, json={"model": CLEF, "answers": {"Q0": categorical(0.1, 0.9)}})

    with pytest.raises(MalformedDecision):
        invoke(d, rebound, [QUESTION])
    monkeypatch.setenv("FREEFALL_HTTP_BASE_URL", BASE)
    with pytest.raises(ConfigError):
        d.check_binding()
    with pytest.raises(MalformedDecision):
        asyncio.run(d.decide([QUESTION], text="again"))
    adapter.client.assert_not_called()


@pytest.mark.parametrize("payload", [
    b"not-json", b'{"answers":[]}', b'{"answers":{}}',
    b'{"answers":[{"name":"ready","type":"predicate","probability":2}]}',
    b'{"answers":[{"name":"ready","type":"predicate","probability":NaN}]}',
    b'{"answers":[{"name":"ready","type":"predicate","probability":true}]}',
    b'{"answers":[{"name":"ready","type":"score","probability":0.8}]}',
    b'{"answers":[{"name":"other","type":"predicate","probability":0.8}]}',
    b'{"answers":[{"name":"ready","type":"predicate","probability":0,"probability":1}]}',
    b'{"error":"synthetic-private","answers":[{"name":"ready","type":"predicate","probability":1}]}',
    b" " * (adapter.MAX_BYTES + 1),
], ids=["not-json", "empty", "wrong-shape", "range", "nan", "bool", "type", "name", "duplicate", "error", "size"])
def test_invalid_or_oversized_replies_are_private(payload):
    with pytest.raises(MalformedDecision) as err:
        invoke(get_decider(SPEC), lambda r: httpx.Response(200, content=payload), [QUESTION])
    assert "synthetic-private" not in str(err.value) and URL not in str(err.value)


def test_redirect_never_posts_again_or_accepts_the_redirect_reply():
    seen = []

    def redirect(request):
        seen.append(str(request.url))
        return httpx.Response(307, headers={"location": "https://example.invalid/"}, json=ANSWERS)

    with pytest.raises(MalformedDecision):
        invoke(get_decider(SPEC), redirect)
    assert seen == [URL]


def test_transport_errors_are_distinct_from_unusable_answers_and_cancellation_stays_cancelled():
    def offline(request):
        raise httpx.ConnectError("synthetic-private")

    def cancelled(request):
        raise asyncio.CancelledError()

    with pytest.raises(ConnectionError) as err:
        invoke(get_decider(SPEC), offline)
    assert "synthetic-private" not in str(err.value)
    with pytest.raises(asyncio.CancelledError):
        invoke(get_decider(SPEC), cancelled)


def test_unusable_or_image_only_evidence_does_not_send_any_request():
    d = get_decider(SPEC)
    assert asyncio.run(d.decide([])) == []
    for q, text, state in (
        (QUESTION, " ", None),
        (step_done(), "Look", None),
        (risk(3), "test", {"invalid_json_data": FRAME.jpeg}),
        (risk(3), "a" * adapter.MAX_BYTES, None),
    ):
        with pytest.raises(MalformedDecision):
            asyncio.run(d.decide([q], text=text, state=state, images=[FRAME]))
    adapter.client.assert_not_called()
