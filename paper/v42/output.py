"""Windows scheduler probe. Requires an explicit opt-in to a silent shared output."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from time import perf_counter as clock
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from skydive_pipeline import audio_route, local_speech_output as speech, speech_cache

RATE = 22050
SAMPLES = round(RATE * 1.435)


async def trial(sd, route, warm, delay):
    # A marker identifies which callbacks carry the reply. The marker is
    # confined to a private byte array. Only zeros reach the device.
    reply = speech_cache.Reply(b"\x01\0" * SAMPLES)
    device_stream = sd.RawOutputStream
    events = []

    def stream(*, callback, **options):
        if options.get("device") != route["device"] or options.get("channels") != 1:
            raise RuntimeError("The default shared route changed")

        def muted(out, count, timing, status):
            out[:] = bytes(len(out))
            marker = bytearray(count * 2)
            start = clock()
            try:
                callback(marker, count, timing, status)
            finally:
                events.append((start, marker.count(1), bool(status)))

        return device_stream(callback=muted, **options)

    start = clock()
    with patch.object(sd, "RawOutputStream", stream):
        if warm:
            async with speech.ready_reply(reply) as pending:
                if pending is reply:
                    raise RuntimeError("No matching shared route")
                ready = clock()
                await speech.listen_with_reply(pending, asyncio.sleep, delay)
                fire = clock()
                ok = await speech.play_reply(pending)
        else:
            ready = fire = start
            ok = await speech.play_reply(reply)
    end = clock()
    sent = sum(row[1] for row in events)
    if not ok or sent != SAMPLES:
        raise RuntimeError(f"Drain failure, standby={warm}, blocks={len(events)}, "
                           f"samples={sent}, flags={sum(row[2] for row in events)}, played={ok}")

    def ms(delta):
        return round(delta * 1000, 3)

    def gap(times):
        return ms(max((b - a for a, b in zip(times, times[1:])), default=0))

    sending = [t for t, n, _ in events if n]
    return dict(standby=warm, startup_ms=ms(ready-start), wait_ms=ms(fire-ready),
                silent_gap_ms=gap([t for t, n, _ in events if not n]),
                first_ms=ms(sending[0]-fire), reply_gap_ms=gap(sending),
                drained_ms=ms(end-fire), flags=sum(int(row[2]) for row in events))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silent-shared-output", action="store_true", required=True,
                        help="Briefly open only the matching default Windows output and send zero samples")
    parser.parse_args()
    if sys.platform != "win32":
        parser.error("Windows only")
    import sounddevice as sd
    route = audio_route.output_options(sd, RATE)
    if not route:
        parser.error("No unambiguous default shared endpoint")
    # Balance which condition goes first within each pair. The first open
    # alone may wake a sleeping endpoint. This does not reset device power.
    rows = []
    for i in range(6):
        for warm in (bool(i % 2), not i % 2):
            rows.append(await trial(sd, route, warm, .4 + i * .013))
    print(json.dumps(dict(sample_rate=RATE, frames=SAMPLES, rows=rows), indent=2))


if __name__ == "__main__":
    asyncio.run(main())
