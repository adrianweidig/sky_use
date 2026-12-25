"""Local Realtime uses a literal loopback WebSocket only. No audio or live desktop."""

import asyncio
import json
from http import HTTPStatus

import pytest
from websockets.asyncio.server import serve
from websockets.exceptions import InvalidStatus

from freefall.config import Config
from freefall.live import TOOLS, LiveEvent, fallbacks, make_backend
from freefall.live.local_realtime import LocalRealtimeBackend, local_realtime_url, validate_local_realtime
from freefall.types import Frame


def local_config(model: str, url: str) -> Config:
    return Config(
        provider="fake:fixture",
        decider="local",
        stt="off",
        grounder="",
        live_provider=f"local-realtime:{model}",
        base_urls={"local-realtime": url},
    )


@pytest.mark.parametrize(
    "address",
    [
        "",
        None,
        1,
        "http://localhost:9000/v1",
        "http://192.0.2.1:9000/v1",
        "http://127.0.0.1:0/v1",
        "https://[::1]:65536/v1",
        "http://127.0.0.1/v1",
        "ws://127.0.0.1:8000/v1",
        "http://secret@127.0.0.1:9000/v1",
        "http://127.0.0.1:9000/v1?secret",
        "http://127.0.0.1:9000/v1#secret",
        "http://127.0.0.1:9000/v1/other",
        "http://127.0.0.1:9000/v1\n",
    ],
)
def test_invalid_local_bindings_are_refused_without_echo(address):
    with pytest.raises(ValueError) as error:
        local_realtime_url(address)
    assert "secret" not in str(error.value)


def test_model_and_endpoint_are_required_and_never_implicitly_rebound():
    cfg = local_config("one", "https://[::1]:8443/v1/")
    for spec in ("local-realtime", "local-realtime: ", "openai:example"):
        with pytest.raises(ValueError):
            validate_local_realtime(spec, cfg)
    with pytest.raises(ValueError):
        make_backend("local-realtime:model", Config())
    model = make_backend("local-realtime:one", cfg, speak=False)
    assert isinstance(model, LocalRealtimeBackend)
    assert model.name == "local-realtime:one" and fallbacks(model.name) == ()
    cfg.base_urls["local-realtime"] = "http://127.0.0.1:9000/v1"
    assert model.url() == "wss://[::1]:8443/v1/realtime?model=one"
    model.base_url = cfg.base_urls["local-realtime"]
    with pytest.raises(ValueError, match="binding changed"):
        model.url()


def test_loopback_handshake_control_frames_and_tool_result_have_no_key_or_extra_model(monkeypatch):
    # Even a configured proxy must never see the request.
    monkeypatch.setattr("urllib.request.getproxies", lambda: {"ws": "http://127.0.0.1:1"})
    monkeypatch.setattr("urllib.request.proxy_bypass", lambda host: False)

    async def run():
        seen = []

        async def handler(socket):
            seen.append((socket.request.path, socket.request.headers.get("authorization")))
            seen.append(json.loads(await socket.recv()))
            seen.append(json.loads(await socket.recv()))
            await socket.send(
                json.dumps(
                    {
                        "type": "response.output_item.done",
                        "item": {
                            "type": "function_call",
                            "status": "completed",
                            "call_id": "id",
                            "name": "say",
                            "arguments": '{"text":"fixture ready"}',
                        },
                    }
                )
            )
            seen.append(json.loads(await socket.recv()))
            seen.append(json.loads(await socket.recv()))
            await socket.send(json.dumps({"type": "response.done", "response": {"status": "completed"}}))

        async with serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            config = local_config("fixture/name", f"http://127.0.0.1:{port}/v1")
            backend = make_backend("local-realtime:fixture/name", config, speak=False)
            await backend.connect("fixture", TOOLS)
            try:
                # Opaque protocol marker replaces the screen. No JPEG is captured.
                assert await backend.send_frame(Frame(b"fixture", 1, 1, 0.0))
                stream = backend.events()
                assert await anext(stream) == LiveEvent(
                    "tool_call", name="say", call_id="id", args={"text": "fixture ready"}
                )
                await backend.send_tool_result("id", "say", {"ok": True})
                assert await anext(stream) == LiveEvent("turn_complete")
            finally:
                await backend.close()
        assert seen[0] == ("/v1/realtime?model=fixture%2Fname", None)
        assert "transcription" not in seen[1]["session"]["audio"]["input"]
        assert seen[1]["session"]["output_modalities"] == ["text"]
        assert seen[2]["item"]["content"][0]["type"] == "input_image"
        assert seen[3]["item"]["call_id"] == "id" and seen[4]["type"] == "response.create"

    asyncio.run(asyncio.wait_for(run(), 5))


def test_even_a_redirect_to_another_loopback_port_is_refused():
    async def run():
        contacted = []

        async def reject(socket):
            contacted.append(socket.request.path)

        async with serve(reject, "127.0.0.1", 0) as destination:
            target = destination.sockets[0].getsockname()[1]

            def redirect(socket, request):
                reply = socket.respond(HTTPStatus.FOUND, "test redirect")
                reply.headers["Location"] = f"ws://127.0.0.1:{target}/v1/realtime"
                return reply

            async with serve(reject, "127.0.0.1", 0, process_request=redirect) as origin:
                port = origin.sockets[0].getsockname()[1]
                b = LocalRealtimeBackend("fixture", base_url=f"http://127.0.0.1:{port}/v1")
                with pytest.raises(InvalidStatus):
                    await b.connect("fixture", [])
                assert contacted == []

    asyncio.run(asyncio.wait_for(run(), 5))
