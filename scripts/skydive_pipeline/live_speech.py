"""Short voice turns. Only the completed, wake-gated command reaches Live."""
from __future__ import annotations

import asyncio
import unicodedata

from .live_voice import Voice, decode_heard

# Fixed messages. Do not speak screen text, addresses, draft contents or model reasoning.
_MESSAGES = {
    "draft": ("Auftrag als Entwurf übernommen.", "Command kept as a draft.", "Instrucción en borrador.",
              "Commande gardée en brouillon.", "Comando guardado como rascunho.", "指令已暂存为草稿。"),
    "applied": ("Eingabe ausgeführt.", "Input sent.", "Acción realizada.", "Action effectuée.", "Ação executada.", "已执行操作。"),
    "draft_ready": ("Der Entwurf ist geöffnet.", "The draft is open.", "Borrador abierto.", "Brouillon ouvert.", "Rascunho aberto.", "已打开草稿。"),
    "opened": ("Geöffnet.", "Opened.", "Abierto.", "Ouvert.", "Aberto.", "已打开。"),
    "requested": ("Öffnen angefordert. Bitte prüfe das Fenster.", "Opening requested. Please check the window.", "Comprueba la ventana.", "Vérifiez la fenêtre.", "Confira a janela.", "请检查窗口。"),
    "found": ("Hier ist das Ziel.", "Here it is.", "Aquí está.", "Le voici.", "Aqui está.", "找到了。"),
    "guided": ("Der Hinweis wird angezeigt.", "The hint is on screen.", "Mira la indicación.", "Indice affiché.", "Veja a indicação.", "请查看提示。"),
    "needed": ("Bitte prüfe das Ziel.", "Please check the target.", "Comprueba el destino.", "Vérifiez la cible.", "Verifique o destino.", "请检查目标。"),
    "unverified": ("Bitte prüfe das Ergebnis.", "Please check the result.", "Comprueba el resultado.", "Vérifiez le résultat.", "Verifique o resultado.", "请检查结果。"),
    "ambiguous": ("Welches Fenster meinst du?", "Which window do you mean?", "¿Qué ventana?", "Quelle fenêtre ?", "Qual janela?", "哪个窗口？"),
    "grant": ("Aktiviere den Vollzugriff für diese Sitzung in Studio.", "Enable full access for this session in Studio.",
              "Activa el acceso completo en Studio.", "Activez l’accès complet dans Studio.", "Ative o acesso completo no Studio.", "请在 Studio 中启用完整访问权限。"),
    "empty": ("Ich habe keinen Auftrag verstanden.", "I didn't catch a command.", "No entendí el pedido.", "Je n’ai pas compris.", "Não entendi o pedido.", "没听清指令。"),
    "ready": ("Ich bin bereit.", "I'm ready.", "Todo listo.", "Je suis prêt.", "Tudo pronto.", "准备好了。"),
}


_MORE = {
    "draft": ("Comando in bozza.", "Opdracht als concept bewaard.", "Polecenie w wersji roboczej."),
    "applied": ("Comando eseguito.", "Opdracht uitgevoerd.", "Polecenie wykonane."),
    "draft_ready": ("La bozza è aperta.", "Het concept staat open.", "Szkic jest otwarty."),
    "opened": ("Aperto.", "Geopend.", "Otwarto."),
    "requested": ("Controlla la finestra.", "Controleer het venster.", "Sprawdź okno."),
    "found": ("Eccolo.", "Hier is het.", "Znaleziono."),
    "guided": ("Guarda il suggerimento.", "Bekijk de aanwijzing.", "Spójrz na wskazówkę."),
    "needed": ("Controlla la destinazione.", "Controleer het doel.", "Sprawdź cel."),
    "unverified": ("Controlla il risultato.", "Controleer het resultaat.", "Sprawdź wynik."),
    "ambiguous": ("Quale finestra?", "Welk venster bedoel je?", "O które okno chodzi?"),
    "grant": ("Attiva l’accesso completo in Studio.", "Sta volledige toegang toe in Studio.",
              "Włącz pełny dostęp w Studio."),
    "empty": ("Non ho capito.", "Ik heb je niet verstaan.", "Nie rozumiem polecenia."),
    "ready": ("Sono pronto.", "Ik ben klaar.", "Możesz zaczynać."),
}


def response(key, language):
    if language in ("it", "nl", "pl"):
        return _MORE[key][("it", "nl", "pl").index(language)]
    languages = ("de", "en", "es", "fr", "pt", "zh")
    return _MESSAGES[key][languages.index(language) if language in languages else 1]


def _echo(text):
    if not isinstance(text, str):
        return ""
    words = "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())
    return "jasir" if words in ("yasir", "jassir", "yessir") else words


class Speech:
    def __init__(self, owner):
        self.live = owner
        self.voice = Voice.from_options(owner.opts)
        self.stage = ""
        self.notice = ""
        self.armed = False
        self.session = self.deadline = self.queued = None
        self.last_found = -1
        self.echo = ""

    def event(self):
        if not self.live.opts.mic:
            return {}
        return {"mic_stage": self.stage, "awaiting_command": self.armed, "voice_notice": self.notice}

    def progress(self, stage):
        if stage == "speech" and self.deadline is not None:
            # The response window limits the start of speech, not recognition latency.
            self.deadline.reschedule(None)
        if self.stage != stage:
            self.stage = stage
            self.live.announce()

    def queue(self, status, reason):
        if not self.live.opts.mic or self.voice.mode != "replies":
            return
        if status in ("searching", "tracking", "paused", "working"):
            self.queued = None
            self.last_found = -1
            return
        if status == "found":
            if self.last_found == self.live.requests:
                return
            self.last_found = self.live.requests
        key = {"draft_verified": "draft_ready", "folder_verified": "opened", "window_focused": "opened",
               "app_requested": "requested", "folder_requested": "requested",
               "draft_requested": "requested"}.get(reason, status)
        if status == "needs_input":
            key = {"full_access_required": "grant", "ambiguous_window": "ambiguous"}.get(reason, "needed")
        # A new turn invalidates the previous result. Never speak stale advice
        # or keep repeating a readiness message while the microphone is idle.
        if key != "ready" and key in _MESSAGES and self.live.requests:
            self.queued = response(key, self.voice.lang(self.live.opts.lang))

    async def say(self, text):
        if self.voice.mode == "off":
            return
        from .local_speech_output import speak
        self.progress("speaking")
        self.live.check()
        try:
            if await speak(text, self.voice, self.live.opts.lang):
                self.echo = _echo(text)
            else:
                self.notice = "speech_unavailable"
        except Exception:
            self.notice = "speech_unavailable"
        self.live.check()
        # Do not let a short loudspeaker tail trigger the next utterance.
        await asyncio.sleep(.12)

    def clear(self):
        self.stage, self.armed, self.queued, self.deadline = "", False, None, None
        self.echo = self.notice = ""

    async def hear(self):
        from skyuse_dictate import DictationError, MicrophoneSession, microphone_status, transcribe
        from skyuse_pilot import Halt
        opts, live = self.live.opts, self.live
        if self.session is None:
            self.session = MicrophoneSession()
        if self.queued:
            message, self.queued = self.queued, None
            await self.say(message)
        live.voice_draft = None
        # A separate wake phrase buys exactly one attempt. A later turn starts disarmed.
        self.armed = False
        for _ in range(2):
            try:
                self.progress("opening")
                self.session.wait_start = self.voice.wait if self.armed else None
                self.session.standby = not self.armed and getattr(live, "continuous_wait", False) is True
                async with asyncio.timeout(self.voice.wait if self.armed else None) as timer:
                    self.deadline = timer if self.armed else None
                    with microphone_status(self.progress, session=self.session):
                        if getattr(opts, "prepare_direct", False) and not self.armed and self.voice.word == "SkyUse":
                            from .companion_preparation import VoiceDraft
                            draft = VoiceDraft()
                            raw = await transcribe(opts.stt, on_partial=lambda text: draft.offer(live, text))
                            live.voice_draft = draft.final(raw)
                        else:
                            raw = await transcribe(opts.stt)
            except TimeoutError:
                self.notice = "command_expired"
                return None
            except DictationError as e:
                reason = str(e)
                if reason == "dictation_cancelled":
                    raise Halt("voice_stop") from None
                if reason not in ("dictation_empty", "dictation_timeout"):
                    raise Halt(reason if reason in ("dictation_microphone", "dictation_model") else "dictation_failed") from None
                self.notice = "command_expired" if self.armed else "no_speech"
                return None
            finally:
                self.deadline = None
            kind, task = decode_heard(raw, self.voice.word, armed=self.armed)
            if kind == "stop":
                raise Halt("voice_stop")
            echo, self.echo = self.echo, ""
            if echo and _echo(raw) == echo:
                self.notice = "echo_ignored"
                return None
            if kind == "wake" and not self.armed:
                self.notice = ""
                await self.say(self.voice.acknowledgment(opts.lang))
                self.armed = True
                self.progress("awake")
                continue
            if kind != "task":
                self.notice = "command_expired" if self.armed else "wake_missing"
                return None
            if self.notice != "speech_unavailable":
                self.notice = ""
            # Treat a repeated acknowledgement as echo, even after a device delay.
            if self.armed and echo and _echo(task) == echo:
                self.notice = "echo_ignored"
                return None
            return task
        return None
