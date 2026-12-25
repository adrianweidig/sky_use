# SkyUse

[English](README.md) · [Handbuch](docs/handbook.de.md) · [Installation](docs/installation.md) · [Modelle](docs/models.md) · [Messwerte](docs/handbook.de.md#skyuse-und-computer-use-im-direkten-vergleich)

**Öffne Studio oder nutze SkyUse in Codex, Claude Code oder Hermes.** Wähle ein Fenster, beschreibe den Auftrag und nenne das sichtbare Ziel. SkyUse verfolgt das Fenster, bewegt die Maus, tippt und prüft das Ergebnis. Mit **Esc** stoppst du die Steuerung.

[![SkyUse im Live-Test mit einem neutralen Fenster](docs/media/skyuse-live.png)](https://adrianweidig.github.io/sky_use/?lang=de#film)

[Live-Test · 32 s](https://adrianweidig.github.io/sky_use/?lang=de#film) · [Rundgang · 48 s](https://adrianweidig.github.io/sky_use/?lang=de&video=tutorial#film) · [Spieltest · 1:59](https://adrianweidig.github.io/sky_use/?lang=de&video=game#film)

## Loslegen

1. [Setup herunterladen](https://github.com/adrianweidig/sky_use/releases/download/v4.1.1/SkyUse-4.1.1.pyz) und [Herkunft prüfen](docs/distribution.md).
2. Mit Python 3.13 und Tk starten. Unter Windows lautet der Befehl `py -3.13 SkyUse-4.1.1.pyz`, unter macOS oder Linux `python3.13 SkyUse-4.1.1.pyz`.
3. Clients auswählen, Studio öffnen und den [Rundgang](docs/studio.de.md) starten.

| Aufgabe | Hilfe |
| --- | --- |
| Programme finden | [Lernmodus](docs/learning.md) · [Lokaler Speicher](docs/memory.de.md) |
| Einen Auftrag freigeben | [Ziele und Berechtigungen](docs/control.md#aufträge-selbstständig-ausführen) |
| Mit mehreren Clients arbeiten | [Eine Steuerung, mehrere Beobachter](docs/sessions.md) · [Statusanzeige](docs/companion.md) |
| Freefall-Funktionen nutzen | [Umfang](docs/freefall-coverage.md) · [Prüfprotokoll](https://adrianweidig.github.io/sky_use/freefall.html?lang=de) |

[Whitepaper](paper/main.pdf) · [Parallelität und Reaktionszeit](paper/v41/concurrency.pdf) · [Sicherheitsprüfung](docs/security-review.md) · [Fehler vertraulich melden](SECURITY.md)
