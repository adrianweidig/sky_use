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


class Theme:
    def __init__(self, root):
        dpi = root.winfo_fpixels("1i") / 96
        width, height = root.winfo_screenwidth(), root.winfo_screenheight()
        self.scale = max(.65, min(max(.92, dpi), (width-20) / 1060, (height-76) / 720))
        fonts = set(font.families(root))
        self.family = next((f for f in ("Segoe UI", "SF Pro Text", "Inter", "DejaVu Sans") if f in fonts),
                           font.nametofont("TkDefaultFont").actual("family"))
        self.cache = {}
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
        self.enabled, self.hover = True, False
        d = theme.d
        w = d(width) if width else self.face.measure(text)+d((20 if kind == "link" else 30)+(26 if icon else 0))
        super().__init__(parent, width=w, height=d(height), takefocus=True, bd=0,
                         highlightthickness=0, bg=parent["bg"], cursor="hand2")
        self.bind("<Configure>", self.draw)
        self.bind("<FocusIn>", self.draw)
        self.bind("<FocusOut>", self.draw)
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<Button-1>", lambda e: self.focus_set() if self.enabled else None)
        self.bind("<ButtonRelease-1>", lambda e: self.invoke() if self.hover else None)
        for key in ("<Return>", "<space>"):
            self.bind(key, lambda e: self.invoke())

    def invoke(self):
        if self.enabled:
            self.command()
        return "break"

    def set_enabled(self, value):
        self.enabled = bool(value)
        self.configure(takefocus=self.enabled, cursor="hand2" if self.enabled else "arrow")
        self.draw()

    def _hover(self, value):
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
        focused = str(self.tk.call("focus", "-displayof", self._w)) == self._w
        rounded(self, 1, 1, w-2, h-2, d(11), bg, PINK if focused else "")
        width = self.face.measure(self.text) + (d(26) if self.icon else 0)
        left = d(15) if self.aligned else (w-width)/2
        if self.kind == "check":
            edge = d(16)
            rounded(self,d(3),h/2-edge/2,edge,edge,d(5), PINK if self.active else FIELD,
                    PINK if self.active or self.hover else DIM)
            if self.active:
                mark(self,"check",d(3),h/2-edge/2,edge,DARK)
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
