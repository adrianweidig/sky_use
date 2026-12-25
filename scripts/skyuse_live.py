"""SkyUse Live, a single local session with continuous visual guidance."""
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

from skyuse_pilot import Halt, select_window
from skydive_pipeline.companion_live import Live, prepare, printable
from skydive_pipeline.studio_commands import BUNDLED_STT, model, supports_pilot, validate_region


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default error can include the complete user-supplied command.
        self.exit(2, 'Invalid Live options. Run "skyuse live --help" for usage.\n')


def arguments(argv=None):
    p = Parser(prog="skyuse live", description=__doc__, allow_abbrev=False,
               epilog="Esc, Ctrl+C or a stdio stop ends the session. No model is started.")
    p.add_argument("--core-only", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--report-owner", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--window", required=True, help="One visible ID from skyuse windows.")
    p.add_argument("--region", type=int, nargs=4, required=True, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    p.add_argument("--share-window", action="store_true", required=True,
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
                   help='Enable local commands beginning with “SkyUse”. Requires --stt. Say “Stop” to end.')
    p.add_argument("--stt", choices=BUNDLED_STT, help="Already installed local speech model.")
    p.add_argument("--prepare-direct", action="store_true",
                   help="Opt in to the local direct planner for spoken Show and Click. "
                   "Prepare one OCR lookup during a pause, then transcribe the whole request again. "
                   "Requires --mic and local STT, without another planner, decider or watcher.")
    p.add_argument("--provider", help="Explicit local planner, e.g. vllm:model. Only loopback endpoints.")
    p.add_argument("--studio-local-url", help=argparse.SUPPRESS)
    p.add_argument("--decider", choices=("local", "skyuse"), default="local",
                   help="Companion task checks, default local. SkyUse uses the configured local decision service.")
    p.add_argument("--watch", help="Continuously assess a proposed next step with a local vision service. "
                   "Advisory only. Never sends input or confirms success.")
    p.add_argument("--fps", type=int, default=8, help="Crop sampling rate from 1 to 30. Default 8.")
    p.add_argument("--seconds", type=int, default=600, help="Session duration from 1 to 3600. Default 600.")
    from skydive_pipeline.studio_i18n import LANGUAGES
    p.add_argument("--lang", choices=tuple(LANGUAGES), default="en", help="Language of the live guide.")
    opts = p.parse_args(argv)
    if opts.prepare_direct and (not opts.mic or opts.core_only or opts.provider or opts.watch
                                or opts.ground or opts.decider != "local"):
        p.error("invalid_local_preparation")
    if (not re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}", opts.window)
            or opts.mic != bool(opts.stt) or not 1 <= opts.fps <= 30 or not 1 <= opts.seconds <= 3600):
        p.error("invalid_options")
    for text, limit in ((opts.text, 1024), (opts.success_label, 120), (opts.watch, 250), (opts.ground, 250)):
        if text is not None and not printable(text, limit):
            p.error("invalid_text")
    if opts.studio_local_url is not None or "SKYUSE_STUDIO_LOCAL_PLAN" in os.environ:
        if (not opts.studio_local_url or not opts.provider or opts.watch or opts.ground
                or opts.prepare_direct or opts.decider != "local" or opts.core_only):
            p.error("invalid_local_session")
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
        config, watch = prepare(opts)
        from skyuse import Desktop
        with Desktop() as desktop:
            target = select_window(opts, desktop)
            validate_region(opts.region, target["bounds"][2:])
            live = Live(desktop, opts, target, emit, config=config, watch=watch)
            result = asyncio.run(live.run())
    except (KeyboardInterrupt, asyncio.CancelledError):
        reason = "interrupted"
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
