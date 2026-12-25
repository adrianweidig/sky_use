"""Leave the real-time server enough quiet PCM to finish a turn, then go idle."""

from __future__ import annotations

from collections.abc import Iterator

from ..audio.vad import EnergyVAD

RATE = 24_000
_BYTES_PER_MS = 2 * RATE // 1000
_STEP = 10 * _BYTES_PER_MS
_LEAD = 200 * _BYTES_PER_MS
_PACKET = 100 * _BYTES_PER_MS


class AudioGate:
    """Keep 200 ms before each onset and at least 500 ms after speech.

    The server still owns turn detection. Full-duplex protocols use timing even
    during a pause, so they and backends without a known threshold pass through.
    """

    def __init__(self, backend):
        delay = getattr(backend, "silence_ms", None)
        self.vad = None
        if (getattr(backend, "full_duplex", False) is not True
                and type(delay) is int and 0 <= delay <= 10_000):
            # Err towards forwarding uncertain sound. Use the existing VAD
            # only as an edge detector, never as a cap on continuous speech.
            self.vad = EnergyVAD(
                rate=RATE, min_db=-65, noise_db=-80, margin_db=6,
                start_ms=5, hangover_ms=max(500, delay + 120),
                noise_escape_ms=0, collect_pcm=False,
            )
        self._lead = bytearray()
        self._open = False

    def feed(self, pcm: bytes) -> Iterator[tuple[bytes, bool]]:
        """Yield (unaltered PCM, end after this packet) with no lookahead."""
        if self.vad is None:
            yield pcm, False
            return
        pending = bytearray()
        for i in range(0, len(pcm), _STEP):
            part = pcm[i:i + _STEP]
            edges = self.vad.feed(part)
            if self._open:
                pending.extend(part)
                if edges:
                    self._open = False
                    yield bytes(pending), True
                    pending.clear()
            elif edges:
                self._open = True
                if self._lead:
                    yield bytes(self._lead), False
                    self._lead.clear()
                pending.extend(part)
            else:
                self._lead.extend(part)
                del self._lead[:-_LEAD]
            if len(pending) >= _PACKET:
                yield bytes(pending), False
                pending.clear()
        if pending:
            yield bytes(pending), False
