"""Window and crop picker. The picture is a dimensioned schematic, never a capture."""
from __future__ import annotations

from .studio_i18n import tr

import tkinter as tk
from tkinter import ttk

from .studio_commands import center_region, validate_region
from .studio_theme import BASE, FIELD, GREEN, LINE, MUTED, PINK, SELECT, Button


def table(parent, theme, columns, rows, *, lines=5):
    widget = tk.Frame(parent, bg=FIELD)
    tree = ttk.Treeview(widget, columns=[key for key, *_ in columns], show="headings",
                        selectmode="browse", height=lines)
    for key, label, width, stretch in columns:
        tree.heading(key, text=label, anchor="w")
        tree.column(key, width=theme.d(width), stretch=stretch, anchor="w")
    scroll = ttk.Scrollbar(widget, command=tree.yview)
    def show_scroll(first,last):
        if float(first)<=0 and float(last)>=1 and scroll.winfo_manager():
            scroll.pack_forget()
        elif (float(first)>0 or float(last)<1) and not scroll.winfo_manager():
            scroll.pack(side="right",fill="y",before=tree)
        scroll.set(first,last)
    tree.configure(yscrollcommand=show_scroll)
    tree.pack(side="left", fill="both", expand=True)
    for i, row in enumerate(rows):
        tree.insert("", "end", iid=str(i), values=row)
    return widget, tree


def modal(root, title):
    top = tk.Toplevel(root, bg=BASE)
    top.title(title+" · SkyUse")
    top.transient(root)
    top.bind("<Escape>", lambda e: top.destroy())
    top.grab_set()
    return top


def center(top, root):
    top.update_idletasks()
    left = root.winfo_rootx()+(root.winfo_width()-top.winfo_width())//2
    upper = root.winfo_rooty()+(root.winfo_height()-top.winfo_height())//2
    top.geometry(f"+{max(0,left)}+{max(0,upper)}")


class Picker:
    """Only sends a window identifier and pixel coordinates back to Studio."""
    def __init__(self, root, theme, windows, selected, region, callback, *, app_name="", show_all=None):
        self.t, self.callback, self.windows = theme, callback, windows
        self.window, self.size, self.anchor = None, (), None
        self.initial = (selected, region)
        top = self.top = modal(root, tr("Fensterausschnitt"))
        top.resizable(False, False)
        d = theme.d
        box = tk.Frame(top, bg=BASE, padx=d(24), pady=d(20))
        box.pack()
        heading = tr("Fenster für „{}“", "Windows for “{}”").format(app_name) if app_name else tr("Fenster wählen")
        theme.label(box, heading, 21, bold=True).pack(fill="x")
        theme.label(box, tr("Die Skizze zeigt nur die Maße. Es werden keine Bilder abgerufen."), 13, MUTED
                    ).pack(fill="x", pady=(d(5),d(14)))
        rows = []
        for w in windows:
            bounds = w.get("bounds") or ()
            size = " × ".join(str(p) for p in bounds[2:4]) if len(bounds)==4 else "–"
            label = str(w.get("app", "App")).replace("\n", " ")[:64]
            if w.get("active", w.get("foreground")):
                label += tr("  ·  aktiv")
            rows.append((label, size, w.get("window", "")))
        panel, self.tree = table(box, theme, (("app",tr("Anwendung"),242,True), ("size","Pixel",132,False),
                                 ("id",tr("Fenster-ID"),180,False)), rows, lines=4)
        panel.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", self.select)
        self.tree.bind("<Return>", self.use)
        self.canvas = tk.Canvas(box, bg=FIELD, width=d(550), height=d(162),
                                highlightthickness=1, highlightbackground=LINE)
        self.canvas.pack(fill="x", pady=d(12))
        self.canvas.bind("<Configure>", self.update)
        self.canvas.bind("<Button-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.drag)
        row = tk.Frame(box, bg=BASE)
        row.pack(fill="x")
        self.coords = []
        for n in ("X", "Y", tr("Breite"), tr("Höhe")):
            theme.label(row, n, 13, MUTED).pack(side="left", padx=(0,d(6)))
            var = tk.StringVar(top)
            var.trace_add("write", self.update)
            self.coords.append(var)
            theme.entry(row, var, width=6).pack(side="left", padx=(0,d(17)), ipady=d(5))
        Button(row, theme, tr("Mitte"), self.reset, height=32).pack(side="right")
        self.message = theme.label(box, tr("Wähle ein Fenster aus."), 12, MUTED)
        self.message.pack(fill="x", pady=(d(12),d(14)))
        footer = tk.Frame(box, bg=BASE)
        footer.pack(fill="x")
        self.use_button = Button(footer, theme, tr("Ausschnitt übernehmen"), self.use, kind="primary")
        self.use_button.pack(side="right")
        self.use_button.set_enabled(False)
        Button(footer, theme, tr("Abbrechen"), top.destroy, kind="link").pack(side="right", padx=d(8))
        if show_all:
            def switch():
                top.destroy()
                show_all()
            Button(footer, theme, tr("Alle Fenster"), switch, kind="link").pack(side="left")
        for i, w in enumerate(windows):
            if w.get("window") == selected:
                self.tree.selection_set(str(i))
                self.tree.see(str(i))
                break
        center(top, root)
        self.tree.focus_set()

    def select(self, *_):
        items = self.tree.selection()
        if not items:
            return
        self.window = self.windows[int(items[0])]
        self.size = tuple((self.window.get("bounds") or ())[2:4])
        self.anchor = None
        if len(self.size)!=2 or any(type(n) is not int or n<8 for n in self.size):
            self.size = ()
            self.update()
            return
        if self.window.get("window") == self.initial[0] and self.initial[1]:
            self.set_region(self.initial[1])
        else:
            self.reset()

    def reset(self):
        try:
            self.set_region(center_region(self.size))
        except (ValueError, TypeError):
            self.size = ()
            self.update()

    def set_region(self, values):
        for v, n in zip(self.coords, values):
            v.set(str(n))
        self.update()

    def point(self, event):
        return tuple(max(0,min(maximum,round((value-origin)/self.step)))
                     for value, origin, maximum in zip((event.x,event.y),self.origin,self.size))

    def press(self, event):
        if self.size:
            self.anchor = self.point(event)

    def drag(self, event):
        if self.anchor is not None:
            x,y = self.anchor
            a,b = self.point(event)
            self.set_region((min(x,a),min(y,b),abs(x-a),abs(y-b)))

    def update(self, *_):
        c = self.canvas
        c.delete("all")
        self.use_button.set_enabled(False)
        if not self.size:
            if self.window is not None:
                self.message.config(text=tr("Für dieses Fenster gibt es keinen nutzbaren Ausschnitt."), fg=PINK)
            return
        w, h = self.size
        sw, sh = c.winfo_width(), c.winfo_height()
        self.step = max(.0001, min((sw-18)/w,(sh-18)/h))
        a,b = w*self.step, h*self.step
        x,y = self.origin = (sw-a)/2,(sh-b)/2
        c.create_rectangle(x,y,x+a,y+b, fill=SELECT, outline=MUTED)
        try:
            values = tuple(int(v.get()) for v in self.coords)
        except ValueError:
            self.message.config(text=tr("Ganze Pixelwerte eingeben."), fg=PINK)
            return
        try:
            self.region = validate_region(values, self.size)
        except ValueError as exc:
            self.message.config(text=str(exc), fg=PINK)
            return
        u,v,w,h = (p*self.step for p in self.region)
        c.create_rectangle(x+u,y+v,x+u+w,y+v+h,fill="#593352",outline=PINK,width=2)
        self.message.config(text=tr("Den Ausschnitt in der Skizze ziehen oder die Pixelwerte ändern."), fg=GREEN)
        self.use_button.set_enabled(True)

    def use(self, *_):
        if self.use_button.enabled and self.window:
            self.top.destroy()
            self.callback(self.window, self.size, self.region)
