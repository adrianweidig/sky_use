"""An explicit, local diagnostic. Only neutral requests, no current Studio configuration."""
from __future__ import annotations

from pathlib import Path
import queue
import tempfile
import tkinter as tk
from tkinter import filedialog, ttk

from .studio_commands import supports_pilot
from .studio_i18n import tr
from .studio_local_endpoint import SERVERS, Target, default_url, endpoint, model_id, save_new
from .studio_theme import BASE, BLUE, CARD, FIELD, GREEN, LINE, MUTED, PINK, SELECT, TEXT, WARN, Button


def result_label(result):
    labels = {
        "passed": tr("Bestanden", "Passed"),
        "empty": tr("Keine Antwort", "No reply"),
        "mismatch": tr("Ziffern weichen ab", "Digits differ"),
        "timeout": tr("Zeitlimit erreicht", "Timed out"),
        "unreachable": tr("Nicht erreichbar", "Unreachable"),
        "request failed": tr("Anfrage fehlgeschlagen", "Request failed"),
        "skipped": tr("Übersprungen", "Skipped"),
    }
    status, elapsed = result
    return labels[status] + (f"  ·  {elapsed} ms" if status != "skipped" else "")


class LocalModelDialog(tk.Toplevel):
    def __init__(self, studio):
        self.s = studio
        self.t, self.d = studio.t, studio.d
        self.job = self.scratch = self.checked = self.content = None
        self.closing = self.shutdown = False
        self.server = "ollama"
        super().__init__(studio.root, bg=BASE)
        self.withdraw()
        self.title(tr("Lokalen Server prüfen", "Check local server"))
        self.transient(studio.root)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self.close)
        self.url = tk.StringVar(self, default_url(self.server))
        self.model = tk.StringVar(self)
        self._layout()
        self.url.trace_add("write", self.invalidate)
        self.model.trace_add("write", self.invalidate)
        self._reset()
        self._restore_saved()
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = max(0, studio.root.winfo_rootx() + (studio.root.winfo_width()-w)//2)
        y = max(self.d(32), studio.root.winfo_rooty() + (studio.root.winfo_height()-h)//2)
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.grab_set()
        self.base.focus_set()

    def _layout(self):
        t, d = self.t, self.d
        outer = tk.Frame(self, bg=BASE, padx=d(22), pady=d(19))
        outer.pack()
        t.label(outer, tr("Lokalen Server prüfen", "Check local server"), 21, bold=True).pack(fill="x")
        t.label(outer, tr("Der Test nutzt nur den lokalen Server. Bildschirmdaten und Schlüssel bleiben privat.",
                          "The check uses only the local server. Screen data and keys stay private."),
                13, MUTED, wraplength=d(595)).pack(fill="x", pady=(d(6), d(14)))
        group = tk.Frame(outer, bg=FIELD, padx=d(3), pady=d(3))
        group.pack(fill="x")
        self.presets = {}
        for value, (title, _) in SERVERS.items():
            if value == "openai-compatible":
                title = tr("OpenAI-kompatibel", "OpenAI-compatible")
            button = Button(group, t, title, lambda v=value: self.select_server(v),
                            kind="segment", active=value == self.server, height=32)
            button.pack(side="left", fill="x", expand=True)
            self.presets[value] = button
        row = tk.Frame(outer, bg=BASE)
        row.pack(fill="x", pady=(d(10), d(9)))
        self.list_models = Button(row, t, tr("Liste abrufen", "List models"), lambda: self.start(False),
                                  icon="search", height=36)
        self.list_models.pack(side="right", padx=(d(9), 0))
        self.base = t.entry(row, self.url, width=28, exportselection=False)
        self.base.pack(side="left", fill="both", expand=True)
        self.base.bind("<Return>", lambda _: self.start(False))
        box = tk.Frame(outer, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="x")
        self.ids = tk.Listbox(box, font=t.f(13), height=4, bg=FIELD, fg=TEXT, exportselection=False,
                              bd=0, selectbackground=SELECT, selectforeground=TEXT, activestyle="none",
                              highlightthickness=1, highlightbackground=FIELD, highlightcolor=PINK)
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.ids.yview)
        scroll.pack(side="right", fill="y")
        self.ids.configure(yscrollcommand=scroll.set)
        self.ids.pack(fill="x", padx=d(5), pady=d(5))
        self.ids.bind("<<ListboxSelect>>", self.pick)
        self.empty = t.label(box, tr("Modellliste laden oder unten eine Modell-ID eingeben.",
                                          "List models or enter an ID below."), 13, MUTED)
        row = tk.Frame(outer, bg=BASE)
        row.pack(fill="x", pady=(d(12), d(8)))
        t.label(row, tr("Modell-ID", "Model ID"), 13, MUTED).pack(side="left", padx=(0, d(9)))
        self.check = Button(row, t, tr("Zifferntest", "Test digits"), lambda: self.start(True),
                            kind="primary", icon="start", height=36)
        self.check.pack(side="right", padx=(d(9), 0))
        self.name = t.entry(row, self.model, width=20, exportselection=False)
        self.name.pack(side="left", fill="both", expand=True)
        t.label(outer, tr("Der Test sendet vier zufällige Ziffern als Text und als Bild. "
                          "Der lokale Server kann dabei ein Modell laden. Nutze nur einen vertrauten Dienst.",
                          "The test sends four random digits as text and as an image. "
                          "The local server may load a model. Only use a trusted service."),
                13, MUTED, wraplength=d(595)).pack(fill="x")
        row = tk.Frame(outer, bg=BASE, width=d(600), height=d(68))
        row.pack(fill="x", pady=(d(12), 0))
        row.pack_propagate(False)
        self.results = []
        for n, label in enumerate((tr("Text", "Text"), tr("Ziffernkarte", "Number card"))):
            box = tk.Frame(row, bg=CARD, padx=d(13), pady=d(10))
            box.place(relx=n*.5, relwidth=.5, x=n*d(4), width=-d(4), relheight=1)
            t.label(box, label, 12, BLUE, True).pack(fill="x")
            line = t.label(box, "–", 14)
            line.pack(fill="x", pady=(d(4), 0))
            self.results.append(line)
        self.message = t.label(outer, size=13, color=MUTED, wraplength=d(590), height=3)
        self.message.pack(fill="x", pady=d(6))
        row = tk.Frame(outer, bg=BASE)
        row.pack(fill="x")
        self.save = Button(row, t, tr("TOML exportieren", "Export TOML"),
                           self.save_profile, kind="link", height=36)
        self.save.pack(side="left")
        self.live = Button(row, t, tr("Einmal zu Live", "Open Live once"), lambda: self.use("live"),
                           kind="link", height=36)
        self.pilot = Button(row, t, tr("Einmal zur Aufgabe", "Open Task once"), lambda: self.use("task"),
                            kind="link", height=36)
        if supports_pilot(self.s.platform):
            self.live.pack(side="right")
            self.pilot.pack(side="right", padx=d(8))
            row = tk.Frame(outer, bg=BASE)
            row.pack(fill="x", pady=(d(8), 0))
        self.cancel = Button(row, t, tr("Schließen", "Close"), self.interrupt, height=36)
        self.remember = Button(row, t, tr("Planer speichern", "Save planner"), self.use,
                               kind="primary", height=36)
        if supports_pilot(self.s.platform):
            self.remember.pack(side="right")
        self.cancel.pack(side="right", padx=d(8))

    def say(self, text, color=MUTED):
        self.message.configure(text=text, fg=color)

    def select_server(self, value):
        if self.job or value == self.server:
            return
        self.server = value
        for key, button in self.presets.items():
            button.active = key == value
            button.draw()
        self.url.set(default_url(value))

    def invalidate(self, variable, *_):
        if variable == str(self.url):
            self._reset()
            return
        self.checked = self.content = None
        selected = self.ids.curselection()
        if selected and self.ids.get(selected[0]) != self.model.get():
            self.ids.selection_clear(0, "end")
        for line in self.results:
            line.configure(text="–", fg=TEXT)
        for action in (self.save, self.remember, self.live, self.pilot):
            action.set_enabled(False)
        self.check.set_enabled(not self.job and bool(self.model.get().strip()))
        if not self.job:
            self.say(tr("Nach beiden Tests kannst du den Planer für Fenster, Freefall und Live speichern.",
                        "Pass both checks to save the planner for Window, Freefall and Live.")
                     if supports_pilot(self.s.platform) else
                     tr("Ein Profil lässt sich nach zwei bestandenen Tests als neue TOML-Datei speichern.",
                        "Pass both tests to save a new TOML profile."))

    def _reset(self):
        self.ids.delete(0, "end")
        self.empty.place(x=self.d(6), rely=.5, anchor="w")
        self.model.set("")

    def _restore_saved(self):
        # A protected planner must go through its own verification dialog.
        saved = self.s.saved_planner or getattr(self.s, "paused_planner", None)
        if type(saved) is Target:
            self.select_server(saved.server)
            self.url.set(saved.url)
            self.model.set(saved.model)

    def pick(self, *_):
        selected = self.ids.curselection()
        if not self.job and selected:
            self.model.set(self.ids.get(selected[0]))
            self.name.icursor("end")
            self.name.xview_moveto(0)

    def target(self, test):
        return Target(self.server, endpoint(self.url.get()), model_id(self.model.get()) if test else "")

    def lock(self, busy):
        for button in (*self.presets.values(), self.list_models):
            button.set_enabled(not busy)
        for widget in (self.base, self.name, self.ids):
            widget.configure(state="disabled" if busy else "normal")
        self.check.set_enabled(not busy and bool(self.model.get().strip()))
        self.cancel.text = tr("Stopp", "Stop") if busy else tr("Schließen", "Close")
        self.cancel.draw()

    def start(self, test):
        if self.job or self.s.job or not self.s.enabled or self.closing:
            return "break"
        try:
            target = self.target(test)
        except ValueError:
            self.say(tr("Prüfe die lokale URL und eine öffentliche Modell-ID ohne Pfad, Schlüssel oder Cloud-Tag.",
                        "Check the loopback URL and a public model ID without a path, key or cloud tag."), WARN)
            return "break"
        if target.url != self.url.get():
            self.url.set(target.url)
            self.model.set(target.model)
        if test:
            self.invalidate(str(self.model))
        else:
            self._reset()
        self.query, self.output = target, ""
        try:
            self.scratch = tempfile.TemporaryDirectory(prefix="skyuse-model-", ignore_cleanup_errors=True)
            self.job = self.s.runner(target.command(Path(self.scratch.name)), local_home=self.scratch.name)
        except (ValueError, OSError):
            self._cleanup()
            self.say(tr("Freefall konnte nicht gestartet werden.", "Could not start Freefall."), WARN)
            return "break"
        self.lock(True)
        self.say(tr("Text und Zahlenbild werden geprüft …", "Checking text and the number card…") if test else
                 tr("Modellliste wird abgerufen …", "Loading model list…"), BLUE)
        self.after(40, self.poll)
        return "break"

    def poll(self):
        for _ in range(32):
            try:
                tag, chunk = self.job.events.get_nowait()
            except queue.Empty:
                break
            if tag == "done":
                self.finish(chunk)
                return
            if tag == "out" and len(self.output) <= 1_048_576:
                self.output += chunk
        self.after(40, self.poll)

    def finish(self, code):
        stopped = self.job.stopping
        self.job = None
        self.lock(False)
        rechecking = False
        try:
            if stopped or self.closing:
                self.say(tr("Prüfung abgebrochen.", "Check cancelled."))
                return
            if self.target(bool(self.query.model)) != self.query:
                raise ValueError("binding")
            rechecking = self.query == (self.s.saved_planner or getattr(self.s, "paused_planner", None))
            result = self.query.read(code, self.output, Path(self.scratch.name))
            if not self.query.model:
                if result:
                    self.empty.place_forget()
                    self.ids.insert("end", *result)
                    self.say(tr("Wähle ein Modell. Der Zifferntest startet nur auf Klick.",
                                "Select a model. Only Test digits starts inference."), BLUE)
                else:
                    self.say(tr("Keine nutzbaren Modell-IDs erhalten.", "No usable model IDs returned."), WARN)
                return
            text, vision, profile = result
            for line, item in zip(self.results, (text, vision)):
                line.configure(text=result_label(item), fg=GREEN if item[0] == "passed" else WARN)
            if profile:
                self.checked, self.content = self.query, profile
                self.save.set_enabled(True)
                for action in (self.remember, self.live, self.pilot):
                    action.set_enabled(supports_pilot(self.s.platform))
                self.say(tr("Beide Tests bestanden. Studio merkt sich den Planer nur mit „Planer speichern“.",
                            "Both checks passed. Choose “Save planner” to remember it in Studio.")
                         if supports_pilot(self.s.platform) else tr("Bestanden", "Passed"), GREEN)
            else:
                self.say(tr("Für ein Profil muss das Modell beide Ziffernfolgen genau wiedergeben.",
                            "To save a profile, the model must repeat both digit sequences exactly."), WARN)
        except (OSError, ValueError, RecursionError):
            self.say(tr("Prüfe Dienst, URL und Modell-ID. Erforderlich ist ein lokaler Server ohne Anmeldung.",
                        "Check the service, URL and model ID. Use a local server that needs no sign-in."), WARN)
        finally:
            if rechecking:
                from .studio_choices import planner_checked
                planner_checked(self.s, self.query, self.checked == self.query)
            self._cleanup()
            if self.closing:
                self.close()

    def use(self, page=None):
        if (not self.checked or self.job or not self.content or self.closing
                or not supports_pilot(self.s.platform) or self.s.job or not self.s.enabled
                or self.s.server_dialog is not self or page not in (None, "live", "task")):
            return
        try:
            if self.target(True) != self.checked:
                return
        except ValueError:
            return
        target = self.checked
        if page is None:
            if self.s.use_planner(target):
                self.close()
            else:
                self.say(self.s.status["text"], WARN)
        else:
            self.close()
            self.s.use_planner(target, page)

    def save_profile(self):
        if not self.checked or self.job or not self.content:
            return
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".toml",
                initialfile=f"skyuse-{self.server}.toml", filetypes=[("TOML", "*.toml")])
        if not path:
            return
        try:
            if self.target(True) != self.checked or not self.content:
                raise ValueError("selection")
            save_new(Path(path), self.content)
        except (OSError, ValueError):
            self.say(tr("Wähle eine neue lokale .toml-Datei. Bestehende Dateien bleiben unverändert.",
                        "Choose a new local .toml file. Existing files are left untouched."), WARN)
            return
        self.say(tr("Profil gespeichert. Nutze die Datei mit skyuse freefall run --config DATEI. "
                    "Die Studio-Einstellungen bleiben unverändert.",
                    "Saved. Use the profile with skyuse freefall run --config FILE. Studio settings are unchanged."), GREEN)

    def _cleanup(self):
        if self.scratch:
            self.scratch.cleanup()
            self.scratch = None
        self.output = ""

    def interrupt(self):
        if self.job:
            if not self.job.stopping:
                self.job.stop()
            self.say(tr("Prüfung wird beendet …", "Stopping the check…"), WARN)
        else:
            self.close()

    def close(self, *_, shutdown=False):
        self.shutdown |= shutdown
        if self.job:
            self.closing = True
            self.interrupt()
            return "break"
        self.s.server_dialog = None
        self.checked = self.content = self.query = None
        self.grab_release()
        self.destroy()
        if self.shutdown:
            self.s.close()
        return "break"
