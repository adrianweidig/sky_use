"""Listen locally for a wake phrase while Studio is open, without recording the desktop."""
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
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from skyuse_pilot import Halt
from skydive_pipeline import live_voice
from skydive_pipeline.live_listener import Listener
from skydive_pipeline.microphone import valid_device_key
from skydive_pipeline.studio_commands import BUNDLED_STT
from skydive_pipeline.studio_i18n import LANGUAGES
from skydive_pipeline.voice_guard import microphone_lease, VoiceBusy


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'Invalid listening options. Run "skyuse listen --help" for usage.\n')


def arguments(argv=None):
    p = Parser(prog="skyuse listen",description=__doc__,allow_abbrev=False,
               epilog="Press Ctrl+C or use the Studio stop button. Windows also supports Esc. "
                      "In personal wake mode, spoken Stop works during the command turn only.")
    p.add_argument("--mic",action="store_true",required=True,
                   help="Allow local speech recognition for this run. Draft mode prints wake-gated text.")
    p.add_argument("--core-only",action="store_true",help=argparse.SUPPRESS)
    p.add_argument("--report-owner",action="store_true",help=argparse.SUPPRESS)
    p.add_argument("--stdio",action="store_true",help="Stop on client disconnect. Accept stop and focus replies only.")
    p.add_argument("--stt",choices=BUNDLED_STT,default=BUNDLED_STT[0],help="Use an already installed local recognizer.")
    p.add_argument("--personal-wake", action="store_true",
                   help="Match the enrolled phrase alone. Transcribe only the next utterance after the cue.")
    p.add_argument("--lang",choices=tuple(LANGUAGES),default="en")
    p.add_argument("--seconds",type=int,default=0,help="0 until stopped, or a time limit from 1 to 86400 seconds.")
    p.add_argument("--full-access",action="store_true",help="Allow direct spoken actions on Windows only.")
    p.add_argument("--decider",choices=("local","skyuse"),default="local",
                   help="Optionally double-check app open and focus commands with the local decision model.")
    p.add_argument("--apply",action="store_true",help="Allow input for this run. Requires --full-access and --activate.")
    p.add_argument("--activate",action="store_true",help="Allow explicit app switches. Requires --full-access and --apply.")
    live_voice.add_arguments(p)
    p.set_defaults(speak="replies",provider=None,decider="local",fps=8,window=None,region=(),
                   whole_window=False,success_label=None,prepare_direct=False,screen=None)
    opts = p.parse_args(argv)
    if opts.personal_wake and opts.wake_alternate:
        p.error("personal_wake")
    if not 0 <= opts.seconds <= 86400 or len({opts.activate,opts.apply,opts.full_access}) != 1:
        p.error("permission")
    if opts.full_access and sys.platform != "win32" or opts.report_owner and not opts.full_access:
        p.error("platform")
    if opts.decider == "skyuse" and not opts.full_access:
        p.error("permission")
    if (opts.mic_device is None) != (opts.mic_device_key is None) or (
            opts.mic_device is not None and not (0 <= opts.mic_device <= 999999 and valid_device_key(opts.mic_device_key))):
        p.error("device")
    try:
        live_voice.Voice.from_options(opts)
    except ValueError:
        p.error("voice")
    owner = os.environ.get("SKYUSE_STUDIO_PID","")
    opts.studio_pid = int(owner) if re.fullmatch(r"[1-9][0-9]{0,9}", owner) else None
    return opts


def emit(payload):
    print(json.dumps(payload,ensure_ascii=True,separators=(",", ":"),allow_nan=False),flush=True)


def main(argv=None):
    opts = arguments(argv)
    if hasattr(signal,"SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
    listener = Listener(opts,emit)
    try:
        if opts.core_only:
            raise Halt("companion_required")
        live_voice.configure(opts)
        from freefall.audio import local_speech
        if not local_speech.is_local(opts.stt) or local_speech.problem(opts.stt):
            raise Halt("dictation_model")
        with microphone_lease():
            if not opts.personal_wake:
                # The ordinary mode uses the selected recognizer for every utterance.
                local_speech.preload(opts.stt)
            final = asyncio.run(listener.run())
    except (KeyboardInterrupt,asyncio.CancelledError):
        final = listener.finish("interrupted")
    except VoiceBusy:
        final = listener.finish("microphone_busy")
    except Halt as e:
        final = listener.finish(str(e))
    except ImportError:
        final = listener.finish("companion_required")
    except Exception:
        final = listener.finish("listener_unavailable")
    emit(final)
    return int(final["outcome"]=="error")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--report-owner"] and "--stdio" not in sys.argv:
        sys.argv.pop(1)
        print("skyuse-owner",os.getpid(),flush=True)
        if sys.stdin.buffer.read(1) != b"1":
            raise SystemExit(1)
    raise SystemExit(main())
