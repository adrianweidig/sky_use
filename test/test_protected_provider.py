"""Synthetic vLLM SSE only. Real sockets, keys and desktop access are unnecessary."""
import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
from skydive_pipeline import protected_provider as pp
from skydive_pipeline.studio_local_endpoint import Target

try:
    import httpx
    from freefall.providers.base import Frame, Message, ProviderError, blip_delay
except ModuleNotFoundError as exc:
    if str(exc.name).startswith("freefall"):
        raise
    raise unittest.SkipTest("The optional companion Python is required.") from exc


BASE = "http://127.0.0.1:8000/v1"
MODEL = "mistral-5-nano"
TASK = [Message("user", "Synthetic prompt")]
HEADERS = {"content-type": "text/event-stream; charset=utf-8"}
END = b"data: [DONE]\r\n\r\n"


def event(content=None, *, model=MODEL, reason=None, **extra):
    choice = dict(index=0, delta=dict(content=content, **extra), finish_reason=reason)
    return b"data: " + json.dumps(dict(model=model, choices=[choice])).encode() + b"\r\n\r\n"


def usage(model=MODEL, tokens=3000, thinking=2998):
    value = dict(prompt_tokens=21, completion_tokens=tokens,
                 completion_tokens_details=dict(reasoning_tokens=thinking))
    return b"data: " + json.dumps(dict(model=model, choices=[], usage=value)).encode() + b"\n\n"


STOP = event(reason="stop")
FIRST = event("point 10 20\n")
VALID = FIRST + STOP + END


class Pieces(httpx.AsyncByteStream):
    def __init__(self, *parts):
        self.parts = parts
        self.closed = False

    async def __aiter__(self):
        for item in self.parts:
            if isinstance(item, Exception):
                raise item
            yield item

    async def aclose(self):
        self.closed = True


class ProtectedTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.target = Target("vllm", BASE, MODEL)
        self.credentials = Mock(return_value="fixture-value")
        self.planner = pp.provider(self.target, self.credentials)
        self.requests = []
        self.response = lambda: httpx.Response(200, headers=HEADERS, content=VALID)
        client = httpx.AsyncClient

        def handle(request):
            self.requests.append(request)
            return self.response()

        def isolated(**options):
            return client(transport=httpx.MockTransport(handle), **options)

        self.factory = self.enterContext(patch.object(httpx, "AsyncClient", side_effect=isolated))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected connection")))
        self.enterContext(patch("freefall.redact.configured_secrets", return_value=[]))
        self.enterContext(patch("freefall.redact.proxy_passwords", return_value=[]))

    async def rejected(self, planner=None, messages=TASK, **kwargs):
        seen = []
        with self.assertRaises(ProviderError) as caught:
            async for text in (planner or self.planner).stream(messages, **kwargs):
                seen.append(text)
        self.assertEqual(seen, [])
        error = caught.exception
        self.assertEqual(str(error), "Protected local planner request failed.")
        self.assertIsNone(error.__context__)
        self.assertIsNone(error.__cause__)
        self.assertFalse(error.retryable)
        self.assertIsNone(blip_delay(error))

    async def test_bound_route_fresh_credentials_and_complete_content_only(self):
        self.credentials.side_effect = ["fixture-first", "fixture-second"]
        response = (b": keepalive\n\n" + event(role="assistant") + event(reasoning_content="never show")
                    + event("point ") + event("10 20\n", reason="stop") + usage() + END)
        for key in ("fixture-first", "fixture-second"):
            pieces = Pieces(response[:17], response[17:-6], response[-6:])
            self.response = lambda: httpx.Response(200, headers=HEADERS, stream=pieces)
            stream = self.planner.stream(TASK, images=(Frame(b"jpg", 3, 1, 0),), max_tokens=600)
            self.assertEqual(await anext(stream), "point ")
            self.assertTrue(pieces.closed)
            self.assertEqual([part async for part in stream], ["10 20\n"])
            request = self.requests[-1]
            self.assertEqual((request.method, str(request.url)), ("POST", BASE + "/chat/completions"))
            self.assertEqual(request.headers["Authorization"], "Bearer " + key)
            self.assertEqual(request.headers["Accept-Encoding"], "identity")
            self.assertNotIn("cookie", request.headers)
            self.assertNotIn(key.encode(), request.content)
            self.assertNotIn(key, repr(vars(self.planner)))
            self.assertNotIn("authorization", self.planner.headers())
            body = json.loads(request.content)
            self.assertEqual((body["model"], body["max_tokens"], body["reasoning_effort"]), (MODEL, 4096, "low"))
            self.assertTrue(body["stream"])
            image, text = body["messages"][-1]["content"]
            self.assertEqual(image["image_url"]["url"], "data:image/jpeg;base64,anBn")
            self.assertEqual(text["text"], TASK[0].content)
            self.assertIs(self.factory.call_args.kwargs["trust_env"], False)
            self.assertIs(self.factory.call_args.kwargs["follow_redirects"], False)
            self.assertEqual(self.planner.timing.thinking_tokens, 2998)
            self.assertIsNotNone(self.planner.timing.done_at)
        self.assertEqual(self.credentials.call_args_list, [call(self.target)] * 2)
        self.assertEqual(len(self.requests), 2)

    async def test_probe_and_other_model_keep_their_own_budget(self):
        for model, budget in ((MODEL, 4096), ("fixture/vision", 64)):
            planner = pp.provider(Target("vllm", BASE, model), self.credentials, probe=True)
            body = event("0429", model=model, reason="stop") + END
            self.response = lambda: httpx.Response(200, headers=HEADERS, content=body)
            self.assertEqual([c async for c in planner.stream(TASK, max_tokens=budget)], ["0429"])
            payload = json.loads(self.requests[-1].content)
            self.assertEqual(payload["max_tokens"], budget)
            self.assertEqual(payload.get("reasoning_effort"), "low" if model == MODEL else None)

    async def test_invalid_or_changed_bindings_never_resolve_credentials(self):
        invalid = [Target("openai-compatible", BASE, MODEL), Target("vllm", BASE, ""),
                   Target("vllm", BASE.replace("8000", "8001"), MODEL),
                   Target("vllm", BASE.replace("/v1", "/other/v1"), MODEL), object()]
        for item in invalid:
            with self.assertRaises(ValueError):
                pp.provider(item, self.credentials)
        for attr, value in (("model", "different"), ("base_url", "https://example.invalid/v1"),
                            ("vendor", "openai-compatible"), ("name", "vllm:different")):
            with patch.object(self.planner, attr, value):
                await self.rejected()
        object.__setattr__(self.target, "model", "different")
        await self.rejected()
        self.credentials.assert_not_called()
        self.factory.assert_not_called()

    async def test_invalid_inputs_and_credential_errors_do_not_start_http(self):
        await self.rejected(max_tokens=0)
        await self.rejected(messages=[Message("user", [{"type": "image_url"}])])
        with patch.object(pp, "_REQUEST_LIMIT", 4):
            await self.rejected()
        self.credentials.assert_not_called()
        for key in (None, "", "a b", "a\rb", "a\nb", "a\x7f", "ü", "z" * 8193):
            self.credentials.return_value = key
            await self.rejected()
        self.credentials.side_effect = OSError("private fixture-value")
        await self.rejected()
        self.factory.assert_not_called()

    async def test_http_status_redirects_and_wrong_formats_are_terminal(self):
        for status in (201, 204, 301, 302, 307, 308, 401, 429, 503):
            headers = dict(HEADERS, location="https://example.invalid/fixture")
            self.response = lambda: httpx.Response(status, headers=headers, content=VALID)
            await self.rejected()
        self.assertEqual(len(self.requests), 9)
        for headers in ({}, {"content-type": "application/json"}, dict(HEADERS, **{"content-encoding": "br"})):
            self.response = lambda: httpx.Response(200, headers=headers, stream=Pieces(VALID))
            await self.rejected()

    async def test_any_bad_late_event_discards_the_earlier_command(self):
        for tail in (b"", END, STOP, STOP + END + FIRST, STOP + event("extra") + END,
                     event(model="different", reason="stop") + END, STOP + usage("different") + END,
                     event(reason="length") + END, event(reason="tool_calls") + END,
                     event(tool_calls=[{}]) + STOP + END, event(42) + STOP + END,
                     b'data: {"error":"private fixture-value"}\n\n' + STOP + END,
                     b'data: {"model":"wrong",' + STOP[7:] + END, b"data: {bad}\n" + STOP + END,
                     b"data: \xff\n" + STOP + END, STOP + usage(tokens=5000, thinking=0) + END):
            with self.subTest(tail=tail[:60]):
                self.response = lambda: httpx.Response(200, headers=HEADERS, content=FIRST + tail)
                await self.rejected()

    async def test_bounded_body_and_whole_stream_or_nothing(self):
        for body in (event(reasoning_content="private") + STOP + END,
                     event("fixture-") + event("value") + STOP + END):
            self.response = lambda: httpx.Response(200, headers=HEADERS, content=body)
            await self.rejected()
        for body in (Pieces(VALID, OSError("private fixture-value")), Pieces(VALID, b" " * 480)):
            self.response = lambda: httpx.Response(200, headers=HEADERS, stream=body)
            with patch.object(pp, "_REPLY_LIMIT", len(VALID) + 1):
                await self.rejected()
            self.assertTrue(body.closed)

    async def test_deadline_and_cancellation(self):
        async def block(request):
            await asyncio.Event().wait()

        with patch.object(httpx.MockTransport, "handle_async_request", side_effect=block), \
                patch.object(pp, "_DEADLINE", 0.01):
            await self.rejected()
        self.credentials.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await anext(self.planner.stream(TASK))


if __name__ == "__main__":
    unittest.main()
