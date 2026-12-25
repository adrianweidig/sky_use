"""Pure command and disclosure policy for SkyUse Studio. No desktop imports."""
from __future__ import annotations

from .studio_i18n import tr

from dataclasses import dataclass
import os
import re
import sys
from pathlib import Path


PILOT, FREEFALL, NATIVE = "pilot", "freefall", "native"
TEXT, MIC, WAV = "text", "mic", "wav"
DRY, LIVE, GUIDE, BACKGROUND = "dry-run", "live", "guide", "background"
BUNDLED_STT = ("parakeet:v3", "canary:180m-flash", "whisper:small", "whisper:turbo")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:+@-]{0,255}")
ITEM = re.compile(r"[a-fA-F0-9]{16}")
COMPANION = Path(__file__).resolve().parents[1] / "skyuse_companion.py"


def supports_pilot(platform, env=None):
    env = os.environ if env is None else env
    return platform in ("win32", "darwin") or (
        platform == "linux" and not env.get("WAYLAND_DISPLAY")
        and env.get("XDG_SESSION_TYPE", "").lower() != "wayland"
    )


def command(args):
    # Use python.exe for an interactive console even when Studio started via pythonw.
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    return [str(python), "-I", "-B", "-X", "utf8", str(COMPANION), *args]


def clean(value, label, *, allow_empty=False):
    if (not isinstance(value, str) or "\0" in value or value.strip().startswith("-")
            or (not allow_empty and not value.strip())):
        raise ValueError(tr("{} fehlt oder ist ungültig.", "{} is missing or invalid.").format(label))
    return value.strip()


def model(value, label):
    value = clean(value, label)
    if not MODEL.fullmatch(value) or "://" in value or re.search(r"(?i)(^|:)(sk-|ghp[_-]|bearer:)",value):
        raise ValueError(tr("{} benötigt eine Modellkennung ohne URL oder Schlüssel.", "{} requires a model ID without a URL or key.").format(label))
    return value


def validate_region(region, size):
    if (len(region) != 4 or any(type(n) is not int for n in region)
            or len(size) != 2 or any(type(n) is not int or n < 8 for n in size)):
        raise ValueError(tr("Breite und Höhe müssen in ganzen Pixeln angegeben werden."))
    x, y, w, h = region
    if min(x, y) < 0 or min(w, h) < 8 or x + w > size[0] or y + h > size[1]:
        raise ValueError(tr("Der Ausschnitt muss mindestens 8 × 8 Pixel groß sein und im Fenster liegen."))
    if w * h > 4_000_000 or (w, h) == tuple(size):
        raise ValueError(tr("Wähle einen Teil des Fensters mit höchstens vier Millionen Pixeln."))
    return tuple(region)


def center_region(size):
    w, h = size
    a, b = min(max(8, w * 2 // 3), 2400), min(max(8, h * 2 // 3), 1600)
    return validate_region(((w - a) // 2, (h - b) // 2, a, b), size)


def item_id(row):
    value = row.get("id")
    if not isinstance(value, str) or not ITEM.fullmatch(value):
        raise ValueError(tr("Wähle eine App aus dem lokalen Verzeichnis."))
    return value


def open_action(row):
    if row.get("launchable") is not True:
        raise ValueError(tr("Wähle eine startbare App aus dem lokalen Verzeichnis."))
    return ["learn", "open", item_id(row), "--apply"]


def application_search(text):
    """A plain spoken or typed opening request can prefill search, never issue a launch."""
    if not isinstance(text,str) or not text.isprintable():
        return None
    phrase = re.fullmatch(r"(?i)(?:(?:bitte|please) +)?(?:(?:öffne|oeffne|starte|open|start|launch|abrir|abre|abra|ouvre|lance|apri|avvia) +|打开 *)"
                          r"(?:(?:bitte|please) +)?(.{1,100})", text.strip())
    if not phrase:
        return None
    name = phrase[1].removesuffix(".").removesuffix("。").strip(" \"“”„«»「」")
    if (not 1 <= len(name) <= 96 or not any(c.isalnum() for c in name)
            or re.search(r'(?i)[/\\:;|<>&=@,?*]|\b(?:und|and|dann|then|puis|et|luego|después|depois|poi|e (?:apri|avvia|scrivi|clicca))\b|然后|并且', name)
            or name.startswith((".", "-"))):
        return None
    return name


def remember_action(row, nickname):
    nickname = clean(nickname,tr("Spitzname"))
    if len(nickname)>64 or not nickname.isprintable() or any(c in nickname for c in ":;&|<>/\\"):
        raise ValueError(tr("Wähle einen kurzen Spitznamen ohne Pfad oder Befehle."))
    return ["learn", "remember", item_id(row), nickname]


@dataclass(frozen=True)
class Plan:
    args: tuple[str, ...]
    disclosure: str
    interactive: bool = False


def dictation(source, file, stt):
    """Preparing an editable draft never changes the selected control surface."""
    if stt not in BUNDLED_STT:
        raise ValueError(tr("Für Diktate unter „Verbindung“ ein lokales Sprachmodell wie parakeet:v3 wählen."))
    if source == MIC:
        args = ("--voice",)
        consent = tr("SkyUse hört bis zur ersten Sprechpause zu, höchstens 20 Sekunden.")
    elif source == WAV:
        path = Path(file)
        if path.suffix.casefold() != ".wav" or not path.is_file():
            raise ValueError(tr("Bitte eine vorhandene WAV-Datei auswählen."))
        args = ("--voice-file",str(path.absolute()))
        consent = tr("SkyUse liest die ausgewählte WAV-Datei. Das Mikrofon bleibt aus.")
    else:
        raise ValueError(tr("Wähle Mikrofon oder WAV aus."))
    return Plan(("dictate", *args, "--stt", stt), consent + tr("\n\n"
                "Die Erkennung läuft lokal. Der Text wird an den Entwurf angehängt. "
                "Es werden keine Bildschirmbilder erfasst oder Befehle ausgeführt."))


@dataclass(frozen=True)
class Task:
    engine: str = PILOT
    mode: str = DRY
    source: str = TEXT
    text: str = ""
    audio: str = ""
    provider: str = ""
    decider: str = "local"
    stt: str = "parakeet:v3"
    window: str = ""
    app: str = ""
    size: tuple[int, int] = ()
    region: tuple[int, int, int, int] = ()
    activate: bool = False
    success_label: str = ""
    private: str = ""
    allow_hosted: bool = False
    pipewire: bool = False
    whole_window: bool = False

    def plan(self, *, enabled, platform=sys.platform):
        if type(self.whole_window) is not bool or self.whole_window and self.engine != PILOT:
            raise ValueError(tr("Wähle ein Fenster aus."))
        if not enabled and (self.engine != PILOT or self.provider.strip()):
            raise ValueError(tr("Richte zuerst den Assistenten unter „Verbindung“ ein."))
        if self.engine not in (PILOT, FREEFALL, NATIVE) or self.source not in (TEXT, MIC, WAV):
            raise ValueError(tr("Bitte eine gültige Eingabe und Steuerung wählen."))
        if self.engine != FREEFALL and self.source != TEXT:
            raise ValueError(tr("Erstelle zuerst einen lokalen Textentwurf und prüfe ihn vor dem Start."))
        if self.mode not in ((DRY, GUIDE, BACKGROUND) if self.engine == NATIVE else (DRY, LIVE)):
            raise ValueError(tr("Dieser Modus ist für die gewählte Steuerung nicht verfügbar."))
        decider = model(self.decider, tr("Entscheidung"))
        provider = model(self.provider, tr("Planung")) if self.provider.strip() else ""
        voice = self.source != TEXT
        stt = model(self.stt, tr("Spracherkennung")) if voice else "off"
        interactive = False
        notes = []
        if not voice:
            text = clean(self.text, tr("Auftrag"))
        if self.engine == PILOT:
            if not supports_pilot(platform):
                raise ValueError(tr("Für Fensterausschnitte ist Windows, macOS oder X11 erforderlich."))
            if not re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}", self.window):
                raise ValueError(tr("Bitte zuerst ein Fenster und einen Ausschnitt auswählen."))
            if len(text)>1024:
                raise ValueError(tr("Für einen Fensterausschnitt sind höchstens 1024 Zeichen möglich."))
            if self.whole_window:
                from . import live_scope
                try:
                    region = live_scope.region(self.region or (0, 0, *self.size), self.size, whole=True)
                except (TypeError, ValueError):
                    raise ValueError(tr("Die Auswahl wurde geändert. Wähle das gewünschte Fenster erneut.")) from None
            else:
                region = validate_region(self.region, self.size)
            x, y, w, h = region
            if not provider:
                from .local_commands import parse
                try:
                    direct = parse(text, region)
                except ValueError as exc:
                    if str(exc) == "missing_local_condition":
                        raise ValueError(tr("Nutze zwischen Eingaben ein Zwischenziel wie Warte auf „Titel“.")) from None
                    raise ValueError(tr("Direktbefehle brauchen vollständige Zeilen und Anführungszeichen.")) from None
                if not enabled and not direct:
                    raise ValueError(tr("Nutze einen Direktbefehl wie Drücke „Tab“ oder richte Freefall ein."))
                if direct:
                    decider = "local"
                    notes.append(tr("Lokale Befehle mit festen Zielbeschriftungen. Es wird kein Modelldienst kontaktiert."))
            args = ["pilot", "--window", self.window]
            if self.whole_window:
                args.extend(["--whole-window", "--share-window"])
                notes.append(f"{self.app or self.window} · " + tr("Ganzes Fenster", "Entire window") + f" · {w} × {h}")
            else:
                args.extend(["--region", *map(str, region)])
                notes.append(tr("Nur {0} · Ausschnitt {1} × {2} ab ({3}, {4}).", "Only {0} · region {1} × {2} at ({3}, {4}).").format(self.app,w,h,x,y))
            args.extend(["--text", text])
            label = clean(self.success_label, tr("Erfolgszeile"), allow_empty=True)
            if label:
                if len(label)>120 or not label.isprintable():
                    raise ValueError(tr("Gib eine sichtbare Erfolgszeile mit höchstens 120 Zeichen ein."))
                args.extend(["--success-label", label])
                notes.append(tr("Erfolgszeile") + "  ·  " + label if self.whole_window else
                             tr("Exakte Erfolgszeile im Ausschnitt  ·  {}", "Exact success line in the region  ·  {}").format(label))
            if self.mode == LIVE:
                args.append("--live")
            if self.activate:
                args.append("--activate")
                notes.append(tr("SkyUse darf dieses Fenster in den Vordergrund holen."))
            if provider:
                args.extend(["--provider", provider])
            if self.allow_hosted and (provider or decider not in ("local", "skyuse")):
                args.append("--allow-hosted")
                if self.whole_window:
                    notes.append(tr("Externe Dienste dürfen das ganze Fenster erhalten.",
                                    "External services may receive the entire window."))
                else:
                    notes.append(tr("Auch externe Dienste sind für diesen Ausschnitt freigegeben."))
        elif self.engine == FREEFALL:
            if platform not in ("win32", "darwin"):
                raise ValueError(tr("Nutze unter Linux den nativen Client oder den Fensterausschnitt unter X11."))
            if not provider:
                raise ValueError(tr("Wähle unter „Verbindung“ einen Planer für Freefall aus."))
            args = ["freefall", "run", "--provider", provider, "--stt", stt]
            if self.source == WAV:
                path = Path(self.audio)
                if not path.is_file() or path.suffix.casefold() != ".wav":
                    raise ValueError(tr("Wähle eine vorhandene WAV-Datei aus."))
                args.extend(["--voice-file", str(path.resolve())])
            elif self.source == MIC:
                args.append("--voice")
            else:
                args.extend(["--text", text])
            args.append("--live" if self.mode == LIVE else "--dry-run")
            interactive = self.mode == LIVE
            notes.append(tr("Freefall erfasst den gesamten ausgewählten Bildschirm, auch im Trockenlauf."))
            notes.append(tr("Auftrag und Modellantworten können im lokalen Freefall-Protokoll stehen."))
        else:
            if platform not in ("win32", "linux"):
                raise ValueError(tr("Auf dem Mac steht die Menüleisten-App zur Verfügung."))
            if not provider:
                raise ValueError(tr("Wähle unter „Verbindung“ zuerst den Planer aus."))
            private = clean(self.private, tr("App-Name"), allow_empty=self.mode != BACKGROUND)
            if "\n" in private or "\r" in private:
                raise ValueError(tr("Bitte einen einzelnen App-Namen angeben."))
            args = ["native", "--text", text, "--mode", self.mode, "--provider", provider]
            if self.pipewire and platform == "linux":
                args.append("--pipewire")
            if private:
                args.extend(["--private", private])
                notes.append(tr("Der native Client erhält Zugriff auf die Fenster von {}.", "The native client can access the windows of {}.").format(private))
            else:
                notes.append(tr("Der native Client erfasst den gesamten Bildschirm."))
            notes.append(tr("Beim ersten Start kann Cargo die benötigten Pakete herunterladen und den Client bauen."))
            interactive = True
        args.extend(["--decider", decider])
        if provider == "fake:demo":
            if self.mode != DRY or voice or self.engine != FREEFALL:
                raise ValueError(tr("Die lokale Demo ist nur für Freefall-Text im Trockenlauf verfügbar."))
            notes.append(tr("Demo spielt ein festes Beispiel ab und wertet deinen Auftrag nicht aus."))
        if voice:
            if stt in ("fake", "off"):
                raise ValueError(tr("Wähle eine Spracherkennung unter „Verbindung“ aus."))
            notes.append(tr("Das Mikrofon wird aktiviert.") if self.source == MIC else tr("Die WAV-Datei wird verarbeitet."))
            notes.append(tr("Spracherkennung  ·  {}", "Speech recognition  ·  {}").format(stt))
        notes.append(tr("Planung  ·  {0}\nEntscheidung  ·  {1}", "Planner  ·  {0}\nDecision  ·  {1}").format(provider or tr("Direktbefehl", "Direct command"), decider))
        if (provider not in ("", "fake:demo") or decider not in ("local", "skyuse") or
                (voice and not stt.startswith(("whisper-local", "parakeet:", "canary:", "whisper:")))):
            if self.engine == PILOT and not self.allow_hosted:
                notes.append(tr("Externe Anbieter bleiben gesperrt. Prüfe bei Bedarf die Verbindung."))
            else:
                notes.append(tr("Diese Dienste können extern sein. Auftrag, Bilddaten und App-Texte können an die "
                             "konfigurierten Anbieter gehen. Bei externer Spracherkennung gilt das auch für Audio."))
        if self.mode == BACKGROUND:
            notes.append(tr("Der Client darf im Hintergrund Aktionen in der gewählten App ausführen."))
        else:
            notes.append(tr("Maus- oder Tastatureingaben sind möglich.") if self.mode == LIVE
                         else tr("Dieser Modus führt keine Maus- oder Tastatureingaben aus."))
        if interactive and platform == "win32":
            notes.append(tr("Weitere Freigaben erfolgen im separaten Terminalfenster."))
        return Plan(tuple(args), "\n\n".join(notes), interactive)
