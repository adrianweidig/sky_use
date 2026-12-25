# SkyUse

[![Aktuelle Version](https://img.shields.io/github/v/release/adrianweidig/sky_use?label=SkyUse&color=ff80bb&labelColor=212537)](https://github.com/adrianweidig/sky_use/releases/latest) [![Plattformtests](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml/badge.svg?branch=main)](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml)

**Wähle ein Fenster und gib SkyUse einen Auftrag.** SkyUse verfolgt das Fenster live auf deinem Rechner. Mit deiner Freigabe klickt es auf Schaltflächen, trägt Text ein und prüft, ob das gewünschte Ergebnis sichtbar ist. Nutze Studio eigenständig oder verbinde Codex, Claude Code oder Hermes über MCP. Mit **Esc** stoppst du die Sitzung.

[**SkyUse 4.2.1 herunterladen**](https://github.com/adrianweidig/sky_use/releases/download/v4.2.1/SkyUse-4.2.1.pyz) · [Download prüfen](docs/distribution.md#check-before-opening) · [Installation](docs/installation.md) · [Handbuch](docs/handbook.de.md) · [llms.txt](https://adrianweidig.github.io/sky_use/llms.txt) · [English](README.md)

[![32 Sekunden SkyUse Live ansehen. Im Testfenster tippt SkyUse „Launch day“, klickt auf „Save note“ und findet „Saved“.](docs/media/skyuse-workflow.svg)](https://adrianweidig.github.io/sky_use/media/skyuse-live.mp4)

[**Live-Test · 32 s**](https://adrianweidig.github.io/sky_use/?lang=de#film) · [Rundgang · 48 s](https://adrianweidig.github.io/sky_use/?lang=de&video=tutorial#film) · [Stimme · 32 s](https://adrianweidig.github.io/sky_use/?lang=de&video=voice#film) · [Spieltest · 1:59](https://adrianweidig.github.io/sky_use/?lang=de&video=game#film)

## Dein erstes Ergebnis in Studio

Du brauchst **Python 3.13 mit Tk**. Prüfe vorab die [Systemvoraussetzungen](docs/platforms.md). Unter Wayland kannst du den Desktop nur beobachten. Starte das Setup im Downloadordner.

| Windows | macOS und Linux |
| --- | --- |
| `py -3.13 SkyUse-4.2.1.pyz` | `python3.13 SkyUse-4.2.1.pyz` |

1. Wähle **Installieren**. Das Setup lädt die benötigten Pakete herunter. Studio ist enthalten.
2. Wähle **Studio öffnen**, drücke **F1** und klicke auf **Beispiel einsetzen → Prüfen**.
3. Jetzt erscheint **Suchtreffer · Sky Notes**. Das [Tutorial](docs/studio.de.md#in-sechs-schritten-üben) verwendet Beispieldaten. Es braucht kein Modell und greift auf keine anderen Fenster zu.

**Dein Agent ist schon verbunden?** Schreibe in einer neuen Sitzung „Rufe `skyuse_status` auf und nenne mir die installierte Version.“ Zum reinen Beobachten dient `access=observe`. Teile [Bildausschnitte](docs/vision-marks.md) nur mit vertrauenswürdigen Clients und Anbietern.

| Was du vorhast | Passende Anleitung |
| --- | --- |
| Eine Schaltfläche finden oder einen Auftrag diktieren | [Live](docs/studio.de.md#live-begleitung) · [Lauschmodus](docs/live.de.md#lauschmodus) · [Wort einlernen](docs/live.de.md#schnellstart) · [10 Stimmen anhören](https://adrianweidig.github.io/sky_use/voices.html?lang=de) · [Einrichten](docs/voices.de.md) |
| Zusatzfunktionen kennenlernen | [Freefall](docs/freefall-coverage.md) · [Prüfprotokoll](https://adrianweidig.github.io/sky_use/freefall.html?lang=de) |
| Einen Auftrag freigeben oder parallel beobachten | [Berechtigungen](docs/control.md#aufträge-selbstständig-ausführen) · [Sitzungen](docs/sessions.md) · [Statusanzeige](docs/companion.md) |
| Programme finden und Einstellungen merken | [Lernmodus](docs/learning.md) · [Lokaler Speicher](docs/memory.de.md) |
| Einen Agenten oder ein Modell verbinden | [MCP-Clients](docs/mcp-clients.md) · [Modelle](docs/models.md) · [Kosten](docs/costs.md) |

## Was die Tests zeigen

Im [Live-Test](docs/live-evidence.md) speichert SkyUse eine Notiz in einem Testfenster auf einem isolierten Linux-ARM64-Desktop. Die lokale Texterkennung findet danach die Meldung **Saved**. [Ereignisdaten](paper/v41/live-trial.json) · [Den Versuch ohne Modell wiederholen](docs/live-evidence.md#reproduce-the-recording)

| Versuch | Ergebnis und Grenzen |
| --- | --- |
| [Klick und Folgeabfrage unter Windows](paper/data/desktop.json) | Im Median **127,8 ms** mit SkyUse **3.2** und **271,5 ms** mit Computer Use. Die 14 Messpaare auf einem Rechner schließen die Denkzeit des Agenten aus. [Direktvergleich](docs/handbook.de.md#skyuse-und-computer-use-im-direkten-vergleich) |
| [Parallelität und Reaktionszeit in 4.1](paper/v41/concurrency.pdf) | Von fünf Varianten auf einem ARM64-Rechner hatten Einzelanfragen die kürzeste Antwortzeit im Median (**144 ms**). Bei acht parallelen Anfragen lieferte das lokale Textmodell **16,42 Antworten/s**. [Daten und Auswertung](paper/v41/README.md) |
| [Aktivierungswort · PDF](paper/v42/wake-words.pdf) | **178 ms** bis zum geschätzten Antwortbeginn im Median, mit synthetischen Stimmen und ohne Audiogeräte. Zwei Zifferntests mit menschlichen Stimmen ergaben 167–218 Treffer bei je 260 Proben und 3–6 Fehlaktivierungen bei je 2.340 anderen Ziffern. [Sprachmodelle](paper/v42/README.md) |

Die Zeiten beziehen sich auf einzelne Arbeitsschritte. [Whitepaper](paper/main.pdf) · [Forschungsdaten](paper/README.md) · [Testergebnisse](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml)

SkyUse ist ein eigenständiges Projekt und enthält ausgewählte Teile von [Freefall](https://github.com/walidboulanouar/freefall) unter der [MIT-Lizenz](vendor/freefall/LICENSE).

[Aktuelle Version](https://github.com/adrianweidig/sky_use/releases/latest) · [Updates](docs/updates.md) · [Sicherheitsprüfung](docs/security-review.md) · [Fehler vertraulich melden](SECURITY.md) · [Mitwirken](CONTRIBUTING.md)
