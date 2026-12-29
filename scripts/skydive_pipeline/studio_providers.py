"""Studio's provider selector. Workers receive questions and secrets over a private pipe."""
from __future__ import annotations

import json
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from . import provider_routes as routes
from .studio_i18n import tr
from .studio_picker import center, modal
from .studio_theme import BASE, FIELD, LINE, MUTED, TEXT, GREEN, WARN, BLUE, Button

# Editable starting points from the bundled Freefall client. Account access varies.
EXAMPLES = {"gemini": "gemini-3.1-flash-lite", "openai": "gpt-6-luna", "codex": "default",
            "anthropic": "claude-haiku-5-5", "openrouter": "google/gemini-3.1-flash-lite",
            "deepseek": "deepseek-flash", "xai": "grok-4"}


def call(op, spec, text=""):
    import skyuse_companion
    home = Path(__file__).resolve().parents[2]
    cfg = skyuse_companion.ready(home)
    if not cfg:
        raise ValueError("companion_required")
    python = skyuse_companion.python_path(home, cfg)
    bootstrap = ("import sys;sys.path.insert(0,sys.argv[1]);"
                 "from skydive_pipeline.provider_service import worker;worker()")
    request = json.dumps([op, spec, text], ensure_ascii=False).encode("utf-8")
    env = routes.environment("" if op in ("set", "remove") else spec)
    p = subprocess.run([python, "-I", "-B", "-X", "utf8", "-c", bootstrap, str(home / "scripts")],
                       stdin=None, input=request, env=env, capture_output=True, timeout=125,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode or len(p.stdout) > 160000:
        raise ValueError("companion_failed")
    return json.loads(p.stdout)


def open_dialog(s):
    if not s.job:
        Dialog(s)


class Dialog:
    def __init__(self, studio):
        self.s = studio
        self.top = top = modal(studio.root, tr("KI-Anbieter", "AI providers"))
        t, d = studio.t, studio.d
        self.busy = False
        self.purpose = "text"
        self.labels = {"text": tr("Textfragen", "Text questions"), "image": tr("Bildfragen", "Image questions"),
                       "window": tr("Fensteraufträge", "Window tasks")}
        self.names = {"": tr("Lokale Einstellungen", "Local settings"), **routes.NAMES}
        self.buttons = {}
        self.provider = tk.StringVar(top)
        self.model = tk.StringVar(top)
        self.secret = tk.StringVar(top)
        area = tk.Frame(top, bg=BASE, padx=d(22), pady=d(16))
        area.pack(expand=True, fill="both")
        top.resizable(True, True)
        t.label(area, tr("KI-Anbieter", "AI providers"), 21, TEXT, True).pack(anchor="w")
        t.label(area, tr("Wähle für jede Aufgabe einen Anbieter. Die Freigabe erfolgt bei der Nutzung.",
                         "Choose a provider for each use. Approve sharing when you use it."),
                13, MUTED).pack(anchor="w", pady=(d(3),d(12)))
        tabs = tk.Frame(area, bg=BASE)
        tabs.pack(fill="x")
        for idx, (purpose, caption) in enumerate(self.labels.items()):
            tabs.columnconfigure(idx, weight=1, uniform="tab")
            b = Button(tabs,t,caption,lambda p=purpose:self.choose(p),kind="segment",height=35)
            b.grid(row=0,column=idx,sticky="ew",padx=d(2))
            self.buttons[purpose] = b
        grid = tk.Frame(area,bg=BASE)
        grid.pack(fill="x",pady=(d(12),d(4)))
        grid.columnconfigure(1, weight=1)
        for i, caption in enumerate((tr("Anbieter","Provider"),tr("Modell-ID","Model ID"))):
            t.label(grid,caption,12,MUTED).grid(row=0,column=i,sticky="w")
        self.combo = ttk.Combobox(grid, state="readonly", values=list(self.names.values()), width=23,
                                  font=t.f(13),textvariable=self.provider)
        self.combo.grid(row=1,column=0,sticky="ew",padx=(0,d(12)),ipady=d(4))
        self.combo.bind("<<ComboboxSelected>>",lambda _:self.change_vendor())
        self.model_box = t.entry(grid, self.model, width=28)
        self.model_box.grid(row=1,column=1,sticky="ew",ipady=d(6))
        self.hint = t.label(area, "", 12, BLUE, wraplength=d(570), justify="left")
        self.hint.pack(fill="x",pady=(d(1),d(6)))
        self.account = account = tk.Frame(area,bg=BASE)
        self.key_box = t.entry(account, self.secret, width=20)
        self.key_box.configure(show="●", exportselection=False)
        self.key_box.bind("<Return>",lambda _:self.store_key())
        self.key_box.pack(side="left",expand=True,fill="x",ipady=d(6))
        Button(account,t,tr("Schlüssel speichern","Save key"),self.store_key,height=32).pack(side="left",padx=d(6))
        Button(account,t,tr("Entfernen","Remove"),self.remove_key,height=32,kind="link").pack(side="right")
        self.actions = actions = tk.Frame(area,bg=BASE)
        actions.pack(fill="x",pady=d(6))
        Button(actions,t,tr("Zugang prüfen","Check access"),self.check,height=34).pack(side="left")
        Button(actions,t,tr("Auswahl speichern","Save selection"),self.save,kind="primary",height=34).pack(side="right")
        self.status = t.label(area, "",12, GREEN,wraplength=d(570), justify="left")
        self.status.pack(fill="x",pady=(0,d(6)))
        tk.Frame(area,bg=LINE,height=1).pack(fill="x",pady=d(4))
        self.guide = t.label(area,"",13,TEXT,wraplength=d(570),justify="left")
        self.guide.pack(fill="x",pady=d(5))
        self.chat = chat = tk.Frame(area,bg=BASE)
        self.draft = tk.StringVar(top)
        self.input = t.entry(chat, self.draft,width=42)
        self.input.pack(side="left",fill="x",expand=True,ipady=d(7))
        self.input.bind("<Return>",lambda _:self.ask())
        Button(chat,t,tr("Fragen","Ask"),self.ask,kind="primary",height=36).pack(side="right",padx=(d(8),0))
        self.response = tk.Frame(area,bg=FIELD)
        self.answer = tk.Text(self.response,bg=FIELD,fg=TEXT,relief="flat",wrap="word",width=58,
                              height=6,padx=d(8),pady=d(7),font=t.f(13),state="disabled")
        scroll = tk.Scrollbar(self.response,command=self.answer.yview)
        scroll.pack(side="right",fill="y")
        self.answer.configure(yscrollcommand=scroll.set)
        self.answer.pack(side="left",fill="both",expand=True)
        self.footer = footer = tk.Frame(area,bg=BASE)
        footer.pack(side="bottom",fill="x",pady=(d(6),0))
        Button(footer,t,tr("Schließen","Close"),top.destroy,height=32,kind="link").pack(side="right")
        self.summary = t.label(footer, "",12,MUTED,wraplength=d(470))
        self.summary.pack(side="left",anchor="w")
        try:
            self.saved = routes.load()
        except (ValueError,TypeError,OSError,RecursionError):
            self.saved = dict.fromkeys(routes.PURPOSES, "")
        self.choose("text")
        top.minsize(d(630), min(d(555),top.winfo_screenheight()-d(90)))
        center(top,studio.root)

    def vendor(self):
        return list(self.names)[self.combo.current()]

    def spec(self):
        vendor = self.vendor()
        if not vendor:
            return ""
        spec = vendor+":"+self.model.get().strip()
        routes.parse(spec)
        return spec

    def choose(self,purpose):
        if self.busy:
            return
        self.purpose = purpose
        for key,b in self.buttons.items():
            b.active = key == purpose
            b.draw()
        vendor, _, model = self.saved[purpose].partition(":")
        self.combo.current(list(self.names).index(vendor))
        self.change_vendor(model)
        hints = {
            "text":tr("Stelle eine Textfrage. Die Antwort löst keine Aktionen aus.",
                      "Ask a text question. The answer cannot trigger actions."),
            "image":tr("Starte Live mit „Was siehst du?“ oder einer Bildfrage. Du kannst auch mit Mikrofon "
                       "im Hinweismodus ohne Auftrag starten. Nur ausdrücklich gestellte Bildfragen teilen ein Bild. "
                       "Die Steuerung und die Erkennung des Aktivierungsworts bleiben lokal.",
                       "Start Live with an image question, or start guidance with the microphone and an empty "
                       "request. Only image questions share an image. Input and wake recognition stay local."),
            "window":tr("Unter Aufgabe ein Fenster und einen Ausschnitt wählen. Bei KI-Aufträgen können mehrere "
                        "Bilder übermittelt werden. Teste zuerst die Vorschau. Direktbefehle bleiben lokal.",
                        "Select a window and region under Task. Planning may share several images. "
                        "Try preview first. Direct commands stay local."),
        }
        self.guide.configure(text=hints[purpose])
        if purpose=="text":
            self.chat.pack(fill="x",pady=(0,self.s.d(8)))
            self.response.pack(fill="both",expand=True)
        else:
            self.chat.pack_forget()
            self.response.pack_forget()
        self.summary.configure(text="\n".join(self.labels[p]+ "    " + self.names[self.saved[p].partition(":")[0]]
                                                  for p in routes.PURPOSES))

    def change_vendor(self, model=""):
        vendor = self.vendor()
        self.secret.set("")
        self.model.set(model or EXAMPLES.get(vendor,""))
        self.model_box.config(state="normal" if vendor else "disabled")
        if vendor in routes.KEYS:
            self.account.pack(fill="x",before=self.actions,pady=self.s.d(4))
            info = tr("API-Schlüssel in der Windows-Anmeldeinformationsverwaltung oder über ",
                      "API key in Windows Credential Manager or via ") + " / ".join(routes.KEYS[vendor])
        else:
            self.account.pack_forget()
            info = (tr("Nutzt die angemeldete Codex-CLI. „default“ übernimmt deren Modellwahl.",
                       "Uses the signed-in Codex CLI. “default” uses its model choice.") if vendor else
                    tr("Deine bestehende lokale Einrichtung bleibt erhalten.",
                       "Keeps your current local setup."))
        self.hint.configure(text=info)
        self.note(tr("Modell-ID bei Bedarf an dein Konto anpassen.","Adjust the model ID to suit your account.") if vendor else "")

    def note(self,text,warning=False):
        self.status.configure(text=text,fg=WARN if warning else GREEN)

    def save(self):
        if self.busy:
            return
        try:
            if self.secret.get():
                self.note(tr("Bitte zuerst den Schlüssel speichern oder das Feld leeren.",
                             "Save the key first or clear the field."), True)
                return
            updated = dict(self.saved)
            updated[self.purpose] = self.spec()
            routes.save(updated)
            self.saved = updated
            self.choose(self.purpose)
            self.note(tr("Auswahl gespeichert. Die anderen Bereiche bleiben unverändert.",
                         "Selection saved. Other uses are unchanged."))
        except (ValueError,OSError):
            self.note(tr("Modell-ID und Schreibzugriff prüfen.","Check model ID and write access."),True)

    def store_key(self):
        vendor = self.vendor()
        if not self.busy and vendor in routes.KEYS and self.secret.get():
            value = self.secret.get().strip()
            self.secret.set("")
            self.run("set",vendor,value)

    def remove_key(self):
        if self.busy or self.vendor() not in routes.KEYS:
            return
        if messagebox.askyesno(tr("Schlüssel entfernen?","Remove key?"),self.names[self.vendor()]+" – SkyUse",parent=self.top):
            self.run("remove",self.vendor())

    def check(self):
        try:
            self.run("check",self.spec())
        except ValueError as exc:
            self.note(str(exc),True)

    def ask(self):
        if self.busy or self.purpose!="text":
            return
        text=self.input.get().strip()
        if not text:
            return
        try:
            spec=self.spec()
        except ValueError as exc:
            self.note(str(exc),True)
            return
        if spec and not messagebox.askyesno(tr("Text senden?","Send question?"),
                                             routes.disclosure("text",spec),parent=self.top):
            return
        self.show("")
        self.run("ask",spec,text)

    def show(self,text):
        self.answer.configure(state="normal")
        self.answer.delete("1.0","end")
        self.answer.insert("1.0",text)
        self.answer.configure(state="disabled")

    def run(self,op,spec,value=""):
        if self.busy:
            return
        self.busy = True
        self.combo.configure(state="disabled")
        self.model_box.configure(state="disabled")
        self.key_box.configure(state="disabled")
        self.note(tr("Einen Moment …","Working…"))
        results=queue.SimpleQueue()
        def background():
            try:
                results.put(call(op,spec,value))
            except Exception:
                results.put({"ok":False})
        def done():
            if results.empty():
                self.top.after(75,done)
                return
            self.busy = False
            self.combo.configure(state="readonly")
            self.key_box.configure(state="normal")
            if self.vendor():
                self.model_box.configure(state="normal")
            result=results.get()
            if not result.get("ok"):
                self.note(tr("Nicht verfügbar. Prüfe Modell, Anmeldung oder API-Schlüssel und Verbindung.",
                             "Unavailable. Check model, sign-in or API key and connection."),True)
                return
            answer=result["value"]
            if op=="ask":
                self.show(answer)
                self.note(routes.label(spec))
                return
            self.note({
                "key_present":tr("Schlüssel vorhanden. Kein API-Aufruf durchgeführt.",
                                 "Key found. No API call made."),
                "key_missing":tr("Kein API-Schlüssel hinterlegt.","No API key stored."),
                "signed_in":tr("Codex angemeldet. Kein Modellauftrag gesendet.",
                               "Codex is signed in. No model request sent."),
                "local":tr("Lokaler Planer gebunden.","Local planner connected."),
                "saved":tr("Schlüssel in Windows gespeichert.","Key stored in Windows."),
                "removed":tr("SkyUse-Schlüssel entfernt. Umgebungsvariablen bleiben erhalten.",
                             "SkyUse key removed. Environment variables remain unchanged."),
            }.get(answer,""),answer=="key_missing")
        threading.Thread(target=background,daemon=True).start()
        self.top.after(75,done)
