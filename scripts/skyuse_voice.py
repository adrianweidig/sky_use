"""Enumerate installed voice options or play one explicitly requested local example."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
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


def main(args=None):
    p = argparse.ArgumentParser(prog="skyuse voice", allow_abbrev=False)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="Show local voice and input device metadata. No recording.")
    mode.add_argument("--preview", action="store_true", help="Play the selected acknowledgement locally.")
    p.add_argument("--lang", default="en", choices=("de", "en", "es", "fr", "pt", "zh"))
    add_arguments(p, preview=True)
    options = p.parse_args(args)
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
    raise SystemExit(main())
