"""Synthetic launcher handshakes. No credentials, models or sockets."""

import asyncio
import io
import os

import pytest

from freefall import cli, server
from freefall.config import Config, ConfigError


@pytest.mark.parametrize("line", [b"\n", b"\r\n"])
def test_private_owner_pipe_consumes_one_line_only(line):
    stream = io.BytesIO(b"a" * 64 + line + b"next")
    assert server.read_owner_token_stdin(stream) == "a" * 64
    assert not stream.closed and stream.read() == b"next"


@pytest.mark.parametrize("bad", [b"", b"\n", b"a" * 64, b"a" * 65 + b"\n", b"A" * 64 + b"\n",
                                  b"e" * 63 + b"\xff\n", b"test" * 15 + b"ffff\n"])
def test_invalid_owner_pipe_never_echoes_the_line(bad):
    with pytest.raises(ValueError) as err:
        server.read_owner_token_stdin(io.BytesIO(bad))
    assert "test" not in str(err.value)


@pytest.mark.parametrize("good", [True, False])
def test_cli_accepts_the_pipe_only_without_legacy_fallback(monkeypatch, good):
    stream = io.BytesIO((b"a" * 64 if good else b"short") + b"\n")
    args = cli.build_parser().parse_args(["serve", "--owner-token-stdin"])
    monkeypatch.setattr(server.sys, "stdin", stream)
    monkeypatch.setenv(server.OWNER_TOKEN_ENV, "b" * 64)
    monkeypatch.delenv("FREEFALL_EXIT_WITH_APP", raising=False)
    monkeypatch.setattr("freefall.typed_text.scrub_console", lambda: None)
    monkeypatch.setattr(cli, "_config_from_args", lambda _: Config(provider="fake", decider="local", stt="off"))
    monkeypatch.setattr(cli, "until_terminated", lambda task: task)
    received = []

    async def accept(host, port, cfg, *, owner_token):
        received.append(owner_token)

    monkeypatch.setattr(server, "serve", accept)
    if good:
        cli.cmd_serve(args)
        assert received == ["a" * 64]
    else:
        with pytest.raises(ConfigError):
            cli.cmd_serve(args)
        assert not received
    assert server.OWNER_TOKEN_ENV not in os.environ


def test_direct_serve_always_clears_legacy_environment(monkeypatch):
    monkeypatch.setenv(server.OWNER_TOKEN_ENV, "b" * 64)

    class Seen(Exception):
        pass

    def fake_hub(cfg, *, owner_token):
        assert owner_token == "a" * 64
        assert server.OWNER_TOKEN_ENV not in os.environ
        raise Seen

    monkeypatch.setattr(server, "Hub", fake_hub)
    with pytest.raises(Seen):
        asyncio.run(server.serve("127.0.0.1", 0, Config(), owner_token="a" * 64))
