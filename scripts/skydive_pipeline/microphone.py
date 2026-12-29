"""Local PCM16 source for a single, explicitly requested microphone utterance."""
from __future__ import annotations

from array import array
import asyncio
from contextlib import aclosing, contextmanager
from contextvars import ContextVar
import hashlib
import json
import os
import re

# Stable PortAudio error codes. Never classify translated device error text.
_INVALID_CHANNEL_COUNT = -9998
_INVALID_SAMPLE_RATE = -9997
_quick = ContextVar("quick_capture", default=False)


class _InputFault(RuntimeError):
    """Keep translated driver messages out of the diagnostics channel."""
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


@contextmanager
def quick_capture():
    """Keep the optimization local to the acoustic wake and its command."""
    token = _quick.set(True)
    try:
        yield
    finally:
        _quick.reset(token)


def _quick_default():
    from .audio_route import shared_default
    import sounddevice as sd

    device = shared_default(sd, "input")
    if device:
        try:
            rate = int(device["default_samplerate"])
            if not 8000 <= rate <= 96000 or rate != device["default_samplerate"]:
                return None
            _input_settings(sd, device, rate)
            return device["index"], input_key(device, "Windows WASAPI")
        except Exception:
            pass
    return None


def valid_device_key(key):
    return type(key) is str and re.fullmatch(r"[a-f0-9]{64}", key) is not None


def input_key(info, host):
    """Bind the unabridged PortAudio identity and capabilities, never the default flag."""
    index, api, name = info["index"], info["hostapi"], info["name"]
    inputs, outputs = info["max_input_channels"], info["max_output_channels"]
    if (type(index) is not int or not 0 <= index <= 999999 or type(api) is not int or api < 0
            or type(inputs) is not int or inputs < 1 or type(outputs) is not int or outputs < 0
            or not isinstance(name, str) or not name.strip() or not isinstance(host, str) or not host.strip()):
        raise ValueError("invalid input metadata")
    values = [info[field] for field in ("default_samplerate", "default_low_input_latency",
                                        "default_high_input_latency", "default_low_output_latency",
                                        "default_high_output_latency")]
    if any(type(n) not in (float, int) or n < 0 for n in values):
        raise ValueError("invalid input metadata")
    metadata = [index, api, host, name, inputs, outputs, *map(float, values)]
    raw = json.dumps(metadata, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _input_settings(sd, info, rate):
    """Some Windows microphone arrays accept only their native three channels."""
    cap = min(3, info["max_input_channels"])
    for channels in range(1, cap + 1):
        settings = dict(device=info["index"], samplerate=rate, channels=channels, dtype="int16")
        try:
            sd.check_input_settings(**settings)
        except sd.PortAudioError as exc:
            if exc.args[1:2] != (_INVALID_CHANNEL_COUNT,) or channels == cap:
                raise
        else:
            return settings
    raise RuntimeError("unavailable input")


def mono(data, channels=2):
    samples = array("h")
    samples.frombytes(data)
    if channels == 3:
        return array("h", ((a+b+c)//3 for a,b,c in zip(samples[::3], samples[1::3], samples[2::3]))).tobytes()
    return array("h", ((l + r) // 2 for l, r in zip(samples[::2], samples[1::2]))).tobytes()


async def _device_pcm(device, rate, key):
    """Pin one input without changing the process-wide sounddevice defaults."""
    import sounddevice as sd
    from freefall.audio.sources import CHUNK_MS, resample
    from . import audio_health

    info = sd.query_devices(device, kind="input")
    index = info["index"]
    if index < 0 or device is not None and index != device:
        raise RuntimeError("unavailable input")
    if device is not None:
        # PortAudio can reuse an index after a reconnect. Check every utterance,
        # including the one following the wake response, before opening a stream.
        try:
            current = input_key(info, sd.query_hostapis(info["hostapi"])["name"])
        except (KeyError, TypeError, ValueError, IndexError, OverflowError, sd.PortAudioError):
            raise RuntimeError("unavailable input") from None
        if current != key:
            raise _InputFault("unavailable input", "input_device_changed")
    native = info["default_samplerate"]
    if not 8000 <= native <= 96000 or native != int(native):
        raise RuntimeError("unsupported input rate")
    native = int(native)
    settings = _input_settings(sd, info, native)

    frames = native * CHUNK_MS // 1000
    if _quick.get():
        settings["latency"] = "low"
    # Report only a new high-water band per stream. The duration includes the
    # next block. Buffered audio is not evidence that the driver dropped data.
    peak = 0
    with sd.RawInputStream(**settings, blocksize=frames) as stream:
        while True:
            # Only read data PortAudio reports as immediately available.
            # Keep cancellation responsive and discard any interrupted command.
            async with asyncio.timeout(2.5):
                while (available := stream.read_available) < frames:
                    if not stream.active:
                        raise _InputFault("input stopped", "input_disconnected")
                    await asyncio.sleep(.01)
            if not stream.active:
                raise _InputFault("input interrupted", "input_disconnected")
            if available > native * 2:
                raise _InputFault("input interrupted", "input_too_old")
            data, overflow = stream.read(frames)
            if overflow:
                raise _InputFault("input interrupted", "input_overflow")
            if len(data) != 2 * frames * settings["channels"]:
                raise _InputFault("input interrupted", "input_short_block")
            if peak < 600 and available * 1000 >= native * 120:
                ms = available * 1000 // native
                band = 600 if ms >= 600 else 300 if ms >= 300 else 120
                if band > peak:
                    peak = band
                    audio_health.mark(f"input_buffer_{band}ms")
            pcm = mono(data, settings["channels"]) if settings["channels"] > 1 else bytes(data)
            yield resample(pcm, native, rate)
            if available >= 2 * frames:
                await asyncio.sleep(0)  # let Stop interrupt a buffered backlog


async def pcm16(rate):
    """Use Freefall's normal source, or a pinned device at its native rate."""
    from .audio_route import device_thread
    from . import audio_health
    received = False
    try:
        with device_thread():
            async with aclosing(_source(rate)) as source:
                async for chunk in source:
                    received = True
                    yield chunk
    except Exception as error:
        if audio_health.library_failure(error):
            audio_health.mark("audio_library_failed")
        elif isinstance(error, _InputFault):
            audio_health.mark(error.code)
        else:
            audio_health.mark("input_disconnected" if received else "input_open_failed")
        raise


async def _source(rate):
    from freefall.audio.sources import mic_chunks

    selection = os.environ.get("SKYUSE_MIC_DEVICE")
    key = os.environ.get("SKYUSE_MIC_DEVICE_KEY")
    automatic = _quick_default() if _quick.get() and selection is None and key is None else None
    if automatic is not None:
        device, key = automatic
    elif selection is None and key is None:
        delivered = False
        try:
            async with aclosing(mic_chunks(rate=rate)) as source:
                async for chunk, _ in source:
                    delivered = True
                    yield chunk
            return
        except Exception as exc:
            # A default input can reject 16 kHz mono. Retry only an opening
            # format error, never a permission failure or an interrupted stream.
            if delivered or exc.args[1:2] not in ((_INVALID_SAMPLE_RATE,), (_INVALID_CHANNEL_COUNT,)):
                raise
            import sounddevice as sd
            if not isinstance(exc, sd.PortAudioError):
                raise
        device = None
    elif selection and re.fullmatch(r"0|[1-9][0-9]{0,5}", selection) and valid_device_key(key):
        device = int(selection)
    else:
        raise RuntimeError("invalid input selection")

    try:
        async with aclosing(_device_pcm(device, rate, key)) as source:
            async for chunk in source:
                yield chunk
    except TimeoutError:
        # A failed device stops the session. A complete window of silence
        # reaches the outer utterance timeout instead and may rearm in Live.
        raise _InputFault("input stalled", "input_stalled") from None
