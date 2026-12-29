"""SkyUse Live, a single local session with continuous visual guidance."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import signal
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from skyuse_pilot import Halt, select_window
from skydive_pipeline.companion_live import Live, prepare, printable
from skydive_pipeline.studio_commands import BUNDLED_STT, model, supports_pilot
from skydive_pipeline import live_scope, live_voice
from skydive_pipeline.voice_guard import microphone_lease, VoiceBusy


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error can include the complete user-supplied command.
        self.exit(2, 'Invalid Live options. Run "skyuse live --help" for usage.\n')


def arguments(argv=None):
    p = Parser(prog="skyuse live", description=__doc__, allow_abbrev=False,
               epilog="Esc, Ctrl+C or a stdio stop ends the session. No model is started.")
    p.add_argument("--core-only", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--report-owner", action="store_true", help=argparse.SUPPRESS)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--window", help="One visible ID from skyuse windows.")
    source.add_argument("--screen", help="One monitor or desktop ID from skyuse windows --screens.")
    p.add_argument("--share-screen", action="store_true", help="Observe that entire display locally for this session.")
    p.add_argument("--whole-window", action="store_true", help="Use the complete selected application window.")
    p.add_argument("--full-access", action="store_true",
                   help="Enable requests across apps, windows and user folders for this session. Requires --apply and --activate.")
    p.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    p.add_argument("--share-window", action="store_true",
                   help="Allow local capture of this window. Only the crop is analysed here.")
    p.add_argument("--activate", action="store_true",
                   help="Allow activating this window at start and on explicit new text requests.")
    p.add_argument("--apply", action="store_true",
                   help="Allow guarded inputs on explicit requests for this session. Default is guide only.")
    task = p.add_mutually_exclusive_group()
    task.add_argument("--text", help='Initial task, for example Show "Next", Click "Next" or Type "Example".')
    task.add_argument("--ground", help="Track a description with the configured local grounding service. "
                      "Advisory only. Never clicks a model prediction.")
    p.add_argument("--success-label", help="End the session on one exact visible line in this crop.")
    p.add_argument("--stdio", action="store_true",
                   help='Read one UTF-8 JSON request per line, e.g. {"op":"ask","text":"…"}, status or stop.')
    p.add_argument("--mic", action="store_true",
                   help='Enable local commands with your wake word. Requires --stt. Press Esc to end.')
    p.add_argument("--personal-wake", action="store_true",
                   help="Match the enrolled phrase alone before a command. Voice stop only works after wake.")
    live_voice.add_arguments(p)
    p.add_argument("--stt", choices=BUNDLED_STT, help="Already installed local speech model.")
    p.add_argument("--prepare-direct", action="store_true",
                   help="Opt in to the local direct planner for spoken Show and Click. "
                   "Prepare one OCR lookup during a pause, then transcribe the whole request again. "
                   "Requires --mic and local STT, without another planner, decider or watcher.")
    p.add_argument("--provider", help="Explicit local planner, e.g. vllm:model. Only loopback endpoints.")
    p.add_argument("--studio-local-url", help=argparse.SUPPRESS)
    p.add_argument("--image-provider", help="One named external provider for a read-only image question session.")
    p.add_argument("--share-image-questions", action="store_true",
                   help="Share only the requested image questions and their selected views for this session.")
    p.add_argument("--decider", choices=("local", "skyuse"), default="local",
                   help="Companion task checks, default local. SkyUse uses the configured local decision service.")
    p.add_argument("--watch", help="Continuously assess a proposed next step with a local vision service. "
                   "Advisory only. Never sends input or confirms success.")
    p.add_argument("--fps", type=int, default=8, help="Crop sampling rate from 1 to 30. Default 8.")
    p.add_argument("--seconds", type=int, default=600, help="Session duration from 1 to 3600. Default 600.")
    from skydive_pipeline.studio_i18n import LANGUAGES
    p.add_argument("--lang", choices=tuple(LANGUAGES), default="en", help="Language of the live guide.")
    opts = p.parse_args(argv)
    owner = os.environ.get("SKYUSE_STUDIO_PID", "")
    opts.studio_pid = int(owner) if re.fullmatch(r"[1-9][0-9]{0,9}", owner) else None
    if opts.prepare_direct and (not opts.mic or opts.core_only or opts.provider or opts.watch
                                or opts.ground or opts.decider != "local"):
        p.error("invalid_local_preparation")
    if opts.full_access and (not opts.apply or not opts.activate or opts.success_label or opts.ground or
                             opts.watch or opts.prepare_direct or not (opts.screen or opts.whole_window)):
        p.error("invalid_scope")
    if opts.screen:
        if (not live_scope.SCREEN.fullmatch(opts.screen) or not opts.share_screen or opts.share_window
                or opts.whole_window or opts.region or opts.success_label or opts.prepare_direct
                or ((opts.apply or opts.activate) and not opts.full_access)):
            p.error("invalid_screen")
    elif (not re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}", opts.window or "")
            or opts.share_screen or not opts.share_window or opts.whole_window == bool(opts.region)):
        p.error("invalid_window")
    if opts.personal_wake and (not opts.mic or opts.wake_alternate or opts.prepare_direct):
        p.error("personal_wake")
    if (opts.mic != bool(opts.stt) or not 1 <= opts.fps <= 30 or not 1 <= opts.seconds <= 3600
            or (not opts.mic and (opts.mic_device is not None or opts.speak != "off"))):
        p.error("invalid_options")
    try:
        live_voice.Voice.from_options(opts)
        if ((opts.mic_device is None) != (opts.mic_device_key is None)
                or opts.mic_device is not None and (not 0 <= opts.mic_device <= 999999
                        or not re.fullmatch(r"[a-f0-9]{64}", opts.mic_device_key or ""))):
            p.error("invalid_device")
    except ValueError:
        p.error("invalid_voice")
    for text, limit in ((opts.text, 1024), (opts.success_label, 120), (opts.watch, 250), (opts.ground, 250)):
        if text is not None and not printable(text, limit):
            p.error("invalid_text")
    if opts.studio_local_url is not None or "SKYUSE_STUDIO_LOCAL_PLAN" in os.environ:
        if (not opts.studio_local_url or not opts.provider or opts.watch or opts.ground
                or opts.prepare_direct or opts.decider != "local" or opts.core_only):
            p.error("invalid_local_session")
    if opts.image_provider is not None or opts.share_image_questions:
        from skydive_pipeline.live_questions import visual_question
        from skydive_pipeline.provider_routes import parse
        if (not opts.share_image_questions or not opts.image_provider or opts.core_only or opts.provider
                or opts.watch or opts.ground or opts.apply or opts.activate or opts.full_access
                or opts.prepare_direct or opts.decider != "local" or opts.success_label
                or not (visual_question(opts.text) or not opts.text and opts.mic)):
            p.error("invalid_image_scope")
        try:
            parse(opts.image_provider)
        except ValueError:
            p.error("invalid_image_provider")
    if opts.provider is not None:
        try:
            spec = model(opts.provider, "provider")
        except ValueError:
            p.error("invalid_provider")
        vendor, _, name = spec.partition(":")
        if (vendor not in ("vllm", "ollama", "lmstudio", "openai-compatible", "omlx") or not name
                or spec != opts.provider or name.startswith(":")):
            p.error("invalid_provider")
    return opts


def emit(event):
    print(json.dumps(event, ensure_ascii=True, separators=(",", ":"), allow_nan=False), flush=True)


def main(argv=None):
    opts = arguments(argv)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    live = None
    try:
        if not supports_pilot(sys.platform):
            raise Halt("read_only_desktop")
        live_voice.configure(opts)
        config, watch = prepare(opts)
        if opts.screen:
            from skydive_pipeline.desktop_source import DesktopSource
            source = DesktopSource(opts.screen, share_screen=opts.share_screen, fps=opts.fps)
        else:
            from skyuse import Desktop
            source = Desktop()
        with (microphone_lease() if opts.mic else nullcontext()), source as desktop:
            if opts.screen:
                target = desktop.target
                opts.window = target["window"]
                opts.indicator_bounds = target["indicator_bounds"]
            else:
                target = select_window(opts, desktop)
            if opts.screen or opts.whole_window:
                opts.region = [0, 0, *target["bounds"][2:]]
            live_scope.region(opts.region, target["bounds"][2:], whole=bool(opts.screen or opts.whole_window))
            live = Live(desktop, opts, target, emit, config=config, watch=watch)
            if opts.mic and not opts.personal_wake:
                # Match voice-only startup. Personal wake waits for the
                # acoustic match before loading the command recognizer.
                from freefall.audio import local_speech
                local_speech.preload(opts.stt)
            result = asyncio.run(live.run())
    except (KeyboardInterrupt, asyncio.CancelledError):
        reason = "interrupted"
    except VoiceBusy:
        reason = "microphone_busy"
    except Halt as e:
        reason = str(e)
    except Exception as e:
        reason = "focus_denied" if str(e).startswith("Fenster nicht sicher aktivierbar.") else "check_setup_and_window"
    else:
        emit(result)
        return int(result["outcome"] == "error")
    if live:
        result = live.finish(reason)
    else:
        result = dict(event="live", status="error", origin="session", outcome="error", reason=reason,
                      frames=0, requests=0, applied=0, elapsed_ms=0, mic=False, verified=False,
                      mode="drive" if opts.apply else "guide")
    emit(result)
    return int(result["outcome"] == "error")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--report-owner"] and "--stdio" not in sys.argv:
        sys.argv.pop(1)
        print("skyuse-owner", os.getpid(), flush=True)
        if sys.stdin.buffer.read(1) != b"1":
            raise SystemExit(1)
    raise SystemExit(main())
