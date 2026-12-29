"""Short voice turns. Only the completed, wake-gated command reaches Live."""
from __future__ import annotations

import asyncio
import unicodedata

from .live_voice import Voice, decode_heard
from .wake_decision import check_phrase, check_recording, transcribe as transcribe_wake
from .spoken_languages import EXTRA_REPLIES

# Fixed status messages. Explicit local image questions have a separate, filtered answer path.
_MESSAGES = {
    "draft": {
        "de": "Nur Entwurf. Ich habe nichts ausgeführt.", "en": "Kept as a draft. No action was taken.",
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
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _echo_matches(expected, text):
    from .voice_matching import one_edit
    heard = _echo(text)
    return heard == expected or (5 <= len(expected) <= 20 and one_edit(heard, expected))


def _attention(volume):
    """Short, volume-limited local cue if synthesis failed before playback."""
    import math
    import struct
    from .speech_cache import Reply
    rate, length = 44100, 5292
    samples = (round(65 * volume * min(1., i / 240, (length - 1 - i) / 240)
                     * math.sin(2 * math.pi * 740 * i / rate)) for i in range(length))
    return Reply(struct.pack(f"<{length}h", *samples), rate)


def opts_local(opts):
    from .studio_commands import BUNDLED_STT
    return getattr(opts, "stt", None) in BUNDLED_STT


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
        self.worker = None
        self.app_name = None
        self._worker_attempted = False
        self.inline = None
        self._fallback = self._on_demand = False

    @property
    def studio(self):
        return getattr(self.live.opts, "studio_heard", False) is True

    def _mark(self, code):
        if self.studio:
            self.live.emit({"event": "voice_diagnostic", "code": code})

    def event(self):
        if not self.live.opts.mic:
            return {}
        return {"mic_stage": self.stage, "awaiting_command": self.armed, "voice_notice": self.notice}

    def progress(self, stage):
        if stage == "wake_missed":
            # A completed phrase, never an intermediate syllable or silence.
            if self.studio:
                self._mark(stage)
                if self.notice != stage:
                    self.notice = stage
                    self.live.announce()
            return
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
            from .live_feedback import messages
            lang = self.voice.lang(self.live.opts.lang)
            detail = messages(lambda de, en: de if lang == "de" else en).get(reason) if lang in ("de", "en") else None
            if lang == "de" and self.app_name and reason == "window_focused":
                detail = f"{self.app_name} ist geöffnet und im Vordergrund."
            self.queued = detail or response(key, lang)
            self.app_name = None

    def queue_answer(self, text):
        # Only the response to an explicit local image question. Never parse it.
        if self.live.opts.mic and self.voice.mode == "replies":
            self.queued = text

    async def say(self, text, *, prepared=None):
        if self.voice.mode == "off":
            return True
        if prepared is None and len(text) > 160:
            import re
            import textwrap
            parts = []
            for sentence in re.split(r"(?<=[.!?。！？])\s+", text):
                if parts and len(parts[-1]) + len(sentence) < 160:
                    parts[-1] += " " + sentence
                else:
                    parts.extend(textwrap.wrap(sentence, width=160, break_on_hyphens=False))
            for part in parts:
                self.live.check()
                if not await self.say(part):
                    return False
            self.echo = _echo(text)
            return True
        from .local_speech_output import play_reply, speak
        self.progress("speaking")
        self.live.check()
        try:
            from .neural_catalog import alias
            if prepared is not None:
                ok = await play_reply(prepared)
            elif self.worker and alias(self.voice.name):
                reply = await self.worker.render(text, self.voice, self.live.opts.lang)
                self.live.check()
                ok = reply is not None and await play_reply(reply)
            else:
                ok = await speak(text, self.voice, self.live.opts.lang)
            if ok:
                self.echo = _echo(text)
            else:
                self.notice = "speech_unavailable"
        except Exception:
            ok = False
            self.notice = "speech_unavailable"
        self._mark("output_ok" if ok else "output_failed")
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
        self._mark("cue_prepare")
        try:
            prepare = self.worker.render if self.worker and synthetic else prepare_reply
            reply = await prepare(self.voice.acknowledgment(lang), self.voice, lang)
        except Exception:
            if not (synthetic and self.studio):
                raise
            reply = None
        self.live.check()
        if synthetic and reply is None:
            self._mark("synthesis_failed")
            if not self.studio:
                raise Halt("speech_unavailable")
            reply = _attention(self.voice.volume)
            self._fallback = True
        self.reply = reply
        self._mark("cue_ready" if reply is not None else "cue_uncached")
        if synthetic and self.stage == "warming":
            self.progress("opening")

    def _wake_options(self):
        if self.studio and getattr(self.live, "listening_only", False) is True:
            return dict(button=self.live.inbox.take_wake)
        return {}

    async def _wake(self):
        """Use local phrase verification only for explicitly enabled profiles."""
        from skyuse_pilot import Halt
        from . import wake_audio
        from .neural_catalog import alias
        self.progress("opening")
        early = None
        self.inline = None
        self.hybrid = bool(self.studio and opts_local(self.live.opts) and wake_audio.hybrid_enabled(self.voice.word))
        if self.detector is None:
            try:
                detector = wake_audio.load(self.voice.word, optional=self.hybrid)
            except (OSError, ValueError, ImportError):
                raise Halt("wake_profile_unavailable") from None
            if not self.hybrid and self.studio and self.voice.mode != "off" and alias(self.voice.name):
                # The enrolled detector can start while the local cue warms.
                # It closes its single input stream on a hit. No command
                # recognition or foreground access until the cue succeeds.
                early = asyncio.create_task(wake_audio.wait(detector, self.progress, **self._wake_options()))
        try:
            if self.detector is None:
                await self._prepare_cue(personal=True)
                self.detector = detector
            await self._match(early)
        finally:
            if early is not None:
                early.cancel()
                await asyncio.gather(early, return_exceptions=True)

    async def _verify(self, pcm, *, acoustic=False):
        self.live.check()
        self.progress("speech")
        spec = self.live.opts.stt
        try:
            if self.worker:
                if not self.warmed:
                    await self.worker.preload(spec)
                    self.warmed = True
                text = await self.worker.transcribe(spec, pcm, 16000, self.voice.hear)
            else:
                text = await transcribe_wake(spec, pcm, self.voice.hear, self._mark)
        except Exception:
            self._mark("wake_decode_failed")
            if self.worker and self.worker.process is None:
                self._drop_worker()
            text = ""
        self.live.check()
        # The hybrid path decodes before the normal command loop. A stop
        # must take precedence here too, without waiting for any model.
        if decode_heard(text, self.voice.word, alternate=self.voice.alternate)[0] == "stop":
            from skyuse_pilot import Halt
            self.inline = None
            raise Halt("voice_stop")
        matched, self.inline = await check_recording(text, pcm, self.voice, self._mark, primary=spec, acoustic=acoustic)
        self.live.check()
        if matched:
            self._mark("wake_inline" if self.inline else "wake_local")
        if not matched:
            self.progress("listening")
        return matched

    async def _match(self, early):
        from skyuse_pilot import Halt
        from . import standby_output, wake_audio
        from .local_speech_output import listen_with_reply, ready_reply
        live, opts = self.live, self.live.opts
        answer = self.voice.acknowledgment(opts.lang)

        async def detect():
            if early is not None:
                return await early
            if self.hybrid:
                return await wake_audio.wait(self.detector, self.progress, verify=self._verify, mark=self._mark,
                                             **self._wake_options())
            return await wake_audio.wait(self.detector, self.progress, **self._wake_options())

        live.check()
        try:
            async with ready_reply(None if self._on_demand else self.reply) as pending:
                if self._on_demand:
                    pending = self.reply
                live.check()
                try:
                    matched = await listen_with_reply(pending, detect)
                except Halt:
                    raise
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
                if self.inline:
                    return
                if not await self.say(answer, prepared=pending):
                    # Never collect the next utterance if an expected cue failed.
                    raise Halt("speech_unavailable")
                if self._fallback:
                    self.notice = "output_fallback"
        except standby_output.Unavailable:
            self._mark("standby_failed")
            raise Halt("speech_unavailable") from None
        live.check()
        if not self.warmed:
            # Load the command recognizer in parallel with the command itself.
            if self.worker:
                try:
                    await self.worker.preload(opts.stt)
                except Exception:
                    self._drop_worker()
                live.check()
            if self.worker is None:
                from freefall.audio import local_speech
                local_speech.preload(opts.stt)
            self._mark("model_preload")
            self.warmed = True
        self.armed = True
        self.progress("awake")

    def _drop_worker(self):
        self._mark("speech_worker_lost")
        self.worker.close()
        self.worker = self.session.worker = None
        self.warmed = False

    def clear(self, *, end=True):
        self.stage, self.armed, self.queued, self.deadline = "", False, None, None
        self.echo = self.notice = ""
        if end:
            if self.worker:
                self.worker.close()
                self.worker = self.session.worker = None
                self.warmed = False
            self.detector = self.reply = None
            self._on_demand = self._fallback = False

    async def hear(self):
        from .audio_health import reporting
        with reporting(self._mark if self.studio else None):
            return await self._hear()

    async def _hear(self):
        from skyuse_pilot import Halt
        try:
            if getattr(self.live.opts, "personal_wake", False) is True:
                from .microphone import quick_capture
                with quick_capture():
                    return await self._turn()
            return await self._turn()
        except Halt as exc:
            if str(exc) != "speech_unavailable" or not self.studio:
                raise
            # A failed cue never authorizes the next utterance. Keep Studio
            # available for a NEW activation and avoid the failed standby.
            self.live.check()
            self.live.voice_draft = None
            self.armed, self.stage, self.queued = False, "", None
            self._on_demand, self.notice = True, "speech_unavailable"
            self._mark("rearm_required")
            self.live.announce()
            await asyncio.sleep(.25)
            self.live.check()
            return None

    async def _turn(self):
        from skyuse_dictate import DictationError, MicrophoneSession, microphone_status, transcribe
        from skyuse_pilot import Halt
        opts, live = self.live.opts, self.live
        if self.session is None:
            self.session = MicrophoneSession()
            # Only after the input lease. The question reader can overlap
            # speculative decodes and keeps its existing cancellation path.
            if (getattr(opts, "isolated_audio", False) and self.studio and opts.personal_wake
                    and not self._worker_attempted
                    and not (opts.stt == "parakeet:v3" and getattr(live, "reader", False))):
                self._worker_attempted = True
                from .speech_compute import Worker
                try:
                    self.worker = self.session.worker = Worker()
                except (OSError, ValueError, RuntimeError):
                    self._mark("speech_worker_unavailable")
                else:
                    self._mark("speech_worker_started")
        elif self.worker and self.worker.process is None:
            self._drop_worker()
        if self.queued:
            message, self.queued = self.queued, None
            await self.say(message)
        live.voice_draft = None
        # A separate wake phrase buys exactly one attempt. A later turn starts disarmed.
        self.armed = False
        if getattr(opts, "personal_wake", False) is True:
            await self._wake()
            if self.inline:
                live.check()
                task, self.inline = self.inline, None
                self._mark("command_detected")
                return task
        else:
            # Normal listening can prepare the greeting while the recognizer loads.
            await self._prepare_cue()
        for _ in range(1 if self.armed else 2):
            try:
                live.check()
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
                            live.check()
                            live.voice_draft = draft.final(raw)
                        elif self.armed and getattr(live, "reader", False) is True:
                            # Only a follow-up after the wake cue in a dedicated,
                            # input-free question session. Never preempt a stop.
                            raw = await transcribe(opts.stt, reader_question=True)
                        else:
                            raw = await transcribe(opts.stt)
            except TimeoutError:
                self._mark("expired_before_speech")
                self.notice = "command_expired"
                return None
            except DictationError as e:
                reason = str(e)
                if reason == "dictation_failed" and self.worker and self.worker.process is None:
                    # The utterance is lost. Never retry a stale command or
                    # authorize a fresh one without another acoustic match.
                    self._drop_worker()
                    self._mark("dictation_failed")
                    self._mark("rearm_required")
                    self.armed, self.notice = False, "no_speech"
                    self.live.announce()
                    return None
                if reason in ("dictation_timeout", "dictation_empty", "dictation_failed", "dictation_model"):
                    self._mark(reason)
                if reason == "dictation_cancelled":
                    raise Halt("voice_stop") from None
                if reason not in ("dictation_empty", "dictation_timeout"):
                    raise Halt(reason if reason in ("dictation_microphone", "dictation_model") else "dictation_failed") from None
                self.notice = "command_expired" if self.armed else "no_speech"
                return None
            finally:
                self.deadline = None
            # A native stop can arrive while a recognizer is unwinding,
            # before task cancellation reaches this coroutine.
            live.check()
            if (getattr(opts, "studio_heard", False) is True and type(raw) is str
                    and 0 < len(raw) <= 1024 and raw.isprintable() and raw.strip()):
                # A one-time Studio notification, separate from progress,
                # permission, task and reply events. No periodic transcript.
                live.emit({"event": "heard", "text": raw})
            kind, task = decode_heard(raw, self.voice.word, armed=self.armed, alternate=self.voice.alternate)
            if kind == "stop":
                raise Halt("voice_stop")
            echo, self.echo = self.echo, ""
            if echo and _echo_matches(echo, raw):
                self.notice = "echo_ignored"
                return None
            if kind == "ignore" and not self.armed and self.studio and opts_local(opts):
                from .wake_audio import hybrid_enabled
                if hybrid_enabled(self.voice.word):
                    matched, inline = await check_phrase(raw, self.voice, self._mark)
                    live.check()
                    if matched and inline is None:
                        kind = "wake"
            if kind == "wake" and not self.armed:
                self.notice = ""
                ok = await self.say(self.voice.acknowledgment(opts.lang), prepared=self.reply)
                if not ok and (self.studio or self.reply is not None):
                    raise Halt("speech_unavailable")
                if self._fallback:
                    self.notice = "output_fallback"
                self.armed = True
                self.progress("awake")
                continue
            if kind != "task":
                self.notice = "command_expired" if self.armed else "wake_missing"
                return None
            if self.notice != "speech_unavailable":
                self.notice = ""
            # Treat a repeated acknowledgement as echo, even after a device delay.
            if self.armed and echo and _echo_matches(echo, task):
                self.notice = "echo_ignored"
                return None
            self._mark("command_detected")
            return task
        return None
