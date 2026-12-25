"""Local X11 window subscription. Never read a root image or remap a key."""
from __future__ import annotations

import os
from functools import wraps
import select
import threading
from time import perf_counter as clock, sleep

from Xlib import X, XK, display, error, protocol
from Xlib.ext import composite, damage, xtest

from portable_stream import Window

KEYS = dict(left="Left", right="Right", up="Up", down="Down", home="Home",
            end="End", tab="Tab", space="space", ctrl="Control_L", shift="Shift_L",
            pageup="Prior", pagedown="Next", esc="Escape")


class Capture:
    def __init__(self, target, feed):
        self.feed = feed
        self.thread = threading.Thread(target=self.pump, args=(target,), daemon=True)
        self.thread.start()

    def close(self):
        self.feed.close()
        self.thread.join(1)

    def pump(self, target):
        d = None
        try:
            d = display.Display()
            d.set_error_handler(lambda *_: self.feed.close("X11 hat die Aufnahme beendet."))
            if not (d.has_extension("Composite") and d.has_extension("DAMAGE")):
                raise RuntimeError("XComposite und XDamage erforderlich.")
            d.composite_query_version()
            d.damage_query_version()
            win = d.create_resource_object("window", target.xid)
            win.change_attributes(event_mask=X.StructureNotifyMask)
            win.composite_redirect_window(composite.RedirectAutomatic)
            d.sync()
            pix = win.composite_name_window_pixmap()
            dirty = win.damage_create(damage.DamageReportNonEmpty)
            w, h = self.feed.size
            geometry = pix.get_geometry()
            info = d.display.info
            if (geometry.width, geometry.height) != (w, h) or not (
                    info.image_byte_order == X.LSBFirst and geometry.depth in (24, 32)
                    and any(fmt.depth == geometry.depth and fmt.bits_per_pixel == 32
                            for fmt in info.pixmap_formats)):
                raise RuntimeError("Ein 32-Bit-BGRX-Fenster ohne externen Rand ist erforderlich.")
            visual = win.get_attributes().visual
            if not any(v.visual_id == visual and
                       (v.red_mask, v.green_mask, v.blue_mask) == (0xff0000, 0xff00, 0xff)
                       for dep in d.screen().allowed_depths for v in dep.visuals):
                raise RuntimeError("Nicht unterstützte Farbanordnung.")
            updated, next_read = True, 0
            while not self.feed.closed.is_set():
                while d.pending_events():
                    ev = d.next_event()
                    if ev.type in (X.UnmapNotify, X.DestroyNotify, X.ReparentNotify):
                        raise RuntimeError("Fenster nicht mehr freigegeben.")
                    if ev.type == X.ConfigureNotify and (ev.width, ev.height) != (w, h):
                        raise RuntimeError("Fenstergröße geändert. Neu prüfen.")
                    updated = True
                # One pending update at most. A static surface has no artificial FPS.
                if updated and clock() >= next_read:
                    d.damage_subtract(dirty)
                    at = clock()
                    pixels = pix.get_image(0, 0, w, h, X.ZPixmap, 0xffffffff).data
                    self.feed.push(pixels, at)
                    updated, next_read = False, at + 1/90
                if not d.pending_events():
                    select.select([d.fileno()], [], [], max(0., next_read - clock()) if updated else .05)
        except RuntimeError as err:
            self.feed.close(str(err))
        except Exception:
            self.feed.close("X11-Aufnahme nicht verfügbar. Freigabe und XComposite prüfen.")
        finally:
            # Disconnect also releases the named pixmap, damage and redirection.
            if d is not None:
                d.close()


def display_call(function):
    """Serialize round trips on the shared X connection across all control threads.

    A read on one thread must not consume the reply awaited by another. Capture
    owns a different Display. Never hold this lock during OCR or model calls.
    """
    @wraps(function)
    def call(self,*args,**kwargs):
        with self.display_lock:
            return function(self,*args,**kwargs)
    return call


class Driver:
    name = "X11"
    cursor_supported = True
    read_only = False
    def __init__(self):
        if not os.environ.get("DISPLAY"):
            raise RuntimeError("Kein aktiver X11-Desktop. DISPLAY und die angemeldete Sitzung prüfen.")
        try:
            self.d = display.Display()
        except Exception:
            raise RuntimeError("X11-Verbindung nicht möglich. Sitzung und XAUTHORITY prüfen.") from None
        self.display_lock = threading.RLock()
        self.root = self.d.screen().root
        self.atoms = {}
        self.a11y = None
        self.input = self.d.has_extension("XTEST")
        self.sent = {}
        self.escape = self.code("esc")

    def atom(self, name):
        if name not in self.atoms:
            self.atoms[name] = self.d.intern_atom(name)
        return self.atoms[name]

    def value(self, win, key):
        p = win.get_full_property(self.atom(key), X.AnyPropertyType)
        return p.value if p is not None and len(p.value) else ()

    def item(self, xid):
        w = self.d.create_resource_object("window", int(xid))
        if w.get_attributes().map_state != X.IsViewable:
            return
        attrs = self.value(w, "_NET_WM_PID")
        if not len(attrs) or not attrs[0]:
            return
        pid = int(attrs[0])
        title = self.value(w, "_NET_WM_NAME")
        title = bytes(title).decode("utf-8", "replace") if len(title) else w.get_wm_name()
        g = w.get_geometry()
        if not title or min(g.width, g.height) < 8:
            return
        pos = self.root.translate_coords(w, 0, 0)
        app = (w.get_wm_class() or ("", ""))[-1] or "X11"
        return Window(int(xid), pid, str(app), str(title), (pos.x, pos.y, g.width, g.height))

    @display_call
    def windows(self):
        result = []
        ids = self.value(self.root, "_NET_CLIENT_LIST_STACKING")
        if not len(ids):
            ids = self.value(self.root, "_NET_CLIENT_LIST")
        for xid in reversed(ids):
            try:
                info = self.item(xid)
                if info:
                    result.append(info)
            except error.XError:
                continue
        return result

    @display_call
    def current(self, window):
        try:
            info = self.item(window.xid)
            if info and info.token == window.token and info.app == window.app:
                return info
        except error.XError:
            pass
        raise RuntimeError("Zielfenster nicht mehr sichtbar.")

    @display_call
    def foreground(self):
        v = self.value(self.root, "_NET_ACTIVE_WINDOW")
        if not len(v):
            return 0
        # The window manager and X server must agree. A popup, lock screen or
        # another client holding keyboard focus invalidates the active handle.
        focus = self.d.get_input_focus().focus
        for _ in range(32):
            if not getattr(focus, "id", None) or focus.id == self.root.id:
                break
            if focus.id == int(v[0]):
                return focus.id
            focus = focus.query_tree().parent
        return 0

    @display_call
    def activate(self, target):
        self.current(target)
        if self.foreground() != target.xid:
            msg = protocol.event.ClientMessage(window=target.xid, client_type=self.atom("_NET_ACTIVE_WINDOW"),
                                               data=(32, [2, X.CurrentTime, 0, 0, 0]))
            self.root.send_event(msg, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            self.d.flush()
            end = clock() + .75
            while clock() < end and self.foreground() != target.xid:
                sleep(.012)
        if self.foreground() != target.xid:
            raise RuntimeError("Fokuswechsel. Eingabe angehalten.")

    def capture(self, target, feed):
        return Capture(target, feed)

    @display_call
    def code(self, key):
        sym = XK.string_to_keysym(KEYS.get(key, key))
        codes = [n for n, level in self.d.keysym_to_keycodes(sym) if level == 0]
        if not sym or not codes:
            raise ValueError("Taste im aktiven Tastaturlayout nicht verfügbar.")
        return codes[0]

    @display_call
    def states(self):
        bits = self.d.query_keymap()
        down = {i*8+j for i, b in enumerate(bits) if b for j in range(8) if b & (1 << j)}
        pointer = self.root.query_pointer()
        buttons = {i for i in range(1, 6) if pointer.mask & (1 << (7+i))}
        return (pointer.root_x, pointer.root_y), buttons, self.escape in down, bool(down - set(self.sent.values()))

    @display_call
    def hit(self, target):
        w = self.root
        for _ in range(32):
            child = w.query_pointer().child
            if not getattr(child, "id", None):
                return False
            if child.id == target.xid:
                return True
            w = child
        return False

    def _emit(self, *args, **kwargs):
        if not self.input:
            raise RuntimeError("XTest ist nicht verfügbar.")
        xtest.fake_input(self.d, *args, **kwargs)
        self.d.flush()

    @display_call
    def motion(self, x, y, drag=False):
        # Display.screen() contains connection-time dimensions. Re-read geometry
        # after a resize and reject holes between truly active RandR outputs.
        bounds = self.root.get_geometry()
        if not (0 <= x < min(bounds.width, 32768) and 0 <= y < min(bounds.height, 32768)):
            raise ValueError("Ziel liegt außerhalb des Bildschirms.")
        monitors = getattr(self.root, "xrandr_get_monitors", None)
        if monitors:
            try:
                active = monitors(True).monitors
            except error.XError:
                raise RuntimeError("Aktive Monitore nicht prüfbar. Eingabe angehalten.") from None
            if not any(m.x <= x < m.x + m.width_in_pixels and
                       m.y <= y < m.y + m.height_in_pixels for m in active):
                raise ValueError("Mausziel liegt auf keinem aktiven Monitor.")
        self._emit(X.MotionNotify, root=self.root.id, x=x, y=y)

    @display_call
    def button(self, button, down, count=1):
        self._emit(X.ButtonPress if down else X.ButtonRelease, button)
        if not down:
            # A synchronous X11 grab can postpone the release even after
            # flush(). Never send another event while the server still shows
            # our button down. Leave the normal takeover checks untouched.
            deadline = clock() + .03
            while self.root.query_pointer().mask & (1 << (7+button)) and clock() < deadline:
                sleep(.001)

    @display_call
    def scroll(self, ticks):
        for _ in range(abs(ticks)):
            self.button(4 if ticks > 0 else 5, True)
            self.button(4 if ticks > 0 else 5, False)

    @display_call
    def key(self, key, down):
        if down:
            code = self.sent[key] = self.code(key)
            self._emit(X.KeyPress, code)
        elif key in self.sent:
            self._emit(X.KeyRelease, self.sent[key])
            del self.sent[key]

    @display_call
    def text_units(self, text):
        if self.root.query_pointer().mask & (X.LockMask | X.Mod5Mask):
            raise RuntimeError("Sperrtaste oder abweichende Tastaturgruppe aktiv.")
        result = []
        for char in text:
            sym = ord(char) if ord(char) < 256 else 0x01000000 + ord(char)
            unit = next(((k, pos) for k, pos in self.d.keysym_to_keycodes(sym) if pos < 2), None)
            if not unit:
                # No event has been sent yet. Keep the entire string together.
                return None
            result.append(unit)
        return result

    @display_call
    def type_unit(self, unit):
        key, shift = unit
        try:
            if shift:
                self.key("shift", True)
            try:
                self._emit(X.KeyPress, key)
            finally:
                self._emit(X.KeyRelease, key)
        finally:
            if shift:
                self.key("shift", False)

    def access(self, target, focus=False):
        if self.a11y is None:
            from desktop_atspi import Accessibility
            self.a11y = Accessibility()
        return self.a11y.read(target, focus)

    def insert_text(self, target, field, text, guard):
        # The field check has already established the accessibility connection.
        self.a11y.insert_text(target, field, text, guard)

    @display_call
    def close(self):
        self.d.close()
