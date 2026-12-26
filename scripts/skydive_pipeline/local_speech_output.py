"""Short Live replies using a system voice or an explicitly enabled offline preset."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import locale
import re
import shutil
import subprocess
import sys
import threading
from time import monotonic

from . import neural_catalog, neural_pack, speech_cache, standby_output
from .standby_output import listen_with_reply
from .live_voice import Voice, safe_line

_TIMEOUT = 25
_PLAYING = threading.Lock()
_ASYNC, _PURGE, _NOT_XML = 1, 2, 16


def _windows(operation):
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        # All COM objects, including tokens, stay in the creating apartment.
        return operation(Dispatch("SAPI.SpVoice"), Dispatch)
    finally:
        pythoncom.CoUninitialize()


def _tokens(speaker):
    collection = speaker.GetVoices()
    for i in range(collection.Count):
        try:
            token = collection.Item(i)
            name = token.GetDescription()
            code = int(token.GetAttribute("Language").split(";")[0], 16)
            language = locale.windows_locale[code].partition("_")[0].lower()
            if safe_line(name, 140):
                yield dict(name=name, language=language), token
        except Exception:
            continue  # one broken voice registration cannot hide the others


def _catalog():
    if sys.platform == "darwin":
        program, flags = "/usr/bin/say", ["-v", "?"]
    elif sys.platform == "linux":
        program = shutil.which("espeak-ng") or shutil.which("espeak")
        flags = ["--voices"]
    else:
        return None, []
    if not program:
        return None, []
    result = subprocess.run([program, *flags], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=3, check=True)
    rows = []
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        if sys.platform == "darwin":
            match = re.fullmatch(r"(.+?)\s+([a-zA-Z]{2,3}(?:[-_]\w+)+)(?:\s*#.*)?", line.strip())
            if not match:
                continue
            name, language = match.groups()
        else:
            cols = line.split()
            if len(cols) < 5 or not cols[0].isdigit():
                continue
            language, name = cols[1], cols[3]
        language = re.split("[-_]", language)[0].lower()
        if safe_line(name, 140) and re.fullmatch("[a-z]{2,3}", language):
            rows.append(dict(name=name, language=language))
    return program, rows


def voices() -> list[dict]:
    """Return display names and language codes without speaking or opening a mic."""
    try:
        if sys.platform == "win32":
            rows = _windows(lambda speaker, _: [row for row, _ in _tokens(speaker)])
        else:
            rows = _catalog()[1]
    except Exception:
        rows = []
    return [r for r in rows if not neural_catalog.alias(r["name"])] + neural_pack.choices()


def _select(rows, voice, ui):
    if voice.name:
        matches = [i for i, row in enumerate(rows) if row["name"] == voice.name]
        return matches[0] if len(matches) == 1 else None
    return next((i for i, row in enumerate(rows) if row["language"] == voice.lang(ui)), None)


def _allowed(text, voice):
    return isinstance(voice, Voice) and voice.mode != "off" and safe_line(text, 240)


def _sapi(text, voice, ui, cancelled, *, wav_path=None, prepare=False):
    """Use one selection, voice settings and cancellation path for every SAPI output."""
    def play(speaker, dispatch):
        choices = list(_tokens(speaker))
        pick = _select([row for row, _ in choices], voice, ui)
        if pick is None or cancelled.is_set():
            return False
        speaker.Voice = choices[pick][1]
        speaker.Rate, speaker.Volume = voice.rate, voice.volume
        output = None
        playing = False
        try:
            if prepare:
                memory = speech_cache.bind(speaker, dispatch)
            elif wav_path is not None:
                output = dispatch("SAPI.SpFileStream")
                output.Open(str(wav_path), 3, False)  # SSFMCreateForWrite
                speaker.AudioOutputStream = output
            if cancelled.is_set():
                return False
            deadline = monotonic() + _TIMEOUT
            playing = True
            speaker.Speak(text, _ASYNC | _NOT_XML)
            while not cancelled.is_set() and monotonic() < deadline:
                if speaker.WaitUntilDone(40):
                    playing = False
                    if cancelled.is_set():
                        return False
                    return speech_cache.capture(memory, _TIMEOUT) if prepare else True
            return False
        finally:
            if playing:
                with suppress(Exception):
                    speaker.Speak("", _ASYNC | _PURGE | _NOT_XML)
                    speaker.WaitUntilDone(200)
            if output is not None:
                output.Close()

    try:
        if prepare and not speech_cache.available():
            return False
        return _allowed(text, voice) and not cancelled.is_set() and _windows(play)
    except Exception:
        return False


def _unix(text, voice, ui, cancelled):
    program, rows = _catalog()
    pick = _select(rows, voice, ui)
    if pick is None or cancelled.is_set():
        return False
    name = rows[pick]["name"]
    speed = str(175 + 15 * voice.rate)
    if sys.platform == "darwin":
        args = [program, "-v", name, "-r", speed]
    else:
        args = [program, "-v", name, "-s", speed, "-a", str(voice.volume), "--stdin"]
    # Text goes through stdin, never through an argument parser or shell.
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with process.stdin as pipe:
            pipe.write((text + "\n").encode("utf-8"))
        deadline = monotonic() + _TIMEOUT
        while process.poll() is None:
            if cancelled.wait(.04) or monotonic() >= deadline:
                return False
        return process.returncode == 0 and not cancelled.is_set()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=.5)


class _SpeechStop(threading.Event):
    """Signal the worker and any running inference owned by this request."""
    run_options = None
    failure = None
    first_pcm = None

    def set(self):
        super().set()
        options = self.run_options
        if options is not None:
            with suppress(Exception):
                options.terminate = True


async def _exclusive(operation, *, standby=False):
    """Never queue a stale answer behind a busy voice."""
    from . import audio_health
    if not _PLAYING.acquire(blocking=False):
        audio_health.mark("output_busy")
        return False
    cancelled, done = _SpeechStop(), asyncio.Event()
    loop = asyncio.get_running_loop()
    success = False

    def worker():
        nonlocal success
        try:
            success = operation(cancelled)
        except Exception as error:
            if audio_health.library_failure(error):
                cancelled.failure = "audio_library_failed"
            elif cancelled.failure is None:
                cancelled.failure = "output_worker_failed"
            success = False
        finally:
            # A tardy driver keeps the lock until it really exits.
            _PLAYING.release()
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(done.set)

    try:
        threading.Thread(target=worker, daemon=True, name="SkyUse speech").start()
    except RuntimeError:
        _PLAYING.release()
        return False
    try:
        await asyncio.wait_for(done.wait(), timeout=None if standby else _TIMEOUT + 1)
        if success:
            audio_health.playback_started(cancelled.first_pcm)
        if not success and cancelled.failure:
            audio_health.mark(cancelled.failure)
        return success
    except TimeoutError:
        audio_health.mark("output_timeout")
        return False
    finally:
        cancelled.set()
        if not done.is_set():
            with suppress(TimeoutError):
                await asyncio.wait_for(done.wait(), timeout=.5)


async def speak(text, voice, ui="de") -> bool:
    """Speak a single local reply."""
    if not _allowed(text, voice):
        return False
    if neural_catalog.alias(voice.name):
        from . import neural_speech
        return await _exclusive(lambda stop: neural_speech.speak(text, voice, ui, stop, _TIMEOUT))
    output = _sapi if sys.platform == "win32" else _unix
    return await _exclusive(lambda cancelled: output(text, voice, ui, cancelled))


async def prepare_reply(text, voice, ui="de") -> speech_cache.Reply | None:
    """Prepare a session-owned reply before the first microphone packet."""
    if not _allowed(text, voice):
        return None
    if neural_catalog.alias(voice.name):
        from . import neural_speech
        result = await _exclusive(lambda stop: neural_speech.render(text, voice, ui, stop))
    elif sys.platform == "win32":
        result = await _exclusive(lambda cancelled: _sapi(text, voice, ui, cancelled, prepare=True))
    else:
        return None
    return result if type(result) is speech_cache.Reply else None


def ready_reply(reply):
    """Keep only an explicitly enabled wake reply ready on a matched shared output."""
    return standby_output.ready(reply, _exclusive, _TIMEOUT)


async def play_reply(handle) -> bool:
    """Play one prepared reply. A failed or interrupted playback is never replayed."""
    if type(handle) is standby_output._Ready:
        return await handle.play()
    if type(handle) is not speech_cache.Reply:
        return False
    return await _exclusive(lambda cancelled: speech_cache.play(handle, cancelled, _TIMEOUT))
