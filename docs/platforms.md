# SkyUse auf Windows, macOS und Linux

SkyUse bietet pro Desktop die Werkzeuge an, die der zugehörige Adapter unterstützt. Die gemeinsame Bildverfolgung verarbeitet Rohpixel in Rust. Fenstererfassung, Fokus, Bedienungshilfen und Eingabe nutzen die Schnittstellen des Betriebssystems. Der Modellserver darf auf einem anderen Rechner laufen. Die Installation richtet keinen GPU-Treiber ein.

## Welche Kombination wurde geprüft?

| Desktop | Bildquelle und Eingabe | Nachweis dieser Ausgabe |
|---|---|---|
| Windows 11 ARM64 | Windows Graphics Capture, D3D11, UI Automation, Windows-OCR, native Tastatur und Maus | Echte Anwendungen, neutrale Testfenster, Browser und vollständige Live-Runde. Zwölf SkyUse-Werkzeuge. |
| Windows x64, Windows x86 | Getrennte DLLs für die Architektur des Python-Prozesses | Beide Bibliotheken unter emuliertem x64- und 32-Bit-Python auf Windows ARM64 geladen. Werkzeugliste und Pixelkern geprüft. Keine Laufzeitmessung auf einem physischen x86-PC. |
| Linux X11 | XComposite und XDamage, AT-SPI, XTest und Tesseract | Linux ARM64 unter Xvfb mit Openbox und zwei GTK-Fenstern. Echte X11-Ereignisse und Bildrückmeldungen. Modelltest mit lokalem Testdienst. Zehn SkyUse-Werkzeuge. |
| Linux Wayland | Ein im Desktopportal freigegebenes Fenster über PipeWire und GStreamer | Sieben Werkzeuge ohne Desktop-Eingabe. Quellenauswahl, Ablehnung, Werkzeugschema und synthetisches GStreamer-Bild geprüft. Eine echte Freigabe am Compositor steht aus. |
| macOS ab 14 | ScreenCaptureKit, AX und Quartz. Zehn SkyUse-Werkzeuge. | [Installation, MCP und Swift-Builds](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml) auf ARM64 und Intel x64 geprüft. Keine Aufnahme und keine Eingabe an einem physischen Mac geprüft. |

Sechs Werkzeuge verwalten Fenster und Sitzungen. Dazu gehören `skyuse_windows`, `skyuse_start`, `skyuse_inspect`, `skyuse_observe`, `skyuse_status` und `skyuse_stop`. Das siebte Werkzeug `skyuse_memory` zeigt den Status des [lokalen Gedächtnisses](memory.md) und sucht auf Wunsch nach Notizen. Auf X11, macOS und Windows kommen `skyuse_run` und `skyuse_control` für Eingaben sowie `skyuse_apps` für den Lernmodus hinzu. Unter Windows gibt es außerdem `skyuse_demo` und `skyuse_pipeline`. Die optionale [Freefall-Erweiterung](freefall-coverage.md) ergänzt neun Werkzeuge. Die plattformeigene Aufnahmefreigabe bleibt maßgeblich. Eine ausbleibende Freigabe lässt sich durch den Agenten nicht ersetzen.

## Anzeige des Mauszeigers

Auf Windows, X11 und macOS verwendet SkyUse eine eigene rosa Markierung. Sie zeigt die vom Eingabekanal gemeldete Position und reagiert auf Klicks, Ziehen und Scrollen. Ein Doppelklick erzeugt zwei Ringe. Rechtsklick und Scrollen verwenden einen hellblauen Ring. Der Systemzeiger bleibt sichtbar und kann einen Teil des Pfeils verdecken. Eine Anwendung mit relativer Maussteuerung kann die Position wieder ändern. Die Markierung verschwindet dann. Ein Fensterstream erfasst die separate Ebene in der Regel nicht.

| Plattform | Umsetzung | Prüfung |
| --- | --- | --- |
| Windows | Durchklickbare [Ebenen](https://learn.microsoft.com/en-us/windows/win32/winmsg/window-features) mit physischem Mauspunkt, DPI-Skalierung und [Positionierung ohne Aktivierung](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowpos) | ARM64-Livetest in einem eigenen Fenster. Die sichtbare Ebene ließ den Klick durch, blieb ohne Fokus und verschwand nach dem Test. |
| X11 | Eigene Oberfläche mit leerem Eingabebereich über [SHAPE 1.1](https://www.x.org/releases/X11R7.7/doc/xextproto/shape.html). Erfordert 24 Bit Farbtiefe, 32 Bit Speicherformat und Little Endian. | ARM64 mit Xvfb und Openbox. Der Zeiger blieb durchklickbar. Bei 144 und 480 dpi maß seine Ebene 102 und 340 Pixel. Das Ziehen erreichte das Testfenster einschließlich Drücken und Loslassen. |
| macOS | [Nicht aktivierendes Panel](https://developer.apple.com/documentation/appkit/nswindow/stylemask-swift.struct/nonactivatingpanel) mit [durchgereichten Mausereignissen](https://developer.apple.com/documentation/appkit/nswindow/ignoresmouseevents). Nur die exakte Prozess- und Fensternummer der eigenen Ebene bleibt bei der Trefferprüfung außen vor. | Schnittstellentests. Eine Prüfung am Mac steht aus. |
| Wayland | Das Portal gibt ein gewähltes Fenster zur Beobachtung frei. | Keine Eingabe oder Mausmarkierung. |

Der Windows-Status bleibt oben mittig. Wenn der SkyUse-Zeiger dort eine Schaltfläche ansteuert, weicht die Anzeige zur Seite oder bei wenig Platz in die nächste Zeile aus. Der Pfeil und die Ringe werden aus geometrischen Formen mit mehrfacher Abtastung für die aktuelle Anzeigeskalierung berechnet. Die Statuszeile verwendet Schriftumrisse. Auf X11 richtet sich die Skalierung nach `Xft.dpi`. Große Zeiger werden in Streifen übertragen, damit die maximale Größe einer X11-Anfrage eingehalten wird.

Der Streamstatus enthält `overlay.cursor` und `overlay.cursor_visible`. Fehlt auf X11 oder macOS die Anzeigeunterstützung, bleibt die Eingabe an die bisherigen Schutzprüfungen gebunden. Der lokale Anzeigeprozess erhält nur die SkyUse-Mausereignisse und endet mit der zugehörigen Sitzung. Für einen Test ohne Anzeige `SKYUSE_CURSOR=0` vor dem Clientstart setzen.

## Installation

Ab Python 3.11. Für die portable Installation zuerst das Repository oder ZIP vollständig lokal bereitstellen. Auf Windows sind alle drei Varianten der nativen Bibliotheken enthalten. Siehe [Windows-Anleitung](installation.md). Unter macOS und Linux benötigt der einmalige lokale Build außerdem ein passendes [Rust-Werkzeugpaket mit Cargo](https://rustup.rs/) und den Systemlinker. Das Rust-Paket hat keine externen Crates. Der Installer verwendet `cargo build --offline --locked --release` in einem temporären Verzeichnis und lädt die erzeugte Bibliothek zur Prüfung. Python-Abhängigkeiten installiert er separat per pip.

### macOS

1. Verwende eine zu deinem Rechner passende Python- und Rust-Architektur. Installiere die [Apple Command Line Tools](https://developer.apple.com/documentation/xcode/installing-the-command-line-tools/) bei Bedarf mit `xcode-select --install`. Installiere [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) samt benötigter Sprachdaten, wenn du OCR, `verify_goal` oder Stopptexte brauchst.
2. Führe die gemeinsamen Befehle weiter unten aus. Die Installation verwendet PyObjC. Das Ziel ist `~/Library/Application Support/SkyUse`.
3. Erlaube dem tatsächlich startenden Client in den Systemeinstellungen unter Datenschutz & Sicherheit die [Bildschirmaufnahme](https://support.apple.com/guide/mac-help/control-access-to-screen-and-system-audio-recording-mchld6aa7d23/mac). Für Eingaben werden [Bedienungshilfen](https://support.apple.com/guide/mac-help/allow-accessibility-apps-to-access-your-mac-mh43185/mac) und [Eingabeüberwachung](https://support.apple.com/guide/mac-help/control-access-to-input-monitoring-on-mac-mchl4cedafb6/mac) benötigt. Öffne den Client danach neu und prüfe `skyuse_status`. Ein Agent sollte bei fehlenden Rechten die konkrete Meldung weitergeben. [Apple zu ScreenCaptureKit](https://developer.apple.com/documentation/screencapturekit/capturing-screen-content-in-macos) · [PyObjC](https://pyobjc.readthedocs.io/en/latest/apinotes/ScreenCaptureKit.html)

Der Filter gilt für ein einzelnes Fenster. Pro Bildschirmpunkt ist ein Streampixel vorgesehen. Die Tastenkürzel `ctrl+a` und `ctrl+l` verwenden auf dem Mac die Befehlstaste. `type` übergibt Unicode-Text. Richtungs- und Steuertasten entsprechen den physischen Positionen der US-Tastatur. Prüfe bei abweichenden Layouts die Wirkung im neutralen Feld. Bei mehrdeutiger Zuordnung des Fensters oder der aktiven Bedienfläche stoppt die Eingabe.

### Linux

Verwende bei Bedarf das Python deiner Distribution. Die virtuelle Umgebung nutzt unter Linux `--system-site-packages` für das native GI-Modul. Die folgende Paketauswahl ist für Debian 13 gedacht. Die Installation der Systempakete kann Verwaltungsrechte erfordern. SkyUse selbst läuft in der Benutzersitzung.

```sh
sudo apt install python3 python3-venv python3-gi build-essential cargo \
  tesseract-ocr tesseract-ocr-eng tesseract-ocr-deu
# Nur für X11
sudo apt install libxcomposite1 libxdamage1 libxtst6 at-spi2-core gir1.2-atspi-2.0
# Nur für Wayland, zusätzlich zum Desktopportal der jeweiligen Sitzung
sudo apt install xdg-desktop-portal pipewire gir1.2-gstreamer-1.0 \
  gir1.2-gst-plugins-base-1.0 gstreamer1.0-plugins-base gstreamer1.0-pipewire python3-gst-1.0
```

- **X11** benötigt einen Fenstermanager mit EWMH, sichtbare Fenster mit Prozesskennung, eine 32-Bit-Pixelanordnung in BGRX und ein aktives AT-SPI für Tastatureingaben. Das Fenster muss vollständig als Eingabeziel erkennbar sein. SkyUse verwendet das aktive Tastaturlayout. Fehlt ein Zeichen, kann SkyUse die gesamte Zeichenfolge über [AT-SPI](https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/method.EditableText.insert_text.html) in ein fokussiertes, einzeiliges Textfeld einfügen. Bei aktiver Auswahl, Passwörtern oder unklarem Fokus stoppt dieser Weg. Die Zwischenablage und die Tastenbelegung bleiben unverändert. [AT-SPI](https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/class.Accessible.html) · [XTest](https://www.x.org/releases/current/doc/libXtst/xtestlib.pdf)
- **Wayland** braucht ein Portal, das einzelne Fenster anbietet. Wähle die von `skyuse_windows` gelieferte Portalquelle. Nach `skyuse_start` wählst du im Systemdialog genau ein Fenster. `activate` entfällt. Bei einer Freigabe des gesamten Desktops lehnt der Adapter ab. Eingaben und externe Bildanalyse sind hier deaktiviert. Die Freigabe kann im Portal beendet werden. Nach der Auswahl wartet SkyUse bis zu acht Sekunden auf ein erstes Bild. Bricht die Quelle ab, fordert der Adapter keinen Wechsel auf eine andere Bildquelle an. [Test mit zwei künstlichen Videostreams](../benchmarks/pipewire/README.md). Eine explizite Vorschau teilt den angefragten Ausschnitt mit dem Client. Die durchgehende Zuordnung von Eingaben, Übernahme und Fokus ist unter diesem Adapter offen. [ScreenCast](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html) · [RemoteDesktop](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html) · [GStreamer](https://gstreamer.freedesktop.org/documentation/app/appsink.html)
- Bei gesetztem `WAYLAND_DISPLAY` oder `XDG_SESSION_TYPE=wayland` wählt SkyUse das Portal. Für die lokale OCR ist `SKYUSE_OCR_LANG=eng` der Standard. Für deutsche und englische Anzeigen setze `SKYUSE_OCR_LANG=deu+eng` im Prozess des MCP-Servers und installiere beide Sprachpakete. Zielverzeichnis ist `$XDG_DATA_HOME/SkyUse` oder `~/.local/share/SkyUse`.

### Gemeinsame Befehle für macOS und Linux

```sh
sh setup.sh install --client codex --client claude --client hermes
sh setup.sh config
# Wahlweise nach dem Einrichten eines eigenen Vision-Dienstes
sh setup.sh model
sh setup.sh check
```

Lass ungenutzte Clients weg. `sh setup.sh install` ohne Client erzeugt die Laufzeit und `mcp.json`. `sh setup.sh connect --client hermes` ergänzt später einen Client. Bei mehreren Python-Versionen kannst du vor der Installation `SKYUSE_PYTHON=/usr/bin/python3` setzen. Bereits installierte MCP-Clients verwenden absolute Pfade zur eigenen virtuellen Umgebung. Bei manueller Registrierung den von `config` gedruckten JSON-Block verwenden. Die heruntergeladenen Quellvorlagen werden bei der Installation durch plattformspezifische Startbefehle ersetzt. Öffne danach eine neue Agentensitzung. Siehe [Modelle](models.md) und [Bedienung](control.md).

## Portabilität selbst überprüfen

```sh
cargo test --manifest-path native/Cargo.toml --offline --locked
python3 -I -B -m unittest discover -s test -p 'test_portable_contract.py'
```

Die folgenden Tests starten je einen **eigenen virtuellen Linux-Desktop**. Sie setzen Docker und die vollständigen Testquellen voraus. Der Lauf erhält keinen Zugriff auf den Host-Bildschirm, den Host-Bus oder das Modell des Rechners. Das interne HTTP-Testprogramm bewertet nur künstliche Beobachtungen. Der Image-Build benötigt einmalig Internetzugriff.

```sh
docker build -f test/linux.Dockerfile -t skyuse-x11-test .
docker run --rm --init --network none -v "$PWD:/src:ro" skyuse-x11-test \
  dbus-run-session -- xvfb-run -a bash -euc '
    mkdir -p "$HOME"
    export GTK_MODULES=gail:atk-bridge NO_AT_BRIDGE=0 SKYUSE_ISOLATED_XVFB=1
    openbox >/dev/null 2>&1 & sleep .35
    python -I -B test/test_x11_live.py
    sh setup.sh install
    python -I -B test/motion_lab.py --apply --scripts "$HOME/.local/share/SkyUse/scripts"
  '
```

Für SkyUse 3.5 ersetze die letzten drei Zeilen ab `python -I -B test/test_x11_live.py` pro frischem Container durch genau einen dieser Aufrufe.

- `python -I -B test/test_x11_live.py --unicode-only` prüft typografische Zeichen, Umlaute, japanische Schrift und ein Emoji im GTK-Feld sowie den Schutz von Auswahl und Passwortfeld.
- `python -I -B test/test_x11_live.py --label-only` prüft die verzögerte Beschriftung sowie den Halt vor weiteren Eingaben.
- `python -I -B test/simulation_lab.py --delegated` prüft die auftragsgebundene Steuerung mit echter OCR und 25 unterschiedlichen Klickzielen in umgekehrter Planreihenfolge. Das Testfenster bestätigt jeden Treffer und zeigt erst danach das nächste Ziel. Der Lauf ist auf den isolierten virtuellen Desktop beschränkt.
- `python -I -B test/simulation_lab.py` prüft die Ablehnung im echten lokalen Dialog und danach zwei OCR-Klicks mit einer eng gebundenen Testfreigabe. Die positive Zustimmung wird im Test nachgebildet. Der Test lässt sich ausschließlich im isolierten Xvfb-Container starten.

Ergänze `python -I -B test/test_x11_live.py` im obigen Aufruf für eine gezielte Prüfung um `--dpi-only`, `--drag-only`, `--feedback-only` für den Bildausschnitt oder `--goal-only` für die lokale Textprüfung. Die letzten beiden Tests kontrollieren zusätzlich, ob das Testfenster genau einen Klick erhielt. Für den [Vergleich der Aufrufzeiten](performance.md#eingabe-und-rückmeldung) verwende in einem frischen Container mit Tk `python -I -B test/feedback_lab.py --apply --out /tmp/feedback.json` und danach `cat /tmp/feedback.json`. Für jeden Versuch einen eigenen virtuellen Desktop verwenden.

Die ARM64-Linux-Messung lief unter Xvfb. Für Linux x64 und i686 sowie macOS x64 und ARM64 wurde der Rust-Kern zusätzlich mit `cargo check` für das jeweilige Ziel geprüft. Ein solcher Lauf prüft den Code für das Ziel und lässt Teile der Codeerzeugung aus. Ein ausführbarer Build und ein interaktiver Test auf den entsprechenden Geräten bleiben erforderlich. [Cargo check](https://doc.rust-lang.org/cargo/commands/cargo-check.html) · [Rust-Plattformen](https://doc.rust-lang.org/rustc/platform-support.html)
