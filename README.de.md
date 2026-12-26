# SkyUse

**[Die beste Alternative zu OpenAI Skydive mit einsehbarem Quellcode für macOS, Windows und Linux](docs/skydive.md)**

[![Aktuelle Version](https://img.shields.io/github/v/release/adrianweidig/sky_use?label=SkyUse&color=ff80bb&labelColor=212537)](https://github.com/adrianweidig/sky_use/releases/latest) [![Plattformtests](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml/badge.svg?branch=main)](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml)
[![MCP Registry · gelistet](https://img.shields.io/badge/MCP_Registry-gelistet-63e3cc?labelColor=212537)](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.adrianweidig%2Fskyuse/versions/4.4.0) [![MCP · stdio](https://img.shields.io/badge/MCP-stdio-63e3cc?labelColor=212537)](docs/mcp-clients.md) [![4.4.0 · 14/14 schneller](https://img.shields.io/badge/4.4.0-14%2F14%20schneller-ff80bb?labelColor=212537)](docs/decision-benchmark.md#with-and-without-advice) [![Median · 153 ms](https://img.shields.io/badge/Median-153%20ms-63e3cc?labelColor=212537)](paper/data/desktop-4.4.json) [![UI · 7 Sprachen](https://img.shields.io/badge/UI-7%20Sprachen-849bff?labelColor=212537)](https://adrianweidig.github.io/sky_use/) [![Lizenz · PolyForm NC](https://img.shields.io/badge/Lizenz-PolyForm%20NC-b59dff?labelColor=212537)](LICENSE)

Wähle ein Fenster und gib deinem Agenten ein Ziel. SkyUse liest Änderungen live, klickt oder tippt mit deiner Freigabe und prüft das Ergebnis. **Esc** stoppt die Steuerung.

**47 % weniger Zeit im Median als mit Codex Computer Use.** Ein Klick und eine neue Abfrage des Fensters dauerten **153,0 statt 288,6 ms**. SkyUse 4.4.0 war in [allen 14 Paaren](docs/decision-benchmark.md) schneller. Gemessen auf einem Windows-PC mit ARM64, ohne Einrichtung und Denkzeit des Agenten.

[**Core 4.4.0**](https://github.com/adrianweidig/sky_use/releases/download/v4.4.0/SkyUse-Core-4.4.0.pyz) · [**Studio 4.4.0**](https://github.com/adrianweidig/sky_use/releases/download/v4.4.0/SkyUse-4.4.0.pyz) · [Download prüfen](docs/distribution.md#check-before-opening) · [Installation](docs/installation.md) · [Handbuch](docs/handbook.de.md) · [llms.txt](https://adrianweidig.github.io/sky_use/llms.txt) · [English](README.md)

[![32 Sekunden SkyUse Live ansehen. Im Testfenster tippt SkyUse „Launch day“, klickt auf „Save note“ und findet „Saved“.](docs/media/skyuse-workflow.svg)](https://adrianweidig.github.io/sky_use/media/skyuse-live.mp4)

[**Live-Test · 32 s**](https://adrianweidig.github.io/sky_use/?lang=de#film) · [Rundgang · 48 s](https://adrianweidig.github.io/sky_use/?lang=de&video=tutorial#film) · [Stimme · 32 s](https://adrianweidig.github.io/sky_use/?lang=de&video=voice#film) · [Spieltest · 1:59](https://adrianweidig.github.io/sky_use/?lang=de&video=game#film)

## Mit deinem Agenten starten

[Core](docs/core.md) läuft ohne Tk, Spracherkennung und Modell. [Verbinde Codex, Claude Code, Cline, VS Code, Hermes oder einen anderen Agenten](docs/mcp-clients.md). Teste zuerst `skyuse_status`. Zum Lesen reicht `access=observe`. [Wayland](docs/wayland.md) unterstützt nur Beobachtung.

```mermaid
flowchart LR
  A[MCP-Client] --> B[SkyUse Core]
  S[Studio mit optionaler Sprache] --> B
  B --> C[Rechte und Ziel prüfen]
  C --> D[Freigegebenes Fenster]
  D -->|Ergebnis prüfen| B
  B -. optional .-> E[Modellrat oder lokaler Speicher]
```

## Dein erstes Ergebnis in Studio

Prüfe den [Download](docs/distribution.md#check-before-opening) und die [Systemanforderungen](docs/getting-started.md#platforms). Nutze für Studio Python 3.13 mit Tk.

| Windows | macOS und Linux |
| --- | --- |
| `py -3.13 SkyUse-4.4.0.pyz` | `python3.13 SkyUse-4.4.0.pyz` |

Wähle **Installieren → Studio öffnen**, dann **F1 → Beispiel einfügen → Prüfen**. Der Rundgang nutzt Beispieldaten. In [Live](docs/live.md) kannst du scrollen und Tabs wechseln. [Aktivierungswort](docs/live.md#quick-wake) · [10 Stimmen](https://adrianweidig.github.io/sky_use/voices.html?lang=de) · [Geteilte Sitzungen](docs/sessions.md) · [Lernmodus](docs/learning.md) · [SQLite und Hindsight](docs/memory.de.md)

## Was die Tests zeigen

| Frage | Ergebnis |
|---|---|
| [Jeden Klick vom Modell prüfen lassen?](docs/decision-benchmark.md#with-and-without-advice) | Separater Test mit 14 Paaren. **204,8 ms** direkt und **402,9 ms** mit Nemotron. Alle Klicks kamen an. |
| [Wann hilft ein Modell?](paper/v44/README.md) | 8 Textaufgaben in 7 Sprachen mit je 3 Anordnungen. **105/168** beim Wortvergleich, **167/168** mit Nemotron. Wer zuerst vergleicht, spart bei gleichem Ergebnis **25 % der Anfragen**. |
| [Acht Fragen gleichzeitig?](docs/performance.md#acht-entscheidungen-auf-einmal) | **834 → 600 ms** bis zu allen acht Antworten in 20 Messpaaren. Die erste Einzelantwort kam früher. |

[Selbst messen](docs/self-benchmark.md) · [Whitepaper](paper/main.pdf) · [Messdaten](paper/README.md) · [Quellcode](docs/review.md) · [Skydive-Vergleich](docs/skydive.md) · [Agentenleitfaden](llms-full.txt)

Der eigene SkyUse-Code steht unter [PolyForm Noncommercial 1.0.0](LICENSE). Eine [kostenpflichtige kommerzielle Lizenz](COMMERCIAL.md) vereinbarst du direkt mit dem Autor.

SkyUse ist ein eigenständiges Projekt und enthält ausgewählte Teile von [Freefall](https://github.com/walidboulanouar/freefall) unter der [MIT-Lizenz](vendor/freefall/LICENSE).

[Aktuelle Version](https://github.com/adrianweidig/sky_use/releases/latest) · [Updates](docs/updates.md) · [Sicherheitsprüfung](docs/security-review.md) · [Fehler vertraulich melden](SECURITY.md) · [Mitwirken](CONTRIBUTING.md)
