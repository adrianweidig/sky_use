"""Classify a stopped window worker without retaining its prompt, images or inputs."""
from __future__ import annotations

from collections import OrderedDict
from enum import IntEnum
import os
import subprocess
from threading import Lock


class End(IntEnum):
    MANUAL = 71
    CAPTURE = 72
    FOCUS = 73
    IDLE = 74
    DESKTOP = 75
    INDICATOR = 76


def classify(message):
    if message in ("Maus übernommen. Eingabe angehalten.", "Maustaste oder Modifikatortaste gedrückt.",
                   "Esc gedrückt.", "Manuelle Übernahme oder Stopp.", "Manuell angehalten. Neue Sitzung erforderlich."):
        return End.MANUAL
    if message in ("Videostream beendet.", "Fenster verschoben oder skaliert. Sitzung neu starten.",
                   "Stream beendet, Fenster verändert oder minimiert."):
        return End.CAPTURE
    if message in ("Fokuswechsel. Eingabe angehalten.", "Tastaturfokus gewechselt.",
                   "Eingabefeld gewechselt.", "Fenstertitel oder Sitzungszustand geändert. Eingabe angehalten."):
        return End.FOCUS
    if message.startswith("Windows gesperrt oder Desktop inaktiv"):
        return End.DESKTOP
    return None


_REASONS = {
    End.MANUAL: ("manual_stop", "Manuelle Übernahme oder Stopp."),
    End.CAPTURE: ("capture_ended", "Aufnahme beendet. Das Fenster kann geschlossen, minimiert, verschoben oder skaliert worden sein."),
    End.FOCUS: ("input_interrupted", "Fokuswechsel. Eingabe angehalten."),
    End.IDLE: ("idle_timeout", "Sitzung nach Inaktivität beendet."),
    End.DESKTOP: ("desktop_unavailable", "Windows gesperrt oder Desktop inaktiv. Sitzung gestoppt."),
    End.INDICATOR: ("indicator_closed", "Die Steuerungsanzeige wurde geschlossen."),
}
# Only the initiating MCP host can attest to a worker's exit. A second host
# or an unrecognized token must report uncertainty instead of claiming success.
_workers = OrderedDict()
_lock = Lock()


def interruption(result, reason, *, manual=False):
    """Refine a generic watchdog stop only with the worker's own evidence."""
    if result.get("error") != "Manuelle Übernahme oder Stopp." or manual:
        return result
    if reason in (End.FOCUS, End.CAPTURE, End.DESKTOP):
        code, message = _REASONS[reason]
        result.update(error=message, code=code, stopped=True, check_effect_before_retry=True)
    return result


def remember(token, process, owner=None):
    with _lock:
        _workers[token] = process,owner
        if len(_workers) > 16:
            _workers.popitem(last=False)


def read_owner(child):
    """Use the interpreter PID from its private pipe. Popen.pid may identify a venv launcher."""
    data=child.stdout.readline(64)
    if not data.startswith(b"skyuse-owner ") or not data.endswith(b"\n"):
        raise RuntimeError("The SkyUse worker did not report its process identity.")
    owner=int(data[13:])
    if not 0 < owner < 0xffffffff:
        raise RuntimeError("Invalid SkyUse worker identity.")
    return owner


def allow_focus(child,owner=None):
    """Pass only an existing Windows foreground right to our explicit activation worker."""
    if os.name!="nt" or child is None or child.poll() is not None:
        return False
    pid = child.pid if owner is None else owner
    if type(pid) is not int or not 0 < pid < 0xffffffff:
        return False
    import ctypes
    try:
        allow=ctypes.WinDLL("user32.dll",winmode=0x800).AllowSetForegroundWindow
        allow.argtypes=[ctypes.c_uint32]
        allow.restype=ctypes.c_int
        return bool(allow(pid))
    except (AttributeError,OSError):
        return False


def focus_request(token, request):
    if (request.get("op")!="run" or request.get("apply") is not True
            or not any(isinstance(p,dict) and p.get("action")=="focus" for p in (request.get("plan") or []))):
        return
    with _lock:
        worker=_workers.get(token)
    if worker:
        allow_focus(*worker)


def unavailable(token, operation, winerror):
    if winerror == 231:  # ERROR_PIPE_BUSY
        return dict(error="Die Sitzung bearbeitet noch einen Auftrag.",code="session_busy",
                    check_effect_before_retry=True,next="Laufenden Auftrag abwarten. Keine Eingabe wiederholen.")
    if winerror == 5:
        return dict(error="Kein Zugriff auf die Sitzung.",code="session_access_denied",
                    check_effect_before_retry=True,next="Die Sitzung nur im ursprünglichen Benutzerkontext verwenden.")
    with _lock:
        worker = _workers.get(token)
    if worker and winerror in (2,109,232,233):
        try:
            status = worker[0].wait(timeout=2 if operation=="stop" else .25)
        except subprocess.TimeoutExpired:
            if operation=="stop":
                return dict(error="Freigabe der eigenen Sitzung noch nicht bestätigt.",
                            code="release_pending", check_effect_before_retry=True,
                            next="Keine neue Eingabe. Eigene Sitzung erneut auf Beendigung prüfen.")
            status = None
        except OSError:
            status = None
        if status in _REASONS or status == 0:
            code, reason = _REASONS.get(status, ("already_stopped", "Sitzung bereits beendet."))
            result = dict(stopped=True, already_ended=True, code=code, input_state="stopped")
            if status in (End.MANUAL, End.INDICATOR):
                result["requires_user_resume"] = True
                result["next"] = "Keine Eingaben oder Fokuswechsel bis zur erneuten Freigabe."
            if operation == "stop":
                return result
            result.update(error=reason, check_effect_before_retry=True)
            result.setdefault("next","Nichts wiederholen. Sichtbare Fenster neu prüfen. Für ein geändertes Fenster den Ausschnitt neu bestimmen.")
            return result
    return dict(error="Sitzung nicht erreichbar. Ende oder letzte Wirkung nicht bestätigt.",
                code="session_unavailable",check_effect_before_retry=True,
                next="Keine Eingabe wiederholen. Eigene Sitzung und sichtbare Wirkung prüfen.")
