"""Visible, revocable phone status for the current Live session only."""
from __future__ import annotations

import io
import tkinter as tk
from tkinter import filedialog

from .studio_i18n import tr
from .studio_theme import BASE, BLUE, CARD, GREEN, MUTED, TEXT, WARN, Button


def template_text(code):
    # Only the desktop owns the actual wording. The phone cannot provide any text.
    return {
        "summary": tr("Beschreibe kurz den sichtbaren Bereich.", "Briefly describe the visible region."),
        "next": tr("Erkläre den nächsten Schritt ohne Eingabe.", "Explain the next step without taking action."),
    }[code]


def _qr(parent, invitation, edge):
    import segno
    code = segno.make(invitation, error="m", micro=False)
    scale = max(1, edge // code.symbol_size(border=4)[0])
    data = io.BytesIO()
    code.save(data, kind="png", scale=scale, border=4)
    return tk.PhotoImage(master=parent, data=data.getvalue(), format="png")


class PhoneDialog(tk.Toplevel):
    def __init__(self, live):
        self.live, self.s, self.t, self.d = live, live.s, live.s.t, live.s.d
        self.job = self.s.job
        self.binding = self._binding()
        self.closed = False
        self.link = self.image = self.timer = self.pending = self.loaded = None
        self.files = {}
        self.phase, self.revision = live.phone_phase, 0
        super().__init__(self.s.root, bg=BASE)
        self.withdraw()
        self.transient(self.s.root)
        self.title(tr("Telefon koppeln", "Pair phone"))
        if hasattr(self.t, "_window_icons"):
            self.iconphoto(False, *self.t._window_icons)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self._stop)
        self.bind("<Destroy>", self._destroyed, add="+")
        self.resizable(False, False)
        self.ip = tk.StringVar(self,"127.0.0.1")
        self.templates = tk.BooleanVar(self)
        self.t.label(self, tr("Telefon koppeln", "Pair phone"), 21, TEXT, True).pack(
            fill="x", padx=self.d(22), pady=(self.d(19),self.d(5)))
        self.t.label(self, tr("Nur Live-Status. Kein Bild, keine Freigaben, keine Fernsteuerung.",
                      "Live status only. No images, approvals or remote control."),
                     13, MUTED, wraplength=self.d(508)).pack(fill="x", padx=self.d(22))
        self.panel = tk.Frame(self,bg=BASE,width=self.d(551),height=self.d(350))
        self.panel.pack(fill="x")
        self.panel.pack_propagate(False)
        self.note = self.t.label(self, size=13, color=MUTED, wraplength=self.d(508))
        self.note.pack(fill="x", padx=self.d(22))
        row = tk.Frame(self,bg=BASE)
        row.pack(fill="x", padx=self.d(22),pady=self.d(16))
        self.cancel = Button(row,self.t,tr("Schließen","Close"),self.close,width=120,height=36)
        self.cancel.pack(side="right")
        self.enable = Button(row,self.t,tr("Kopplung starten", "Start pairing"),self.start,
                             height=36,kind="primary")
        self.enable.pack(side="right",padx=self.d(9))
        self._settings()
        self.update_idletasks()
        w,h=self.winfo_reqwidth(),self.winfo_reqheight()
        x=self.s.root.winfo_rootx()+(self.s.root.winfo_width()-w)//2
        y=self.s.root.winfo_rooty()+(self.s.root.winfo_height()-h)//2
        self.geometry(f"+{max(0,x)}+{max(0,y)}")
        self.deiconify()
        self.address.focus_set()
        self.live.phone=self

    def _binding(self):
        return (self.live.window.get("window"), tuple(self.live.region), self.live.apply.get(),
                self.s.provider.get(), self.s.decider.get(), self.s.local_planner)

    def valid(self):
        return (not self.closed and self.live.phone is self and self.s.job is self.job
                and self.job is not None and not self.job.stopping and not self.s.closing
                and self.s.page=="live" and self.s.operation=="live" and self.binding==self._binding())

    def _settings(self):
        t,d=self.t,self.d
        self.body=tk.Frame(self.panel,bg=BASE)
        self.body.pack(fill="both",expand=True,padx=d(22),pady=(d(18),0))
        t.label(self.body,tr("Private IP dieses Computers", "This computer’s private IP"),14,TEXT,True).pack(fill="x")
        self.address=t.entry(self.body,self.ip,exportselection=False)
        self.address.pack(fill="x",ipady=d(8),pady=(d(7),d(6)))
        t.label(self.body,tr("127.0.0.1 funktioniert nur auf diesem Computer.",
                     "127.0.0.1 works on this computer only."),13,MUTED).pack(fill="x")
        self.pickers={}
        for name,label in (("cert",tr("Zertifikat (PEM)", "Certificate (PEM)")),
                           ("key",tr("Privater Schlüssel (PEM)", "Private key (PEM)"))):
            line=tk.Frame(self.body,bg=CARD)
            line.pack(fill="x",pady=(d(9),0))
            button=Button(line,t,tr("Wählen", "Choose"),lambda n=name:self.pick(n),kind="link",
                          width=126,height=40)
            button.pack(side="right")
            self.pickers[name]=button
            t.label(line,label,14).pack(side="left",padx=d(10))
        t.label(self.body,tr("Das Zertifikat muss zur IP passen und auf dem Telefon vertrauenswürdig sein. "
                    "Bei einer Zertifikatswarnung abbrechen.",
                    "The certificate must match the IP and be trusted on your phone. "
                    "Stop if you see a certificate warning."),13,MUTED,
                    wraplength=d(500)).pack(fill="x",pady=(d(10),d(11)))
        self.allow=t.check(self.body,tr("Vorlagen zur Prüfung vorschlagen", "Suggest templates for review"),
                           self.templates)
        self.allow.pack(anchor="w")
        self.can_suggest=bool((self.s.local_planner or self.s.provider.get().strip()) and not self.live.apply.get())
        self.allow.set_enabled(self.can_suggest)
        t.label(self.body,tr("Nur im Hinweismodus mit Planer. Du prüfst jeden Entwurf am Computer.",
                     "Only in guidance mode with a planner. Review each draft on the computer."),
                13,MUTED,wraplength=d(500)).pack(fill="x",pady=(d(4),0))
        self.note.configure(text=tr("Start öffnet vorübergehend einen HTTPS-Port an dieser IP. "
                                    "Nur in einem vertrauten Netzwerk verwenden.",
                                    "Starting opens a temporary HTTPS port at this IP. "
                                    "Use only on a trusted network."))
        self.enable.set_enabled(False)

    def pick(self,name):
        if not self.valid() or self.link:
            return
        selected=filedialog.askopenfilename(parent=self, filetypes=[("PEM","*.pem *.crt *.key")])
        if selected and self.valid() and not self.link:
            self.files[name]=selected
            self.pickers[name].text=tr("Wechseln", "Change")
            self.pickers[name].draw()
            self.enable.set_enabled(len(self.files)==2)

    def start(self):
        if self.link or not self.valid() or len(self.files)!=2:
            return
        self.enable.set_enabled(False)
        try:
            from .phone_link import PhoneLink
            import segno  # noqa: F401 — refuse missing QR support before opening any socket
            self.link=PhoneLink(self.ip.get().strip(), self.files["cert"], self.files["key"],
                                templates=self.templates.get() and self.can_suggest)
            if not self.valid():
                self.close()
                return
            self.image=_qr(self,self.link.start(),self.d(235))
        except (ImportError, OSError, TypeError, ValueError, RuntimeError, tk.TclError):
            if self.link:
                self.link.close()
                self.link=None
            self.enable.set_enabled(True)
            self.note.configure(fg=WARN,text=tr(
                "Keine Verbindung. Prüfe IP, Zertifikat, Schlüssel und Installation.",
                "Could not connect. Check the IP, certificate, key and installation."))
            return
        self.files.clear()
        self.body.destroy()
        self.enable.pack_forget()
        self.cancel.text=tr("Trennen", "Disconnect")
        self.cancel.kind="danger"
        self.cancel.draw()
        self.status=self.t.label(self.panel,size=16,color=BLUE,bold=True,anchor="center")
        self.status.pack(fill="x",pady=(self.d(14),self.d(5)))
        self.qr_label=self.t.label(self.panel,image=self.image,anchor="center")
        self.qr_label.pack(fill="x")
        self.t.label(self.panel,self.link.origin,13,MUTED,anchor="center").pack(
            side="bottom",fill="x",pady=(0,self.d(10)))
        self.note.configure(fg=MUTED,text=tr(
            "Scanne den Code mit deinem Telefon. Halte den Code privat. Schließen trennt die Verbindung.",
            "Scan with your phone. Keep the code private. Closing this window disconnects it."))
        self.live.phone_button.text=tr("Telefon aktiv", "Phone active")
        self.live.phone_button.draw()
        self._heartbeat()

    def _connected(self):
        self.qr_label.destroy()
        self.image=None  # release the QR immediately
        self.panel.configure(height=self.d(267 if self.templates.get() and self.can_suggest else 208))
        self.note.configure(text=tr("Bei Inaktivität oder am Ende von Live wird die Verbindung getrennt.",
                                    "The link closes when idle or when Live ends."))
        card=tk.Frame(self.panel,bg=CARD,padx=self.d(16),pady=self.d(16))
        card.pack(fill="x",padx=self.d(22),pady=self.d(18))
        self.caption=self.t.label(card,size=15,color=TEXT,bold=True,wraplength=self.d(455))
        self.caption.pack(fill="x")
        self.detail=self.t.label(card,size=13,color=MUTED,wraplength=self.d(455))
        self.detail.pack(fill="x",pady=self.d(12))
        row=tk.Frame(card,bg=CARD)
        row.pack(fill="x")
        self.reject=Button(row,self.t,tr("Verwerfen","Discard"),lambda:self.review(False),kind="link")
        self.insert=Button(row,self.t,tr("Als Entwurf laden", "Load draft"),lambda:self.review(True),kind="primary")
        if self.templates.get() and self.can_suggest:
            self.insert.pack(side="right")
            self.reject.pack(side="left")

    def refresh(self):
        if not self.valid():
            self.close()
            return
        if not self.link:
            return
        view=self.link.update(self.phase,self.revision)
        if not view:
            self.close()
            return
        if view.connected:
            if self.image:
                self._connected()
            self.status.configure(fg=GREEN,text=tr("Ein Telefon verbunden", "One phone connected"))
            self.pending=view.pending
            self.caption.configure(text=template_text(self.pending[1]) if self.pending else
                tr("Nur Status wird geteilt.", "Only status is shared."))
            self.detail.configure(text=tr(
                "Die Vorlage bleibt ein Entwurf. Sende sie selbst im Studio.",
                "This is an editable draft. Send it yourself in Studio.") if self.pending else
                tr("Trennen widerruft den Zugriff sofort.", "Disconnect to revoke access immediately."))
            self.reject.set_enabled(bool(self.pending))
            self.insert.set_enabled(bool(self.pending and not self.live.text.get()))
        else:
            self.status.configure(text=tr("Einmalcode für {} s", "One-time code for {} s").format(view.seconds))

    def status_changed(self, phase):
        self.phase=phase
        self.revision+=1
        self._clear_draft()
        self.refresh()

    def _heartbeat(self):
        self.refresh()
        if not self.closed:
            self.timer=self.after(200,self._heartbeat)

    def review(self, accept):
        offer=self.pending
        if not offer or not self.valid() or (accept and self.live.text.get()):
            return
        if self.link.consume(offer) and accept:
            self.loaded=template_text(offer[1])
            self.live.text.set(self.loaded)
        self.refresh()

    def _clear_draft(self):
        if self.loaded and self.live.text.get()==self.loaded:
            self.live.text.set("")
        self.loaded=None

    def _stop(self,event):
        self.close()
        self.s.stop()
        return "break"

    def _destroyed(self,event):
        if event.widget is self and not self.closed:
            self._release()

    def _release(self):
        self.closed=True
        if self.link:
            self.link.close()
        if self.timer:
            self.after_cancel(self.timer)
        self.files.clear()
        self.pending=self.image=self.link=None
        self._clear_draft()
        if self.live.phone is self:
            self.live.phone=None
        if self.live.phone_button.winfo_exists():
            self.live.phone_button.text=tr("Telefon…", "Phone…")
            self.live.phone_button.draw()

    def close(self):
        if not self.closed:
            self._release()
            self.destroy()
