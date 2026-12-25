"""List local voice options, preview a reply or explicitly test a microphone."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import signal
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from skydive_pipeline.live_voice import Voice, add_arguments, valid_word, valid_alternate
from skydive_pipeline.local_speech_output import speak, voices
from skydive_pipeline.microphone import input_key
from skydive_pipeline.studio_commands import BUNDLED_STT
from skydive_pipeline.studio_i18n import LANGUAGES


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


def _read_test_word(fd):
    # Do not consume a later stop event buffered on the same pipe.
    raw = bytearray()
    while len(raw) < 448:
        byte = os.read(fd, 1)
        if not byte:
            break
        if byte == b"\n":
            pairs = json.loads(raw.decode("utf-8"), object_pairs_hook=tuple)
            if isinstance(pairs, tuple) and len(pairs) in (2, 3):
                packet = dict(pairs)
                word, alternate = packet.get("word"), packet.get("alternate", "")
                if (len(packet) == len(pairs) and set(packet) <= {"op", "word", "alternate"}
                        and packet.get("op") == "test_word" and valid_word(word) and valid_alternate(word, alternate)):
                    return word, alternate
            break
        raw.extend(byte)
    raise ValueError("Invalid wake test input.")


def _test_input(options):
    from skydive_pipeline import microphone_level

    def emit(**fields):
        print(json.dumps(fields, separators=(",", ":")), flush=True)

    indices, keys = options.mic_device or [], options.mic_device_key or []
    if not indices and not keys:
        device, key = None, None
    elif len(indices) == len(keys) == 1 and re.fullmatch(r"0|[1-9][0-9]{0,5}", indices[0]):
        device, key = int(indices[0]), keys[0]
    else:
        emit(result="unavailable")
        return 1
    if options.test_wake or options.learn_wake or options.check_pattern:
        try:
            word, alternate = (_read_test_word(sys.stdin.fileno()) if options.stdio else
                               (options.wake_word, options.wake_alternate))
        except (AttributeError, OSError, ValueError, RecursionError):
            emit(result="stopped")
            return 1
        if not valid_word(word) or not valid_alternate(word, alternate):
            emit(result="failed")
            return 1
        if options.test_wake:
            result = microphone_level.check_phrase(device, key, emit, word=word, stt=options.stt,
                                                  hear=options.speech_language, stdio=options.stdio,
                                                  alternate=alternate, suggest=options.suggest_spelling)
        elif alternate:
            result = "failed"
        else:
            from skydive_pipeline import wake_audio
            result = wake_audio.run(device, key, emit, word=word, learn=options.learn_wake, stdio=options.stdio)
    else:
        result = microphone_level.check(device, key, lambda n: emit(level=n), stdio=options.stdio)
    emit(result=result)
    return 0 if result in ("signal", "quiet", "clipped", "matched", "missed", "learned") else 1


def main(args=None):
    p = argparse.ArgumentParser(prog="skyuse voice", allow_abbrev=False)
    p.add_argument("--stdio", action="store_true", help=argparse.SUPPRESS)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="Show local voice and input device metadata. No recording.")
    mode.add_argument("--install-voices", action="store_true",
                      help="Install ten optional AI-generated voices locally. Up to 401 MB from Hugging Face.")
    p.add_argument("--accept-openrail", action="store_true",
                   help="Accept the Supertonic 3 OpenRAIL-M terms. See docs/voices.md before setup.")
    mode.add_argument("--preview", action="store_true", help="Play the selected acknowledgement locally.")
    mode.add_argument("--test-input", action="store_true",
                      help="Measure the microphone level locally for up to five seconds. No transcription or playback.")
    mode.add_argument("--test-wake", action="store_true",
                      help="Check a wake phrase locally for up to five seconds. No commands or playback.")
    mode.add_argument("--learn-wake", action="store_true",
                      help="Learn 10 short samples in up to 90 seconds. Replaces the local acoustic profile.")
    mode.add_argument("--check-pattern", action="store_true",
                      help="Check one utterance against the local profile. No transcription or playback.")
    p.add_argument("--stt", choices=BUNDLED_STT, help="Installed local recognizer for --test-wake.")
    p.add_argument("--suggest-spelling", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--mic-device", action="append", metavar="INDEX", help="Test this input from --list.")
    p.add_argument("--mic-device-key", action="append", metavar="KEY", help="Matching input key from --list.")
    p.add_argument("--lang", default="en", choices=tuple(LANGUAGES))
    add_arguments(p, preview=True)
    options = p.parse_args(args)
    if options.install_voices != options.accept_openrail:
        p.error("Review docs/voices.md first. Voice setup requires --install-voices and --accept-openrail.")
    if options.install_voices:
        if sorted(sys.argv[1:] if args is None else args) != ["--accept-openrail", "--install-voices"]:
            p.error("Run voice setup separately from all speech and microphone options.")
        from skydive_pipeline import neural_pack
        ok, reason = False, "unavailable"
        try:
            ok = neural_pack.install(accept_openrail=options.accept_openrail)
        except neural_pack.MissingRuntime:
            reason = "runtime"
        except neural_pack.CacheConflict:
            reason = "conflict"
        except Exception:
            pass
        print(json.dumps({"ok": ok, "reason": "installed" if ok else reason}))
        return 0 if ok else 1
    if options.suggest_spelling and not (options.stdio and options.test_wake):
        p.error("Spelling previews require an interactive Studio wake test.")
    if options.test_wake != bool(options.stt):
        p.error("Use --test-wake together with --stt.")
    if options.test_input or options.test_wake or options.learn_wake or options.check_pattern:
        return _test_input(options)
    if options.mic_device or options.mic_device_key or options.stdio:
        p.error("Input selection requires a microphone check or enrollment.")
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
    if set(sys.argv) & {"--test-input", "--test-wake", "--learn-wake", "--check-pattern"} and hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    raise SystemExit(main())
