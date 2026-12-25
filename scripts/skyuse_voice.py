"""List local voice options, preview a reply or explicitly test a microphone."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import re
import signal
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from skydive_pipeline.live_voice import Voice, add_arguments
from skydive_pipeline.local_speech_output import speak, voices
from skydive_pipeline.microphone import input_key


def inputs():
    """Enumerate input metadata, without opening a stream. Never persist an index."""
    try:
        import sounddevice as sd
        default = sd.default.device[0]
        apis = sd.query_hostapis()
        result = []
        for i, device in enumerate(sd.query_devices()):
            try:
                if device["index"] != i or device["max_input_channels"] <= 0:
                    continue
                api = apis[device["hostapi"]]["name"]
                key = input_key(device, api)
            except (KeyError, IndexError, ValueError, TypeError, OverflowError):
                continue
            name = " ".join(device["name"].split())[:110].strip()
            host = " ".join(api.split())[:36].strip()
            if name.isprintable() and host.isprintable():
                result.append({"index": i, "key": key, "name": name, "host": host, "default": i == default})
        return result[:128]
    except Exception:
        return []


def _test_input(options):
    from skydive_pipeline import microphone_level

    def emit(**fields):
        print(json.dumps(fields, separators=(",", ":")), flush=True)

    indices, keys = options.mic_device or [], options.mic_device_key or []
    if not indices and not keys:
        result = microphone_level.check(None, None, lambda n: emit(level=n), stdio=options.stdio)
    elif len(indices) == len(keys) == 1 and re.fullmatch(r"0|[1-9][0-9]{0,5}", indices[0]):
        result = microphone_level.check(int(indices[0]), keys[0], lambda n: emit(level=n), stdio=options.stdio)
    else:
        result = "unavailable"
    emit(result=result)
    return 0 if result in ("signal", "quiet", "clipped") else 1


def main(args=None):
    p = argparse.ArgumentParser(prog="skyuse voice", allow_abbrev=False)
    p.add_argument("--stdio", action="store_true", help=argparse.SUPPRESS)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="Show local voice and input device metadata. No recording.")
    mode.add_argument("--preview", action="store_true", help="Play the selected acknowledgement locally.")
    mode.add_argument("--test-input", action="store_true",
                      help="Measure the microphone level locally for up to five seconds. No transcription or playback.")
    p.add_argument("--mic-device", action="append", metavar="INDEX", help="Test this input from --list.")
    p.add_argument("--mic-device-key", action="append", metavar="KEY", help="Matching input key from --list.")
    p.add_argument("--lang", default="en", choices=("de", "en", "es", "fr", "pt", "zh"))
    add_arguments(p, preview=True)
    options = p.parse_args(args)
    if options.test_input:
        return _test_input(options)
    if options.mic_device or options.mic_device_key or options.stdio:
        p.error("Input selection requires --test-input.")
    if options.list:
        try:
            available = voices()[:256]
        except Exception:
            available = []
        print(json.dumps({"voices": available, "inputs": inputs()}, ensure_ascii=True))
        return 0
    try:
        choice = Voice.from_options(options)
        ok = choice.mode != "off" and asyncio.run(speak(choice.acknowledgment(options.lang), choice, options.lang))
    except Exception:
        ok = False
    print(json.dumps({"ok": bool(ok), "reason": "played" if ok else "speech_unavailable"}))
    return 0 if ok else 1


if __name__ == "__main__":
    if "--test-input" in sys.argv and hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    raise SystemExit(main())
