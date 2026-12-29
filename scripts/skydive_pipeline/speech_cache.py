"""Session-local mono PCM. A stream belongs to at most one wake turn."""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from importlib.util import find_spec
import sys
import threading
from time import monotonic

from .audio_route import device_thread

_FORMAT = 22  # SAPI SAFT22kHz16BitMono
_SAPI_RATE = 22050


@dataclass(frozen=True, slots=True, repr=False)
class Reply:
    """Uncompressed mono PCM16 at the source's sample rate."""
    pcm: bytes
    rate: int = _SAPI_RATE

    def levels(self):
        """Return visual activity at 20 ms intervals without playing this reply."""
        from .audio_meter import levels
        return levels(self.pcm,self.rate)

    def opus(self, *, ffmpeg, bitrate=48000):
        """Explicit local conversion. No speaker or microphone is opened."""
        from .media_audio import encode_opus
        return encode_opus(self.pcm,self.rate,ffmpeg=ffmpeg,bitrate=bitrate)


def available() -> bool:
    # Importing sounddevice initializes PortAudio. Leave that to actual playback.
    if "sounddevice" in sys.modules:
        return callable(getattr(sys.modules["sounddevice"], "RawOutputStream", None))
    return find_spec("sounddevice") is not None


def bind(speaker, dispatch):
    """Fail before Speak unless the voice has accepted this exact memory sink."""
    stream = dispatch("SAPI.SpMemoryStream")
    fmt = dispatch("SAPI.SpAudioFormat")
    fmt.Type = _FORMAT
    stream.Format = fmt
    speaker.AllowAudioOutputFormatChangesOnNextSet = False
    speaker.AudioOutputStream = stream
    attached = speaker.AudioOutputStream
    if attached._oleobj_ != stream._oleobj_ or attached.Format.Type != _FORMAT:
        raise ValueError("unavailable memory output")
    return stream


def capture(stream, timeout: int) -> Reply | None:
    if stream.Format.Type != _FORMAT:
        return None
    data = memoryview(stream.GetData())
    if not 0 < data.nbytes <= 2 * _SAPI_RATE * timeout or data.nbytes % 2:
        return None
    samples = data.cast("B").cast("h")
    # Keep 10 ms before the first signal. Tolerate near-zero dither at startup.
    onset = next((i for i, sample in enumerate(samples) if abs(sample) > 4), None)
    if onset is None:
        return None
    # SAPI can append more than half a second of zeros. The mic stays closed
    # through playback. Keep every nonzero sample and 10 ms of trailing silence.
    end = next(i + 1 for i in range(len(samples) - 1, onset - 1, -1) if samples[i])
    pad = _SAPI_RATE // 100
    return Reply(samples[max(0, onset - pad):end + pad].tobytes())


def _headset(sd, options):
    """Bluetooth endpoints may change profile as the microphone closes."""
    if sys.platform != "win32":
        return False
    try:
        device = sd.query_devices(options.get("device"), kind="output")
        name = device["name"].casefold()
        return any(label in name for label in ("bluetooth", "hands-free", "freisprech", "headset", "headphones", "kopfhörer", "écouteurs", "auriculares", "cuffie"))
    except Exception:
        return False  # optional route metadata, never switch the output


@device_thread()
def play(reply: Reply, cancelled: threading.Event, timeout: int, *, standby=None) -> bool | None:
    """Return None only if no shared standby route matched before any device open."""
    if cancelled.is_set() or type(reply) is not Reply:
        return False
    pcm, rate = reply.pcm, reply.rate
    if (type(rate) is not int or rate not in (_SAPI_RATE, 44100) or type(pcm) is not bytes
            or not 0 < len(pcm) <= 2 * rate * timeout or len(pcm) % 2 or not any(pcm)):
        return False
    import sounddevice as sd
    from .audio_route import output_options

    options = output_options(sd, rate)
    if standby is not None and not options:
        return None
    # BT headsets need time to switch profiles when the microphone closes.
    # Drain real silence through the same stream before closing it. Sleeping
    # after close cannot protect the final syllable queued by the endpoint.
    buffered = _headset(sd, options)
    prefix = 0
    if buffered:
        prefix = (rate * 650 // 1000) * 2
        pcm = bytes(prefix) + pcm + bytes(rate)
    finished = threading.Event()
    position = 0
    underflow = False
    duration = min(timeout, len(pcm) / (2 * rate) + 2)
    deadline = monotonic() + duration if standby is None else None

    def write(out, frames, _time, status):
        nonlocal position, underflow
        size = frames * 2
        if (standby is not None and not position and not cancelled.is_set()
                and standby.idle(status.output_underflow)):
            out[:] = bytes(size)
            return
        if cancelled.is_set() or status.output_underflow:
            underflow = bool(status.output_underflow)
            out[:] = bytes(size)
            raise sd.CallbackAbort
        chunk = pcm[position:position + size]
        out[:] = chunk.ljust(size, b"\0")
        if position <= prefix < position + len(chunk):
            cancelled.first_pcm = monotonic()
        position += len(chunk)
        if position == len(pcm):
            raise sd.CallbackStop

    # Only update a local flag on the audio thread. The event loop sends
    # the fixed indication after playback or device-open has returned.
    cancelled.failure = "output_open_failed"
    stream = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", latency=.04 if buffered else "low",
                                prime_output_buffers_using_stream_callback=True,
                                callback=write, finished_callback=finished.set, **options)
    try:
        if cancelled.is_set() or (deadline is not None and monotonic() >= deadline):
            return False
        stream.start()
        cancelled.failure = "output_timeout"
        while not cancelled.is_set():
            if deadline is None:
                if standby.trigger.is_set():
                    deadline = monotonic() + duration
                elif monotonic() - standby.last > 3:
                    return False
            if deadline is not None and monotonic() >= deadline:
                return False
            if finished.wait(.04 if deadline is None else .01):
                cancelled.failure = "output_underflow" if underflow else "output_disconnected"
                return position == len(pcm) and not cancelled.is_set()
        return False
    finally:
        if underflow:
            cancelled.failure = "output_underflow"
        if not finished.is_set():
            with suppress(Exception):
                stream.abort()
        stream.close()
