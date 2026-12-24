"""One explicit, same-window receipt for a plan. Never retries input."""
from time import perf_counter as clock, sleep

PICTURE = {"preview_region", "watch_region", "preview_timeout_ms", "settle_ms"}
OPTIONS = PICTURE | {"goal_region", "guard_region"}
OBSERVATIONS = ("wait_change", "wait_label")
RECHECK = "Die Eingabe wurde ausgeführt. Wirkung im Ziel prüfen, nicht erneut senden."


def validate_options(request):
    if not OPTIONS.intersection(request):
        return
    if "goal_region" in request and PICTURE.intersection(request):
        raise ValueError("Entweder goal_region für das Ergebnis oder preview_region für ein Bild verwenden.")
    if (request.get("apply") is not True or not {"preview_region", "goal_region", "guard_region"}.intersection(request)
            or not isinstance(request.get("plan"), list) or not request["plan"]
            or any(not isinstance(s, dict) or s.get("action") == "focus" for s in request["plan"])
            or all(s.get("action") in OBSERVATIONS for s in request["plan"])):
        raise ValueError("Rückmeldung erfordert eine freigegebene Eingabe im selben Fenster ohne focus.")
    if "guard_region" in request:
        moves = [s for s in request["plan"] if s.get("action") not in OBSERVATIONS]
        if len(moves) < 2 or any(s.get("follow_ms") for s in moves):
            raise ValueError("guard_region benötigt mindestens zwei Eingaben ohne laufende Mausverfolgung.")
    for name in ("preview_region", "watch_region", "goal_region", "guard_region"):
        if name not in request:
            continue
        r = request[name]
        if (type(r) is not list or len(r) != 4 or invalid_dimensions(r)
                or r[2] * r[3] > 4_000_000):
            raise ValueError("Engen Ausschnitt [x,y,Breite,Höhe] mit höchstens 4 Mio. Pixeln wählen.")
    if not PICTURE.intersection(request):
        return
    if "preview_region" not in request:
        raise ValueError("Für Bildrückmeldung fehlt preview_region.")
    if not inside(request.get("watch_region", request["preview_region"]), request["preview_region"]):
        raise ValueError("watch_region muss innerhalb von preview_region liegen.")
    timeout = request.get("preview_timeout_ms", 400)
    if type(timeout) is not int or not 1 <= timeout <= 2000:
        raise ValueError("preview_timeout_ms muss zwischen 1 und 2000 liegen.")
    if "settle_ms" in request:
        quiet = request["settle_ms"]
        if type(quiet) is not int or not 1 <= quiet <= 500 or quiet >= timeout:
            raise ValueError("settle_ms muss bei 1 bis 500 ms und unter preview_timeout_ms liegen.")


def invalid_dimensions(box):
    return any(type(i) is not int or not 0 <= i <= 32768 for i in box) or min(box[2:]) < 8


def inside(box, outer):
    return all(a >= b and a + w <= b + h for a, b, w, h in zip(box[:2], outer[:2], box[2:], outer[2:]))


def identity(state):
    if not state.get("foreground"):
        raise ValueError("Bildrückmeldung nur im aktiven Zielfenster.")
    return state["window"], state["generation"], tuple(state["bounds"])


def changed(before, current):
    # Compare sampled BGR pixels with the pre-input view, ignoring alpha, minor
    # encoding noise and lone outliers. This is a repaint cue, never goal proof.
    from PIL import Image, ImageChops
    delta = ImageChops.difference(Image.frombytes("RGB", before.size, current, "raw", "BGRX"), before)
    r,g,b = delta.split()
    hits = ImageChops.lighter(r, ImageChops.lighter(g,b)).histogram()
    return sum(hits[16:]) >= max(3, (before.width * before.height + 399) // 400)


def sampler(dll, generation, region):
    from PIL import Image
    from .frames import RegionStream
    size = min(96, region[2]), min(64, region[3])
    stream = RegionStream(dll, generation, region, size)
    if hasattr(stream, "repaint_only"):
        stream.repaint_only = True
    pixels = stream.next()
    if pixels is None:
        raise ValueError("Kein Ausgangsbild. Keine Eingabe ausgeführt.")
    return stream, Image.frombytes("RGB", size, bytes(pixels), "raw", "BGRX")


class GuardStop(ValueError):
    # A changed target ends this plan. Keep an otherwise healthy capture
    # available for inspection, just as for a changed preview anchor.
    def __init__(self, reason):
        super().__init__({"changed":"Kontrollbereich verändert.",
                          "timeout":"Kein neues Bild für den Kontrollbereich.",
                          "unavailable":"Kontrollbereich nicht mehr sicher prüfbar."}[reason])
        self.details = dict(stopped=True, input_state="stopped", code="scene_"+reason,
                            next="Folge gestoppt. Bisherige Schritte und sichtbare Wirkung prüfen. Nicht erneut abspielen.")


class SceneGuard:
    """Keep one small local reference for the entire plan, including slow target lookups."""
    def __init__(self, dll, generation, region, verify):
        self.dll, self.verify = dll, verify
        self.stream, self.before = sampler(dll, generation, region)
        self.sampled = self.stream.frame
        self.after = None
        self.not_before = 0.
        self.checks = 0
        verify()

    def sent(self, receipt):
        if receipt.get("applied"):
            self.after = max(self.stream.frame, receipt["input_frame"])
            self.not_before = clock() + .04

    def ready(self):
        # A hover repaint can precede the dialog. Let the app handle the input
        # before grounding the next target. An explicit wait_ms counts as well.
        remaining = self.not_before - clock()
        if remaining > 0:
            sleep(remaining)
        if self.after is not None:
            # A dialog can invalidate the next target altogether. Stop before
            # doing OCR/UIA or spending a model request on the wrong screen.
            self._observe()
            self.after = None

    def check(self):
        # Run immediately before dispatch, after any wait and target lookup.
        self._observe()
        self.checks += 1

    def _observe(self):
        try:
            current = self.verify()
            if self.after is not None or current["frames"] > self.stream.frame:
                lower = max(self.stream.frame, self.after or 0, current["frames"]-1)
                self.stream.frame = lower
                deadline = clock() + .16
                while True:
                    pixels = self.stream.next()
                    self.verify()
                    if pixels is not None and self.stream.frame > lower:
                        self.sampled = self.stream.frame
                        if changed(self.before, bytes(pixels)):
                            raise GuardStop("changed")
                        break
                    if clock() >= deadline:
                        raise GuardStop("timeout")
        except GuardStop:
            raise
        except Exception:
            if self.dll.sky_watch(0):
                raise RuntimeError("Manuelle Übernahme oder Stopp.") from None
            raise GuardStop("unavailable") from None


def settled_crop(stream, before, verify, deadline, quiet, preview, crop, info):
    """Wait for a changed patch that stays still across distinct capture frames.

    Compare against a copy, not the last sample. Small changes can accumulate,
    and the native BGRA buffer is overwritten on every read. A stalled stream
    or an intermediate value cannot qualify merely because time has passed.
    """
    from PIL import Image
    ref = before
    since = None
    last_frame = stream.frame
    info.update(state="timeout", settle_ms=quiet)
    while clock() < deadline:
        verify()
        data = stream.next()
        if data is None or stream.frame <= last_frame:
            continue
        now = clock()
        if now > deadline:
            break
        last_frame = stream.frame
        info.update(state="unstable", sampled_frame=last_frame)
        raw = bytes(data)
        if changed(ref, raw):
            ref = Image.frombytes("RGB", before.size, raw, "raw", "BGRX")
            since = now
            continue
        if since is None or not changed(before, raw):
            # No change yet or a transient highlight reverted. Never certify
            # the original view as the new result.
            since, ref = None, before
            continue
        age = max(0., getattr(stream, "age_ms", 0.))
        span = (now - since) * 1000 - age
        if span < quiet:
            continue
        verify()
        reply = preview(crop)
        verify()
        # If capture advanced during encoding, confirm the watched area once
        # more. Drop the candidate on a race, never repeat the action.
        if reply["preview"]["frame"] > last_frame:
            fresh = stream.next()
            verify()
            if (fresh is None or stream.frame < reply["preview"]["frame"]
                    or changed(ref, bytes(fresh)) or not changed(before, bytes(fresh))):
                since, ref = None, before
                continue
        info.update(quiet_ms=round(span, 2))
        return reply
    return None


def run_with_feedback(request, dll, state, run, preview, *, check_goal=None):
    """Validate before sending. Sample only the chosen area into a private, bounded buffer."""
    if not OPTIONS.intersection(request):
        return run(request["plan"], request["apply"])
    validate_options(request)
    text_only = "goal_region" in request
    if text_only and check_goal is None:
        raise ValueError("goal_region benötigt ein success_label beim Sitzungsstart.")
    crop = request.get("goal_region" if text_only else "preview_region")
    region = request.get("watch_region", crop)
    initial = state()
    binding = identity(initial)
    _, generation, bounds = binding
    for box in (crop, request.get("guard_region")):
        if box and (tuple(box[2:]) == bounds[2:] or not inside(box, (0, 0, *bounds[2:]))):
            raise ValueError("Teilbereich innerhalb des aktuellen Fensters wählen.")
    def verify():
        if dll.sky_watch(0):
            raise RuntimeError("Manuelle Übernahme oder Stopp.")
        current = state()
        if identity(current) != binding:
            raise RuntimeError("Aufnahme unterbrochen oder Fenster geändert.")
        return current

    if dll.sky_watch(0):
        raise RuntimeError("Manuelle Übernahme oder Stopp.")
    baseline = initial["frames"]
    if "preview_region" in request:
        stream, before = sampler(dll, generation, region)
        baseline = stream.frame
        verify()
    if "guard_region" in request:
        guard = SceneGuard(dll, generation, request["guard_region"], verify)
        result = run(request["plan"], True, guard=guard)
        result["guard"] = dict(checks=guard.checks, frame=guard.sampled)
    else:
        result = run(request["plan"], True)
    if not crop or result.get("error") or result.get("stopped") or not any(s.get("applied") for s in result["steps"]):
        return result

    # Post-input failures must preserve the original receipt, including applied steps.
    start = clock()
    info = result["feedback"] = {"state":"unavailable"}
    try:
        if dll.sky_watch(0) or identity(result["stream"]) != binding:
            raise RuntimeError("Aufnahme gewechselt.")
        # A fast UI can repaint before the input call returns. On a
        # damage-driven stream this may be the only frame we ever see.
        # Never accept a frame older than the final step's receipt.
        last = next(s for s in reversed(result["steps"]) if s.get("applied"))
        finish = result["stream"]["frames"]
        after = max(baseline, last.get("input_frame", finish), finish-1)
        info["after_frame"] = after
        if text_only:
            verify()
            reply = check_goal(dict(region=crop, after_frame=after, timeout_ms=900, verify_goal=True))
            verify()
            if identity(reply["stream"]) != binding:
                raise RuntimeError("Aufnahme gewechselt.")
            if reply.get("timed_out"):
                info["state"] = "timeout"
            else:
                item = reply["verification"]
                if (type(item.get("frame")) is not int or item["frame"] <= after
                        or type(item.get("matches")) is not int or item["matches"] < 0
                        or item.get("matched") is not (item["matches"] == 1)
                        or item.get("source") not in ("controls", "ocr")):
                    raise ValueError("Ungültige Zielprüfung.")
                result["verification"] = {key:item[key] for key in ("matched","matches","source","frame")}
                info["state"] = "matched" if item["matched"] else "ambiguous" if item["matches"] else "not_found"
            result["stream"] = reply["stream"]
        elif "settle_ms" in request:
            stream.frame = after
            deadline = start + request.get("preview_timeout_ms", 400) / 1000
            reply = settled_crop(stream, before, verify, deadline, request["settle_ms"], preview, crop, info)
            verify()
            if reply is not None:
                attach_preview(result, info, reply, crop, info["sampled_frame"], True, state, binding, dll)
        else:
            deadline = start + request.get("preview_timeout_ms", 400) / 1000
            stream.frame = after
            detected = False
            while clock() < deadline:
                verify()
                data = stream.next()
                if data is not None and stream.frame > after and changed(before, bytes(data)):
                    detected = True
                    break
            verify()
            if stream.frame <= after:
                info["state"] = "timeout"
            else:
                attach_preview(result, info, preview(crop), crop, stream.frame, detected, state, binding, dll)
    except Exception:
        # Never pass backend exceptions, encoded bytes or a stale crop to a client.
        info["state"] = "unavailable"
        result.update(stopped=True, input_state="stopped")
        if dll.sky_watch(0):
            result.update(code="manual_stop",requires_user_resume=True)
        for key in ("stream", "preview", "_preview_jpeg", "verification"):
            result.pop(key, None)
    if info["state"] not in ("changed", "matched"):
        result.update(check_effect_before_retry=True, next=RECHECK)
        if info["state"] == "unstable":
            result["next"] = "Keine stabile Änderung bestätigt. Aktuellen Stand prüfen, keine Eingabe wiederholen."
        if info["state"] == "unavailable":
            result["next"] += " Bei Übernahme oder Stopp auf Freigabe warten."
    info["elapsed_ms"] = round((clock()-start)*1000, 2)
    return result


def attach_preview(result, info, reply, crop, frame, detected, state, binding, dll):
    meta = reply["preview"]
    if (meta["region"] != crop or meta["frame"] < frame
            or meta["mimeType"] != "image/jpeg" or not reply["_preview_jpeg"]):
        raise ValueError("Veraltete oder unpassende Bildrückmeldung.")
    latest = state()
    if identity(latest) != binding or dll.sky_watch(0):
        raise RuntimeError("Aufnahme unterbrochen.")
    result.update(preview=meta, _preview_jpeg=reply["_preview_jpeg"], stream=latest)
    info.update(state="changed" if detected else "unchanged", sampled_frame=frame)
