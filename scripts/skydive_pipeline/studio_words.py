"""Local speech vocabulary and optional review of suggested spellings in a draft."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import voice_words
from .studio_i18n import tr
from .studio_picker import center
from .studio_theme import BASE, BLUE, CARD, FIELD, LINE, MUTED, PINK, TEXT, WARN, Button
from .voice_suggestions import apply_selected, suggestions


def dictionary_label():
    return tr("Eigene Wörter", "Custom words")


def check_label():
    return tr("Wörter prüfen", "Check spelling")


def edit(studio, owner):
    if studio.job or studio.closing or getattr(owner, "meter", None):
        return
    return WordBook(studio, owner)


def review(studio, *, listener=None):
    """Review only when idle. Never copy or replace a draft after it changed."""
    if studio.job or studio.closing:
        return
    editor = None if listener else studio.editor
    if listener:
        if studio.page != "listen" or not listener.draft or listener.bar:
            return
        text = listener.draft
    elif studio.page == "task" and editor:
        text = editor.get("1.0", "end-1c")
    else:
        return

    def commit(result):
        if studio.job or studio.closing:
            return False
        if listener:
            if studio.page != "listen" or listener.draft != text or listener.bar:
                return False
            listener.draft = result
            listener._display_draft()
        else:
            if (studio.page != "task" or studio.editor is not editor or not editor.winfo_exists()
                    or editor.get("1.0", "end-1c") != text):
                return False
            editor.edit_separator()
            editor.replace("1.0", "end-1c", result)
            editor.edit_separator()
        return True

    return WordBook(studio, studio.root, text, commit)


class WordBook(tk.Toplevel):
    def __init__(self, studio, owner, text="", commit=None):
        super().__init__(owner, bg=BASE)
        self.withdraw()
        self.transient(owner)
        self.studio, self.t, self.owner = studio, studio.t, owner
        self.text, self.commit = text, commit
        self.old_grab = self.grab_current()
        self.old_focus = self.focus_get()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self.close)
        self.bind("<Command-s>" if studio.platform == "darwin" else "<Control-s>", self.save)
        self.title(dictionary_label() + " · SkyUse")
        self.base = tk.Frame(self, bg=BASE, padx=self.t.d(23), pady=self.t.d(20))
        self.base.pack(fill="both", expand=True)
        try:
            self.saved = voice_words.read()
        except (ValueError, OSError):
            self.saved = None
        self.draw()
        self.deiconify()
        self.grab_set()
        self.initial.focus_set()

    def draw(self, *, editing=False):
        for child in self.base.winfo_children():
            child.destroy()
        t, d = self.t, self.t.d
        self.items = () if editing else suggestions(self.text, self.saved or ())
        self.title((check_label() if self.items else dictionary_label()) + " · SkyUse")
        t.label(self.base, check_label() if self.items else dictionary_label(), 20, bold=True).pack(fill="x")
        detail = (tr("Nur markierte Wörter ändern sich. SkyUse startet keinen Auftrag.",
                     "Select spellings for this draft. No commands will run.") if self.items else
                  tr("Ein Name oder Begriff pro Zeile. SkyUse merkt sich die Schreibweise auf diesem Gerät. "
                     "Ähnliche Wörter kannst du im Entwurf prüfen.",
                     "Enter one name or term per line. SkyUse remembers the spelling on this device. "
                     "Review similar words in a draft."))
        t.label(self.base, detail, 13, MUTED, wraplength=d(490)).pack(fill="x", pady=(d(6),d(14)))
        body = tk.Frame(self.base, bg=CARD)
        body.pack(fill="both", expand=True)
        self.status = t.label(self.base, "", 12, MUTED, wraplength=d(490), height=2)
        self.status.pack(fill="x", pady=d(4))
        footer = tk.Frame(self.base, bg=BASE)
        footer.pack(fill="x")
        self.confirm = Button(footer, t, tr("Übernehmen", "Apply") if self.items else tr("Speichern", "Save"),
                              self.save, kind="primary", icon="check")
        self.confirm.pack(side="right")
        self.cancel = Button(footer, t, tr("Abbrechen", "Cancel"), self.close)
        self.cancel.pack(side="right", padx=(0,d(9)))
        if self.items:
            self.options(body, footer)
        else:
            self.editor(body, footer)
        self.geometry("")
        self.update_idletasks()
        self.minsize(d(542), self.winfo_reqheight())
        center(self, self.owner)

    def options(self, body, footer):
        t, d = self.t, self.t.d
        self.rows = []
        self.confirm.set_enabled(False)
        for item in self.items:
            variable = tk.BooleanVar(self)
            label = f"{item.original}  →  {item.replacement}"
            row = tk.Frame(body, bg=CARD)
            row.pack(fill="x", padx=d(12), pady=d(7))
            check = t.check(row, "", variable)
            check.pack(side="left")
            title = t.label(row, label, 14, TEXT, wraplength=d(433), cursor="hand2")
            title.pack(side="left", fill="x", expand=True, padx=(d(6),0))
            title.bind("<Button-1>", lambda _, c=check: c.invoke())
            variable.trace_add("write", self.selected)
            self.rows.append((item, variable, check))
        self.initial = self.rows[0][2]
        self.change = Button(footer, t, dictionary_label(), lambda: self.draw(editing=True), kind="link")
        self.change.pack(side="left")

    def selected(self, *_):
        self.confirm.set_enabled(any(v.get() for _,v,_ in self.rows))

    def editor(self, body, footer):
        t, d = self.t, self.t.d
        self.field = tk.Text(body, width=1, height=9, wrap="word", undo=True, exportselection=False,
                             font=t.f(15), bg=FIELD, fg=TEXT, insertbackground=PINK, selectbackground=LINE,
                             selectforeground=TEXT, highlightbackground=LINE, highlightcolor=PINK,
                             highlightthickness=1, relief="flat", padx=d(12), pady=d(9), spacing3=d(4))
        self.scroll = ttk.Scrollbar(body, command=self.field.yview, takefocus=False)
        self.field.configure(yscrollcommand=self.show_scroll)
        self.field.pack(fill="both", expand=True)
        self.field.bind("<Tab>", lambda e: self.traverse(True))
        self.field.bind("<Shift-Tab>", lambda e: self.traverse(False))
        self.field.bind("<ISO_Left_Tab>", lambda e: self.traverse(False))
        self.field.insert("1.0", "\n".join(self.saved or ()))
        self.field.edit_reset()
        self.field.edit_modified(False)
        self.field.bind("<<Modified>>", self.modified)
        self.clear = Button(footer, t, tr("Liste leeren", "Clear list"), lambda: self.field.delete("1.0","end"),
                            kind="link")
        self.clear.pack(side="left")
        if self.saved is None:
            self.notice(tr("Wörterbuch nicht lesbar. Prüfe voice-words.json im SkyUse-Ordner.",
                           "Cannot read custom words. Check voice-words.json in the SkyUse folder."))
            self.field.configure(state="disabled")
            self.clear.set_enabled(False)
            self.initial = self.cancel
            return
        self.initial = self.field
        self.updated()
        if self.text and self.saved and not self.items and not suggestions(self.text, self.saved):
            self.status.configure(fg=BLUE, text=tr("Keine eindeutigen Vorschläge für diesen Entwurf.",
                                                   "No clear suggestions for this draft."))

    def show_scroll(self, first, last):
        if float(first) <= 0 and float(last) >= 1:
            if self.scroll.winfo_manager():
                self.scroll.pack_forget()
        elif not self.scroll.winfo_manager() and self.field.winfo_manager():
            self.scroll.pack(side="right", fill="y", before=self.field)
        self.scroll.set(first, last)

    def traverse(self, forward):
        (self.field.tk_focusNext() if forward else self.field.tk_focusPrev()).focus_set()
        return "break"

    def notice(self, value):
        self.status.configure(text=value, fg=WARN)
        self.confirm.set_enabled(False)

    def modified(self, *_):
        if not self.field.edit_modified():
            return
        self.field.edit_modified(False)
        self.updated()

    def entries(self):
        if self.field.compare("end-1c", ">", "1.0 + 4096 chars"):
            raise ValueError("invalid_voice_words")
        lines = self.field.get("1.0","end-1c").split("\n")
        return voice_words.validate([line for line in lines if line.strip()])

    def updated(self):
        self.clear.set_enabled(bool(self.field.compare("end-1c", ">", "1.0")))
        try:
            values = self.entries()
        except ValueError:
            self.notice(tr("Bis zu 64 Begriffe mit je 64 Zeichen, insgesamt höchstens 1.024 Zeichen.",
                           "Use up to 64 terms with 64 characters each, 1,024 characters in total."))
            return
        self.confirm.set_enabled(values != self.saved)
        self.status.configure(fg=MUTED, text=tr("{n} von 64 Begriffen  ·  {size} von 1.024 Zeichen",
                                                "{n} of 64 terms  ·  {size} of 1,024 characters").format(
            n=len(values), size=sum(map(len,values))))

    def save(self, *_):
        if not self.confirm.enabled or self.studio.job or self.studio.closing:
            return "break"
        try:
            if self.saved is None or voice_words.read() != self.saved:
                self.notice(tr("Die Liste wurde geändert. Öffne sie erneut.",
                               "The list has changed. Open it again."))
                return "break"
            if self.items:
                result = apply_selected(self.text, [item for item,v,_ in self.rows if v.get()])
                if result == self.text or not self.commit(result):
                    self.notice(tr("Der Entwurf bleibt unverändert. Prüfe den Text erneut.",
                                   "The draft is unchanged. Check the text again."))
                    return "break"
            else:
                self.saved = voice_words.save(self.entries())
                if self.text and suggestions(self.text, self.saved):
                    self.draw()
                    self.initial.focus_set()
                    return "break"
        except (OSError, ValueError):
            self.notice(tr("Speichern fehlgeschlagen. Prüfe den Zugriff auf den SkyUse-Ordner.",
                           "Could not save. Check access to the SkyUse folder."))
            return "break"
        return self.close()

    def close(self, *_):
        if self.winfo_exists():
            self.destroy()
            if self.old_grab and self.old_grab.winfo_exists() and not self.owner.grab_current():
                self.old_grab.grab_set()
            if self.old_focus and self.old_focus.winfo_exists():
                self.old_focus.focus_set()
        return "break"
