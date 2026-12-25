"""Small, DPI-aware Tk components for SkyUse Studio. Pillow is optional."""
from __future__ import annotations

import tkinter as tk
from tkinter import font, ttk

BASE, SIDE, CARD, FIELD = "#0b1120", "#0f1729", "#151f34", "#0d162a"
LINE, DIM, MUTED, TEXT = "#293854", "#8094b6", "#afbfda", "#f0f5ff"
PINK, BRIGHT, BLUE, GREEN = "#ff81b3", "#ff96c1", "#93bdff", "#60dec4"
DARK, SELECT, HOVER, WARN = "#250f22", "#28334f", "#233149", "#ffc889"


def rounded(canvas, x, y, w, h, radius, color, outline=""):
    r = min(radius, w / 2, h / 2)
    a, b = x+w, y+h
    canvas.create_polygon(x+r, y, a-r, y, a, y, a, y+r, a, b-r, a, b, a-r, b,
                          x+r, b, x, b, x, b-r, x, y+r, x, y,
                          smooth=True, splinesteps=20, fill=color, outline=outline)


def mark(canvas, key, x, y, size, ink):
    """Icons use the same coordinate system as the high-resolution brand mark."""
    s = size / 24
    weight = max(1, round(1.75*s))

    def line(*p):
        canvas.create_line(*(v*s+(y if i%2 else x) for i, v in enumerate(p)),
                           width=weight, capstyle="round", joinstyle="round", fill=ink)

    def circle(a, b, r):
        canvas.create_oval(x+(a-r)*s, y+(b-r)*s, x+(a+r)*s, y+(b+r)*s, outline=ink, width=weight)

    if key == "world":
        circle(12, 12, 9.5)
        line(2.5, 12, 21.5, 12)
        canvas.create_oval(x+8*s, y+2.5*s, x+16*s, y+21.5*s, outline=ink, width=weight)
    elif key == "task":
        line(4,3, 20,11, 13,13, 10,21, 4,3)
        line(14,15, 20,21)
    elif key == "learn":
        line(2,7, 12,2, 22,7, 12,12, 2,7)
        line(2,12, 12,17, 22,12)
        line(2,17, 12,22, 22,17)
    elif key == "memory":
        line(6,3, 18,3, 20,5, 20,21, 6,21, 4,19, 4,5, 6,3)
        line(4,17, 20,17)
        line(9,3, 9,11, 12,9, 15,11, 15,3)
    elif key == "tutorial":
        circle(12,12,10)
        line(16,6, 14,14, 8,18, 10,10, 16,6)
    elif key == "live":
        circle(12,12,2)
        line(7,7, 5,10, 5,14, 7,17)
        line(17,7, 19,10, 19,14, 17,17)
        line(4,4, 1,9, 1,15, 4,20)
        line(20,4, 23,9, 23,15, 20,20)
    elif key == "settings":
        for v, c in ((6, 9), (12, 16), (18, 8)):
            line(3,v, c-2,v)
            circle(c,v,2)
            line(c+2,v, 21,v)
    elif key == "stop":
        rounded(canvas, x+5*s, y+5*s, 14*s, 14*s, s*2, ink)
    elif key == "start":
        canvas.create_polygon(x+6*s, y+3*s, x+21*s, y+12*s, x+6*s, y+21*s, fill=ink)
    elif key == "search":
        circle(10,10,7)
        line(15,15,21,21)
    elif key == "mic":
        line(9,12, 9,5, 10,3, 14,3, 15,5, 15,12, 13,14, 11,14, 9,12)
        line(5,11, 6,15, 9,18, 15,18, 18,15, 19,11)
        line(12,18,12,22)
    elif key == "folder":
        line(3,19, 3,5, 10,5, 12,8, 21,8, 21,19, 3,19)
    elif key == "text":
        line(5,7, 5,4, 19,4, 19,7)
        line(12,4, 12,20)
        line(8,20, 16,20)
    elif key == "add":
        line(4,12, 20,12)
        line(12,4, 12,20)
    elif key == "window":
        line(3,5, 21,5, 21,19, 3,19, 3,5)
        line(3,9, 21,9)
    elif key == "arrow":
        line(4,12, 20,12)
        line(14,6, 20,12, 14,18)
    elif key == "check":
        line(3,12, 9,18, 21,5)


def _check_style(checked, enabled, hover, focused):
    if not enabled:
        return (DIM, DIM, DARK, None) if checked else (FIELD, LINE, None, None)
    ring = PINK if focused else None
    if checked:
        color = BRIGHT if hover else PINK
        return color, color, DARK, ring
    return FIELD, PINK if hover else DIM, None, ring


def _check_image(edge, pad, background, style):
    """Render at the final pixel grid. An opaque matte keeps Tk from clipping edge alpha."""
    from PIL import Image, ImageDraw

    fill, border, tick, ring = style
    side, factor = edge + 2 * pad, 8
    end = side * factor - 1
    margin, scale = pad * factor, edge * factor / 16
    image = Image.new("RGB", (end + 1, end + 1), background)
    draw = ImageDraw.Draw(image)
    radius, stroke = round(4.25 * scale), max(1, round(1.25 * scale))
    if ring and pad:
        draw.rounded_rectangle((0, 0, end, end), radius + margin, outline=ring, width=stroke)
    draw.rounded_rectangle((margin, margin, end-margin, end-margin), radius,
                           fill=fill, outline=border, width=stroke)
    if tick:
        points = [(margin + round(x*scale), margin + round(y*scale))
                  for x, y in ((3.8, 8.0), (6.8, 10.9), (12.1, 5.2))]
        pen = max(1, round(scale))
        draw.line(points, fill=tick, width=2 * pen, joint="curve")
        for x, y in points:
            draw.ellipse((x-pen, y-pen, x+pen-1, y+pen-1), fill=tick)
    return image.resize((side, side), Image.Resampling.BOX)


def _draw_check(canvas, height, focused):
    d = canvas.t.d
    edge = d(16)
    x, y = d(3), (height - edge) // 2
    pad = max(0, min(x, y))
    style = _check_style(canvas.active, canvas.enabled, canvas.hover, focused)
    key = edge, pad, canvas["bg"], style
    # Keep Tk images alive and confined to this theme's Tcl interpreter.
    cache = canvas.t._check_icons
    if key not in cache:
        try:
            from PIL import ImageTk
            cache[key] = ImageTk.PhotoImage(_check_image(*key), master=canvas)
        except ImportError:
            cache[key] = None
    if cache[key] is not None:
        canvas.create_image(x-pad, y-pad, anchor="nw", image=cache[key])
        return

    # Without Pillow, use integer-aligned straight edges instead of Tk's
    # aliased splines. The label and keyboard focus stay at the same positions.
    fill, border, tick, ring = style
    if ring and pad:
        canvas.create_rectangle(x-pad, y-pad, x+edge+pad-1, y+edge+pad-1, outline=ring)
    canvas.create_rectangle(x, y, x+edge-1, y+edge-1, fill=fill, outline=border)
    if tick:
        canvas.create_line(x+d(4), y+d(8), x+d(7), y+d(11), x+d(12), y+d(5),
                           width=max(1, d(2)), capstyle="round", joinstyle="round", fill=tick)


def choice_arrow(root, width, ink):
    """Draw the same antialiased chevron for a native combobox and the device popup."""
    rgb = lambda color: tuple(bytes.fromhex(color[1:]))
    bg, fg = rgb(FIELD), rgb(ink)
    height, scale = round(width * .36), width / 32
    image = tk.PhotoImage(master=root, width=width, height=height)
    pixels = []
    for y in range(height):
        row = []
        for x in range(width):
            dx, dy = abs(x + .5 - width / 2), y + .5 - height / 2
            u = min(5 * scale, max(0, (dx - dy + 2.5 * scale) / 2))
            distance = ((dx-u)**2 + (dy+u-2.5*scale)**2)**.5
            coverage = max(0, min(1, scale + .5 - distance))
            row.append("#%02x%02x%02x" % tuple(round(a+(b-a)*coverage) for a,b in zip(bg,fg)))
        pixels.append(row)
    image.put(pixels)
    return image


class Theme:
    def __init__(self, root):
        dpi = root.winfo_fpixels("1i") / 96
        width, height = root.winfo_screenwidth(), root.winfo_screenheight()
        self.scale = max(.65, min(max(.92, dpi), (width-20) / 1060, (height-76) / 720))
        fonts = set(font.families(root))
        self.family = next((f for f in ("Segoe UI", "SF Pro Text", "Inter", "DejaVu Sans") if f in fonts),
                           font.nametofont("TkDefaultFont").actual("family"))
        self.cache = {}
        self._check_icons = {}
        root.configure(bg=BASE)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview", background=FIELD, fieldbackground=FIELD, foreground=TEXT,
                        font=self.f(13), rowheight=self.d(35), borderwidth=0, relief="flat",
                        bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD)
        style.layout("Treeview", [("Treeview.treearea", {"sticky":"nswe"})])
        style.configure("Treeview.Item", padding=(self.d(9),0))
        style.configure("Treeview.Heading", foreground=MUTED, background=CARD, relief="flat",
                        borderwidth=0, padding=self.d(5), font=self.f(12, True))
        style.map("Treeview.Heading", background=[("active", HOVER)])
        style.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", PINK)])
        style.configure("Vertical.TScrollbar", troughcolor=FIELD, background=LINE, gripcount=0,
                        bordercolor=FIELD, arrowcolor=MUTED, lightcolor=LINE, darkcolor=LINE)

    def d(self, units):
        return round(units * self.scale)

    def choice_style(self, widget, key, *, compact=False):
        root = widget.winfo_toplevel()._root()
        style = ttk.Style(root)
        width = self.d(32)
        cache = getattr(root, "_skyuse_arrows", None)
        if cache is None:
            cache = root._skyuse_arrows = {}
        if width not in cache:
            cache[width] = {ink: choice_arrow(root, width, ink) for ink in (MUTED, PINK, DIM)}
        self.choice_arrows = arrows = cache[width]
        arrow = f"SkyUse{width}.downarrow"
        if arrow not in style.element_names():
            style.element_create(arrow, "image", arrows[MUTED], ("disabled", arrows[DIM]),
                                 ("active", arrows[PINK]), ("focus", arrows[PINK]))
        style.layout(key, [("Entry.field", {"sticky": "nswe", "children": [
            (arrow, {"side": "right", "sticky": ""}),
            ("Combobox.padding", {"sticky": "nswe", "children": [
                ("Combobox.textarea", {"sticky": "nswe"})]})]})])
        style.configure(key, padding=(self.d(8 if compact else 10),self.d(5),0,self.d(5)),
                        bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, background=FIELD)
        style.map(key, fieldbackground=[("disabled", FIELD), ("readonly", FIELD)],
                  foreground=[("disabled", MUTED), ("readonly", TEXT)], selectbackground=[("readonly", FIELD)],
                  selectforeground=[("readonly", TEXT)], bordercolor=[("focus", PINK)])

    def f(self, size, bold=False):
        if (size, bold) not in self.cache:
            self.cache[size, bold] = font.Font(family=self.family, size=-self.d(size),
                                               weight="bold" if bold else "normal")
        return self.cache[size, bold]

    def label(self, parent, text="", size=13, color=TEXT, bold=False, **kw):
        base = dict(font=self.f(size,bold), bg=parent["bg"], fg=color, justify="left",
                    anchor="w", bd=0, padx=0, pady=0, highlightthickness=0)
        return tk.Label(parent, text=text, **{**base, **kw})

    def entry(self, parent, variable, **kw):
        return tk.Entry(parent, textvariable=variable, bg=FIELD, fg=TEXT,
                        insertbackground=PINK, selectbackground=SELECT, selectforeground=TEXT,
                        relief="flat", highlightthickness=1, highlightbackground=LINE,
                        highlightcolor=PINK, font=self.f(14), **kw)

    def check(self, parent, label, variable):
        control = Button(parent,self,label,lambda: variable.set(not variable.get()),kind="check",
                         height=23,aligned=True,active=variable.get())
        def paint(*_):
            control.active = variable.get()
            control.draw()
        token = variable.trace_add("write", paint)
        control.bind("<Destroy>",lambda e: variable.trace_remove("write",token))
        return control

    def logo(self, parent):
        side = self.d(43)
        try:
            from PIL import ImageTk
            from .studio_launcher import icon_image
        except ImportError:
            c = tk.Canvas(parent, width=side, height=side, highlightthickness=0, bg=SIDE)
            mark(c, "task", 0, 0, side, PINK)
            return c
        root = parent.winfo_toplevel()
        icon = ImageTk.PhotoImage(icon_image(side), master=root)
        if not hasattr(self, "_window_icons"):
            # Tk asks Windows for both small title-bar and large taskbar icons.
            self._window_icons = tuple(ImageTk.PhotoImage(icon_image(n), master=root)
                                       for n in (16, 24, 32, 48, 64, 128, 256))
            root.iconphoto(True, *self._window_icons)
        label = self.label(parent, image=icon)
        label.image = icon
        return label


class Card(tk.Canvas):
    def __init__(self, parent, theme, height, *, fill=CARD, border=LINE, pad=20):
        d = theme.d
        super().__init__(parent, height=d(height), width=1, bg=parent["bg"], bd=0, highlightthickness=0)
        self.body = tk.Frame(self, bg=fill)
        window = self.create_window(d(pad), d(pad), anchor="nw", window=self.body)

        def resize(event):
            self.delete("panel")
            rounded(self, 0, 0, event.width, event.height, d(18), border)
            rounded(self, 1, 1, event.width-2, event.height-2, d(18)-1, fill)
            self.addtag_withtag("panel", "all")
            self.dtag(window, "panel")
            self.tag_lower("panel")
            self.itemconfigure(window, width=max(1,event.width-2*d(pad)), height=max(1,event.height-2*d(pad)))
        self.bind("<Configure>", resize)


class Button(tk.Canvas):
    """A keyboard-focusable, size-independent action with a visible focus ring."""
    def __init__(self, parent, theme, text, command, *, kind="", icon="", width=None,
                 height=38, size=13, aligned=False, active=False):
        self.t, self.command, self.text = theme, command, text
        self.kind, self.icon, self.aligned, self.active = kind, icon, aligned, active
        self.face = theme.f(size, kind not in ("link", "segment", "check"))
        self.enabled, self.hover, self._pressed = True, False, False
        d = theme.d
        if kind == "check":
            # Keep the existing label origin and allow for glyph overhang at every DPI.
            label = d(28) + (d(26) if icon else 0)
            w = max(d(width or 0), label + self.face.measure(text) + max(3, d(4)))
        else:
            w = d(width) if width else self.face.measure(text)+d((20 if kind == "link" else 30)+(26 if icon else 0))
        super().__init__(parent, width=w, height=d(height), takefocus=True, bd=0,
                         highlightthickness=0, bg=parent["bg"], cursor="hand2")
        self.bind("<Configure>", self.draw)
        self.bind("<FocusIn>", self.draw)
        self.bind("<FocusOut>", self._focus_out)
        self.bind("<Unmap>", self._unmap)
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", self._leave)
        # Cancel a held click, then let Esc reach Studio's stop handler.
        self.bind("<Escape>", self._leave)
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            self.bind(key, lambda e: self.invoke())

    def invoke(self):
        self._pressed = False
        if self.enabled:
            self.command()
        return "break"

    def set_enabled(self, value):
        self.enabled = bool(value)
        if not self.enabled:
            self.hover = self._pressed = False
        self.configure(takefocus=self.enabled, cursor="hand2" if self.enabled else "arrow")
        self.draw()

    def _inside(self, event):
        return (event.widget is self and 0 <= event.x < self.winfo_width()
                and 0 <= event.y < self.winfo_height())

    def _press(self, event):
        # A widget placed under the pointer may receive a click before Enter.
        self._pressed = self.enabled and self._inside(event)
        if self._pressed:
            self.focus_set()
            self._hover(True)
        return "break"

    def _drag(self, event):
        if self._pressed and not self._inside(event):
            self._leave(event)

    def _leave(self, event):
        self._pressed = False
        self._hover(False)

    def _release(self, event):
        armed, self._pressed = self._pressed, False
        if not self._inside(event):
            self._hover(False)
        elif armed and self.enabled:
            return self.invoke()
        return "break"

    def _focus_out(self, event):
        self._pressed = False
        self.draw()

    def _unmap(self, event):
        self.hover = self._pressed = False

    def _hover(self, value):
        value = self.enabled and value
        if value != self.hover:
            self.hover = value
            self.draw()

    def draw(self, *_):
        d = self.t.d
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4:
            return
        self.delete("all")
        bg, ink = (HOVER if self.hover else SELECT), TEXT
        if self.kind == "primary":
            bg, ink = (BRIGHT if self.hover else PINK), DARK
        elif self.kind in ("link", "nav", "segment"):
            bg, ink = (HOVER if self.hover else self["bg"]), (TEXT if self.hover else MUTED)
            if self.active:
                bg, ink = ("#312941", PINK) if self.kind == "nav" else (SELECT, TEXT)
            elif self.kind == "link":
                ink = PINK if self.hover else BLUE
        elif self.kind == "danger":
            bg, ink = ("#4e2c42" if self.hover else "#35273f"), PINK
        elif self.kind == "check":
            bg, ink = self["bg"], TEXT if self.hover or self.active else MUTED
        if not self.enabled:
            bg, ink = CARD, DIM
        # Native Tk dialogs can own focus without a corresponding Python
        # widget. Compare Tcl paths so repainting never has to resolve one.
        focused = self.enabled and str(self.tk.call("focus", "-displayof", self._w)) == self._w
        if self.kind != "check":
            rounded(self, 1, 1, w-2, h-2, d(11), bg, PINK if focused else "")
        width = self.face.measure(self.text) + (d(26) if self.icon else 0)
        left = d(15) if self.aligned else (w-width)/2
        if self.kind == "check":
            _draw_check(self, h, focused)
            left = d(28)
        if self.icon:
            mark(self, self.icon, left, h/2-d(9), d(18), ink)
            left += d(26)
        self.create_text(left, h/2, text=self.text, anchor="w", fill=ink, font=self.face)


def segments(parent, theme, items, selected, command):
    row = tk.Frame(parent, bg=FIELD, padx=theme.d(3), pady=theme.d(3))
    for value, label, *icon in items:
        Button(row, theme, label, lambda v=value: command(v), icon=icon[0] if icon else "",
               active=value==selected, height=32, kind="segment").pack(side="left")
    return row
