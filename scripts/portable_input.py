"""Short input leases. Desktop callbacks do not receive model-generated code."""
from contextlib import contextmanager
import math
import re
import threading
from time import perf_counter as clock
from risk import category, SYSTEM_APPS
from skydive_pipeline.local_commands import tab_keys
from skydive_pipeline import input_review
from skydive_pipeline.cursor_motion import DragPath, Flight, validate_speed

HANDOFF = "Maus übernommen. Eingabe angehalten."
INTERRUPTED = "Fokuswechsel. Eingabe angehalten."
FIELD = "Textfeld hat Fokus. Steuertaste zurückgehalten."
NO_FOCUS = "Tastaturziel nicht prüfbar. Eingabe angehalten."
RELEASE_FAILED = "Eine Eingabe konnte nicht freigegeben werden. Sitzung angehalten."
BLOCKED = SYSTEM_APPS | {"iterm2", "iterm", "terminal", "konsole", "xterm", "kitty",
                         "alacritty", "wezterm", "tilix", "gnome-terminal-server",
                         "gnome-terminal", "gnome-console", "org.gnome.console", "ghostty",
                         "xfce4-terminal", "lxterminal", "org.gnome.ptyxis", "loginwindow",
                         "system settings", "system preferences", "securityagent", "keychain access"}
MOUSE = frozenset(("move", "click", "right", "double", "drag", "wheel"))
HOLD = re.compile(r"(left|right|up|down|space|[a-z0-9])")
KEYS = {"tab", "shift+tab", "home", "end", "pageup", "pagedown", "ctrl+l", "ctrl+a"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(n, lo, hi, name):
    require(type(n) is int and lo <= n <= hi, f"{name} muss zwischen {lo} und {hi} liegen.")
    return n


def chord(keys):
    require(type(keys) is list and 1 <= len(keys) <= 6 and
            all(type(k) is str and HOLD.fullmatch(k.lower()) for k in keys)
            and len({k.lower() for k in keys}) == len(keys), "Ungültige Halte-Tasten.")
    return tuple(k.lower() for k in keys)


def validate(step, *, permit=None):
    require(isinstance(step, dict), "Ungültiger Schritt.")
    validate_speed(step)
    op = step.get("action")
    if op == "wait_label":
        from skydive_pipeline.label_wait import validate_label
        return validate_label(step,accessibility="accessibility")
    fields = dict(key={"key"}, hold={"keys","duration_ms"}, type={"text"},
                  focus={"window"}, wait_change={"threshold","timeout_ms","region"})
    require(op in fields or op in MOUSE, "Unbekannte Aktion.")
    allowed = fields.get(op, {"target","via","region","colors","tolerance","ticks","duration_ms","to","anchor","point","speed","waypoints"})
    require(set(step) <= allowed | {"action", "wait_ms"}, "Unpassende Aktionsfelder.")
    number(step.get("wait_ms", 0), 0, 10000, "wait_ms")
    if op == "focus":
        require(isinstance(step.get("window"), str), "Fensterkennung fehlt.")
    if op == "key":
        k = step.get("key", "")
        require(isinstance(k, str) and (k.lower() in KEYS or k.lower() in tab_keys() or HOLD.fullmatch(k.lower())),
                "Nicht freigegebene Taste.")
    if op == "hold":
        chord(step.get("keys"))
        number(step.get("duration_ms"), 16, 2500, "duration_ms")
    if op == "type":
        text = step.get("text")
        require(isinstance(text, str) and text.isprintable() and 0 < len(text.encode("utf-16-le")) <= 8192
                and not category(text=text), "Nur nicht vertraulichen einzeiligen Text eingeben.")
    if "region" in step:
        box = step["region"]
        require(type(box) is list and len(box) == 4 and all(type(i) is int and 0 <= i <= 32768 for i in box)
                and min(box[2:]) >= 8, "Ungültiger Ausschnitt.")
    if op == "wait_change":
        number(step.get("timeout_ms", 3000), 1, 60000, "timeout_ms")
        require(type(step.get("threshold", .08)) in (int, float) and 0 < step.get("threshold", .08) <= 2,
                "Ungültige Schwelle.")
    if op in MOUSE:
        if "anchor" in step:
            require(isinstance(step["anchor"],str) and re.fullmatch("[0-9a-f]{16}",step["anchor"])
                    and step.get("via") != "color", "Ungültige Zielreferenz.")
        target = step.get("target", "")
        require(isinstance(target, str) and 0 < len(target.strip()) <= 200 and
                (not category(target=target) or permit is not None and step==permit.step),
                "Sichtbares, freigegebenes Ziel erforderlich.")
        via = step.get("via", "auto")
        require(via in ("auto","accessibility","ocr","color","preview"), "Unbekannte Zielsuche.")
        from skydive_pipeline.preview_target import validate_point
        validate_point(step)
        if via == "color":
            colors = step.get("colors")
            require(isinstance(colors, dict) and isinstance(colors.get(target), str)
                    and re.fullmatch("#[0-9a-fA-F]{6}", colors[target]), "Farbe im Format #rrggbb fehlt.")
            number(step.get("tolerance", 14), 0, 45, "tolerance")
        else:
            require(not ({"colors","tolerance"} & set(step)), "Farbparameter erfordern color.")
        if op == "wheel":
            require(number(step.get("ticks"), -12, 12, "ticks") != 0, "ticks darf nicht 0 sein.")
        else:
            require("ticks" not in step, "ticks erfordert wheel.")
        if op == "drag":
            number(step.get("duration_ms", 350), 60, 2500, "duration_ms")
            to = step.get("to")
            require(isinstance(to, list) and len(to) == 2 and
                    all(type(v) is int and 0 <= v <= 32768 for v in to), "Zielpunkt fehlt.")
        else:
            require(not ({"to","duration_ms"} & set(step)), "Unzulässige Mausparameter.")


class Guard:
    def __init__(self, driver, window, feed, expiry):
        self.lock = threading.RLock()
        self.io, self.target, self.feed = driver, window, feed
        self.expiry, self.until = expiry, 0
        self.down, self.pressed = (), set()
        self.armed, self.pointer = False, None
        self.cursor = None
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.thread.start()

    def enable_cursor(self):
        import os
        if (self.io.read_only or not self.io.input or not getattr(type(self.io),"cursor_supported",False)
                or os.getenv("SKYUSE_CURSOR")=="0"):return
        from skydive_pipeline.cursor_surface import Surface
        with self.lock:
            if self.feed.closed.is_set() or self.cursor:return
            try:self.cursor=Surface(self.io)
            except OSError:pass

    def release(self):
        with self.lock:
            self.until = 0
            failed = False
            # One rejected key-up must not prevent release of the remaining
            # modifiers or a held mouse button. Keep only failures for cleanup.
            for key in reversed(self.down):
                try:
                    self.io.key(key, False)
                except Exception:
                    failed = True
                else:
                    self.down = tuple(k for k in self.down if k != key)
            for button in list(self.pressed):
                try:
                    self.io.button(button, False)
                except Exception:
                    failed = True
                else:
                    self.pressed.discard(button)
            if failed:
                self.feed.close(RELEASE_FAILED)
                raise RuntimeError(RELEASE_FAILED)

    def close(self):
        self.feed.close()
        self.thread.join(.6)
        self.release()

    def watch(self):
        try:
            while not self.feed.closed.wait(.012 if self.armed else .055):
                if clock() >= self.expiry():
                    self.feed.close("Sitzung abgelaufen.")
                    break
                with self.lock:
                    if self.armed:
                        if self.until and clock() >= self.until:
                            self.release()
                        self.check()
                    elif not self.io.read_only:
                        pos,_,esc,_=self.io.states()
                        if esc:self.feed.close("Esc gedrückt.")
                        if self.cursor:self.cursor.check(pos,self.target)
        except Exception as exc:
            self.feed.close(str(exc) if isinstance(exc, RuntimeError) else INTERRUPTED)
        finally:
            try:
                self.release()
            except RuntimeError:
                # The feed is closed and close() retries only unacknowledged ups.
                pass
            finally:
                if self.cursor:self.cursor.close()

    def check(self, initial=False):
        input_review.check()
        if self.feed.closed.is_set():
            raise RuntimeError(self.feed.reason)
        pos, buttons, esc, extra = self.io.states()
        if esc:
            raise RuntimeError("Esc gedrückt.")
        if extra or buttons != self.pressed:
            raise RuntimeError("Maustaste oder Modifikatortaste gedrückt.")
        if self.pointer is not None and math.dist(self.pointer, pos) > 2:
            raise RuntimeError(HANDOFF)
        if self.io.foreground() != self.target.xid:
            raise RuntimeError(INTERRUPTED)
        now = self.io.current(self.target)
        if now != self.target:
            raise RuntimeError("Fenstertitel oder Sitzungszustand geändert. Eingabe angehalten.")
        if initial:
            self.pointer = pos

    @contextmanager
    def arm(self):
        require(not self.io.read_only and self.io.input, "Diese Sitzung erlaubt nur Beobachtung.")
        require(self.target.app.casefold() not in BLOCKED, "Gesperrtes Systemfenster.")
        acquired = False
        try:
            with self.lock:
                require(not self.armed, "Eingabe läuft bereits.")
                self.check(initial=True)
                self.armed = acquired = True
            yield
        except RuntimeError as err:
            self.feed.close(str(err))
            raise
        finally:
            # A second rejected request cannot disarm the active lease.
            if acquired:
                with self.lock:
                    try:
                        self.release()
                    finally:
                        self.armed, self.pointer = False, None

    def field(self, purpose, previous=None):
        try:
            kind, identity = self.io.access(self.target, focus=True)
        except Exception:
            raise RuntimeError(NO_FOCUS) from None
        if kind not in ("control","edit") or identity is None or (purpose == "type" and kind != "edit"):
            raise RuntimeError(NO_FOCUS)
        if purpose == "control" and kind != "control":
            raise RuntimeError(FIELD)
        if previous is not None and previous != identity:
            raise RuntimeError("Eingabefeld gewechselt.")
        return identity

    def keys(self, desired, ttl):
        with self.lock:
            if self.cursor:self.cursor.clear()
            self.check()
            require(self.armed, "Tastatursteuerung beendet.")
            require(len(set(desired)) == len(desired), "Doppelte Taste.")
            for key in reversed(self.down):
                if key not in desired:
                    self.io.key(key, False)
                    self.down = tuple(k for k in self.down if k != key)
            for key in desired:
                if key not in self.down:
                    self.down += (key,)
                    self.io.key(key, True)
            self.until = clock() + ttl / 1000 if desired else 0

    def delay(self, ms):
        if input_review.active():
            end=clock()+ms/1000
            while True:
                input_review.check()
                left=end-clock()
                if left<=0:
                    return
                if self.feed.closed.wait(min(.008,left)):
                    raise RuntimeError(self.feed.reason)
        if self.feed.closed.wait(ms / 1000):
            raise RuntimeError(self.feed.reason)

    def keyboard(self, step):
        if self.cursor:self.cursor.clear()
        op = step["action"]
        if op == "type":
            units = self.io.text_units(step["text"])
            target = self.field("type")
            if units is None:
                # Only X11 may report an unmapped character before the first key.
                def guard():
                    self.field("type", target)
                    self.check()
                    require(self.armed, "Tastatursteuerung beendet.")

                with self.lock:
                    self.check()
                    require(self.armed, "Tastatursteuerung beendet.")
                    self.io.insert_text(self.target, target, step["text"], guard)
                return
            for unit in units:
                self.field("type", target)
                with self.lock:
                    self.check()
                    require(self.armed, "Tastatursteuerung beendet.")
                    self.io.type_unit(unit)
        else:
            keys = chord(step["keys"]) if op == "hold" else tuple(step["key"].lower().split("+"))
            self.field("control" if op == "hold" or (len(keys) == 1 and (len(keys[0]) == 1 or keys[0] == "space"))
                       else "navigate")
            duration = step.get("duration_ms", 24)
            input_review.check(duration/1000)
            self.keys(keys, duration)
            self.delay(duration)
            self.release()

    def move(self, point):
        with self.lock:
            self.check()
            require(self.armed, "Maussteuerung beendet.")
            x, y = point
            left, top, w, h = self.target.bounds
            require(0 <= x < w and 0 <= y < h, "Mausziel außerhalb des Fensters.")
            self.io.motion(left+x, top+y, bool(self.pressed))
            self.pointer = (left+x, top+y)
            self.check()
            require(self.io.hit(self.target), "Mausziel wird von einem anderen Fenster verdeckt.")
            if self.cursor:self.cursor.show("move",self.pointer)

    def mouse(self, step, point, gesture=None, *, recheck=None, immediate=False):
        op = step["action"]
        speed = step.get("speed", getattr(self,"cursor_speed","balanced"))
        drag_path = None
        if op == "drag":
            drag_path = DragPath.plan(point, step["to"], bounds=self.target.bounds[2:],
                                      waypoints=step.get("waypoints",()), speed=speed,
                                      duration_ms=step.get("duration_ms"))
        with self.lock:
            self.check()
            require(self.armed, "Maussteuerung beendet.")
            left, top, width, height = self.target.bounds
            require(0 <= point[0] < width and 0 <= point[1] < height, "Ziel außerhalb des Fensters.")
            if drag_path:
                require(0 <= drag_path.target[0] < width and 0 <= drag_path.target[1] < height,
                        "Ziehziel außerhalb des Fensters.")
            origin = (self.pointer[0]-left, self.pointer[1]-top)
        def guarded():
            with self.lock:
                self.check()
                require(self.armed, "Maussteuerung beendet.")
        if (not immediate and step.get("via") != "color" and 0 <= origin[0] < width and 0 <= origin[1] < height
                and tuple(point) != origin):
            flight = Flight.plan(origin, point, speed=speed)
            input_review.check(flight.seconds)
            flight.play(lambda x, y: self.move((x, y)), guarded, sleep=lambda dt: self.delay(dt*1000))
            if flight.seconds and recheck and op != "move":
                guarded()
                recheck()
                guarded()
        else:
            self.move(point)
        if op == "move":
            return
        if op == "wheel":
            with self.lock:
                self.check()
                require(self.io.hit(self.target), "Scrollziel verdeckt.")
                self.io.scroll(step["ticks"])
                if self.cursor:self.cursor.show("wheel",self.pointer)
            return
        button = 3 if op == "right" else 1
        if op == "drag":
            input_review.check(sum(p.seconds for p in drag_path.segments))
        for seq in range(1, 3 if op == "double" else 2):
            if seq > 1:
                self.delay(65)
            with self.lock:
                self.check()
                require(self.io.hit(self.target), "Ziel verdeckt.")
                if gesture:gesture.begin()
                self.pressed.add(button)
                if op=="drag":self.until=clock()+2.58
                self.io.button(button, True, seq)
                if gesture:gesture.pressed(point)
                if self.cursor and op=="drag":self.cursor.show("down",self.pointer)
            if op == "drag":
                def drag_move(x, y):
                    coordinate = (x, y)
                    with self.lock:
                        require(button in self.pressed, "Ziehbewegung abgelaufen.")
                        self.move(coordinate)
                    if gesture:gesture.moved(coordinate)
                drag_path.play(drag_move, guarded, sleep=lambda dt: self.delay(dt*1000))
                guarded()
            with self.lock:
                self.io.button(button, False, seq)
                self.pressed.discard(button)
                if op=="drag":self.until=0
                if gesture:gesture.released()
                if self.cursor and (op!="double" or seq==2):
                    self.cursor.show("up" if op=="drag" else op,self.pointer)
