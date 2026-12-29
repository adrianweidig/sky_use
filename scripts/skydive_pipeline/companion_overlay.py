"""SkyUse Live's non-interactive badge and guide. No capture, text content or input."""
from __future__ import annotations

from contextlib import ExitStack
from functools import lru_cache
import math
import sys
from time import monotonic

from PIL import Image, ImageDraw, ImageFont

from .brand import arrow, gradient


_LABELS = {
    "ready": ("Ready", "Bereit", "Listo", "Prêt", "Pronto", "就绪", "Pronto"),
    "idle": ("Watching", "Beobachtet", "Observando", "Observation", "Observando", "观察中", "In osservazione"),
    "changed": ("View changed", "Ansicht geändert", "Vista cambiada", "Vue modifiée", "Tela alterada", "画面已变化", "Vista cambiata"),
    "listening": ("Say “{word}”", "Sag „{word}“", "Di «{word}»", "Dites « {word} »", "Diga “{word}”", "请说“{word}”", "Di’ «{word}»"),
    "transcribing": ("Transcribing", "Verstehe dich", "Transcribiendo", "Transcription", "Transcrevendo", "正在转写", "Trascrizione"),
    "opening": ("Starting mic", "Mikro startet", "Iniciando micro", "Démarrage micro", "Iniciando micro", "开启麦克风", "Avvio microfono"),
    "warming": ("Loading speech", "Lade Sprache", "Cargando voz", "Chargement voix", "Carregando voz", "加载语音", "Carico la voce"),
    "speech": ("Hearing you", "Ich höre dich", "Te escucho", "Je vous écoute", "Estou ouvindo", "正在聆听", "Ti ascolto"),
    "awake": ("Speak now", "Sprich jetzt", "Habla ahora", "Parlez maintenant", "Fale agora", "请讲话", "Parla ora"),
    "speaking": ("Speaking…", "Spricht …", "Hablando…", "Réponse vocale…", "Falando…", "正在说话…", "Parlo…"),
    "paused": ("Paused", "Pausiert", "En pausa", "En pause", "Em pausa", "已暂停", "In pausa"),
    "working": ("Checking…", "Prüft …", "Comprobando…", "Vérification…", "Verificando…", "检查中…", "Controllo…"),
    "tracking": ("Tracking", "Folgt dem Ziel", "Siguiendo", "Suivi", "Acompanhando", "跟踪中", "Seguo il bersaglio"),
    "searching": ("Looking for label", "Sucht Text", "Buscando texto", "Recherche de texte", "Buscando texto", "查找文字", "Cerco il testo"),
    "ambiguous": ("Several matches", "Mehrere Treffer", "Varias opciones", "Plusieurs résultats", "Vários resultados", "多个匹配项", "Più risultati"),
    "found": ("Here", "Hier", "Aquí", "Ici", "Aqui", "这里", "Qui"),
    "guided": ("Preview only", "Vorschau", "Vista previa", "Aperçu", "Prévia", "仅预览", "Solo anteprima"),
    "applied": ("Input sent", "Eingabe gesendet", "Entrada enviada", "Saisie envoyée", "Entrada enviada", "已发送输入", "Input inviato"),
    "unverified": ("Check the result", "Ergebnis prüfen", "Revisa el resultado", "À vérifier", "Confira o resultado", "请确认结果", "Verifica l’esito"),
    "verified": ("Verified", "Bestätigt", "Verificado", "Vérifié", "Verificado", "已验证", "Verificato"),
    "needs_input": ("Your turn", "Du bist dran", "Tu turno", "À vous", "Sua vez", "请操作", "Tocca a te"),
    "busy": ("Busy", "Beschäftigt", "Ocupado", "Occupé", "Ocupado", "忙碌", "Occupato"),
    "error": ("Check setup", "Einrichtung prüfen", "Revisa los ajustes", "Vérifier les réglages", "Ver configurações", "检查设置", "Verifica le impostazioni"),
    "stopped": ("Stopped", "Angehalten", "Detenido", "Arrêté", "Pausado", "已停止", "Interrotto"),
    "WAIT": ("AI    Wait", "KI    Warten", "IA    Espera", "IA    Patientez", "IA    Aguarde", "AI    等待", "IA    Attendi"),
    "ACT": ("AI    Looks ready", "KI    Wirkt bereit", "IA    Parece listo", "IA    Semble prêt", "IA    Parece pronto", "AI    似乎已就绪", "IA    Sembra pronto"),
    "DONE": ("AI    Check result", "KI    Ergebnis prüfen", "IA    Comprueba", "IA    Vérifier", "IA    Confira", "AI    查看结果", "IA    Verifica l’esito"),
    "REPLAN": ("AI    Review step", "KI    Schritt prüfen", "IA    Revisa el paso", "IA    Revoir l’étape", "IA    Rever etapa", "AI    检查步骤", "IA    Verifica il passo"),
    "SAFETY_BLOCK": ("AI    Hold", "KI    Stopp", "IA    Pausa", "IA    Pause", "IA    Pausa", "AI    暂停", "IA    Stop"),
}
_W, _H = 280, 50
_LOCALES = ("en", "de", "es", "fr", "pt", "zh", "it")
_DRIVE = ("Drive", "Aktiv", "Activo", "Actif", "Ativo", "控制", "Attivo")
_GUIDE = ("Guide", "Hilfe", "Guía", "Guide", "Guia", "引导", "Guida")
_HINT = ("MODEL HINT", "KI-HINWEIS", "SUGERENCIA DE IA", "CONSEIL IA", "DICA DE IA", "模型提示", "SUGGERIMENTO IA")


@lru_cache(maxsize=10)
def _cjk(size):
    for path in ("msyh.ttc", "/System/Library/Fonts/PingFang.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return None


def _language(lang):
    if lang not in _LOCALES or (lang == "zh" and not _cjk(24)):
        return 0
    return _LOCALES.index(lang)


@lru_cache(maxsize=24)
def _face(size):
    for path in ("segoeuisb.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf",
                 "/System/Library/Fonts/Supplemental/Arial Bold.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10
        return ImageFont.load_default()


def _color(status):
    if status in ("needs_input", "ambiguous", "unverified", "error", "SAFETY_BLOCK"):
        return "#ffd089"
    if status in ("found", "verified", "applied"):
        return "#83f5d2"
    return "#ff90cb"


@lru_cache(maxsize=32)
def badge(status, lang, drive, mic, dpi, scope="LIVE", word="SkyUse"):
    """Fixed messages and the user's chosen wake phrase only. Never display microphone input."""
    scale = max(3, math.ceil(dpi / 96 * 1.5))
    img = gradient((_W * scale, _H * scale), "#27314e", "#101526")
    d = ImageDraw.Draw(img)

    def rect(x1, y1, x2, y2, radius, **style):
        d.rounded_rectangle(tuple(round(i * scale) for i in (x1, y1, x2, y2)),
                            round(radius * scale), **style)

    def title(x, y, text, size, color, anchor="lm"):
        font = _cjk if lang == "zh" and _cjk(24) else _face
        if x == 45:
            while size > 9 and d.textlength(text, font=font(round(size * scale))) > 123 * scale:
                size -= .5
            if d.textlength(text, font=font(round(size * scale))) > 123 * scale:
                while text and d.textlength(text + "…", font=font(round(size * scale))) > 123 * scale:
                    text = text[:-1]
                text += "…"
        d.text((x * scale, y * scale), text, fill=color, anchor=anchor,
               font=font(round(size * scale)))

    mask = Image.new("L", img.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), 22 * scale, 248)
    img.putalpha(mask)
    rect(0, 0, _W - .2, _H - .2, 22, outline="#65739a", width=scale)
    tint = _color(status)
    # A small orbital dot and a level glyph explicitly distinguish an open mic.
    rect(11, 12, 37, 38, 13, fill="#233251", outline="#5b6d95", width=scale)
    if mic:
        for i, size in enumerate((2, 5, 8, 4, 2)):
            x = 16 + i * 3.5
            rect(x, 25 - size, x + 2, 25 + size, 1, fill="#ff8abb")
    else:
        img.alpha_composite(arrow(38 * scale, small=True), (-2 * scale, -2 * scale))
    index = _language(lang)
    title(45, 16, "SKYUSE    " + scope + ("    MIC" if mic else ""), 9, "#a9badc")
    title(45, 33, _LABELS.get(status, _LABELS["idle"])[index].format(word=word), 11.6, "#f5f8ff")
    rect(174, 13, 228, 37, 12, fill="#121d35")
    title(201, 25, (_DRIVE if drive else _GUIDE)[index],
          10, tint, "mm")
    rect(235, 13, 267, 37, 7, fill="#2b3854", outline="#687a99", width=scale)
    title(251, 25, "Esc", 10, "#e1e9ff", "mm")
    return img.resize((round(_W * dpi / 96), round(_H * dpi / 96)), Image.Resampling.LANCZOS)


@lru_cache(maxsize=36)
def pointer(phase, dpi):
    """A pulsing target ring and the regular SkyUse mark. Hotspot at the centre."""
    edge = round(80 * dpi / 96)
    k = max(3, math.ceil(edge / 40))
    img = Image.new("RGBA", (80 * k, 80 * k))
    d = ImageDraw.Draw(img)
    r = 9 + phase * .7
    for size, color, width in ((r, (103, 205, 255, 240 - phase * 14), 1.5),
                               (6, "#101527", 4), (6, "#f8faff", 2)):
        d.ellipse(tuple(round(i * k) for i in (40 - size, 40 - size, 40 + size, 40 + size)),
                  outline=color, width=round(width * k))
    img.alpha_composite(arrow(64 * k), (12 * k, 12 * k))
    return img.resize((edge, edge), Image.Resampling.LANCZOS)


def caption(text, lang, dpi):
    """Render a short model reply as plain text. Deliberately never cached."""
    z = max(3, math.ceil(dpi / 96 * 1.5))
    img = gradient((360 * z, 102 * z), "#243355", "#111b33")
    d = ImageDraw.Draw(img)
    index = _language(lang)
    face = _cjk if index == 5 else _face
    d.text((16 * z, 15 * z), _HINT[index], anchor="lm", font=face(9 * z), fill="#ffafda")
    font = (_cjk(12 * z) if any("\u3400" <= ch <= "\u9fff" for ch in text) else None) or face(12 * z)
    rows = 0
    for row in range(4):
        if not text:
            break
        # Bound width even for a long unbroken word or a CJK response.
        n = min(len(text), 60)
        while n > 1 and d.textlength(text[:n], font=font) > 324 * z:
            n -= 1
        if n < len(text):
            n = max(0, text.rfind(" ", 0, n + 1)) or n
        line, text = text[:n], text[n:].lstrip()
        if row == 3 and text:
            line = line[:-1] + "…"
        d.text((16 * z, (34 + row * 17) * z), line, font=font, anchor="lm", fill="#f3f6ff")
        rows += 1
    height = 34 + rows * 17
    img = img.crop((0, 0, 360 * z, height * z))
    mask = Image.new("L", img.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), 16 * z, 249)
    img.putalpha(mask)
    return img.resize((round(360 * dpi / 96), round(height * dpi / 96)), Image.Resampling.LANCZOS)


def outline(shape, dpi):
    from .annotations import Layer
    if isinstance(shape,Layer):
        return shape.raster(2 if sys.platform=="darwin" else 1)
    kind, (x1, y1), (x2, y2) = shape
    ratio = 2 if sys.platform == "darwin" else 1
    left, top = min(x1, x2), min(y1, y2)
    w, h = ratio * (abs(x2 - x1) + 1), ratio * (abs(y2 - y1) + 1)
    img = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(img)
    for color, stroke in (("#122342", 5), ("#64e2ff", 3)):
        thickness = max(1, round(dpi * stroke / 96))
        if kind == "arrow":
            d.line([(ratio * (x1 - left), ratio * (y1 - top)), (ratio * (x2 - left), ratio * (y2 - top))],
                   fill=color, width=thickness)
        elif kind == "circle":
            d.ellipse((0, 0, w - 1, h - 1), outline=color, width=thickness)
        else:
            d.rounded_rectangle((0, 0, w - 1, h - 1), radius=round(dpi * 5 / 96),
                                outline=color, width=thickness)
    return left, top, img


class _Windows:
    def __init__(self, target):
        import indicator as ui
        self.ui = ui
        ui.U.SetThreadDpiAwarenessContext(ui.P(-4))
        self.win = ui.Layer()
        try:
            if isinstance(target, tuple):
                # All our own layers must stay outside the observed screen. An
                # animated guide appearing in its own feed would invalidate it.
                affinity = ui.api(ui.U, "SetWindowDisplayAffinity", ui.I, ui.P, ui.W.DWORD)
                ui.checked(affinity(self.win.hwnd, 0x11))  # WDA_EXCLUDEFROMCAPTURE
                self.dpi = ui.geometry(None, self.win.hwnd, point=target[:2])[-1]
            else:
                self.dpi = ui.geometry(target, self.win.hwnd)[-1]
        except BaseException:
            self.close()
            raise

    def draw(self, x, y, image):
        self.win.paint(x, y, image)

    def hide(self):
        self.ui.show(self.win.hwnd, 0)

    def pump(self):
        ui = self.ui
        msg = ui.W.MSG()
        while ui.peek(ui.C.byref(msg), self.win.hwnd, 0, 0, 1):
            ui.dispatch(ui.C.byref(msg))

    def close(self):
        self.win.close()


def _layer(target):
    if sys.platform == "win32":
        return _Windows(target)
    from .cursor_surface import MacLayer, XLayer
    return MacLayer() if sys.platform == "darwin" else XLayer()


def _draw(layer, left, top, image):
    if sys.platform == "darwin":
        # MacLayer normally takes a 68pt cursor. Our panels vary in size, and
        # the guide position, unlike a cursor hotspot, is already in points.
        w, h = image.width // 2, image.height // 2
        layer.win.setContentSize_(layer.ns.NSMakeSize(w, h))
        layer.view.setFrame_(layer.ns.NSMakeRect(0, 0, w, h))
        left, top = left - w // 2, top - h // 2
    layer.draw(left, top, image)


class Overlay:
    """Run on the CLI main thread (required by AppKit). Never takes focus."""

    def __init__(self, opts):
        self.opts = opts
        screen = getattr(opts, "screen", None)
        self.scope = ("DESKTOP" if screen.startswith("desktop-") else "MONITOR") if screen else "LIVE"
        self.indicator_bounds = tuple(opts.indicator_bounds) if screen else None
        self._open(None if screen else opts.window)

    def _open(self, window):
        self.last = self.pin = None
        self.ink = self.card = self.outline = self.message = None
        with ExitStack() as stack:
            target = self.indicator_bounds if self.indicator_bounds is not None else int(window.partition(".")[0])
            self.status = _layer(target)
            stack.callback(self.status.close)
            self.mark = _layer(target)
            stack.callback(self.mark.close)
            self.cleanup = stack.pop_all()
        self.window, self.target = window, target

    def visible(self):
        """A screen reader may pull another frame only while this badge remains visible."""
        if self.last is None or self.indicator_bounds is None:
            return False
        handle, ui = self.status.win.hwnd, self.status.ui
        return bool(handle and ui.visible(handle) and not ui.minimized(handle))

    def hide(self):
        if self.pin is not None:
            self.mark.hide()
        if self.last is not None:
            self.status.hide()
        if self.outline:
            self.ink.hide()
        if self.message:
            self.card.hide()
        self.outline = self.message = None
        self.last = self.pin = None

    def close(self):
        self.window = self.message = self.outline = self.last = self.pin = None
        self.cleanup.close()

    def update(self, bounds, status, mic, point=None, shape=None, text=None):
        """All guide points are relative to the selected source."""
        if sys.platform == "darwin":
            from objc import autorelease_pool
            with autorelease_pool():
                return self._paint(bounds, status, mic, point, shape, text)
        self._paint(bounds, status, mic, point, shape, text)

    def _paint(self, bounds, status, mic, point, shape, text):
        # A verified app switch changes the full window identity, even if a
        # handle is reused. Each new layer measures DPI on the new target.
        if self.indicator_bounds is None and self.window != self.opts.window:
            self.close()
            self._open(self.opts.window)
        self.status.pump()
        self.mark.pump()
        dpi = self.status.dpi
        z = 1 if sys.platform == "darwin" else dpi / 96
        left, top = bounds[:2]
        # A virtual desktop can have empty corners. Keep the badge and its
        # caption on one real monitor, retaining source coordinates for marks.
        bx, by, width, height = self.indicator_bounds or bounds
        dx, dy = round((_W + 12) * z), round((_H + 12) * z)
        x, y = max(0, width - dx), max(0, height - dy)
        if (point and x - (120 if text else 40) * z <= point[0] + left - bx < width
                and y - (150 if text else 40) * z <= point[1] + top - by < height):
            x, y = min(round(12 * z), x), min(round(56 * z), y)
        key = (bx + x, by + y, status, mic, dpi)
        if self.last != key:
            _draw(self.status, bx + x, by + y, badge(status, self.opts.lang, self.opts.apply, mic, dpi, self.scope,
                                                    getattr(self.opts, "wake_word", "SkyUse")))
            self.last = key
        if self.outline != shape:
            if shape:
                if self.ink is None:
                    self.ink = _layer(self.target)
                    self.cleanup.callback(self.ink.close)
                sx, sy, image = outline(shape, dpi)
                _draw(self.ink, left + sx, top + sy, image)
            else:
                self.ink.hide()
            self.outline = shape
        card = (bx + x, by + y, text) if text else None
        if card != self.message:
            if card:
                if self.card is None:
                    self.card = _layer(self.target)
                    self.cleanup.callback(self.card.close)
                img = caption(text, self.opts.lang, dpi)
                cx = max(0, x - round(80 * z))
                offset = (img.height // 2 if sys.platform == "darwin" else img.height) + round(8 * z)
                cy = y - offset if y >= offset else y + round(58 * z)
                _draw(self.card, bx + cx, by + cy, img)
            else:
                self.card.hide()
            self.message = card
        if self.ink:
            self.ink.pump()
        if self.card:
            self.card.pump()
        if point is None:
            if self.pin is not None:
                self.mark.hide()
                self.pin = None
        else:
            phase = int(monotonic() * 10) % 12
            if self.pin != (point, phase):
                _draw(self.mark, round(left + point[0] - 40 * z), round(top + point[1] - 40 * z),
                      pointer(phase, dpi))
                self.pin = point, phase
