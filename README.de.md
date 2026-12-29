# SkyUse · Die bessere lokale Alternative zu OpenAI Skydive

**Schneller als Codex Computer Use in allen 14 Windows-Testpaaren.** Selbst der langsamste Durchlauf mit SkyUse dauerte nur **190,9 ms**. Der schnellste mit Codex Computer Use brauchte **259,1 ms**.

**Dein Agent hat die App gebaut. Lass ihn jetzt zeigen, dass Speichern funktioniert.** SkyUse beobachtet das freigegebene Fenster live, tippt, klickt und prüft, was danach auf dem Bildschirm steht. Der lokale MCP-Server funktioniert auch bei Programmen ohne API.

[**Im Browser ausprobieren**](https://adrianweidig.github.io/sky_use/practice.html?lang=de) · [**Echter Codex-Test · 66 s**](https://adrianweidig.github.io/sky_use/plugin/#recording) · [**Agent verbinden**](docs/getting-started.md#connect-your-client) · [English](README.md)

[![Aktuelle Version](https://img.shields.io/github/v/release/adrianweidig/sky_use?label=SkyUse&color=ff80bb&labelColor=212537)](https://github.com/adrianweidig/sky_use/releases/latest) [![Plattformtests](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml/badge.svg?branch=main)](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml)
[![MCP Registry · gelistet](https://img.shields.io/badge/MCP_Registry-gelistet-63e3cc?labelColor=212537)](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.adrianweidig%2Fskyuse/versions/4.7.3) [![MCP · stdio](https://img.shields.io/badge/MCP-stdio-63e3cc?labelColor=212537)](docs/mcp-clients.md) [![4.4.0 · 14/14 schneller](https://img.shields.io/badge/4.4.0-14%2F14%20schneller-ff80bb?labelColor=212537)](docs/decision-benchmark.md#with-and-without-advice) [![Median · 153 ms](https://img.shields.io/badge/Median-153%20ms-63e3cc?labelColor=212537)](paper/data/desktop-4.4.json) [![UI · 7 Sprachen](https://img.shields.io/badge/UI-7%20Sprachen-849bff?labelColor=212537)](https://adrianweidig.github.io/sky_use/) [![Lizenz · PolyForm NC](https://img.shields.io/badge/Lizenz-PolyForm%20NC-b59dff?labelColor=212537)](LICENSE)

[![SkyUse 4.4.0 und Codex Computer Use in 14 Messpaaren. Klick und Auslesen im Median in 153,0 statt 288,6 Millisekunden.](docs/media/skyuse-latency.svg)](https://adrianweidig.github.io/sky_use/benchmarks/de.html#click)

**47 % weniger Zeit im Median** für einen Klick und das erneute Auslesen per UI Automation. SkyUse brauchte **153,0 ms** und Codex Computer Use **288,6 ms**. SkyUse 4.4.0 auf einem Windows-11-PC mit ARM64, ohne Einrichtung und Denkzeit. [**Alle 14 Paare vergleichen**](https://adrianweidig.github.io/sky_use/benchmarks/de.html#click) · [Rohdaten](paper/data/desktop-4.4.json) · [Grafik nachrechnen](tools/readme_chart.py)

**Neu in 4.7.3**   Unter Windows führt die EXE durch die Einrichtung und bietet bei Bedarf Python für das eigene Benutzerkonto an. SkyUse prüft das Ziel vor einem Klick erneut und berechnet überlappende Audioabschnitte für die Weckworterkennung gemeinsam. [Bildauswahl und Grenzen](paper/v47/README.md)   [Messungen mit CPU, GPU und NPU](paper/v47/acceleration.md)   [Lokale Skydive-Kompatibilität](docs/skydive-coverage.md)

[**Windows-Setup 4.7.3**](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Setup-4.7.3.exe)   [**Core 4.7.3**](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Core-4.7.3.pyz) · [**Studio 4.7.3**](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.pyz) · [Download prüfen](docs/distribution.md#check-before-opening) · [Installation](docs/installation.md) · [Handbuch](docs/handbook.de.md) · [llms.txt](https://adrianweidig.github.io/sky_use/llms.txt)

## Warum SkyUse lokal nutzen?

Du nutzt dein vorhandenes Modell mit Codex, Claude Code, Hermes oder einem anderen MCP-Client. Für einen eindeutigen Button braucht SkyUse keine Modellanfrage. Bei einer Frage wie **„Wo ist Speichern?“** zeigt [Live](docs/live.de.md) die Stelle, ohne zu klicken. Stimmen zwei Buttons überein, grenze das Ziel ein.

**Ohne Installation ausprobieren.** [Drei Übungen im Browser](https://adrianweidig.github.io/sky_use/practice.html?lang=de) simulieren die Steuerung. Du kannst sie zum Üben offline speichern.

**Deinen Agenten selbst testen.** Wenn SkyUse installiert ist, öffne [die Übungsnotiz](https://adrianweidig.github.io/sky_use/practice.html?note=1&lang=de), klicke ins leere Textfeld und gib deinem verbundenen Agenten diesen Auftrag.

> Trage in „SkyUse Practice Note“ den Text „Starttag“ ein. Klicke einmal auf „Notiz speichern“. Prüfe, ob „Gespeichert“ erscheint. Halte an, falls das Ziel wechselt.

- **Ein Build-Protokoll beobachten**, ohne den Fokus zu wechseln. `access=observe` erlaubt Lesen über Bedienungshilfen oder lokale Texterkennung, sofern verfügbar.
- **Ein Formular testen.** Ein Agent steuert die Eingabe, [weitere Clients können gleichzeitig mitlesen](docs/sessions.md). Mit **Esc** stoppst du die Steuerung.
- **Aufgaben wiederholen.** Finde [installierte Apps](docs/learning.md) über ihren Namen und merke dir in [SQLite](docs/memory.de.md), wie ein Ergebnis geprüft wurde. Gedächtnis und Hindsight sind optional.

```mermaid
flowchart LR
  A[MCP-Client] --> B[SkyUse Core]
  S[Studio mit optionaler Sprache] --> B
  B --> C[Rechte und Ziel prüfen]
  C --> D[Freigegebenes Fenster]
  D -->|Ergebnis prüfen| B
  B -. optional .-> E[Modellrat oder lokaler Speicher]
```

[![32 Sekunden SkyUse Live ansehen. Im Testfenster tippt SkyUse „Launch day“, klickt auf „Save note“ und findet „Saved“.](docs/media/skyuse-workflow.svg)](https://adrianweidig.github.io/sky_use/media/skyuse-live.mp4)

[**Live-Test · 32 s**](https://adrianweidig.github.io/sky_use/?lang=de#film) · [Rundgang · 48 s](https://adrianweidig.github.io/sky_use/?lang=de&video=tutorial#film) · [Stimme · 32 s](https://adrianweidig.github.io/sky_use/?lang=de&video=voice#film) · [Spieltest · 1:59](https://adrianweidig.github.io/sky_use/?lang=de&video=game#film)

## SkyUse Core installieren und einen MCP-Client verbinden

[Core](docs/core.md) läuft ohne Studio, Tk, Audiobibliotheken oder Entscheidungsmodell. Verwende [Python 3.13](docs/getting-started.md#platforms), auf macOS und Linux zusätzlich Cargo. [Prüfe den Download](docs/distribution.md#check-before-opening) vor der Installation.

| Plattform | Core installieren |
|---|---|
| Windows PowerShell | `py -3.13 SkyUse-Core-4.7.3.pyz install` |
| macOS oder Linux | `python3.13 SkyUse-Core-4.7.3.pyz install` |

Falls das Terminal `skyuse` nicht findet, verwende den [vollständigen Pfad](docs/getting-started.md#installed-launcher).

| Agent | Einmalig verbinden |
|---|---|
| Codex | `skyuse connect --client codex` für alle Werkzeuge. [Desktop-Vorschau](docs/codex-preview.md) für ein separates Testprofil. |
| [Claude Code](docs/mcp-clients.md#claude-code-marketplace-and-mcpb) | `skyuse connect --client claude` |
| [Hermes](docs/getting-started.md#hermes) | `skyuse connect --client hermes` |
| VS Code | `skyuse config --client vscode --link` erzeugt einen Importlink. |
| Cline-Erweiterung | `skyuse config --client cline` gibt den JSON-Eintrag aus. |
| [Cline CLI 3](llms-install.md) | `skyuse config --client cline-cli` erzeugt das JSON für die CLI. |

[Cursor, Gemini CLI, GitHub Copilot CLI, Zed, OpenCode und weitere Clients](docs/mcp-clients.md) können denselben Server nutzen. Prüfe die Verbindung in einem neuen Chat.

> Rufe `skyuse_status` ohne Argumente auf. Zeige mir Version und Funktionen. Starte keine Desktop-Sitzung.

## Studio und lokale Sprachsteuerung ausprobieren

Öffne das [Windows-Setup](docs/installation.md) oder starte die [PYZ-Datei](docs/getting-started.md#install-once) mit Python 3.13 und Tk. Wähle Studio, prüfe die Downloads und bestätige die Installation. Öffne Studio und wähle **F1 → Beispiel einfügen → Prüfen**.

Wähle in [Live](docs/live.de.md) **Mit Bildschirm** und ein Übungsfenster. Mit Eingabefreigabe kannst du `Scroll nach unten` oder `Nächster Tab` ohne Planer ausprobieren. Mit dem optionalen Sprachpaket diktierst du unter **Nur Stimme → Nur Entwurf**. **Zuletzt gehört** zeigt den erkannten Wortlaut. [Aktivierungswort einrichten](docs/live.de.md#schnellstart) · [Zehn Hörproben](https://adrianweidig.github.io/sky_use/voices.html?lang=de)

**Braucht „Öffne Outlook“ ein großes Sprachmodell?** Studio kann eine eindeutig erkannte App nach deiner Freigabe direkt öffnen. Die Spracherkennung läuft lokal. Ein generativer Planer ist optional. [Was die zusätzliche Modellprüfung kostet](docs/decision-benchmark.md#opening-an-app-by-voice).

**Live bleibt still?** Öffne [Details → Live-Diagnose](docs/live.de.md#wenn-live-still-bleibt-oder-abbricht) oder nutze `skyuse diagnostics`. Du siehst, ob Aktivierung, Antwort, Erkennung oder Eingaberechte den Auftrag gestoppt haben. Ton und Wortlaut bleiben aus dem Protokoll.

## Ist SkyUse schneller als Computer Use?

**Ja, im [Windows-Klicktest](paper/data/desktop-4.4.json) oben.** Der Vergleich mit Codex Computer Use erfasst einen einzelnen Arbeitsschritt. Die Dauer kompletter Aufgaben, Anthropic Computer Use und OpenAI Skydive wurden dabei nicht gemessen. Die folgenden Tests liefen separat.

| Frage | Ergebnis |
|---|---|
| [Jeden Klick vom Modell prüfen lassen?](https://adrianweidig.github.io/sky_use/benchmarks/de.html#advice) | Separater Test mit 14 Paaren. **204,8 ms** direkt und **402,9 ms** mit Nemotron. Alle Klicks kamen an. |
| [Was ist bei anderer Wortwahl?](docs/decision-benchmark.md#choosing-labels) | SkyUse 4.6.1 löste per Wortvergleich **8/12** Textfälle. Mit Nemotron bei fehlendem Treffer waren es **12/12 mit 8 Aufrufen**. Die Auswahl dauerte im Median **70,1 ms** gegenüber **89,7 ms** bei durchgängiger Modellabfrage. |
| [Wann hilft ein Modell?](paper/v44/README.md) | 8 Textaufgaben in 7 Sprachen mit je 3 Anordnungen. **105/168** beim Wortvergleich, **167/168** mit Nemotron. Wer zuerst vergleicht, spart bei gleichem Ergebnis **25 % der Anfragen**. |
| [Acht Fragen gleichzeitig?](docs/performance.md#acht-entscheidungen-auf-einmal) | **834 → 600 ms** bis zu allen acht Antworten in 20 Messpaaren. Die erste Einzelantwort kam früher. |
| [Kann SkyUse eine Schaltfläche vorschlagen, ohne zu klicken?](paper/v45/README.md) | In 72 deutschen und englischen Fällen lag der exakte Vergleich **48-mal** richtig, der Vorschlag von SkyUse 4.5 **72-mal** bei **54 Modellanfragen**. |
| [Wie schnell versteht Live eine gesprochene Rückfrage?](https://adrianweidig.github.io/sky_use/benchmarks/de.html#speech) | Ab dem letzten Laut brauchte der Lesemodus im Median **883 ms** gegenüber **996 ms** bei nachgelagerter Erkennung. Alle 24 synthetischen Paare waren schneller. Beide Verfahren trafen **22/24** Beschriftungen. |

`skyuse benchmark` misst den Start und die Werkzeugerkennung über MCP. `skyuse benchmark --decision` vergleicht drei Auswahlverfahren mit einem kompatiblen lokalen Modell. Beide Tests laufen ohne Desktop-Eingaben.

[Beschriftung auswählen](docs/mcp-clients.md#choose-a-label-without-clicking) · [Selbst messen](docs/self-benchmark.md) · [Whitepaper](paper/main.pdf) · [Messdaten](paper/README.md) · [Quellcode](docs/review.md) · [Skydive-Vergleich](docs/skydive.md) · [Agentenleitfaden](llms-full.txt)

## Datenschutz, Plattformen und Lizenz

**[Die beste Alternative zu OpenAI Skydive mit einsehbarem Quellcode für macOS, Windows und Linux](docs/skydive.md)** ist unser Anspruch. Der [Vergleich](docs/skydive.md) zeigt, für welche Aufgaben sich SkyUse eignet und wo noch Messungen fehlen.

**Bekommt ein Modell meinen Bildschirm?** Die direkte Steuerung läuft lokal. Der Agent kann Text und ausdrücklich angeforderte Bildausschnitte erhalten. Prüfe, [welche Daten beim Client ankommen](docs/review.md) und wo er sie verarbeitet. Die Auswahl zwischen Beschriftungen nutzt nur Text.

**Kann SkyUse Linux steuern?** Unter X11 sind Eingaben möglich. [Wayland](docs/wayland.md) erlaubt das Beobachten eines im Desktop-Portal freigegebenen Fensters. Die Steuerung erfordert einen zugänglichen Desktop und die nötigen Systemrechte.

**Darf ich SkyUse kommerziell einsetzen?** Der eigene SkyUse-Code steht unter [PolyForm Noncommercial 1.0.0](LICENSE). Eine [kostenpflichtige kommerzielle Lizenz](COMMERCIAL.md) vereinbarst du direkt mit dem Autor.

SkyUse ist ein eigenständiges Projekt und enthält ausgewählte Teile von [Freefall](https://github.com/walidboulanouar/freefall) unter der [MIT-Lizenz](vendor/freefall/LICENSE).

[Aktuelle Version](https://github.com/adrianweidig/sky_use/releases/latest) · [Updates](docs/updates.md) · [Sicherheitsprüfung](docs/security-review.md) · [Fehler vertraulich melden](SECURITY.md) · [Mitwirken](CONTRIBUTING.md)
