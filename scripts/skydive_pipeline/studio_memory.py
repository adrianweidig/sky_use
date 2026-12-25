"""Studio's bilingual, keyboard-accessible local memory panel."""
from __future__ import annotations

from datetime import datetime
import tkinter as tk
from tkinter import messagebox, simpledialog

from . import memory_store as store
from .studio_i18n import tr
from .studio_picker import table
from .studio_theme import Button, FIELD, GREEN, MUTED, PINK, WARN


def memory_page(studio):
    t, d = studio.t, studio.d
    try:
        info = store.status()
    except store._ERRORS:
        card = studio.card(135)
        t.label(card, tr("Gedächtnis nicht verfügbar", "Memory unavailable"), 17, WARN, True).pack(fill="x")
        t.label(card, tr("Prüfe die Zugriffsrechte auf den privaten SQLite-Ordner.",
                         "Check the permissions on the private SQLite directory."), 14, MUTED).pack(fill="x", pady=d(12))
        return
    enabled, linked = info["enabled"], info["hindsight"]

    def safe(fn):
        if studio.job:
            return
        try:
            fn()
        except store._ERRORS:
            studio.note(tr("Vorgang fehlgeschlagen. Prüfe den lokalen Speicher und die Verbindung.",
                           "This operation failed. Check local storage and your connection."), WARN)

    def toggle():
        if enabled:
            store.disable()
        else:
            title = tr("Lokales Gedächtnis einschalten?", "Turn on local memory?")
            details = tr("SkyUse speichert Notizen und zählt erfolgreiche Prüfungen nach Aufgabe und Methode. "
                         "Bildschirminhalte und Eingaben bleiben außen vor.",
                         "SkyUse stores notes and counts successful checks by task and method. "
                         "Screen content and keystrokes are excluded.")
            if linked:
                details += tr(" Die lokale Hindsight-Verbindung wird fortgesetzt.",
                              " The local Hindsight connection will resume.")
            if not studio.ask(title, details):
                return
            store.enable()
        studio.render()
        studio.note(tr("Gedächtnis pausiert. Deine Notizen bleiben erhalten.", "Memory paused. Your notes are kept.")
                    if enabled else tr("Gedächtnis eingeschaltet.", "Memory enabled."))

    def completed(_data):
        studio.render()
        studio.note(tr("Lokaler Abgleich abgeschlossen.", "Local sync complete."), GREEN)

    def sync():
        if not studio.job:
            studio.run(["memory", "sync"], tr("Abgleichen", "Sync"), completed)

    def connect():
        if linked:
            if studio.ask(tr("Hindsight trennen?", "Disconnect Hindsight?"),
                          tr("Die gespiegelten Notizen dieses Geräts aus Hindsight entfernen und SQLite behalten?",
                             "Remove this device’s mirrored notes from Hindsight and keep the SQLite copy?")):
                studio.run(["memory", "disconnect", "--confirm"], tr("Trennen", "Disconnect"), completed)
            return
        if not studio.ask(tr("Lokales Hindsight verwenden?", "Use local Hindsight?"),
                          tr("SkyUse übernimmt die lokale Adresse von Hermes. Bestehende und künftige Notizen "
                             "werden in die eigene Hindsight-Bank „skyuse“ kopiert. Prüfe vorher die Modellanbieter "
                             "deines Hindsight-Dienstes.",
                             "SkyUse reads the local Hermes address and copies existing and future notes into "
                             "its own “skyuse” bank. Check your Hindsight service’s model providers first.")):
            return
        try:
            origin = store.remote.hermes_url()
        except ValueError:
            origin = simpledialog.askstring("Hindsight", tr("Lokale Adresse mit Port", "Local URL with port"),
                                             initialvalue="http://127.0.0.1:8888", parent=studio.root)
        if origin:
            store.enable(origin=origin)
            studio.render()
            sync()

    def add():
        value = simpledialog.askstring(tr("Neue Notiz", "New note"),
                                       tr("Kurze Notiz ohne private Angaben oder Zugangsdaten",
                                          "Short note without personal details or credentials"), parent=studio.root)
        if not value:
            return
        try:
            store.add(value)
        except ValueError:
            studio.note(tr("Bitte höchstens 360 Zeichen ohne sensible Daten, Links und Dateipfade verwenden.",
                           "Use up to 360 characters without sensitive data, links or file paths."), WARN)
            return
        studio.render()
        studio.note(tr("Notiz gespeichert.", "Note saved."), GREEN)
        if linked:
            sync()

    card = studio.card(154, pad=15)
    line = studio.row(card, 40, 4)
    t.label(line, tr("Auf diesem Gerät", "On this device"), 17, bold=True).pack(side="left")
    Button(line, t, tr("Pausieren", "Pause") if enabled else tr("Einschalten", "Enable"),
           lambda: safe(toggle), kind="" if enabled else "primary", height=34).pack(side="right")
    count = tr("{n} Einträge", "{n} entries").format(n=info["notes"])
    desc = tr("SQLite   ·   {n}   ·   Nur Notizen und bestätigte Prüfungen",
              "SQLite   ·   {n}   ·   Notes and verified checks only").format(n=count)
    t.label(card, desc, 13, MUTED).pack(fill="x")
    line = studio.row(card, 55)
    t.label(line, "Hindsight", 14, bold=True).pack(side="left")
    waiting = info["queued"] + info["deletions"]
    detail = (tr("Lokal   ·   {n} offen", "Local   ·   {n} pending").format(n=waiting) if linked
              else tr("Optional", "Optional"))
    t.label(line, detail, 13, GREEN if linked and enabled else MUTED).pack(side="left", padx=d(12))
    if linked or enabled:
        Button(line, t, tr("Trennen", "Disconnect") if linked else tr("Verbinden", "Connect"),
               lambda: safe(connect), height=32, kind="link").pack(side="right")
    if linked and enabled:
        Button(line, t, tr("Abgleichen", "Sync"), sync, height=32).pack(side="right", padx=d(5))

    body = studio.card(366, bottom=0, pad=15)
    if not enabled:
        t.label(body, tr("Du entscheidest, was bleibt.", "Choose what stays."), 20, bold=True,
                anchor="center").pack(fill="x", pady=(d(80), d(12)))
        t.label(body, tr("Nach dem Einschalten kannst du Notizen durchsuchen, neue anlegen\n"
                         "und einzelne Einträge jederzeit wieder entfernen.",
                         "Enable memory to search, add and remove individual notes\nwhenever you like."),
                14, MUTED, anchor="center", justify="center").pack(fill="x")
        return

    row = studio.row(body, 38, 9)
    q = tk.StringVar(studio.root)
    studio.memory_query = q
    Button(row, t, tr("+ Notiz", "+ Note"), lambda: safe(add), kind="primary").pack(side="right", padx=(d(10), 0))
    studio.action = Button(row, t, tr("Suchen", "Search"), lambda: safe(refresh), icon="search")
    studio.action.pack(side="right", padx=(d(10), 0))
    entry = t.entry(row, q, width=8)
    entry.pack(side="left", fill="both", expand=True)
    entry.bind("<Return>", lambda e: safe(refresh))
    frame, tree = table(body, t, (("body", tr("Eintrag", "Entry"), 340, True),
                                ("date", tr("Zuletzt", "Last used"), 144, False),
                                ("count", tr("Anzahl", "Count"), 78, False)), [])
    studio.memory_tree = tree
    footer = studio.row(body, 45)
    footer.pack_forget()
    footer.pack(side="bottom", fill="x")
    frame.pack(fill="both", expand=True)
    caption = t.label(footer, "", 12, MUTED)
    caption.pack(side="left")
    empty = t.label(frame, size=14, color=MUTED, bg=FIELD, anchor="center")
    entries = {}

    def selected():
        keys = tree.selection()
        return entries.get(keys[0]) if keys else None

    def show(_event=None):
        row = selected()
        if row and not studio.job:
            messagebox.showinfo(tr("Gespeicherter Eintrag", "Saved entry"), row["body"], parent=studio.root)

    def remove():
        item = selected()
        if not item or not studio.ask(tr("Eintrag vergessen?", "Forget this entry?"),
                                      tr("Diesen Eintrag lokal und bei der nächsten Synchronisation in Hindsight löschen?",
                                         "Delete this entry locally and in Hindsight on the next sync?") if linked
                                      else tr("Diesen lokalen Eintrag löschen?", "Delete this local entry?")):
            return
        store.forget(item["id"])
        studio.render()
        if linked:
            sync()

    forget = Button(footer, t, tr("Vergessen", "Forget"), lambda: safe(remove), kind="link", height=33)
    forget.pack(side="right")
    view = Button(footer, t, tr("Lesen", "Read"), show, height=33)
    view.pack(side="right", padx=d(6))
    tree.bind("<Return>", show)
    tree.bind("<Double-Button-1>", show)

    def selection(_event=None):
        for button in (view, forget):
            button.set_enabled(selected() is not None)

    tree.bind("<<TreeviewSelect>>", selection)

    def refresh():
        try:
            data = store.find(q.get(), limit=100)
        except ValueError:
            studio.note(tr("Bitte gib einen kurzen Suchbegriff ohne private Angaben ein.",
                           "Enter a short search term without personal details."), WARN)
            return
        tree.delete(*tree.get_children())
        entries.clear()
        for item in data["notes"]:
            key = item["id"]
            entries[key] = item
            stamp = datetime.fromisoformat(item["updated"]).astimezone().strftime("%Y-%m-%d %H:%M")
            text = item["body"]
            if item["kind"] == "verified":
                method = text.rsplit(" ", 1)[-1].rstrip(".")
                text = tr("Ziel bestätigt", "Verified target") + "   ·   " + item["topic"] + "   ·   " + method
            tree.insert("", "end", iid=key, values=(text, stamp, item["uses"]))
        caption.configure(text=tr("{n} Treffer", "{n} results").format(n=len(entries)))
        if not entries:
            empty.configure(text=tr("Keine Treffer", "No matches") if q.get()
                            else tr("Noch keine Einträge", "No entries yet"))
            empty.place(relx=.5, rely=.5, anchor="center")
        else:
            empty.place_forget()
        selection()

    safe(refresh)
