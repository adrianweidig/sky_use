"""Optional local voices. The owner runs the setup job and refreshes the inventory."""
from __future__ import annotations

import threading
import tkinter as tk
import webbrowser

from . import neural_catalog
from .studio_i18n import language, tr
from .studio_picker import center
from .studio_theme import BASE, BLUE, CARD, MUTED, TEXT, Button


_LANGUAGES = ("en", "de", "es", "fr", "it", "pt", "zh")
_LABELS = {
    "open": ("AI voices…", "KI-Stimmen …", "Voces de IA…", "Voix IA…", "Voci IA…", "Vozes de IA…", "AI 语音…"),
    "voice": ("AI-generated voice", "KI-generierte Stimme", "Voz generada por IA", "Voix générée par IA",
              "Voce generata dall’IA", "Voz gerada por IA", "AI 生成的语音"),
    "heading": ("Ten AI voices", "Zehn KI-Stimmen", "Diez voces de IA", "Dix voix IA", "Dieci voci IA",
                "Dez vozes de IA", "十种 AI 语音"),
    "local": (
        "SkyUse generates speech on this device. Setup keeps your current voice and leaves the microphone off.",
        "SkyUse erzeugt die Sprache auf diesem Gerät. Beim Einrichten bleiben deine Stimme ausgewählt und das Mikrofon aus.",
        "SkyUse genera la voz en este dispositivo. La instalación conserva tu voz actual y deja el micrófono apagado.",
        "SkyUse génère la voix sur cet appareil. L’installation conserve la voix choisie et laisse le micro éteint.",
        "SkyUse genera la voce su questo dispositivo. L’installazione mantiene la voce scelta e il microfono spento.",
        "O SkyUse gera a voz neste dispositivo. A instalação mantém sua voz atual e o microfone desligado.",
        "SkyUse 在本机生成语音。设置过程中会保留当前声音，麦克风保持关闭。",
    ),
    "download": (
        "Download up to 401 MB from Hugging Face. Verified files are reused.",
        "Bis zu 401 MB von Hugging Face. Bereits geprüfte Dateien werden wiederverwendet.",
        "Descarga de hasta 401 MB de Hugging Face. Se reutilizan los archivos ya verificados.",
        "Jusqu’à 401 Mo à télécharger depuis Hugging Face. Les fichiers déjà vérifiés sont réutilisés.",
        "Download fino a 401 MB da Hugging Face. I file già verificati vengono riutilizzati.",
        "Download de até 401 MB do Hugging Face. Os arquivos já verificados são reutilizados.",
        "从 Hugging Face 下载最多 401 MB。已验证的文件将重复使用。",
    ),
    "accept": (
        "I agree to the OpenRAIL-M license.",
        "Ich stimme der OpenRAIL-M-Lizenz zu.",
        "Acepto la licencia OpenRAIL-M.",
        "J’accepte la licence OpenRAIL-M.",
        "Accetto la licenza OpenRAIL-M.",
        "Aceito a licença OpenRAIL-M.",
        "我同意 OpenRAIL-M 许可协议。",
    ),
    "setup": ("Set up", "Einrichten", "Instalar", "Installer", "Installa", "Instalar", "安装"),
    "working": ("Setting up voices…", "Stimmen werden eingerichtet …", "Instalando voces…",
                "Installation des voix…", "Installazione delle voci…", "Instalando vozes…", "正在安装语音…"),
    "stopped": ("Setup stopped.", "Einrichtung gestoppt.", "Instalación detenida.", "Installation arrêtée.",
                "Installazione interrotta.", "Instalação interrompida.", "已停止安装。"),
    "runtime": (
        "Set up local speech support first. No voices were downloaded.",
        "Richte zuerst die lokale Sprachfunktion ein. Es wurden keine Stimmen geladen.",
        "Configura primero la voz local. No se descargó ninguna voz.",
        "Configurez d’abord la parole en local. Aucune voix téléchargée.",
        "Configura prima il supporto vocale locale. Nessuna voce scaricata.",
        "Configure primeiro a fala local. Nenhuma voz foi baixada.",
        "请先设置本地语音功能。尚未下载任何语音。",
    ),
    "conflict": (
        "Unexpected voice files found. Setup left them in place. See the voice guide.",
        "Unerwartete Stimmdateien blieben unverändert. Hilfe findest du in der Stimmenanleitung.",
        "Se conservaron los archivos de voz inesperados. Consulta la guía de voces.",
        "Fichiers vocaux inattendus conservés. Consultez le guide des voix.",
        "File vocali inattesi lasciati intatti. Consulta la guida alle voci.",
        "Arquivos de voz inesperados foram preservados. Consulte o guia de vozes.",
        "发现异常语音文件，已保留原文件。请查看语音指南。",
    ),
    "failed": (
        "Could not set up AI voices. Check your connection and free space, then try again.",
        "KI-Stimmen konnten nicht eingerichtet werden. Prüfe Verbindung und Speicherplatz und versuche es erneut.",
        "No se pudieron instalar las voces de IA. Comprueba la conexión y el espacio libre e inténtalo de nuevo.",
        "Installation des voix IA impossible. Vérifiez la connexion et l’espace disponible, puis réessayez.",
        "Impossibile installare le voci IA. Verifica la connessione e lo spazio libero e riprova.",
        "Não foi possível instalar as vozes de IA. Verifique a conexão e o espaço livre e tente novamente.",
        "无法安装 AI 语音。请检查网络连接和可用空间后重试。",
    ),
    "installed": (
        "AI voices are ready. Choose a voice to preview it.",
        "Die KI-Stimmen sind bereit. Wähle eine Stimme zum Vorhören.",
        "Las voces de IA están listas. Elige una para escucharla.",
        "Les voix IA sont prêtes. Choisissez une voix pour l’écouter.",
        "Le voci IA sono pronte. Scegli una voce per ascoltarla.",
        "As vozes de IA estão prontas. Escolha uma para ouvir.",
        "AI 语音已就绪。请选择一种声音试听。",
    ),
    "unsupported": (
        "For Chinese, choose a system voice or change the reply language.",
        "Wähle für Chinesisch eine Systemstimme oder ändere die Sprache der Antwort.",
        "Para chino, elige una voz del sistema o cambia el idioma de la respuesta.",
        "Pour le chinois, choisissez une voix du système ou changez la langue de réponse.",
        "Per il cinese scegli una voce di sistema o cambia la lingua della risposta.",
        "Para chinês, escolha uma voz do sistema ou mude o idioma da resposta.",
        "中文回复需要系统语音。请选择系统语音，或更改回复语言。",
    ),
}


def label(key):
    return _LABELS[key][_LANGUAGES.index(language())]


def display_name(name):
    alias = neural_catalog.alias(name)
    return f"{alias} · {label('voice')}" if alias else name


def _license():
    # A browser launch can wait for the user to close the browser on some platforms.
    try:
        webbrowser.open_new_tab(neural_catalog.LICENSE_URL)
    except (OSError, webbrowser.Error):
        pass


class VoicePack:
    """Keep the unsaved voice, language and input selections in the owner."""

    def __init__(self, owner, installed, supported):
        self.owner, self.installed = owner, installed
        t, d = owner.t, owner.d
        self.top = top = tk.Toplevel(owner, bg=BASE)
        top.withdraw()
        top.transient(owner)
        top.title(label("heading") + " · SkyUse")
        top.protocol("WM_DELETE_WINDOW", self.close)
        top.bind("<Escape>", self.close)
        top.bind("<Destroy>", self._destroyed)
        body = tk.Frame(top, bg=BASE, padx=d(18), pady=d(16))
        body.pack(fill="both", expand=True)
        t.label(body, label("heading"), 19, TEXT, True).pack(fill="x")
        t.label(body, label("local"), 13, MUTED, wraplength=d(400)).pack(fill="x", pady=(d(6), d(12)))
        card = tk.Frame(body, bg=CARD, padx=d(12), pady=d(10))
        card.pack(fill="x")
        header = tk.Frame(card, bg=CARD)
        header.pack(fill="x")
        t.label(header, "Supertonic 3", 14, TEXT, True).pack(side="left")
        self.link = Button(header, t, "OpenRAIL-M ↗",
                           lambda: threading.Thread(target=_license, daemon=True).start(), kind="link", height=28)
        self.link.pack(side="right")
        self.note = t.label(card, label("installed" if installed else "download"), 13, MUTED,
                            wraplength=d(376), height=3, anchor="nw")
        self.note.pack(fill="x", pady=(d(5), 0))
        if not supported:
            t.label(body, label("unsupported"), 13, BLUE, wraplength=d(400)).pack(fill="x", pady=(d(10), 0))
        self.accepted = tk.BooleanVar(top, False)
        if not installed:
            self.check = t.check(body, label("accept"), self.accepted)
            self.check.pack(fill="x", pady=(d(12), 0))
        row = tk.Frame(body, bg=BASE)
        row.pack(fill="x", pady=(d(14), 0))
        self.cancel = Button(row, t, tr("Schließen", "Close"), self.close, width=112)
        self.cancel.pack(side="left")
        if not installed:
            self.setup = Button(row, t, label("setup"), self.begin, kind="primary")
            self.setup.pack(side="right")
            self.setup.set_enabled(False)
            trace = self.accepted.trace_add("write", lambda *_: self.setup.set_enabled(self.accepted.get()))
            self.check.bind("<Destroy>", lambda _: self.accepted.trace_remove("write", trace), add="+")
        top.update_idletasks()
        top.minsize(max(d(436), top.winfo_reqwidth()), top.winfo_reqheight())
        top.deiconify()
        center(top, owner)
        top.grab_set()
        self.link.focus_set()

    def begin(self):
        owner = self.owner
        if (self.installed or owner.pack_dialog is not self or owner.job or owner.meter
                or not owner._active() or not owner._ready() or not self.top.winfo_viewable()
                or not self.accepted.get()):
            return
        self.check.set_enabled(False)
        self.setup.set_enabled(False)
        self.cancel.text = tr("Stopp", "Stop")
        self.cancel.draw()
        self.cancel.focus_set()
        self.note.configure(text=label("working"), fg=BLUE)
        owner._run(["voice", "--install-voices", "--accept-openrail"])

    def close(self, *_):
        if self.owner.pack_dialog is self:
            self.top.destroy()
        return "break"

    def _destroyed(self, event):
        owner = self.owner
        if event.widget is not self.top or owner.pack_dialog is not self:
            return
        owner.pack_dialog = None
        if owner.closed:
            return
        if owner.job:
            owner._cancel_job()
            owner._controls(True)
            owner.status.configure(fg=MUTED, text=label("stopped"))
        if owner.winfo_viewable():
            owner.grab_set()
            owner.pack_button.focus_set()
