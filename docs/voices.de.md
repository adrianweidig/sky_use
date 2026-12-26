# Eine Stimme für SkyUse auswählen

[**10 Stimmen in 31 Sprachen anhören**](https://adrianweidig.github.io/sky_use/voices.html?lang=de) · [Video mit Noah und Mira · 27 s](media/skyuse-voices-de.mp4) · [English](voices.md) · [Stimme in Live einstellen](live.de.md#aktivierungswort-und-antwort-einstellen)

SkyUse verwendet standardmäßig eine **Systemstimme**. Für einen natürlicheren Klang kannst du die zehn KI-Stimmen von **Supertonic 3** ausprobieren. Die Auswahl ändert nur die Sprachausgabe. Deine Spracherkennung und dein Aktivierungswort bleiben gleich.

## Eine Stimme in Studio ausprobieren

1. Öffne **Live** und wähle in **Nur Stimme** oder **Mit Bildschirm** die Schaltfläche **Stimme und Sprache**. Falls **Speichern und einrichten** erscheint, richte darüber die lokale Sprachunterstützung ein. Öffne anschließend den Dialog erneut.
2. Gib eine kurze **Antwort auf das Aktivierungswort** ein. Wähle **Nur die Antwort** oder **Antwort und Ergebnisse** und stelle die **Sprache der Antwort** ein.
3. Für die optionalen Stimmen klicke neben **Installierte Stimme** auf **KI-Stimmen …**. Lies die Bedingungen unter **OpenRAIL-M ↗**. Wenn du einverstanden bist, setze das Häkchen bei „Ich stimme der OpenRAIL-M-Lizenz zu.“ und wähle **Einrichten**. Deine bisherige Stimme bleibt ausgewählt.
4. Wähle unter **Installierte Stimme** eine Systemstimme oder ein Profil wie **Mira · KI-generierte Stimme**. Stelle **Sprechtempo** und **Lautstärke** ein. **Vorhören** spielt deine Antwort ab. Das Mikrofon bleibt aus.
5. Vergleiche mehrere Stimmen mit demselben Satz. Mit **Speichern** übernimmst du die Auswahl für beide Live-Ansichten. Die Mikrofonwahl gilt nur für die Sitzung. Wenn du zurückwechseln möchtest, wähle eine Systemstimme und speichere erneut.

In **Nur Stimme** bereitet SkyUse deine KI-Antwort beim Einschalten einmal vor, auch ohne [Schnellstart](live.de.md#schnellstart). Warte, bis das Mikrofon bereit ist. Die Antwort bleibt für diese Sitzung im Arbeitsspeicher.

Wähle zum Ausprobieren **Zugriff → Nur Entwurf** und bestätige **Einschalten**. Sage dein Aktivierungswort, warte die Antwort ab und diktiere einen kurzen Auftrag. Unter **Zuletzt gehört** prüfst du den erkannten Wortlaut. Mit **Esc** beendest du die Sitzung.

## Profile und Voraussetzungen für Supertonic 3

Du brauchst die [optionale Freefall-Erweiterung](installation.md#studio-und-lauschmodus-einrichten) mit ONNX Runtime. Der Prozessor deines Rechners erzeugt die Sprache lokal. SkyUse lädt den Antworttext dafür nicht hoch.

Jede der zehn Stimmen kann in [31 Sprachen](https://huggingface.co/supertone-oss-archive/supertonic-3#supported-languages) antworten. Wenn du das Antwortfeld leer lässt, hörst du die Standardbegrüßung in der gewählten Sprache. Deinen eigenen Text liest SkyUse so vor, wie du ihn eingibst. Die Sprache deiner Befehle und die Sprache der Oberfläche bleiben unabhängig davon. Für Chinesisch wählst du eine installierte Systemstimme.

| F-Profile | M-Profile |
| --- | --- |
| F1 · Alva | M1 · Mats |
| F2 · Juna | M2 · Finn |
| F3 · Livia | M3 · Theo |
| F4 · Nele | M4 · Elias |
| F5 · Mira | M5 · Noah |

Die Namen in Studio bezeichnen feste Stimmprofile. Sie ahmen keine bestimmte Person nach.

**Lies vor der Installation die [OpenRAIL-M-Lizenz](https://huggingface.co/supertone-oss-archive/supertonic-3/blob/aafc6e32416a594460b32413efc49d7fe4ce6d46/LICENSE).** Wenn andere zuhören, kennzeichne die Sprachausgabe deutlich als KI-generiert. Für eine Vorführung eignet sich der Hinweis „Diese Stimme wurde mit KI erzeugt.“ [Supertone hat das Projekt archiviert](https://github.com/supertone-oss-archive/supertonic#readme) und bietet keine weiteren Updates, Sicherheitskorrekturen oder Unterstützung an.

SkyUse prüft 17 Dateien aus dem [Archiv auf Hugging Face](https://huggingface.co/supertone-oss-archive/supertonic-3/tree/aafc6e32416a594460b32413efc49d7fe4ce6d46) im Unterordner `voices` deines SkyUse-Datenordners. Der vollständige Download umfasst rund 401 MB (401.291.751 Byte). Nach deiner Zustimmung kann die Einrichtung vorhandene Dateien erneut prüfen und verwenden.

## Befehle im Terminal

Bei unerwarteten Stimmdateien lässt die Einrichtung die Dateien unverändert. Prüfe den Unterordner `voices/supertonic-3-3cadd1ee6394` im SkyUse-Datenordner. Wenn du ihn zuordnen kannst und die Stimmen neu laden möchtest, schließe SkyUse, verschiebe diesen Ordner an einen anderen Ort und starte die Einrichtung erneut. Fehlt die lokale Sprachfunktion, richte diese zuerst ein.

Mit `skyuse voice --list` siehst du die verfügbaren Stimmen. Die Liste, die Statusabfrage und die Diagnose installieren nichts. Wenn du die Lizenz akzeptierst, kannst du die Stimmen auch im Terminal einrichten.

```sh
skyuse voice --install-voices --accept-openrail
```

Im Terminal verwendest du die Profilkennung. Dieses Beispiel spielt eine kurze Antwort mit der Stimme F5 ab.

```sh
skyuse voice --preview --voice-name "Supertonic 3 F5" --voice-language de --acknowledgement "Ich höre zu."
```

## Verfügbare Antwortsprachen

| | | | |
| --- | --- | --- | --- |
| Arabisch · ar | Bulgarisch · bg | Dänisch · da | Deutsch · de |
| Englisch · en | Estnisch · et | Finnisch · fi | Französisch · fr |
| Griechisch · el | Hindi · hi | Indonesisch · id | Italienisch · it |
| Japanisch · ja | Koreanisch · ko | Kroatisch · hr | Lettisch · lv |
| Litauisch · lt | Niederländisch · nl | Polnisch · pl | Portugiesisch · pt |
| Rumänisch · ro | Russisch · ru | Schwedisch · sv | Slowakisch · sk |
| Slowenisch · sl | Spanisch · es | Tschechisch · cs | Türkisch · tr |
| Ukrainisch · uk | Ungarisch · hu | Vietnamesisch · vi | |

Mit `python tools/voice_check.py --full` in der Python-Umgebung der Erweiterung lässt sich die Sprachausgabe aus dem Repository prüfen. Der Test erzeugt jede Begrüßung mit allen Stimmen und die festen Statusmeldungen mit Noah. Er prüft die Audiosignale im Arbeitsspeicher. Aussprache und Übersetzungsqualität musst du beim Anhören beurteilen.

Im [Hörvergleich](voices.html) hörst du KI-generierte Standardbegrüßungen. Die Wellenformen zeigen die Spitzenpegel der komprimierten MP3-Dateien. Mit FFmpeg und dem Stimmenpaket kannst du sie über `python tools/voice_gallery.py neue-proben` in einem neuen Ordner selbst erzeugen.

## Prüfung der Sprachausgabe

Die [713 Messwerte](data/voice-check.json) stammen aus dem [Quellstand 4.3.0](https://github.com/adrianweidig/sky_use/commit/a64982f43e80549063260fa53fcaa17267a535de) unter Windows auf ARM64. In jedem der 310 Fälle für eine Begrüßung und 403 Fälle für eine weitere Rückmeldung entstand ein hörbares Signal im Speicher. Die Erzeugung der ersten Begrüßung dauerte 2,80 Sekunden. Bei den übrigen 309 Begrüßungen lag der Median mit geladenem Modell bei **404 ms**.

Der Test lief auf der CPU mit vier Threads und sechs Verfeinerungsschritten. Er prüfte Dauer, Spitzenpegel und Format jeder Kombination einmal. Alle Signale entstanden aus festen Texten in Mono bei 44,1 kHz. Das Mikrofon blieb aus. Eine muttersprachliche Prüfung aller Texte und Stimmen steht aus.

## Wann die Stimme antwortet

Auf einem Windows-Rechner mit ARM64-Prozessor dauerte die erste Erzeugung einer Antwort einschließlich Modellstart 2,14 Sekunden. Über die zehn KI-Profile lag der Median für „Ja, Sir.“ bei 306 ms Rechenzeit und 666 ms Sprechdauer. SkyUse erzeugte pro Profil vier deutsche Sätze mit dem voreingestellten Tempo. Nach dem ersten Satz war das Modell bereits geladen.

Mit Noah und Parakeet V3 ohne eingelerntes Wort verlagerte sich die Wartezeit auf den Start. Bis zur ersten Eingabe vergingen 4,98 statt 0,01 Sekunden. Nach dem Aktivierungswort war der Ton beim ersten Mal nach 0,93 statt 4,00 Sekunden eingeplant, beim zweiten Mal nach 0,90 statt 1,45 Sekunden. Beide Versionen liefen je einmal unter Windows auf ARM64 mit künstlicher Sprache und simulierter Ausgabe. Mikrofon und Lautsprecher waren an der Messung unbeteiligt.

In einem einzelnen Test mit Mira und einem künstlich gesprochenen Aktivierungswort dauerte die Vorbereitung mit Ausgabegerät 2,53 Sekunden. Danach war der erste Ton 155 ms nach Wortende eingeplant. Der echte Ausgang erhielt nur Stille. Wie schnell du die Antwort tatsächlich hörst, hängt auch von deiner Stimme und deinem Audiogerät ab. [Technische Details](voices.md#what-the-delay-means)
