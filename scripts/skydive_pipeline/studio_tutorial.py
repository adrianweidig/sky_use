"""Hands-on practice using real validators and a synthetic window, entirely in memory."""
from __future__ import annotations

import tkinter as tk

from . import studio_commands as spec
from .local_commands import parse
from .studio_i18n import language, tr
from .studio_picker import Picker
from .studio_theme import BLUE, CARD, DIM, FIELD, GREEN, LINE, MUTED, PINK, TEXT, WARN, Button

_APP = "Sky Notes"
_TOKEN = "101.201"
_SIZE = (960, 600)
_STEPS = 6
_LISTEN = _STEPS + 1  # Optional exercise reached only from the completion page.


def _fit(text, font, width):
    """Keep long wake phrases and replies on one line at Studio's current scale."""
    if font.measure(text) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        end = (low + high + 1) // 2
        if font.measure(text[:end] + "…") <= width:
            low = end
        else:
            high = end - 1
    return text[:low].rstrip() + "…"


def lessons():
    return (
        (tr("App finden", "Find an app"),
         tr("Deine erste Suche", "Your first search"),
         tr("Gib den Auftrag ein, Sky Notes zu öffnen. Ohne gewähltes Fenster füllt SkyUse damit die lokale App-Suche aus.",
            "Ask SkyUse to open Sky Notes. With no window selected, an opening request fills in the local app search.")),
        (tr("Bereich", "Region"),
         tr("Nur einen Ausschnitt freigeben", "Share a region"),
         tr("Wähle Sky Notes im Übungsfenster. Ziehe einen Bereich um die Mitte oder übernimm den Vorschlag.",
            "Pick Sky Notes in the practice dialog. Draw a region around the center or keep the suggested region.")),
        (tr("Auftrag", "Request"),
         tr("Ein sichtbares Ziel benennen", "Name a visible target"),
         tr("Formuliere einen Klick auf die Schaltfläche „Weiter“. Setze die sichtbare Beschriftung in Anführungszeichen.",
            "Write a command to click the “Next” button. Put the visible label in quotation marks.")),
        (tr("Modus", "Mode"),
         tr("Den Plan vorab prüfen", "Preview the plan"),
         tr("Du möchtest nur sehen, welche Eingabe geplant ist. Welche Einstellung verhindert echte Mausklicks?",
            "You only want to see the proposed input. Which setting prevents real clicks?")),
        (tr("Ergebnis", "Result"),
         tr("Das Ergebnis erkennen", "Verify the result"),
         tr("Nach dem Klick zeigt Sky Notes „Seite 2 von 4“. Wähle diese genaue Zeile als Erfolgszeile.",
            "After the click Sky Notes shows “Page 2 of 4”. Choose this exact text as the success line.")),
        (tr("Stopp", "Stop"),
         tr("Jederzeit unterbrechen", "Stop at any time"),
         tr("Starte die Übung und drücke Esc oder wähle Stopp. Im echten Live-Modus bleiben Mikrofon und Eingaben bis zur Freigabe aus.",
            "Start the practice session and press Esc or select Stop. In Live, the mic and input stay off until you allow them.")),
    )


class Tutorial:
    def __init__(self, studio):
        self.s = studio
        self.step = 0
        self.region = ()
        self.solved = self.simulating = False
        self.answer = tk.StringVar(studio.root)

    def render(self):
        s, t, d = self.s, self.s.t, self.s.d
        self.simulating = False
        self.solved = False
        self.answer.set("")
        self.check_button = None
        lessons_now = lessons()
        header = s.card(95, pad=16)
        row = s.row(header, 23, 10)
        label = (tr("Schritt {i} von {n}", "Step {i} of {n}").format(i=self.step+1, n=_STEPS)
                 if self.step < _STEPS else tr("Alle Übungen abgeschlossen", "All exercises complete"))
        if self.step == _LISTEN:
            label = tr("Freiwillige Übung", "Optional exercise")
        t.label(row, label, 14, PINK, True).pack(side="left")
        t.label(row, tr("Übung  ·  Nur Beispieldaten", "Practice  ·  Sample data only"), 12, MUTED).pack(side="right")
        row = s.row(header, 31)
        for i, (name, *_rest) in enumerate(lessons_now):
            slot = tk.Frame(row, bg=CARD)
            slot.grid(row=0, column=i, sticky="nsew", padx=(0,d(7)))
            row.grid_columnconfigure(i, weight=1, uniform="steps")
            color = GREEN if i < self.step else PINK if i == self.step else LINE
            tk.Frame(slot, bg=color, height=d(3)).pack(fill="x")
            t.label(slot, name, 12, TEXT if i <= self.step else DIM, True).pack(fill="x", pady=d(6))
        body = s.card(313, pad=23)
        footer = s.card(97, bottom=0, pad=18)
        self.back = Button(footer, t, tr("Zurück", "Back"), self.previous)
        self.back.pack(side="left")
        self.back.set_enabled(self.step > 0)
        self.next = Button(footer, t, tr("Weiter", "Next") if self.step < _STEPS else tr("Zur Aufgabe", "Go to task"),
                           self.next_step, kind="primary", icon="arrow", height=41, width=158)
        self.next.pack(side="right")
        self.next.set_enabled(self.step == _STEPS)
        self.feedback = t.label(footer, "", 13, MUTED, wraplength=d(405))
        self.feedback.pack(side="left", padx=d(17))
        if self.step == _STEPS:
            self.finish_page(body)
            return
        if self.step == _LISTEN:
            self.listen_page(body)
            return
        _, title, question = lessons_now[self.step]
        t.label(body, title, 21, bold=True).pack(fill="x")
        t.label(body, question, 15, MUTED, wraplength=d(654)).pack(fill="x", pady=(d(11), d(21)))
        surface = tk.Frame(body, bg=FIELD, padx=d(18), pady=d(16))
        surface.pack(fill="both", expand=True)
        if self.step in (0, 2):
            self.typed(surface)
        elif self.step == 1:
            t.label(surface, "Sky Notes    ·    960 × 600", 14, BLUE, True).pack(fill="x")
            self.check_button = Button(surface, t, tr("Fenster wählen", "Choose window"),
                                       self.open_picker, icon="window", kind="primary")
            self.check_button.pack(anchor="w", pady=d(14))
            t.label(surface, tr("Die Skizze nutzt nur Fenstermaße.", "The diagram uses only window dimensions."),
                    13, MUTED).pack(fill="x")
        elif self.step in (3, 4):
            self.options(surface)
        else:
            self.sim_label = t.label(surface, tr("Übung ist aus", "Practice is off"), 15, BLUE, True)
            self.sim_label.pack(fill="x")
            row = s.row(surface, 55)
            self.check_button = Button(row, t, tr("Übung starten", "Start practice"), self.start_practice,
                                       icon="start", kind="primary")
            self.check_button.pack(side="left")
            self.stop_button = Button(row, t, tr("Stopp", "Stop"), self.stop, kind="danger", icon="stop")
            self.stop_button.pack(side="left", padx=d(12))
            self.stop_button.set_enabled(False)
            t.label(surface, tr("Esc gilt hier nur für die Übung.", "Here, Esc only affects the exercise."),
                    13, MUTED).pack(fill="x")
        self.feedback.configure(text=tr("Löse die Aufgabe, um fortzufahren.", "Complete the exercise to continue."))
        s.note(tr("Diese Übung sendet keine Eingaben und startet keine Dienste.",
                  "Practice sends no input and starts no services."))

    def typed(self, surface):
        s, t, d = self.s, self.s.t, self.s.d
        self.sample = (tr("Öffne Sky Notes", "Open Sky Notes") if self.step == 0 else
                       tr("Klicke auf „Weiter“.", 'Click "Next".'))
        top = s.row(surface, 30, 8)
        t.label(top, self.sample, 14, BLUE, True).pack(side="left")
        Button(top, t, tr("Beispiel einsetzen", "Insert example"), lambda: self.fill(),
               height=30, kind="link").pack(side="right")
        row = s.row(surface, 40, 10)
        self.check_button = Button(row, t, tr("Prüfen", "Check"), self.verify, icon="check", kind="primary")
        self.check_button.pack(side="right", padx=(d(10), 0))
        self.entry = t.entry(row, self.answer)
        self.entry.pack(side="left", fill="both", expand=True)
        self.entry.bind("<Return>", self.verify)
        self.entry.focus_set()
        self.result = t.label(surface, "", 13, MUTED)
        self.result.pack(fill="x")

    def fill(self):
        self.answer.set(self.sample)
        self.entry.focus_set()
        self.entry.icursor("end")

    def verify(self, *_):
        if self.step == 0:
            ok = (spec.application_search(self.answer.get()) or "").casefold() == _APP.casefold()
            self.result.configure(text=tr("Suchtreffer   ·   Sky Notes", "Search result   ·   Sky Notes") if ok else "")
            self.grade(ok, tr("Richtig. Der App-Start braucht eine eigene Bestätigung.",
                              "Correct. Launching the app needs separate confirmation."),
                       tr("Versuche „Öffne Sky Notes“.", "Try “Open Sky Notes”."))
        elif self.step == 2:
            try:
                steps = parse(self.answer.get(), self.region)
            except ValueError:
                steps = None
            expected = parse(self.sample, self.region)
            ok = steps == expected
            self.result.configure(text=tr("Ein lokaler Klick auf „Weiter“", "One local click on “Next”") if ok else "")
            self.grade(ok, tr("Exakter Direktbefehl. Kein Planer nötig.", "Exact direct command. No planner needed."),
                       tr("Prüfe Beschriftung und Anführungszeichen.", "Check the label and quotation marks."))
        return "break"

    def open_picker(self):
        windows = [{"window": _TOKEN, "app": _APP, "bounds": [0, 0, *_SIZE]},
                   {"window": "102.202", "app": "Archive", "bounds": [0, 0, 800, 600]}]
        self.picker = Picker(self.s.root, self.s.t, windows, None, (), self.picked,
                             app_name=tr("Übung", "Practice"))

    def picked(self, window, size, region):
        if window.get("window") != _TOKEN or tuple(size) != _SIZE:
            self.grade(False, "", tr("Wähle Sky Notes statt Archive.", "Choose Sky Notes instead of Archive."))
            return
        x, y, w, h = spec.validate_region(region, size)
        ok = x <= 480 < x+w and y <= 300 < y+h
        if ok:
            self.region = tuple(region)
        self.grade(ok, tr("Bereich gewählt. Nur die Mitte ist nötig.", "Region selected. Only the center is needed."),
                   tr("Der Bereich muss die Fenstermitte enthalten.", "Include the center of the window."))

    def options(self, surface):
        t, d = self.s.t, self.s.d
        if self.step == 3:
            label = tr("Klicke auf „Weiter“.", 'Click "Next".')
            choices = (tr("Trockenlauf", "Dry run"), "Live")
        else:
            label = tr("Sky Notes   ·   Seite 2 von 4", "Sky Notes   ·   Page 2 of 4")
            choices = (tr("Weiter", "Next"), tr("Seite 2 von 4", "Page 2 of 4"), tr("Seite 2", "Page 2"))
        t.label(surface, label, 15, BLUE, True).pack(fill="x")
        row = self.s.row(surface, 67)
        for i, name in enumerate(choices):
            Button(row, t, name, lambda i=i: self.choose(i)).pack(side="left", padx=(0,d(12)))

    def choose(self, index):
        if self.step == 3:
            plan = spec.Task(text=tr("Klicke auf „Weiter“.", 'Click "Next".'),
                             app=_APP, window=_TOKEN, size=_SIZE, region=self.region,
                             mode=spec.DRY if index == 0 else spec.LIVE).plan(enabled=False, platform="win32")
            self.grade("--live" not in plan.args,
                       tr("Genau. Ein Trockenlauf darf den Ausschnitt lesen.",
                          "Correct. A dry run can still read the selected region."),
                       tr("Live kann echte Eingaben senden. Wähle Trockenlauf.",
                          "Live allows real input. Choose Dry run."))
        elif self.step == 4:
            self.grade(index == 1, tr("Nur die vollständige, eindeutige Zeile bestätigt das Ziel.",
                                       "Only the full, unique line confirms the goal."),
                       tr("Wähle den gesamten Text des Ergebnisses.", "Choose the entire result line."))

    def start_practice(self):
        self.simulating = True
        self.check_button.set_enabled(False)
        self.stop_button.set_enabled(True)
        self.stop_button.focus_set()
        self.sim_label.configure(text=tr("●  Übung läuft", "●  Practice running"), fg=PINK)
        self.feedback.configure(text=tr("Jetzt Esc drücken oder Stopp wählen.", "Now press Esc or select Stop."))

    def stop(self):
        if self.step == _LISTEN and not self.solved:
            if self.check_button is not self.stop_button:
                self.previous()
                return
            self.simulating = False
            self.stop_button.set_enabled(False)
            self.grade(True, tr("Übung beendet", "Practice ended"), "")
        elif self.step == 5 and self.simulating:
            self.simulating = False
            self.sim_label.configure(text=tr("Übung beendet", "Practice ended"), fg=GREEN)
            self.stop_button.set_enabled(False)
            self.grade(True, tr("Gestoppt. Vor einem Neustart immer das Ergebnis prüfen.",
                                "Stopped. Check the result before restarting."), "")

    def grade(self, ok, right, retry):
        self.solved = ok
        self.feedback.configure(text=right if ok else retry, fg=GREEN if ok else WARN)
        self.next.set_enabled(ok)
        if ok:
            if self.step in (0, 2):
                self.entry.configure(state="readonly", readonlybackground=FIELD)
                self.check_button.set_enabled(False)
            self.next.focus_set()

    def primary(self):
        if self.solved or self.step == _STEPS:
            self.next_step()
        elif self.check_button:
            self.check_button.invoke()

    def previous(self):
        if self.step > 0:
            self.step -= 1
            self.s.render()

    def next_step(self):
        if self.step == _STEPS or self.step == _LISTEN and self.solved:
            self.step = _STEPS
            self.s.mode, self.s.source = spec.DRY, spec.TEXT
            self.s.hosted.set(False)
            self.s.activate.set(False)
            self.s.go("task")
            self.s.note(tr("Dein Entwurf bleibt erhalten. Wähle ein echtes Ziel separat.",
                           "Your draft is preserved. Choose a real target separately."))
        elif self.solved:
            self.step += 1
            self.s.render()

    def restart(self):
        self.step, self.region = 0, ()
        self.s.render()

    def finish_page(self, body):
        s, t, d = self.s, self.s.t, self.s.d
        t.label(body, tr("Bereit für deine erste Aufgabe", "Ready for your first task"), 21, bold=True).pack(fill="x")
        t.label(body, tr("Die Übungen haben keine Fenster freigegeben und keine Apps geöffnet. "
                         "Du kannst nun mit einem echten Ziel im Trockenlauf beginnen.",
                         "The exercises did not share windows or launch apps. "
                         "You can now start a dry run with a real target."),
                15, MUTED, wraplength=d(650)).pack(fill="x", pady=(d(12),d(25)))
        for text in (
            tr("Lernmodus   ·   Erfasse Apps und vergib lokale Spitznamen.",
               "Learning   ·   Index your apps and give them local nicknames."),
            tr("Gedächtnis   ·   Wähle selbst, was SkyUse behalten darf.",
               "Memory   ·   Decide what SkyUse may remember."),
            tr("Verbindung   ·   Lege Planer, Entscheidungsmodell und Sprache fest.",
               "Connection   ·   Choose a planner, a decision model and speech recognition.")):
            t.label(body, text, 14, BLUE).pack(fill="x", pady=d(5))
        row = s.row(body, 40)
        Button(row, t, tr("Noch einmal üben", "Practice again"), self.restart, kind="link").pack(side="left")
        self.listen_button = Button(row, t, tr("Sprachsteuerung üben", "Practice voice control"),
                                    self.open_listen, icon="mic")
        self.listen_button.pack(side="right")
        self.next.focus_set()

    def open_listen(self):
        if self.step == _STEPS:
            self.step = _LISTEN
            self.s.render()

    def listen_page(self, body):
        """Use Studio's in-memory preferences only inside the silent exercise."""
        s, t, d = self.s, self.s.t, self.s.d
        t.label(body, tr("Sprachsteuerung üben", "Practice voice control"), 21, bold=True).pack(fill="x")
        t.label(body, tr("Wähle die Schaltflächen der Reihe nach. Die Antwort erscheint als Text. "
                         "Mikrofon und Ton bleiben aus.",
                         "Choose the buttons in order. The reply appears as text. The microphone and sound stay off."),
                15, MUTED, wraplength=d(654)).pack(fill="x", pady=(d(10), d(14)))
        surface = tk.Frame(body, bg=FIELD, padx=d(16), pady=d(12))
        surface.pack(fill="both", expand=True)
        row = s.row(surface, 40, 6)
        word = _fit(s.live.voice.word, t.f(13, True), d(210))
        self.wake_button = Button(row, t, word, self.wake_example, kind="primary")
        self.wake_button.pack(side="left")
        self.reply = t.label(row, tr("Aktivierungswort", "Wake phrase"), 14, MUTED, True)
        self.reply.pack(side="left", padx=d(16))
        row = s.row(surface, 40, 6)
        self.request_button = Button(row, t, tr("Öffne Sky Notes", "Open Sky Notes"), self.draft_example)
        self.request_button.pack(side="left")
        self.request_button.set_enabled(False)
        self.draft_hint = t.label(row, tr("Auftrag", "Request"), 13, MUTED, wraplength=d(400))
        self.draft_hint.pack(side="left", padx=d(16))
        row = s.row(surface, 40)
        self.stop_button = Button(row, t, tr("Stopp", "Stop"), self.stop, kind="danger", icon="stop")
        self.stop_button.pack(side="left")
        t.label(row, tr("Esc gilt hier nur für die Übung.", "Here, Esc only affects the exercise."),
                13, MUTED).pack(side="left", padx=d(16))
        self.feedback.configure(text=tr("Wähle zuerst dein Aktivierungswort.", "Select your wake phrase first."))
        self.check_button = self.wake_button
        self.check_button.focus_set()
        s.note(tr("Diese Übung sendet keine Eingaben und startet keine Dienste.",
                  "Practice sends no input and starts no services."))

    def wake_example(self):
        if self.step != _LISTEN or self.check_button is not self.wake_button:
            return
        self.simulating = True
        self.wake_button.set_enabled(False)
        voice = self.s.live.voice
        reply = (tr("Nur Text · Sprachausgabe aus", "Text only · Spoken feedback off")
                 if voice.mode == "off" else "SkyUse   ·   " + voice.acknowledgment(language()))
        self.reply.configure(text=_fit(reply, self.s.t.f(14, True), self.s.d(375)), fg=GREEN)
        self.feedback.configure(text=tr("Wähle jetzt den Auftrag.", "Now select the request."))
        self.check_button = self.request_button
        self.check_button.set_enabled(True)
        self.check_button.focus_set()

    def draft_example(self):
        if self.step != _LISTEN or self.check_button is not self.request_button:
            return
        self.request_button.set_enabled(False)
        self.draft_hint.configure(text=tr("Nur ein Entwurf. Sky Notes bleibt geschlossen.",
                                          "Draft only. Sky Notes stays closed."), fg=BLUE)
        self.feedback.configure(text=tr("Jetzt Esc drücken oder Stopp wählen.", "Now press Esc or select Stop."))
        self.check_button = self.stop_button
        self.check_button.focus_set()
