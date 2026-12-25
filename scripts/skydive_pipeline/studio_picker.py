"""Window and crop picker. The picture is a dimensioned schematic, never a capture."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import live_scope
from .studio_commands import center_region
from .studio_i18n import tr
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


def _available(row, allow_whole):
    """Keep screen identities out of crop-only pickers, even with missing metadata."""
    identifier = row.get("window")
    kind = row.get("kind")
    screen_id = isinstance(identifier, str) and live_scope.SCREEN.fullmatch(identifier)
    if kind in ("monitor", "desktop") or screen_id:
        return bool(allow_whole and screen_id and identifier.partition("-")[0] == kind)
    return True


class Picker:
    """Only sends a window identifier and pixel coordinates back to Studio."""
    def __init__(self, root, theme, windows, selected, region, callback, *, app_name="", show_all=None,
                 allow_whole=False):
        self.allow_whole = allow_whole is True
        self.t, self.callback = theme, callback
        self.windows = [w for w in windows if _available(w, self.allow_whole)]
        self.window, self.size, self.anchor = None, (), None
        self.screen, self.whole, self.region, self._writing = False, (), (), False
        self.initial = (selected, region)
        title = tr("Fensterausschnitt")
        if self.allow_whole:
            title = (tr("Fenster oder Bildschirm wählen", "Choose a window or screen")
                     if any(w.get("kind") in ("desktop", "monitor") for w in self.windows)
                     else tr("Fenster wählen"))
        top = self.top = modal(root, title)
        top.resizable(False, False)
        d = theme.d
        box = tk.Frame(top, bg=BASE, padx=d(24), pady=d(20))
        box.pack()
        heading = title if self.allow_whole else tr("Fenster wählen")
        if app_name:
            heading = tr("Fenster für „{}“", "Windows for “{}”").format(app_name)
        theme.label(box, heading, 21, bold=True).pack(fill="x")
        theme.label(box, tr("Die Skizze zeigt nur die Maße. Es werden keine Bilder abgerufen."), 13, MUTED
                    ).pack(fill="x", pady=(d(5),d(14)))
        rows = []
        for w in self.windows:
            bounds = w.get("bounds") or ()
            size = " × ".join(str(p) for p in bounds[2:4]) if len(bounds)==4 else "–"
            label = str(w.get("app", "App")).replace("\n", " ")[:64]
            if w.get("kind") == "desktop":
                label = tr("Desktop · alle Monitore", "Desktop · all monitors")
            elif w.get("active", w.get("foreground")):
                label += tr("  ·  aktiv")
            rows.append((label, size, "–" if w.get("kind") in ("monitor", "desktop") else w.get("window", "")))
        source = tr("Quelle", "Source") if self.allow_whole else tr("Anwendung")
        panel, self.tree = table(box, theme, (("app",source,242,True), ("size","Pixel",132,False),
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
        self.coords, self.entries = [], []
        for n in ("X", "Y", tr("Breite"), tr("Höhe")):
            theme.label(row, n, 13, MUTED).pack(side="left", padx=(0,d(6)))
            var = tk.StringVar(top)
            var.trace_add("write", self.update)
            self.coords.append(var)
            entry = theme.entry(row, var, width=6)
            entry.pack(side="left", padx=(0,d(17)), ipady=d(5))
            self.entries.append(entry)
        self.reset_button = Button(row, theme, tr("Mitte"), self.reset, height=32)
        self.reset_button.pack(side="right")
        self.prompt = title if self.allow_whole else tr("Wähle ein Fenster aus.")
        self.message = theme.label(box, self.prompt, 12, MUTED, wraplength=d(550))
        self.message.pack(fill="x", pady=(d(12),d(14)))
        footer = tk.Frame(box, bg=BASE)
        footer.pack(fill="x")
        self.use_button = Button(footer, theme, tr("Ausschnitt übernehmen"), self.use, kind="primary")
        self.use_button.pack(side="right")
        self.use_button.set_enabled(False)
        self.whole_button = None
        if self.allow_whole:
            self.whole_button = Button(footer, theme, tr("Ganzes Fenster", "Entire window"), self.use_whole)
            self.whole_button.pack(side="right", padx=(d(8), d(8)))
            self.whole_button.set_enabled(False)
        Button(footer, theme, tr("Abbrechen"), top.destroy, kind="link").pack(side="right", padx=d(8))
        if show_all:
            def switch():
                top.destroy()
                show_all()
            Button(footer, theme, tr("Alle Fenster"), switch, kind="link").pack(side="left")
        for i, w in enumerate(self.windows):
            if w.get("window") == selected:
                self.tree.selection_set(str(i))
                self.tree.focus(str(i))
                self.tree.see(str(i))
                break
        center(top, root)
        self.tree.focus_set()

    def select(self, *_):
        items = self.tree.selection()
        self.window = self.windows[int(items[0])] if items else None
        row = self.window or {}
        self.screen = row.get("kind") in ("monitor", "desktop")
        self.size = tuple((row.get("bounds") or ())[2:4])
        self.anchor, self.whole = None, ()
        if len(self.size)!=2 or any(type(n) is not int or n<8 for n in self.size):
            self.size = ()
        if self.allow_whole:
            try:
                self.whole = live_scope.region((0, 0, *self.size), self.size, whole=True)
            except ValueError:
                pass  # A large window can still have a valid crop.
            button = self.whole_button
            button.text = {"monitor": tr("Ganzer Monitor", "Entire monitor"),
                           "desktop": tr("Gesamter Desktop", "Entire desktop")}.get(
                               row.get("kind"), tr("Ganzes Fenster", "Entire window"))
            button.configure(width=button.face.measure(button.text) + self.t.d(30))
            button.kind = "primary" if self.screen else ""
            button.set_enabled(bool(self.whole))
            editable = bool(self.size and not self.screen)
            for entry in self.entries:
                entry.configure(state="normal" if editable else "disabled",
                                disabledbackground=FIELD, disabledforeground=MUTED)
            self.reset_button.set_enabled(editable)
        if self.screen or not self.size:
            self.set_region(self.whole or ("",) * 4)
        elif self.window.get("window") == self.initial[0] and self.initial[1]:
            self.set_region(self.initial[1])
        else:
            self.reset()

    def reset(self):
        if self.screen:
            return
        try:
            self.set_region(center_region(self.size))
        except (ValueError, TypeError):
            if self.whole:
                self.set_region(self.whole)
                return
            self.size = ()
            self.update()

    def set_region(self, values):
        if self.screen:
            values = self.whole or ("",) * 4
        self._writing = True
        try:
            for v, n in zip(self.coords, values):
                v.set(str(n))
        finally:
            self._writing = False
        self.update()

    def point(self, event):
        return tuple(max(0,min(maximum,round((value-origin)/self.step)))
                     for value, origin, maximum in zip((event.x,event.y),self.origin,self.size))

    def press(self, event):
        if self.size and not self.screen:
            self.anchor = self.point(event)

    def drag(self, event):
        if self.anchor is not None and not self.screen:
            x,y = self.anchor
            a,b = self.point(event)
            self.set_region((min(x,a),min(y,b),abs(x-a),abs(y-b)))

    def update(self, *_):
        if self._writing:
            return
        c = self.canvas
        c.delete("all")
        self.region = ()
        self.use_button.set_enabled(False)
        if self.screen and not self.whole:
            self.message.config(text=tr("Diese Bildschirmgröße wird nicht unterstützt. Wähle eine andere Quelle.",
                                        "This screen size is unsupported. Choose another source."), fg=PINK)
            return
        if not self.size:
            text = tr("Für dieses Fenster gibt es keinen nutzbaren Ausschnitt.") if self.window else self.prompt
            self.message.config(text=text, fg=PINK if self.window else MUTED)
            return
        w, h = self.size
        sw, sh = c.winfo_width(), c.winfo_height()
        self.step = max(.0001, min((sw-18)/w,(sh-18)/h))
        a,b = w*self.step, h*self.step
        x,y = self.origin = (sw-a)/2,(sh-b)/2
        c.create_rectangle(x,y,x+a,y+b, fill=SELECT, outline=MUTED)
        try:
            values = self.whole if self.screen else tuple(int(v.get()) for v in self.coords)
        except ValueError:
            self.message.config(text=tr("Ganze Pixelwerte eingeben."), fg=PINK)
            return
        try:
            self.region = self.whole if values == self.whole else live_scope.region(values, self.size)
        except ValueError as exc:
            self.message.config(text=str(exc), fg=PINK)
            return
        u,v,w,h = (p*self.step for p in self.region)
        c.create_rectangle(x+u,y+v,x+u+w,y+v+h,fill="#593352",outline=PINK,width=2)
        if self.region == self.whole:
            if self.window.get("kind") == "desktop":
                text = tr("Alle Monitore und alle darauf sichtbaren Fenster werden einbezogen.",
                          "All monitors and every visible window on them will be included.")
            elif self.screen:
                text = tr("Alle sichtbaren Fenster auf diesem Monitor werden einbezogen.",
                          "All visible windows on this monitor will be included.")
            else:
                text = tr("Wähle „Ganzes Fenster“ oder ziehe einen Ausschnitt in der Skizze.",
                          "Choose “Entire window” or drag a region in the diagram.")
        else:
            text = tr("Den Ausschnitt in der Skizze ziehen oder die Pixelwerte ändern.")
            if self.allow_whole and not self.whole:
                text = tr("Das Fenster ist zu groß. Wähle einen Ausschnitt.",
                          "The window is too large. Choose a region.")
            self.use_button.set_enabled(True)
        self.message.config(text=text, fg=GREEN)

    def use(self, *_):
        if self.use_button.enabled and not self.screen:
            self._accept(self.region)
        elif self.whole and self.region == self.whole:
            self.whole_button.focus_set()
        return "break"

    def use_whole(self):
        if self.allow_whole and self.whole_button.enabled and self.whole:
            self._accept(self.whole)

    def _accept(self, region):
        # A queued tree selection must not confirm the previously highlighted source.
        items = self.tree.selection()
        if (not self.window or not items or self.windows[int(items[0])] is not self.window
                or tuple((self.window.get("bounds") or ())[2:4]) != self.size):
            return
        window, self.window = self.window, None
        self.top.destroy()
        self.callback(window, self.size, region)
