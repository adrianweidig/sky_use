"""Pure command and disclosure policy for SkyUse Studio. No desktop imports."""
from __future__ import annotations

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
        raise ValueError(f"{label} fehlt oder ist ungültig.")
    return value.strip()


def model(value, label):
    value = clean(value, label)
    if not MODEL.fullmatch(value) or "://" in value or re.search(r"(?i)(^|:)(sk-|ghp[_-]|bearer:)",value):
        raise ValueError(f"{label} benötigt eine Modellkennung ohne URL oder Schlüssel.")
    return value


def validate_region(region, size):
    if (len(region) != 4 or any(type(n) is not int for n in region)
            or len(size) != 2 or any(type(n) is not int or n < 8 for n in size)):
        raise ValueError("Breite und Höhe müssen in ganzen Pixeln angegeben werden.")
    x, y, w, h = region
    if min(x, y) < 0 or min(w, h) < 8 or x + w > size[0] or y + h > size[1]:
        raise ValueError("Der Ausschnitt muss mindestens 8 × 8 Pixel groß sein und im Fenster liegen.")
    if w * h > 4_000_000 or (w, h) == tuple(size):
        raise ValueError("Wähle einen Teil des Fensters mit höchstens vier Millionen Pixeln.")
    return tuple(region)


def center_region(size):
    w, h = size
    a, b = min(max(8, w * 2 // 3), 2400), min(max(8, h * 2 // 3), 1600)
    return validate_region(((w - a) // 2, (h - b) // 2, a, b), size)


def item_id(row):
    value = row.get("id")
    if not isinstance(value, str) or not ITEM.fullmatch(value):
        raise ValueError("Wähle eine App aus dem lokalen Verzeichnis.")
    return value


def open_action(row):
    if row.get("launchable") is not True:
        raise ValueError("Wähle eine startbare App aus dem lokalen Verzeichnis.")
    return ["learn", "open", item_id(row), "--apply"]


def application_search(text):
    """A plain spoken or typed opening request can prefill search, never issue a launch."""
    if not isinstance(text,str) or not text.isprintable():
        return None
    phrase = re.fullmatch(r"(?i)(?:(?:bitte|please) +)?(?:öffne|oeffne|starte|open|start|launch) +"
                          r"(?:(?:bitte|please) +)?(.{1,100})", text.strip())
    if not phrase:
        return None
    name = phrase[1].removesuffix(".").strip(" \"“”„«»")
    if (not 1 <= len(name) <= 96 or not any(c.isalnum() for c in name)
            or re.search(r'(?i)[/\\:;|<>&=@,?*]|\b(?:und|and|dann|then)\b', name)
            or name.startswith((".", "-"))):
        return None
    return name


def remember_action(row, nickname):
    nickname = clean(nickname,"Spitzname")
    if len(nickname)>64 or not nickname.isprintable() or any(c in nickname for c in ":;&|<>/\\"):
        raise ValueError("Wähle einen kurzen Spitznamen ohne Pfad oder Befehle.")
    return ["learn", "remember", item_id(row), nickname]


@dataclass(frozen=True)
class Plan:
    args: tuple[str, ...]
    disclosure: str
    interactive: bool = False


def dictation(source, file, stt):
    """Preparing an editable draft never changes the selected control surface."""
    if stt not in BUNDLED_STT:
        raise ValueError("Für Diktate unter „Verbindung“ ein lokales Sprachmodell wie parakeet:v3 wählen.")
    if source == MIC:
        args = ("--voice",)
        consent = "SkyUse hört bis zur ersten Sprechpause zu, höchstens 20 Sekunden."
    elif source == WAV:
        path = Path(file)
        if path.suffix.casefold() != ".wav" or not path.is_file():
            raise ValueError("Bitte eine vorhandene WAV-Datei auswählen.")
        args = ("--voice-file",str(path.absolute()))
        consent = "SkyUse liest die ausgewählte WAV-Datei. Das Mikrofon bleibt aus."
    else:
        raise ValueError("Wähle Mikrofon oder WAV aus.")
    return Plan(("dictate", *args, "--stt", stt), consent + "\n\n"
                "Die Erkennung läuft lokal. Der Text wird an den Entwurf angehängt. "
                "Es werden keine Bildschirmbilder erfasst oder Befehle ausgeführt.")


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

    def plan(self, *, enabled, platform=sys.platform):
        if not enabled and (self.engine != PILOT or self.provider.strip()):
            raise ValueError("Richte zuerst den Assistenten unter „Verbindung“ ein.")
        if self.engine not in (PILOT, FREEFALL, NATIVE) or self.source not in (TEXT, MIC, WAV):
            raise ValueError("Bitte eine gültige Eingabe und Steuerung wählen.")
        if self.engine != FREEFALL and self.source != TEXT:
            raise ValueError("Erstelle zuerst einen lokalen Textentwurf und prüfe ihn vor dem Start.")
        if self.mode not in ((DRY, GUIDE, BACKGROUND) if self.engine == NATIVE else (DRY, LIVE)):
            raise ValueError("Dieser Modus ist für die gewählte Steuerung nicht verfügbar.")
        decider = model(self.decider, "Entscheidung")
        provider = model(self.provider, "Planung") if self.provider.strip() else ""
        voice = self.source != TEXT
        stt = model(self.stt, "Spracherkennung") if voice else "off"
        interactive = False
        notes = []
        if not voice:
            text = clean(self.text, "Auftrag")
        if self.engine == PILOT:
            if not supports_pilot(platform):
                raise ValueError("Für Fensterausschnitte ist Windows, macOS oder X11 erforderlich.")
            if not re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}", self.window):
                raise ValueError("Bitte zuerst ein Fenster und einen Ausschnitt auswählen.")
            if len(text)>1024:
                raise ValueError("Für einen Fensterausschnitt sind höchstens 1024 Zeichen möglich.")
            x, y, w, h = validate_region(self.region, self.size)
            if not provider:
                from .local_commands import parse
                try:
                    direct = parse(text, self.region)
                except ValueError as exc:
                    if str(exc) == "missing_local_condition":
                        raise ValueError("Nutze zwischen Eingaben ein Zwischenziel wie Warte auf „Titel“.") from None
                    raise ValueError("Direktbefehle brauchen vollständige Zeilen und Anführungszeichen.") from None
                if not enabled and not direct:
                    raise ValueError("Nutze einen Direktbefehl wie Drücke „Tab“ oder richte Freefall ein.")
                if direct:
                    decider = "local"
                    notes.append("Lokale Befehle mit festen Zielbeschriftungen. Es wird kein Modelldienst kontaktiert.")
            args = ["pilot", "--window", self.window, "--region", *map(str, self.region), "--text", text]
            notes.append(f"Nur {self.app} · Ausschnitt {w} × {h} ab ({x}, {y}).")
            label = clean(self.success_label, "Erfolgszeile", allow_empty=True)
            if label:
                if len(label)>120 or not label.isprintable():
                    raise ValueError("Gib eine sichtbare Erfolgszeile mit höchstens 120 Zeichen ein.")
                args.extend(["--success-label", label])
                notes.append(f"Exakte Erfolgszeile im Ausschnitt  ·  {label}")
            if self.mode == LIVE:
                args.append("--live")
            if self.activate:
                args.append("--activate")
                notes.append("SkyUse darf dieses Fenster in den Vordergrund holen.")
            if provider:
                args.extend(["--provider", provider])
            if self.allow_hosted and (provider or decider not in ("local", "skyuse")):
                args.append("--allow-hosted")
                notes.append("Auch externe Dienste sind für diesen Ausschnitt freigegeben.")
        elif self.engine == FREEFALL:
            if platform not in ("win32", "darwin"):
                raise ValueError("Nutze unter Linux den nativen Client oder den Fensterausschnitt unter X11.")
            if not provider:
                raise ValueError("Wähle unter „Verbindung“ einen Planer für Freefall aus.")
            args = ["freefall", "run", "--provider", provider, "--stt", stt]
            if self.source == WAV:
                path = Path(self.audio)
                if not path.is_file() or path.suffix.casefold() != ".wav":
                    raise ValueError("Wähle eine vorhandene WAV-Datei aus.")
                args.extend(["--voice-file", str(path.resolve())])
            elif self.source == MIC:
                args.append("--voice")
            else:
                args.extend(["--text", text])
            args.append("--live" if self.mode == LIVE else "--dry-run")
            interactive = self.mode == LIVE
            notes.append("Freefall erfasst den gesamten ausgewählten Bildschirm, auch im Trockenlauf.")
            notes.append("Auftrag und Modellantworten können im lokalen Freefall-Protokoll stehen.")
        else:
            if platform not in ("win32", "linux"):
                raise ValueError("Auf dem Mac steht die Menüleisten-App zur Verfügung.")
            if not provider:
                raise ValueError("Wähle unter „Verbindung“ zuerst den Planer aus.")
            private = clean(self.private, "App-Name", allow_empty=self.mode != BACKGROUND)
            if "\n" in private or "\r" in private:
                raise ValueError("Bitte einen einzelnen App-Namen angeben.")
            args = ["native", "--text", text, "--mode", self.mode, "--provider", provider]
            if self.pipewire and platform == "linux":
                args.append("--pipewire")
            if private:
                args.extend(["--private", private])
                notes.append(f"Der native Client erhält Zugriff auf die Fenster von {private}.")
            else:
                notes.append("Der native Client erfasst den gesamten Bildschirm.")
            notes.append("Beim ersten Start kann Cargo die benötigten Pakete herunterladen und den Client bauen.")
            interactive = True
        args.extend(["--decider", decider])
        if provider == "fake:demo":
            if self.mode != DRY or voice or self.engine != FREEFALL:
                raise ValueError("Die lokale Demo ist nur für Freefall-Text im Trockenlauf verfügbar.")
            notes.append("Demo spielt ein festes Beispiel ab und wertet deinen Auftrag nicht aus.")
        if voice:
            if stt in ("fake", "off"):
                raise ValueError("Wähle eine Spracherkennung unter „Verbindung“ aus.")
            notes.append("Das Mikrofon wird aktiviert." if self.source == MIC else "Die WAV-Datei wird verarbeitet.")
            notes.append(f"Spracherkennung  ·  {stt}")
        notes.append(f"Planung  ·  {provider or 'Direktbefehl'}\nEntscheidung  ·  {decider}")
        if (provider not in ("", "fake:demo") or decider not in ("local", "skyuse") or
                (voice and not stt.startswith(("whisper-local", "parakeet:", "canary:", "whisper:")))):
            if self.engine == PILOT and not self.allow_hosted:
                notes.append("Externe Anbieter bleiben gesperrt. Prüfe bei Bedarf die Verbindung.")
            else:
                notes.append("Diese Dienste können extern sein. Auftrag, Bilddaten und App-Texte können an die "
                             "konfigurierten Anbieter gehen. Bei externer Spracherkennung gilt das auch für Audio.")
        if self.mode == BACKGROUND:
            notes.append("Der Client darf im Hintergrund Aktionen in der gewählten App ausführen.")
        else:
            notes.append("Maus- oder Tastatureingaben sind möglich." if self.mode == LIVE
                         else "Dieser Modus führt keine Maus- oder Tastatureingaben aus.")
        if interactive and platform == "win32":
            notes.append("Weitere Freigaben erfolgen im separaten Terminalfenster.")
        return Plan(tuple(args), "\n\n".join(notes), interactive)
