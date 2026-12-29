"""Local, bounded Live timings. No arbitrary strings cross the storage boundary."""
from __future__ import annotations

from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time

from . import __version__, live_voice
from .studio_launcher import _check_path, _exists

_LIMIT = 6
_TAIL = 144
_MAX = 64 * 1024
_NAME = re.compile(r"live-(\d{8}-\d{6}-\d{6})-[a-f0-9]{12}\.json")
_LOCK = threading.RLock()
_ERRORS = (OSError, ValueError, OverflowError, TypeError, RecursionError, KeyError)
_CODES = frozenset("""
    voice_only screen window mic_enabled mic_disabled personal_wake standard_wake
    with_planner direct_only observe input_enabled full_access session_grant
    process_started start_failed studio_stop process_exit exit_ok exit_error
    missing_result exit_access_violation exit_abort exit_killed truncated
    wake_match wake_missed wake_duration wake_distance wake_decision_yes wake_decision_no wake_decision_unavailable wake_keyword wake_local wake_inline wake_decode_failed wake_overlong recognized cue_prepare cue_ready cue_uncached
    synthesis_failed standby_failed output_ok output_failed output_fallback
    rearm_required speech_unavailable no_speech command_expired wake_missing echo_ignored
    opening warming listening quiet speech speaking awake transcribing waiting_command
    ready idle busy activating searching tracking paused working applied found guided
    unverified needed needs_input draft stopped verified error completed result
    manual_stop user_stop voice_stop input_closed interrupted time_limit target_changed
    permission_changed input_interrupted indicator_closed focus_denied microphone_busy
    capture_ended input_unavailable full_access_required input_ownership_lost
    unsupported_request invalid_request ambiguous_window voice_stop listener_unavailable
    app_not_found ambiguous_target folder_unavailable draft_unavailable
    provider_unavailable vision_needs_view vision_waiting_view vision_wait_expired
    vision_unavailable window_not_found window_outside_screen choose_input_window
    desktop_unavailable keyboard_focus_unavailable target_not_in_foreground
    companion_required read_only_desktop wake_profile_unavailable local_decision_changed
    local_decision_required local_vision_required local_vision_unavailable
    dictation_empty dictation_timeout dictation_model dictation_failed dictation_microphone
    check_setup_and_window request_stopped check_effect_before_retry ocr_unavailable
    provide_a_planner_for_this_task app_requested window_focused folder_verified
    folder_requested draft_requested draft_verified goal_verified invalid_local_sequence
    missing_local_condition invalid_local_preparation external_model_requires_allow_hosted
    audio_library_failed input_open_failed input_disconnected input_overflow
    input_device_changed input_short_block input_too_old input_stalled
    input_buffer_120ms input_buffer_300ms input_buffer_600ms
    speech_worker_started speech_worker_unavailable speech_worker_lost
    wake_steady_floor wake_filtered wake_no_features wake_primary_veto wake_secondary_veto wake_other_word
    acoustic_match ack_within_250ms ack_within_500ms ack_within_1s ack_over_1s
    output_open_failed output_underflow output_timeout output_busy output_worker_failed output_disconnected
    app_check_unavailable app_check_unclear question_only no_scroll_context prepared_target_changed
    screen_guide_only invalid_label action_unconfirmed_check_effect
    model_preload command_detected expired_before_speech unknown_reason
""".split())


def _folder():
    return live_voice.settings_path().parent / "diagnostics"


def _files():
    directory = _folder()
    if not _exists(directory, directory=True):
        return []
    return sorted((p for p in directory.iterdir() if _NAME.fullmatch(p.name)
                   and _exists(p)), reverse=True)


def enabled():
    try:
        flag = _folder() / "live.off"
        _check_path(flag)
        return not _exists(flag)
    except _ERRORS:
        return False


def set_enabled(value: bool) -> bool:
    if type(value) is not bool:
        return False
    try:
        with _LOCK:
            flag = _folder() / "live.off"
            _check_path(flag)
            if value:
                if _exists(flag):
                    flag.unlink()
            elif not _exists(flag):
                flag.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                _check_path(flag)
                os.close(os.open(flag, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            return True
    except _ERRORS:
        return False


def clear() -> bool:
    """Unlink only our regular files. Active writers cannot recreate a deleted session."""
    try:
        with _LOCK:
            for path in _files():
                path.unlink()
            return True
    except _ERRORS:
        return False


def _save(path, rows):
    # Keep a complete previous record even if the child dies during a write.
    raw = json.dumps([__version__, rows], separators=(",", ":"), allow_nan=False).encode("ascii")
    if len(raw) > _MAX:
        raise ValueError
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".live-", delete=False) as out:
            temporary = Path(out.name)
            out.write(raw)
        _check_path(path)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _read(path, explain=None):
    # Treat even a local file as untrusted. Never display arbitrary text or
    # terminal escapes from a renamed file, crash dump or corrupted record.
    _check_path(path)
    info = path.lstat()
    if info.st_size > _MAX or not _exists(path):
        raise ValueError
    with path.open("rb") as src:
        if not os.path.samestat(info, os.fstat(src.fileno())):
            raise ValueError
        version, rows = json.loads(src.read(_MAX + 1))
    if (type(version) is not str or not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,5}){2}", version)
            or type(rows) is not list or not 1 <= len(rows) <= _TAIL + 2):
        raise ValueError
    date = datetime.strptime(_NAME.fullmatch(path.name)[1], "%Y%m%d-%H%M%S-%f")
    result = [f"{date:%Y-%m-%d %H:%M:%S}   SkyUse {version}"]
    before = 0
    for row in rows:
        if type(row) is not list or not 2 <= len(row) <= 10:
            raise ValueError
        ms, *codes = row
        if (type(ms) is not int or not before <= ms <= 10**12
                or any(type(c) is not str or c not in _CODES for c in codes)):
            raise ValueError
        result.append(f"{ms:>8} ms  (+{ms - before:>5})  " + "  ".join(codes))
        before = ms
    # Explanations are generated in the current UI language after validating
    # the complete session. Never write translated text to the report file.
    if explain:
        hint = explain(rows)
        if hint:
            result.insert(1, "→ " + hint)
    return "\n".join(result)


def report(*, explain=None) -> str:
    reports = []
    try:
        with _LOCK:
            for path in _files()[:_LIMIT]:
                try:
                    reports.append(_read(path, explain))
                except _ERRORS:
                    continue
    except _ERRORS:
        pass
    return "\n\n".join(reports)


def _codes(event):
    if type(event) is not dict:
        return ()
    kind = event.get("event")
    if kind == "heard":
        return ("recognized",)
    if kind == "wake_match":
        return ("wake_match",)
    if kind == "voice_diagnostic":
        code = event.get("code")
        return (code,) if type(code) is str and code in _CODES else ()
    if kind not in ("live", "listen", None):
        return ()
    values = []
    for field in ("status", "mic_stage", "voice_notice", "reason"):
        value = event.get(field)
        if field == "reason" and value == "outlook_unavailable":
            value = "draft_unavailable"
        if type(value) is str and value in _CODES:
            values.append(value)
        elif field == "reason" and value:
            values.append("unknown_reason")
    if event.get("awaiting_command") is True:
        values.append("waiting_command")
    if event.get("full_access") is True:
        values.append("session_grant")
    if event.get("outcome") in ("error", "stopped", "completed"):
        values.append("result")
    return tuple(dict.fromkeys(values))


class Trace:
    """Called on the Studio pipe reader, never on a microphone or playback callback."""

    def __init__(self, args):
        self.started = time.monotonic()
        self.pending = ""
        self.skip = self.final = self.truncated = False
        self.path = None
        self.tail = deque(maxlen=_TAIL)
        self.first = [0, "voice_only" if args[0] == "listen" else "screen" if "--screen" in args else "window",
                      "with_planner" if "--provider" in args else "direct_only",
                      "full_access" if "--full-access" in args else "input_enabled" if "--apply" in args else "observe",
                      "mic_enabled" if "--mic" in args else "mic_disabled"]
        if "--mic" in args:
            self.first.append("personal_wake" if "--personal-wake" in args else "standard_wake")
        try:
            with _LOCK:
                if not enabled():
                    return
                name = f"live-{datetime.now():%Y%m%d-%H%M%S-%f}-{secrets.token_hex(6)}.json"
                path = _folder() / name
                path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                _check_path(path)
                if _exists(path):
                    return
                _save(path, [self.first])
                self.path = path
                for old in _files()[_LIMIT:]:
                    old.unlink()
        except _ERRORS:
            self.path = None

    def mark(self, *codes):
        if (self.path is None or not 1 <= len(codes) <= 9
                or any(type(c) is not str or c not in _CODES for c in codes)):
            return
        try:
            with _LOCK:
                if self.path is None:
                    return
                if self.tail and self.tail[-1][1:] == list(codes) and codes != ("wake_missed",):
                    return
                if not enabled() or not _exists(self.path):
                    self.path = None
                    return
                self.truncated |= len(self.tail) == _TAIL
                self.tail.append([round((time.monotonic() - self.started) * 1000), *codes])
                rows = [self.first]
                if self.truncated:
                    rows.append([self.tail[0][0], "truncated"])
                _save(self.path, [*rows, *self.tail])
        except _ERRORS:
            self.path = None

    def feed(self, chunk):
        if self.path is None:
            return
        # A partial line exists in memory only until its newline. Never
        # persist stdout, stderr, transcripts, command arguments or exceptions.
        for part in chunk.splitlines(keepends=True):
            if not self.skip:
                self.pending += part
                self.skip = len(self.pending) > 16384
            if not part.endswith("\n"):
                continue
            if not self.skip:
                try:
                    codes = _codes(json.loads(self.pending))
                    self.final |= "result" in codes
                    self.mark(*codes)
                except _ERRORS:
                    pass
            self.pending = ""
            self.skip = False

    def finish(self, code, stopping=False):
        self.pending = ""
        status = {0: "exit_ok", 0xC0000005: "exit_access_violation",
                  -9: "exit_killed", -6: "exit_abort", -15: "exit_killed"}.get(code, "exit_error")
        self.mark("process_exit", status, *(["studio_stop"] if stopping else []),
                  *([] if self.final else ["missing_result"]))
        self.path = None
