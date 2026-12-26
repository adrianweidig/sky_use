"""Session-private, offline speech kernels. No recording, output device or desktop here.

ONNX can hold Python's interpreter lock for several hundred milliseconds while
opening a graph. Keep that cold work away from the microphone and Esc loop.
Only the owning Studio session has handles to these anonymous pipes.
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import subprocess
import sys
import threading

_HEADER = 4096
_PCM = 16000 * 2 * 21
_VOICE = 44100 * 2 * 25
_TEXT = 16384


def _send(pipe, fields, data=b""):
    header = json.dumps([len(data), *fields], ensure_ascii=True, separators=(",", ":")).encode() + b"\n"
    if len(header) > _HEADER:
        raise ValueError
    pipe.write(header)
    if data:
        pipe.write(data)
    pipe.flush()


def _receive(pipe, limit):
    header = pipe.readline(_HEADER + 1)
    if not header:
        raise EOFError
    if len(header) > _HEADER or not header.endswith(b"\n"):
        raise ValueError
    packet = json.loads(header)
    if type(packet) is not list or not 2 <= len(packet) <= 8:
        raise ValueError
    size, *args = packet
    if type(size) is not int or not 0 <= size <= limit:
        raise ValueError
    data = pipe.read(size) if size else b""
    if len(data) != size:
        raise ValueError
    return args, data


class Worker:
    """One serialized stream. A lost or cancelled reply invalidates the entire stream."""

    def __init__(self):
        from .studio_bound_planner import local_environment

        self.job = self.spec = None
        self.busy = False
        path = Path(__file__).resolve()
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-B", "-X", "utf8", path],
            cwd=path.parent, env=local_environment(), close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        if sys.platform == "win32":
            from .studio_process import _WindowsJob
            try:
                self.job = _WindowsJob(self.process, linked=True)
            except Exception:
                self.close()
                raise

    def close(self):
        proc, self.process = self.process, None
        if proc is None:
            return
        if self.job:
            self.job.close(terminate=True)
        if proc.poll() is None:
            with suppress(OSError):
                proc.kill()
        with suppress(OSError, subprocess.TimeoutExpired):
            proc.wait(timeout=.5)
        for pipe in (proc.stdin, proc.stdout):
            with suppress(OSError):
                pipe.close()

    async def _exchange(self, fields, payload=b"", *, response=0):
        proc = self.process
        if self.busy or proc is None:
            raise OSError("speech_worker_unavailable")

        def transfer():
            _send(proc.stdin, fields, payload)
            if response:
                return _receive(proc.stdout, response)
        self.busy = True
        try:
            async with asyncio.timeout(30):
                return await asyncio.to_thread(transfer)
        except BaseException:
            self.close()
            raise
        finally:
            self.busy = False

    async def render(self, text, voice, ui):
        from .live_voice import safe_line
        from .speech_cache import Reply
        if voice.mode == "off" or not safe_line(text, 240):
            return None
        fields = ["render", text, voice.name, voice.lang(ui), voice.rate, voice.volume]
        args, data = await self._exchange(fields, response=_VOICE)
        if args == ["silent"] and not data:
            return None
        if args != ["reply"] or not data or len(data) % 2:
            self.close()
            raise ValueError
        return Reply(data, 44100)

    async def preload(self, spec):
        # One-way. The interpreter can start recording while the model loads.
        if self.spec is not None:
            raise ValueError
        await self._exchange(["warm", spec])
        self.spec = spec

    async def transcribe(self, spec, pcm, rate, language):
        if self.spec is None or spec != self.spec or rate != 16000 or not 0 < len(pcm) <= _PCM or len(pcm) % 2:
            raise ValueError
        args, data = await self._exchange(["decode", language], pcm, response=_TEXT)
        if args != ["text"]:
            self.close()
            raise ValueError
        return data.decode("utf8")


def _serve(source, sink):
    """No executable names, file paths, plug-ins or network URLs in this protocol."""
    from skydive_pipeline.live_voice import Voice
    from skydive_pipeline.studio_commands import BUNDLED_STT

    spec = None
    while True:
        try:
            fields, audio = _receive(source, _PCM)
        except EOFError:
            return
        match fields:
            case ["render", text, name, lang, rate, volume] if not audio:
                from skydive_pipeline import neural_speech
                voice = Voice(name=name, language=lang, rate=rate, volume=volume)
                try:
                    reply = neural_speech.render(text, voice, lang, threading.Event())
                except Exception:
                    reply = None
                if reply is None:
                    _send(sink, ["silent"])
                else:
                    _send(sink, ["reply"], reply.pcm)
                del reply
            case ["warm", selected] if not audio and spec is None and selected in BUNDLED_STT:
                from freefall.audio import local_speech
                spec = selected
                local_speech._run(spec, None)
            case ["decode", language] if spec and audio and not len(audio) % 2 and type(language) is str:
                text = local_speech._run(spec, audio, 16000, language)
                _send(sink, ["text"], text.encode("utf8"))
                del text
            case _:
                raise ValueError
        del fields, audio


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        _serve(sys.stdin.buffer, sys.stdout.buffer)
    except Exception:
        raise SystemExit(1) from None
