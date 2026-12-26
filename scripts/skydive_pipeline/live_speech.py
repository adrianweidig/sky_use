"""Short voice turns. Only the completed, wake-gated command reaches Live."""
from __future__ import annotations

import asyncio
import unicodedata

from .live_voice import Voice, decode_heard
from .spoken_languages import EXTRA_REPLIES

# Fixed messages. Do not speak screen text, addresses, draft contents or model reasoning.
_MESSAGES = {
    "draft": {
        "de": "Auftrag als Entwurf übernommen.", "en": "Command kept as a draft.",
        "es": "Instrucción en borrador.", "fr": "Commande gardée en brouillon.",
        "pt": "Comando guardado como rascunho.", "zh": "指令已暂存为草稿。", "it": "Il comando è in bozza.",
        "nl": "Opdracht als concept bewaard.", "pl": "Polecenie w wersji roboczej.",
    },
    "applied": {
        "de": "Eingabe ausgeführt.", "en": "Input sent.", "es": "Acción realizada.", "fr": "Action effectuée.",
        "pt": "Ação executada.", "zh": "已执行操作。", "it": "Comando eseguito.", "nl": "Opdracht uitgevoerd.",
        "pl": "Polecenie wykonane.",
    },
    "draft_ready": {
        "de": "Der Entwurf ist geöffnet.", "en": "The draft is open.", "es": "Borrador abierto.",
        "fr": "Brouillon ouvert.", "pt": "Rascunho aberto.", "zh": "已打开草稿。", "it": "La bozza è aperta.",
        "nl": "Het concept staat open.", "pl": "Szkic jest otwarty.",
    },
    "opened": {
        "de": "Geöffnet.", "en": "Opened.", "es": "Abierto.", "fr": "Ouvert.", "pt": "Aberto.", "zh": "已打开。",
        "it": "Aperto.", "nl": "Geopend.", "pl": "Otwarto.",
    },
    "requested": {
        "de": "Öffnen angefordert. Bitte prüfe das Fenster.",
        "en": "Opening requested. Please check the window.", "es": "Comprueba la ventana.",
        "fr": "Vérifiez la fenêtre.", "pt": "Confira a janela.", "zh": "请检查窗口。",
        "it": "Ho richiesto l’apertura. Controlla la finestra.", "nl": "Controleer het venster.",
        "pl": "Sprawdź okno.",
    },
    "found": {
        "de": "Hier ist das Ziel.", "en": "Here it is.", "es": "Aquí está.", "fr": "Le voici.",
        "pt": "Aqui está.", "zh": "找到了。", "it": "Ecco il risultato.", "nl": "Hier is het.",
        "pl": "Znaleziono.",
    },
    "guided": {
        "de": "Der Hinweis wird angezeigt.", "en": "The hint is on screen.", "es": "Mira la indicación.",
        "fr": "Indice affiché.", "pt": "Veja a indicação.", "zh": "请查看提示。",
        "it": "Il suggerimento è sullo schermo.", "nl": "Bekijk de aanwijzing.", "pl": "Spójrz na wskazówkę.",
    },
    "needed": {
        "de": "Bitte prüfe das Ziel.", "en": "Please check the target.", "es": "Comprueba el destino.",
        "fr": "Vérifiez la cible.", "pt": "Verifique o destino.", "zh": "请检查目标。",
        "it": "Controlla la destinazione.", "nl": "Controleer het doel.", "pl": "Sprawdź cel.",
    },
    "unverified": {
        "de": "Bitte prüfe das Ergebnis.", "en": "Please check the result.", "es": "Comprueba el resultado.",
        "fr": "Vérifiez le résultat.", "pt": "Verifique o resultado.", "zh": "请检查结果。",
        "it": "Controlla il risultato.", "nl": "Controleer het resultaat.", "pl": "Sprawdź wynik.",
    },
    "ambiguous": {
        "de": "Welches Fenster meinst du?", "en": "Which window do you mean?", "es": "¿Qué ventana?",
        "fr": "Quelle fenêtre ?", "pt": "Qual janela?", "zh": "哪个窗口？", "it": "Quale finestra intendi?",
        "nl": "Welk venster bedoel je?", "pl": "O które okno chodzi?",
    },
    "grant": {
        "de": "Aktiviere den Vollzugriff für diese Sitzung in Studio.",
        "en": "Enable full access for this session in Studio.", "es": "Activa el acceso completo en Studio.",
        "fr": "Activez l’accès complet dans Studio.", "pt": "Ative o acesso completo no Studio.",
        "zh": "请在 Studio 中启用完整访问权限。", "it": "Attiva l’accesso completo per questa sessione in Studio.",
        "nl": "Sta volledige toegang toe in Studio.", "pl": "Włącz pełny dostęp w Studio.",
    },
    "empty": {
        "de": "Ich habe keinen Auftrag verstanden.", "en": "I didn't catch a command.",
        "es": "No entendí el pedido.", "fr": "Je n’ai pas compris.", "pt": "Não entendi o pedido.",
        "zh": "没听清指令。", "it": "Non ho capito il comando.", "nl": "Ik heb je niet verstaan.",
        "pl": "Nie rozumiem polecenia.",
    },
    "ready": {
        "de": "Ich bin bereit.", "en": "I'm ready.", "es": "Todo listo.", "fr": "Je suis prêt.",
        "pt": "Tudo pronto.", "zh": "准备好了。", "it": "Ci sono.", "nl": "Ik ben klaar.", "pl": "Możesz zaczynać.",
    },
}


for _key, _phrases in _MESSAGES.items():
    _phrases.update({code: items[_key] for code, items in EXTRA_REPLIES.items()})


def response(key, language):
    messages = _MESSAGES[key]
    return messages.get(language, messages["en"])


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
        self.detector = self.reply = None
        self.warmed = False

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

    async def say(self, text, *, prepared=None):
        if self.voice.mode == "off":
            return True
        from .local_speech_output import play_reply, speak
        self.progress("speaking")
        self.live.check()
        try:
            ok = await play_reply(prepared) if prepared is not None else await speak(text, self.voice, self.live.opts.lang)
            if ok:
                self.echo = _echo(text)
            else:
                self.notice = "speech_unavailable"
        except Exception:
            ok = False
            self.notice = "speech_unavailable"
        self.live.check()
        # Do not let a short loudspeaker tail trigger the next utterance.
        await asyncio.sleep(.12)
        return ok

    async def _prepare_cue(self, *, personal=False):
        """Only cache the fixed acknowledgement. Do not retain spoken requests or results."""
        if self.voice.mode == "off" or self.reply is not None:
            return
        from .neural_catalog import alias
        synthetic = bool(alias(self.voice.name))
        if not (synthetic or personal):
            return
        from skyuse_pilot import Halt
        from .local_speech_output import prepare_reply

        lang = self.live.opts.lang
        if synthetic:
            self.progress("warming")
        self.live.check()
        reply = await prepare_reply(self.voice.acknowledgment(lang), self.voice, lang)
        self.live.check()
        if synthetic and reply is None:
            raise Halt("speech_unavailable")
        self.reply = reply
        if synthetic:
            self.progress("opening")

    async def _wake(self):
        """No STT, foreground query or command text before an acoustic match."""
        from skyuse_pilot import Halt
        from . import standby_output, wake_audio
        from .local_speech_output import listen_with_reply, ready_reply

        live, opts = self.live, self.live.opts
        answer = self.voice.acknowledgment(opts.lang)
        self.progress("opening")
        if self.detector is None:
            try:
                detector = wake_audio.load(self.voice.word)
            except (OSError, ValueError, ImportError):
                raise Halt("wake_profile_unavailable") from None
            await self._prepare_cue(personal=True)
            self.detector = detector
        live.check()
        try:
            async with ready_reply(self.reply) as pending:
                live.check()
                try:
                    matched = await listen_with_reply(pending, wake_audio.wait, self.detector, self.progress)
                except standby_output.Unavailable:
                    raise
                except Exception:
                    raise Halt("dictation_microphone") from None
                live.check()
                if not matched:
                    raise Halt("dictation_microphone")
                self.echo = self.notice = ""
                if getattr(opts, "studio_heard", False) is True:
                    live.emit({"event": "wake_match"})
                if not await self.say(answer, prepared=pending):
                    # Never collect the next utterance if an expected cue failed.
                    raise Halt("speech_unavailable")
        except standby_output.Unavailable:
            raise Halt("speech_unavailable") from None
        live.check()
        if not self.warmed:
            # Load the command recognizer in parallel with the command itself.
            from freefall.audio import local_speech
            local_speech.preload(opts.stt)
            self.warmed = True
        self.armed = True
        self.progress("awake")

    def clear(self, *, end=True):
        self.stage, self.armed, self.queued, self.deadline = "", False, None, None
        self.echo = self.notice = ""
        if end:
            self.detector = self.reply = None

    async def hear(self):
        if getattr(self.live.opts, "personal_wake", False) is True:
            from .microphone import quick_capture
            with quick_capture():
                return await self._turn()
        return await self._turn()

    async def _turn(self):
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
        if getattr(opts, "personal_wake", False) is True:
            await self._wake()
        else:
            # Normal listening can prepare the greeting while the recognizer loads.
            await self._prepare_cue()
        for _ in range(1 if self.armed else 2):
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
                        elif self.armed and getattr(live, "reader", False) is True:
                            # Only a follow-up after the wake cue in a dedicated,
                            # input-free question session. Never preempt a stop.
                            raw = await transcribe(opts.stt, reader_question=True)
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
            if (getattr(opts, "studio_heard", False) is True and type(raw) is str
                    and 0 < len(raw) <= 1024 and raw.isprintable() and raw.strip()):
                # A one-time Studio notification, separate from progress,
                # permission, task and reply events. No periodic transcript.
                live.emit({"event": "heard", "text": raw})
            kind, task = decode_heard(raw, self.voice.word, armed=self.armed, alternate=self.voice.alternate)
            if kind == "stop":
                raise Halt("voice_stop")
            echo, self.echo = self.echo, ""
            if echo and _echo(raw) == echo:
                self.notice = "echo_ignored"
                return None
            if kind == "wake" and not self.armed:
                self.notice = ""
                ok = await self.say(self.voice.acknowledgment(opts.lang), prepared=self.reply)
                if self.reply is not None and not ok:
                    raise Halt("speech_unavailable")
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
