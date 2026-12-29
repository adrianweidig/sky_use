# Hintergrundbedienung unter Windows prüfen

Messung vom 28. Dezember 2026 mit der lokalen Korrektur von SkyUse 4.7.3 unter Windows ARM64. Der native Windows-Client hatte die SHA-256-Prüfsumme `C3FFD3A89FFA05AAE0F5B9B088B8BDE42A871BB2D79B80B760834AD73FE46CF5`. Der Test lief in eigenen Fenstern und einem getrennten Chromium-Profil. Der Versuchsaufbau enthält keine persönlichen Programme oder Konten.

## Lokale Schrittfolge vom 28. Dezember 2026

Ein weiterer Versuch nutzte ein [eigenes Win32-Fenster](../test/flow_panel.py), einen nachgebildeten Öffnen-Dialog in einem zweiten Prozess und die ARM64-Streambibliothek mit Prüfsummenanfang `4408AF2AFA9D`. Der [Hintergrundhelfer](windows-flow.md) führte alle drei Schritte innerhalb einer Sitzung ohne neue Modellaufrufe aus. Die Messung umfasst keine echte Nachricht, keinen externen Upload und keinen Versand.

| Schritt | Bestätigung der Aktion | Erstes neues Bild nach der Bestätigung |
| --- | ---: | ---: |
| Schaltfläche im Testfenster | 61 ms | 178 ms |
| Öffnen des Testdialogs | 60 ms | 308 ms einschließlich Dateiauswahl |
| Mehrzeiliger Entwurf | 123 ms für den gesamten Schritt | im Gesamtwert enthalten |

Der Aufruf dauerte insgesamt 3,314 s. Darin enthalten waren 1,836 s bis zur ersten Zielauswahl einschließlich des Clientstarts. In einem früheren Versuch lagen die beiden Wartezeiten bis zum neuen Bild bei 1.271 und 1.179 ms. Die Werte stammen aus je einem Durchlauf mit unterschiedlichen Builds. Sie belegen weder eine typische Reaktionszeit noch die Bildrate des Desktops.

Das Testfenster bestätigte eine Dateiauswahl. Eine unabhängige Abfrage des Eingabefelds bestätigte die vollständigen 358 Zeichen in 26 Zeilen einschließlich Leerzeile, Unicode und Codeblock. Die Statuszeile des Testfensters reagierte dabei nicht auf die erwartete Änderungsmeldung. Das Testprogramm prüft den Wert jetzt zusätzlich direkt. Die vollständige Schrittfolge wurde damit noch nicht erneut am Desktop durchgeführt.

Bei der anschließenden Kontrolle meldete die Lesesitzung einen manuellen Stopp. Eine im selben Aufruf schon eingeplante Schutzprobe sah das belegte Feld und brach mit `draft_not_empty` und `attempted=false` ab. Der Feldinhalt blieb unverändert. In der weiterentwickelten Fassung kann der Helfer die Schrittfolge explizit an die Lesesitzung binden. Simulierte Tests prüfen den Abbruch vor dem ersten Eingabeversuch bei Stopp, Ausfall oder Zielwechsel sowie das Verwerfen wiederholt übermittelter Bilder.

Bei WebView2 wurden die Lesbarkeit der eingebetteten Ziele und die Begrenzung auf das richtige Fenster geprüft. Ungeprüft bleiben das Schreiben in einen echten eingebetteten Editor und der Versand an einen realen Empfänger. Die Erkennung des fertigen Downloadlinks wurde mit synthetischen Bedienelementen geprüft.

## Getrennter Windows-Gast

Der [Offline-Grafiktest](../test/warp_device.cpp) erstellte unter Windows ARM64 ein WARP-Gerät, die WinRT-Verbindung und den Skalierungs-Shader. Alle vier künstlichen Bildpunkte ließen sich unverändert zurücklesen. Eine Zugriffsverweigerung und ein verlorenes Grafikgerät lösten im Test keine weiteren Geräteversuche aus. Die [Testumgebung](windows-isolation.md) ist vorbereitet. Der Fenstertest im Gast, ein unabhängiger Zeiger und die Reaktion bei getrenntem Gastfenster sind dadurch noch nicht geprüft.

## Ergebnis am Gerät

Bei allen vier Eingaben meldete der Hintergrundbefehl `effect_verified=true`. Eine getrennte Lesesitzung bestätigte anschließend das jeweilige Ziel. Die Fenster selbst zählten die ausgelösten Ereignisse und meldeten keine Aktivierung.

| Szenario | Unabhängig geprüft | Übergabe und Bestätigung der Eingabe | Erstes neues Bild danach | Gesamter Aufruf |
| --- | --- | ---: | ---: | ---: |
| Win32, zwei Schaltflächen mit identischem Text | Nur rechte Schaltfläche einmal ausgelöst, „Second option“ erschien | 46 ms | 62 ms | 2,43 s |
| Win32, verzögertes Ergebnis | Eine Anforderung, erst „Working“, dann „Report ready“ | 43 ms | 89 ms | 4,07 s |
| Win32, Eingabefeld | „Café 17“ genau einmal eingetragen, „Entry accepted“ erschien | 43 ms | 72 ms | 1,77 s |
| WPF, zwei Fenster eines Prozesses | Nur Fenster A reagierte einmal, „Compact view“ erschien | 62 ms | 77 ms | 1,77 s |

Die Zeiten sind Einzelmessungen. Der gesamte Aufruf umfasst den Programmstart, die Fensterauswahl, die Prüfung der Wirkung und das Beenden des Helfers. Die zusätzliche Kontrolle durch die Lesesitzung erfolgte danach. Beim ersten Szenario wartete die Vorfassung nach der Eingabebestätigung 1.098 ms auf das nächste Bild. Der gesamte Aufruf dauerte damals 2,80 s. Beim verzögerten Ergebnis wartet das Testprogramm absichtlich 1,65 s. Ein neues Bild allein belegt den Erfolg noch nicht.

Ein früher Win32-Versuch endete beim Erkennen einer Aktivierung. Für geeignete klassische Schaltflächen prüft der Client jetzt das Windows-Steuerelement und übermittelt eine einzelne Schaltflächenbenachrichtigung an das zugehörige Elternfenster. Eine Anwendung kann als Reaktion auf einen Befehl weiterhin selbst einen Dialog öffnen oder den Fokus wechseln.

## Ablauf zum Nachstellen

1. Den [Ablauf für ein Windows-Fenster](control.md#ein-windows-fenster-ohne-fokuswechsel-bedienen) mit einer Studio- oder Voice-Installation verwenden. Pro Testprogramm ein eigenes leeres temporäres Verzeichnis anlegen. Nur die eigens gestarteten Testfenster auswählen.
2. [Win32-Testfenster](../test/background_panel.py) mit Python starten und den Verzeichnispfad als einziges Argument übergeben. Für „Same label“ die rechte Schaltfläche anhand von `role` und `box` aus der aktuellen Abfrage wählen. Bei „Prepare report“ das verzögerte Endergebnis erwarten. Für „Project name“ eine UTF-8-Zeile mit `--type` übergeben und den Feldwert lokal prüfen lassen.
3. [WPF-Fensterpaar](../test/background_pair.cs) als Windows-Anwendung mit WindowsBase, PresentationCore, PresentationFramework, System.Xaml und UIAutomationTypes übersetzen. Die Anwendung mit dem zweiten Verzeichnispfad starten. „Compact layout“ ausschließlich in A auslösen. Die Beschriftung allein unterscheidet die beiden Fenster nicht.
4. `--timings` für die Zeitmessung verwenden. Vor jedem Schritt `success_label` passend zum Ziel setzen. Nach dem Schritt mit `skyuse_observe`, `verify_goal=true` und `timeout_ms=3000` prüfen und die eigene Sitzung schließen. Die Zähler in `result.json` vergleichen. Bei unklarer Wirkung keine Eingabe wiederholen. Zum Schließen eine leere Datei namens `stop` im jeweiligen Testverzeichnis anlegen. Beide Programme haben außerdem eine Zeitbegrenzung.

## Aktivierungswort und Berechtigungen

SkyUse kann eine gleichmäßige, leise Geräuschkulisse zu Beginn der Aufnahme als Ruhepegel erkennen. Die Prüfung betrachtet nur die erste Sekunde des Abschnitts. Bei erkanntem Dauergeräusch hält SkyUse für den nächsten Wortanfang sechs zusätzliche Audiopakete im Arbeitsspeicher. Bei 30 ms pro Paket entspricht das 180 ms zusätzlichem Vorlauf. Ein Wechsel im Klangspektrum verhindert das Zurücksetzen. Für die spätere Rauschdämpfung müssen Anfang und Ende der Aufnahme einen ähnlichen ruhigen Hintergrund haben. Der Klangvergleich verlangt bei gefilterten Aufnahmen einen um zehn Prozent geringeren Abstand zum Muster. Der erste Spracherkenner erhält weiter den Originalton. Die zweite Erkennung darf nur eine neue Gesprächsrunde anfordern.

In einem künstlichen Signal stieg die gemessene Länge durch Brummen von 41 auf 85 Analysefenster. Mit Filter waren es wieder 41. Für die zweite Prüfung wurden vorhandene Freefall-Sprachbeispiele aus der in [pin.json](../tools/freefall/pin.json) verzeichneten Revision lokal im Speicher verarbeitet. Die Sprachprobe folgte jeweils auf sechs Sekunden simuliertes Hintergrundgeräusch bei −42 dBFS. Vor der Korrektur kam in allen drei Fällen kein verwendbarer Abschnitt zum Vergleich.

| Geräusch | Erkannter Abschnitt einschließlich Pausen | Klangvergleich nach der Korrektur |
| --- | ---: | --- |
| Brummen | 1.350 ms | Treffer |
| Lüfterähnliches Rauschen | 1.320 ms | Treffer |
| Weißes Rauschen | 1.320 ms | Abgewiesen |

Keines der sechs Gegenbeispiele löste aus. Dazu gehörten eine andere Äußerung, Stopp-Beispiele in drei Sprachen, Husten und Stille. Der [Wiederholungstest](../test/wake_replay.py) verwendet für das Muster und die positive Probe veränderte Fassungen derselben Quelldatei. Damit lässt sich der Fehler nachstellen. Eine Erkennungsquote für Menschen oder Headsets lässt sich daraus nicht ableiten.

```powershell
& $companionPython -I -B -X utf8 test/wake_replay.py --source $freefallGit
```

Die Sprachleiste zeigt die beim Start bestätigte Freigabe. **Nur Entwurf** übernimmt Text. **Vollzugriff** kann unter Windows nach der Freigabe für diese Sitzung unter anderem Apps öffnen. Die Prüfungen decken den Moduswechsel, das Verhindern nachträglicher Rechteerweiterungen und die Abmessungen der nicht eingeblendeten Leiste auf Deutsch und Englisch ab. Das [Live-Handbuch](live.de.md#einschalten-und-beenden) erläutert die Freigaben und die Diagnosecodes.

## Browser und KI

Im [Chromium-Test](../test/browser_e2e.py) erzeugten die Texteingabe „Résumé · 10 €“ und das Speichern jeweils genau ein Ereignis. Das zusätzliche Kontrollkästchen blieb unverändert. Der Leser ließ verdeckte, deaktivierte und vertrauliche Felder aus. Ein doppeltes Ziel nach 210 ausgeblendeten Elementen und ein neu geladenes Dokument mit derselben Adresse wurden abgewiesen.

Der Test benötigt Python mit Playwright und installiertem Chromium. Die beiden Parameter verweisen auf die Python-Programme der installierten Erweiterung und Pipeline.

```powershell
python -I -B -X utf8 test/browser_e2e.py --companion $companionPython --reader-python $pipelinePython
```

[Vision](../test/test_local_vision.py) und [Anbieterwahl](../test/test_provider_routes.py) wurden mit künstlichen Bildern und simulierten Dienstantworten geprüft. Die fünf ausgewählten Fälle decken die Vorschau ohne Markierungen, die Bildfreigabe, getrennte Text- und Bildanfragen an Gemini, Codex ohne Steuerwerkzeuge und den begrenzten Bildausschnitt im Probelauf ab. Die Prüfung umfasst keine echten Konten, Spracherkennung oder allgemeine Freigabe für beliebige Anwendungen.
