# Die Aufnahme von SkyUse

[![Blauer SkyUse-Rahmen mit Zeit, Wellenstand und aktiven Tasten](media/skyuse-poster.jpg)](media/skyuse-demo.mp4)

[MP4 öffnen oder herunterladen](media/skyuse-demo.mp4) · [Lokaler Player mit Kapiteln](media/index.html) · [Messdaten mit Prüfsummen](../paper/data/recording.json)

Der Clip zeigt eine durchgehende Runde im sichtbaren Chrome-Fenster. **29.370 Punkte, Welle 10, 15 Minuten und 52,054 Sekunden vom Startauftrag bis zur Zielerkennung.** SkyUse hat die Runde beim Erreichen der Welle pausiert. Das Erreichen der Welle ist das geprüfte Ziel. Der weitere Verlauf dieser Welle ist offen.

## Weitergeben

| Ziel | Praktisches Vorgehen |
|---|---|
| WhatsApp | Für die Originalqualität die MP4 als Dokument auswählen. Für die direkte Wiedergabe im Chat über die Galerie als normales Video senden. Der Dienst kann das Video erneut komprimieren. [WhatsApp-Hilfe](https://faq.whatsapp.com/759301289012856/?cms_platform=android) |
| GitHub | Die README enthält ein verlinktes Vorschaubild. Das funktioniert auch beim Klonen. Für einen abspielbaren Anhang in einem Issue oder einer Diskussion die Datei nach Freigabe über den Upload anhängen. Die 9,21 MB liegen unter der von GitHub für Videoanhänge im kostenlosen Tarif genannten Grenze von 10 MB. [GitHub zum Anhängen von Dateien](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/attaching-files) |
| LinkedIn | Die MP4 direkt im Videobeitrag auswählen. Bei erneuter Kompression kann die größere Masterdatei vorteilhaft sein. [LinkedIn zu Videoformaten](https://www.linkedin.com/help/linkedin/answer/a551346) |
| Eigene Seite | `docs/media/` als Verzeichnis bereitstellen. `index.html` enthält einen Player mit Sprungmarken. Alternativ genügt das Videoelement unten. |

Es fand kein Upload statt. Die Dateiprüfung erfolgte lokal. Die tatsächliche Darstellung nach einer Verarbeitung durch Drittanbieter wurde nicht geprüft.

**Für den sichtbaren Rahmen** die gesamte Breite im 16∶9-Format beibehalten. In einer Website passt `object-fit: contain` auch bei einem anderen Seitenverhältnis. Der mitgelieferte Player platziert die Bedienelemente außerhalb des Videos. Auf dem Smartphone sind feine Linien und die kleinen Originalbeschriftungen im Querformat am besten zu erkennen.

```html
<video controls playsinline preload="metadata" width="1920" height="1080"
       style="width:100%;height:auto;max-width:1920px"
       poster="docs/media/skyuse-poster.jpg"
       aria-label="SkyUse erreicht Welle 10 im sichtbaren Chrome-Fenster">
  <source src="docs/media/skyuse-demo.mp4" type="video/mp4">
  <a href="docs/media/skyuse-demo.mp4">SkyUse als MP4 herunterladen</a>
</video>
```

## Bild und Zeit richtig lesen

Oben links läuft die Zeit zwischen dem Auftrag zum Startklick und dem automatischen Erkennen des Ziels. Die Anzeige zeigt Zehntelsekunden und hält beim bestätigten Ziel an. Oben rechts ist die aus der Aufnahme abgelesene Welle vergrößert. Die Taste Esc im Status gehört zur aufgenommenen Bedienanzeige. Die Tasten unten stellen von SkyUse übergebene Eingaben mit kurzem Nachleuchten dar. Zwei leuchtende Richtungen können daher kurz aufeinanderfolgende Tastenwechsel zeigen. Es wurden keine physischen Benutzertasten für diese Einblendung aufgezeichnet.

Der Fensterstream hat das Spielfeld mit 1.536 × 754 Pixeln an den NVIDIA-Encoder geliefert. Systemleiste, Browserleisten, andere Fenster und Ton sind ausgeschlossen. SkyUse zeichnet den Rahmen und die Statusleiste als eigenständige Fenster. Für den Export erzeugt der originale Renderer diese beiden Ebenen aus den zeitgleich protokollierten Statuswechseln in der Ausgabegröße neu. Der Export hebt dunkle Linien an. Die Zeitanzeige, Kapitel und Tasten sind redaktionelle Ergänzungen. Die Echtzeitdatei enthält das ursprüngliche Fensterbild ohne diese Ebenen.

| Abgelesene Welle | Zeit im Kurzfilm | Zeitpunkt in der vollständigen Aufnahme |
|---:|---:|---:|
| 1 | 0:01,52 | 0:01,52 |
| 2 | 0:09,12 | 0:57,56 |
| 3 | 0:17,72 | 2:10,56 |
| 4 | 0:27,24 | 3:31,28 |
| 5 | 0:42,44 | 5:40,08 |
| 6 | 1:12,36 | 9:53,40 |
| 7 | 1:22,68 | 11:21,00 |
| 8 | 1:36,08 | 13:14,40 |
| 9 | 1:44,28 | 14:23,92 |
| 10 | 1:55,44 | 15:53,24 |

Die Zeitleiste beginnt mit der Erfassung des Startbildes. Der Startauftrag folgt nach 1,359 s. Die Bildanzeige von Welle 10 erscheint bei 953,24 s, die Steuerung meldet das Ziel bei 953,413 s. Die anschließende Prüfung bestätigt genau einen Treffer. Die Zeitmarken beziehen sich jeweils auf das erste sichtbare Videobild, nicht auf den späteren Prüfzeitpunkt.

## Technische Kontrolle

- Die Quelle enthält 23.925 Bilder auf einem Zeitraster von 25 Bildern pro Sekunde. Bei ausbleibendem neuen Fensterbild oder einer zeitlichen Lücke schreibt der Recorder das letzte Bild erneut. Er protokollierte 6.027 solcher Ausgaben. Die vollständige Videodauer beträgt 957,0 s einschließlich Vor- und Nachlauf. Die Eingabesteuerung hat davon unabhängig 31.711 aktuelle Bilder ausgewertet.
- Der Export enthält 2.980 Bilder bei 25 Bildern pro Sekunde. Die ersten 65 und die letzten 112 Bilder laufen in Echtzeit. Dazwischen verkürzt die gleichmäßige zeitliche Auswahl den Film um den Faktor 8,472351. Es gibt keine Sprünge zwischen Versuchen.
- Versand und Master verwenden H.264 High, `yuv420p`, 1.920 × 1.080 Pixel, BT.709 und eine vorangestellte MP4-Indexstruktur. Kein Ton. Die kleine Datei umfasst 9.212.362 Bytes. Alle 2.980 Bilder beider Ausgaben wurden dekodiert und verglichen. FFmpeg meldete SSIM 0,986677 und PSNR 43,92 dB. Diese Werte betreffen den Abstand zum Master und ersetzen keine visuelle Prüfung der Lesbarkeit.
- Als Belastungsprobe wurde die kleine Datei lokal auf 640 × 360 Pixel verkleinert und erneut als H.264 mit 380 kbit/s Zielrate codiert. Auf allen 2.980 Bildern blieb der blaue Saum an jeder Seite messbar. In jedem zwei Pixel breiten Randstreifen lag der mittlere Blauwert mindestens 94 Stufen über Rot auf einer Skala von 0 bis 255. Bei der Sichtprüfung von Start, Spiel und Ziel waren Zeit, Wellenstand und SkyUse-Anzeige auch in diesem Format erkennbar. Die kleinen Originaltexte im Spiel sind in dieser Auflösung schwer lesbar. Das ist eine eigene Simulation, kein Messwert eines Messengerdienstes.
- SHA-256 der kleinen MP4 ist `6e49fed06983410a08ffb369cd92ffa39653b666680d5e258b3de41f2c4393e3`. Die Prüfsummen der beiden anderen Fassungen, die Zeitabbildung und die 16 Steuerungsblöcke sind im [Protokoll](../paper/data/recording.json) hinterlegt.

[Wie sich die beiden Modellpfade unterscheiden](../README.de.md#belastungstest-mit-einem-sichtbaren-chrome-fenster) · [Methodik und Grenzen](../paper/README.md)
