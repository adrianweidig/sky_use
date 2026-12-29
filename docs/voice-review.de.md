# SkyUse 4.7.3 – Sprachverarbeitung und Bedienung

## Plan und Ausgangslage

1. Die bestehende Freefall-Laufzeit, das akustische Profil, die lokale Modellsuche und beide Installationswege prüfen.
2. Offene Voice-Projekte auf kurze Sprachäußerungen, Pausenerkennung, Windows-Eignung und die Trennung von Code und Modellen vergleichen.
3. Das Puffern und die Impulserkennung verbessern. Das gespeicherte Stimmprofil, die Freigaben und die Erkennungsschwelle beibehalten.
4. Entscheidungsmodelle separat von Planern anbieten, seltene Einstellungen einklappen und Plugin, Studio und Voice einzeln installierbar machen.
5. Mit lokalen Sprachbeispielen, neutralen Modellantworten und isolierten Installationen prüfen.

Der alte Puffer hielt zehn Audiopakete vor, nach einem erkannten Dauergeräusch sechzehn. Bei 10 ms pro Paket blieben 100 bzw. 160 ms, bei 30 ms bereits 300 bzw. 480 ms. Dieselbe Sprachaufnahme fiel bei kleinen Paketen mit Lüftergeräusch und Brummen durch. Außerdem zählte gleichmäßiges Grundrauschen nach einem kurzen Impuls zur Sprachdauer. Im Setup war Studio fest vorgegeben. Die Suche nach Planern schloss ausdrücklich als Decision bezeichnete Modelle aus.

## Quellen und Konsequenzen für SkyUse

| Projekt | Was sich daraus für SkyUse ergibt |
| --- | --- |
| [OpenWhispr](https://github.com/OpenWhispr/openwhispr) | Die MIT-lizenzierte Desktopanwendung verwendet unter anderem lokale Parakeet- und Whisper-Modelle. Ein Wechsel der ganzen Anwendung würde die Abgrenzung kurzer Wörter nicht gezielt lösen. |
| [Silero VAD](https://github.com/snakers4/silero-vad) und [Segmentierung](https://github.com/snakers4/silero-vad/blob/master/src/silero_vad/utils_vad.py) | Der MIT-lizenzierte Sprachaktivitätsdetektor behandelt Zeitränder und die Mindestpause getrennt. SkyUse berechnet den Vorlauf über die Samplezahl. Der vorhandene Pausenschutz bleibt bestehen. |
| [WebRTC-VAD-Beispiel](https://github.com/wiseman/py-webrtcvad/blob/master/example.py) und [RealtimeSTT](https://github.com/KoljaB/RealtimeSTT/blob/master/RealtimeSTT/audio_recorder.py) | Beide zeigen, wie vor dem erkannten Sprachbeginn gepuffertes Audio erhalten bleibt. Das schützt leise Anlaute. Der Puffer bleibt auf die aktuelle Äußerung begrenzt. |
| [openWakeWord](https://github.com/dscripka/openWakeWord) | Unter Windows nutzt das Projekt ONNX Runtime. Der Schwerpunkt der mitgelieferten Spracherkennung liegt auf Englisch. SkyUse behält die vorhandene optionale Prüfung für passende Modelle und das frei gewählte Aktivierungswort. |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | Die Apache-2.0-Bibliothek unterstützt Offline-Schlüsselworterkennung und Sprachaktivität. Die vorhandene optionale Anbindung bleibt bestehen. Für externe Modellgewichte sind deren eigene Lizenzen und Zielsprachen zu prüfen. |

Für diese Änderung wurden keine fremden Modellgewichte, neuen Sprachdienste oder zusätzlichen Audiobibliotheken eingebunden. Die Verfahren wurden für die vorhandene lokale Verarbeitung umgesetzt. Die Einschränkungen der einzelnen Modellpakete gelten unabhängig von der Lizenz des zugehörigen Quellcodes.

## Ergebnis mit reproduzierbaren Sprachbeispielen

Der Test verwendet das gesprochene Wort aus der Freefall-Datei `voice-bench/scroll.wav`. Fünf leicht veränderte Varianten derselben Aufnahme bilden das Testprofil. Dem Prüfsignal werden sechs Sekunden Vorlauf und jeweils ein Störgeräusch mit −42 dBFS hinzugefügt.

| Geräusch | 10 ms | 30 ms | 60 ms | 100 ms |
| --- | --- | --- | --- | --- |
| Brummen | erkannt | erkannt | erkannt | erkannt |
| Lüfter | erkannt | erkannt | erkannt | erkannt |
| Weißes Rauschen | abgewiesen | abgewiesen | abgewiesen | abgewiesen |

Sechs andere Clips mit Lüftergeräusch wurden in vier Paketgrößen geprüft. Keiner der 24 Durchläufe löste die Aktivierung aus. Die Aufnahmen umfassen ein anderes Wort, drei Stoppsignale, Husten und Stille. Diese Ergebnisse beschreiben die Testdateien. Für eine Trefferquote im Alltag fehlen unabhängige Sprecher, echte Mikrofone und unterschiedliche Räume.

Für die Wiederholung eignet sich die Voice-Umgebung mit einem lokalen Freefall-Git-Spiegel am in `tools/freefall/pin.json` angegebenen Stand.

```powershell
python -B test/wake_replay.py --source <Freefall-Git-Spiegel>
```

## Bedienung und Bestätigungen

Im Dialog für das Entscheidungsmodell steht der Name in der Auswahlliste. Die Serveradresse hat eine eigene Zeile. Gleiche Modellnamen können schon vor der Auswahl anhand des Hosts und Ports unterschieden werden. Dieses Layout folgt den Windows-Empfehlungen für [einzeilige Auswahlfelder](https://learn.microsoft.com/en-us/windows/apps/design/controls/combo-box) und [visuelle Gruppierung durch Abstände und Schrift](https://learn.microsoft.com/en-us/windows/apps/design/basics/content-basics). In weiteren Ansichten ersetzen aussagekräftige Beschriftungen, eigene Zeilen und verständliche Kurzsätze frühere Trennpunkte.

Eine Neuinstallation kann die gemeinsame Laufzeit separat nach Freigabe beziehen. Weitere Downloads hängen von der Komponentenauswahl ab. Die Zustimmung gilt für die angezeigte Auswahl. Zurückgehen oder eine Änderung erfordern eine neue Bestätigung. Der isolierte ARM64-Test nutzte eine lokale Python-Testkopie und den Paketcache. Die Prüfung deckte das Ablehnen, eine falsche Prüfsumme, die Bereitstellung im Benutzerordner sowie Plugin und Voice ab. Für den Modellstatus wurden Testdateien mit passender Größe verwendet. Ein vollständiger Online-Durchlauf auf einem fabrikneuen Windows-System steht aus.

[Installation, Agenten und Modellwahl](installation.md)
