# Welche Parallelität passt zum Auftrag?

## Acht Entscheidungen auf einmal

Für eine einzelne Entscheidung war die serielle Abfrage schneller. Die erste Antwort stand im Median nach **106 ms** bereit. Brauchte SkyUse alle acht Antworten, half die parallele Abfrage in jeder der 20 Vergleichsrunden. Der Median für alle acht Antworten sank von **834 auf 600 ms**.

| Messgröße | Nacheinander | Acht parallel |
| --- | ---: | ---: |
| Erste verfügbare Antwort, Median | 105,9 ms | 599,6 ms |
| Alle acht Antworten, Median | 833,7 ms | 599,6 ms |
| Alle acht Antworten, 95. Perzentil | 881,9 ms | 771,4 ms |
| Vollständige Runden in einer Sekunde | 19 von 20 | 19 von 20 |
| Richtige Antworten innerhalb einer Sekunde | 154 von 160 | 152 von 160 |
| Richtige Antworten insgesamt | 160 von 160 | 160 von 160 |

Getestet wurde ein lokaler NVIDIA-Dienst mit Nemotron 3.5 Decision 8B NVFP4 auf einem Windows-ARM64-Rechner. Die parallele Variante lieferte alle Antworten zusammen aus. Nur die erste Runde überschritt bei beiden Verfahren die Sekunde. Je 40 Mal fehlte ein passendes Ziel oder es gab mehrere. In allen 80 Fällen pro Verfahren unterblieb die Auswahl.

Der Test mit SkyUse 4.3.0 verwendete künstliche Textaufgaben. Aufnahme, Bilderkennung und Klicks waren ausgeschlossen. Fasse unabhängige Fragen zusammen, wenn du alle Antworten brauchst. Hängt der nächste Schritt von der Wirkung einer Aktion ab, prüfe zuerst den aktuellen Zustand.

[Versuchsaufbau und Befehl](benchmark-issues.md#decision-model-comparison) · [Einzelwerte](../benchmarks/results/windows-decisions-8.json)

## Zielpfad mit 25 Alternativen

SkyUse 3.5 löste im isolierten Linux-ARM64-Test unter Xvfb und Openbox mit einem Aufruf 25 aufeinanderfolgende OCR-Klicks in 6,959 Sekunden aus. Die Reihenfolge der sichtbaren Schaltflächen war der Reihenfolge im Plan entgegengesetzt. Die Tk-Anwendung registrierte 25 Treffer und keinen Fehlklick. Erst die Anzeige „Exercise complete“ beendete den Ablauf. Danach war die auftragsgebundene Freigabe inaktiv.

Ein einzelner Funktionstest mit realen X11-Ereignissen und Tesseract belegt die Ausführung unter diesen Bedingungen. Er misst die Zeit vom Aufruf bis zur bestätigten Abschlussanzeige, ohne Sitzungsstart oder Modellaufrufe. Die Aufgabe verwendete statische Texte und virtuelle Punkte. Ein direkter Vergleich mit Windows, der Spielrunde oder der Ausführungszeit eines vollständigen Agentenauftrags ist daraus nicht ableitbar. [Testcode](../test/simulation_lab.py) · [Testumgebung](platforms.md#portabilität-selbst-überprüfen)

**Mehrere mögliche Klicks im selben Bild** lassen sich mit `skyuse_observe` und `assessments` zusammen prüfen. Das spart wiederholte Bildübertragungen. **Bei laufender Bewegung** hängt die Reaktion davon ab, wie alt das Bild bei der Entscheidung ist. Verwende dafür `parallel` mit einem Latenzziel. **Bei wiederkehrenden Richtungswechseln** kann `anticipate` die nächste Richtung vorbereiten.

Die [vLLM-Beschreibung für Clef-Flash](https://docs.vllm.ai/en/latest/models/structured_decisions_models/) erklärt, wie das Modell mehrere Fragen gemeinsam bearbeitet. Videodateien werden dort mit zwei Bildern pro Sekunde abgetastet. Deshalb hält SkyUse den lokalen Windows-Bildstrom offen und übermittelt jeweils den jüngsten verfügbaren Bildstand an einen freien Modellplatz. Es entstehen keine Videodateien. Der beschriebene Modellanschluss stellt keine durchgehende Videoverbindung zur GPU des Modellservers her.

## Eingabe und Rückmeldung

Bei interaktiven Aufgaben zählt die Zeit vom Auftrag bis zum geprüften Ergebnis. Trenne dafür drei Abschnitte. Der Agent wählt eine Handlung, SkyUse führt sie aus, dann wertet der Agent das Ergebnis aus. `goal_region` und `preview_region` in [skyuse_run](control.md#eingabe-und-prüfung-in-einem-aufruf) sparen den zweiten Werkzeugaufruf. Auch wenn der lokale Dienst nur wenige Millisekunden benötigt, kann die zusätzliche Übergabe an einen entfernten Agenten länger dauern. Ihre Dauer hängt vom Client ab.

| SkyUse 3.3, Median | Erst Klick, danach gezielter Bildabruf | Klick und Bild in einem Aufruf | Lokale Mehrzeit | Treffer |
|---|---:|---:|---:|---:|
| [Windows ARM64](../benchmarks/results/windows-feedback.json) | 58,108 ms | 72,577 ms | 14,469 ms | je 6/6 |
| [Linux ARM64, X11 unter Xvfb](../benchmarks/results/x11-feedback.json) | 21,973 ms | 25,281 ms | 3,308 ms | je 6/6 |

Die Zeichenfläche maß 720 × 438 Pixel. Das aufgenommene Fenster maß unter Windows einschließlich Rahmen 724 × 485 Pixel und unter X11 720 × 438 Pixel. Ein grüner Kreis wechselte mit jedem Treffer seine Position und verschwand am Schluss. Die beiden Methoden wechselten sich ab. Im zweiten Durchgang wurde die Reihenfolge umgekehrt. Ein Treffer erforderte das richtige Ereignis im Testfenster und ein neueres JPEG mit geänderter Position oder ohne Kreis nach dem letzten Klick. Gemessen wurde die Summe der lokalen MCP-Aufrufe je Position. Start, Auswahl des Ziels, clientseitige Bildprüfung und Modelllaufzeit sind ausgeklammert. Beide Wege kannten die Zielfarbe. Die getrennte Abfrage nutzte `after_frame` mit einer Änderungsschwelle von 0,005. Die kombinierte Abfrage verglich vor und nach dem Plan eine Pixelstichprobe. Die beiden Erkennungsverfahren unterscheiden sich.

Der kombinierte Weg lohnt sich zeitlich, wenn die eingesparte Übergabe an den Client die lokale Mehrzeit übersteigt. Wie schnell der Agent das zurückgegebene Bild auswertet, wurde hier nicht gemessen. Die sechs Paare pro Plattform reichen für eine Funktionsprüfung. Der unterbrochene erste Windows-Versuch ist ausgeschlossen. Die Tabelle verwendet den anschließenden vollständigen Versuch mit zwei Blöcken. Der [X11-Versuchsaufbau](platforms.md) verwendet einen isolierten virtuellen Desktop. Im separaten GTK-Test lag der aktualisierte Bildausschnitt nach 18,13 ms vor. Die direkte OCR-Prüfung bestätigte „UPDATED“ nach 131,19 ms. Beide Zeiten beginnen erst mit dem Ende der Eingabe und stammen jeweils aus einem Einzelversuch.

### Zwischenziele in der Schrittfolge

Der [X11-Test](../test/test_x11_live.py) schickt einen Klick, einen lokalen `wait_label`-Schritt und die Pfeiltaste in **einem** MCP-Aufruf. Die neutrale GTK-Oberfläche zeigt erst nach 180 ms den Text „UPDATED“. Das Protokoll des Fensters enthält genau einen Klick, die aktualisierte Beschriftung sowie das Drücken und Loslassen der Pfeiltaste in dieser Reihenfolge. Die Abfrage nach einem fehlenden Text stoppte vor einer weiteren Taste. Ein separater Plan mit einem kritischen zweiten Schritt stoppte bereits vor dem ersten Klick.

| Linux ARM64 unter Xvfb | OCR-Aufrufe | Gesamter Prüfschritt | Gesamter MCP-Aufruf |
|---|---:|---:|---:|
| Vor dem Überspringen identischer Ausschnitte | 4 | 321,96 ms | 407,14 ms |
| Mit dem Vergleich des unveränderten Ausschnitts | 2 | 280,58 ms | 371,72 ms |

Die zweite Variante übersprang zwölf weitere Aufnahmen, deren Bildausschnitt exakt der letzten erfolglosen OCR-Prüfung entsprach. Die Zahl der verfügbaren Aufnahmen hängt davon ab, wie lange eine Erkennung läuft. Jeder Wert stammt aus **einem** isolierten Durchgang. Die Differenz von 35,42 ms ist eine Einzelbeobachtung. Die Ergebnisse erlauben keine Schätzung für Windows, macOS oder andere Anwendungen.

Das [separate Testfenster](../test/simulation_lab.py) lieferte zusätzlich zwei bestätigte Mausklicks bei realer Texterkennung und zwei blockierte Wiederholungen mit verbrauchten Referenzen. Für die Zustimmung diente eine auf den Testprozess, das Fenster und genau eine Regel begrenzte Funktion. Der echte lokale Dialog lehnte bei Esc ab. Die Zustimmung eines Menschen und die sichere Einordnung einer beliebigen Anwendung waren kein Bestandteil dieser Messung.

[Messprotokoll](../benchmarks/results/x11-dialog.json) · [Isoliert nachstellen](platforms.md#portabilität-selbst-überprüfen) · [Optionen und Fehlerverhalten](control.md#auf-eine-beschriftung-warten)

### Dialogwechsel während einer Klickfolge

Der Auslöser war eine Folge von vier Klicks in einer Aufbausimulation. Die erste Werkstatt öffnete ein Menü. Alle vier Eingaben wurden gemeldet, aber nur eine Werkstatt stand auf der Karte. Nach einer Sichtprüfung ließ sich die zweite einzeln platzieren. Die folgenden Tests prüfen die daraufhin ergänzte Option [`guard_region`](control.md#klickfolgen-bei-dialogwechseln) mit neutralen Daten.

Ein Testfenster bot durchgehend ein gültiges grünes Klickziel an. Es zeigte zusätzlich ein Dialogfeld außerhalb der Ziele nach dem ersten Treffer und blendete es nach dem vierten Treffer aus. Der überwachte Bereich umfasste 140 × 31 Pixel im Dialogfeld. Jede Zeile begann mit zwei beauftragten Klicks. Die letzte Spalte zählt die Ereignisse aus dem Log des Testfensters je Plattform.

| Zustand nach dem ersten Klick | [Windows ARM64](../benchmarks/results/windows-guard.json) | [X11 ARM64](../benchmarks/results/x11-guard.json) | Im Fenster angekommen |
|---|---:|---:|---:|
| Dialog erscheint | 68,561 ms | 54,189 ms | 1, zweiter gestoppt |
| Dialog bleibt | 66,195 ms | 64,653 ms | 2 |
| Dialog verschwindet | 69,210 ms | 61,567 ms | 1, zweiter gestoppt |
| Dialog bleibt ausgeblendet | 63,537 ms | 60,445 ms | 2 |

Die Zeiten messen den lokalen MCP-Aufruf bis zum Abschluss oder Stopp im Stand `e81b26e`. Eine spätere Änderung prüft den Kontrollbereich zusätzlich vor der Zielsuche. Die Tabelle misst deren Laufzeit nicht. Das Testprogramm prüfte nach weiteren 150 ms das Ereignisprotokoll. Die Prüfung gehört nicht zur gemessenen Zeit. Es handelt sich um einzelne Durchläufe. Der Test belegt das Verhalten für diese sichtbaren Wechsel. Er misst keine allgemeine Dialogerkennungsrate. Die Tests wurden mit `python -I -B test/feedback_lab.py --apply --guard --out <neue-Datei>-guard.json` auf einem freigegebenen Windows-Desktop bzw. im [isolierten X11-Testfenster](platforms.md) durchgeführt. Die gespeicherten Zähler und Zeiten lassen sich ohne Eingaben mit `python -I -B benchmarks/receipts.py` prüfen.

Im anschließenden Test mit der überarbeiteten Reihenfolge wechselte eine Werkstattansicht in Agromatic. Mit `wait_ms=95` am Folgeschritt meldete SkyUse sowohl beim Öffnen als auch beim Schließen `scene_changed`. Beide Pläne enthielten einen Klick und eine anschließende Mausbewegung. SkyUse meldete jeweils nur den Klick. Beim Schließen eines Lagerfensters mit der Mindestwartezeit von 40 ms erkannte erst die Prüfung des nächsten Bildziels die Änderung und meldete `preview_changed`. Der Kontrollbereich allein ist also keine Garantie gegen verzögert erscheinende Menüs.

### Verzögerte Anzeigen

Bei einer Auswahl aus drei Positionen zeigte die erste Antwort 975 Spielgold für zwei Positionen. Zwei Bilder später war die dritte Position enthalten und der Gesamtbetrag betrug 3.597. Erst nach dieser Kontrolle wurde der Verkauf ausgelöst. Die zusätzliche Prüfung [`settle_ms`](control.md#verzögerte-summen-und-listen) ist für solche nachlaufenden Anzeigen gedacht.

In einem neutralen Testfenster wechselte eine Fläche 65 ms nach dem zweiten Klick vom vorläufigen zum endgültigen Farbwert. Im letzten Versuch änderte sie sich alle 26 ms. Eine getrennte Animation außerhalb des überwachten Bereichs sorgte für weitere Bilder. Die Prüfung verlangte mindestens 100 ms Ruhe bei maximal 550 ms Beobachtung. Der zweite Klick hatte jeweils 95 ms Vorlauf. Die Zeiten umfassen den lokalen MCP-Aufruf mit beiden Klicks und der Prüfung.

| Anzeige | [Windows ARM64](../benchmarks/results/windows-settle.json) | [X11 ARM64](../benchmarks/results/x11-settle.json) | Geprüfte Rückgabe |
|---|---:|---:|---|
| Erste Änderung mit verzögertem Ergebnis | 396 ms | 295 ms | Endfarbe Blau |
| Zweite Änderung mit zusätzlicher Dialogprüfung | 363 ms | 302 ms | Endfarbe Violett |
| Ständige Änderung | 730 ms | 670 ms | `unstable`, kein Bild |

Auf jedem System kamen sechs Klicks in der vorgesehenen Reihenfolge an. Das Testprogramm verglich den mittleren RGB-Pixel der beiden JPEGs mit der erwarteten Endfarbe und verlangte beim dritten Paar eine Antwort ohne Bild. Jede Zeile ist eine Einzelbeobachtung. Die Ergebnisse belegen keine allgemeine Reaktionszeit. Bleibt ein Zwischenergebnis länger als die eingestellte Ruhezeit sichtbar, kann es die Prüfung bestehen. Für die Wiederholung im eigenen freien Windows-Testfenster oder isolierten X11-Desktop dient `python -I -B test/feedback_lab.py --apply --settle --out <neue-Datei>-settle.json`. Die gespeicherten Werte lassen sich ohne Eingaben mit `python -I -B benchmarks/receipts.py` prüfen.

### Interaktiver Einsatz unter Windows

Im Live-Test nach dem Einbau der Ruheprüfung wurden in einem gemeinsamen Aufruf zwei Posten ausgewählt. Die Eingaben dauerten zusammen 112,39 ms einschließlich der vorgesehenen 85 ms Pause. SkyUse prüfte den unveränderten Dialogtitel und wartete auf den Betrag. Der zurückgegebene Bildausschnitt enthielt nach 115,76 ms beobachteter Ruhe beide Positionen und die korrekte Summe von 1.882 Spielgold. Einschließlich der Übertragung durch den Testclient vergingen 382 ms. Der folgende separate Verkauf erhöhte die Anzeige von zwei auf drei erreichte Ziele. Dies ist ein einzelner Anwendungsfall ohne parallelen Kontrollversuch.

In einem sichtbaren Aufbauspiel wurden 85 erfolgreich abgeschlossene Folgen mit 126 Eingabeschritten und je einer zurückgegebenen Vorschau erfasst. Der Agent wählte anhand der sichtbaren Ausschnitte zwischen Werkzeugaufrufen aus. Alle lokalen Entscheidungsmodelle waren aus. Der ältere Weg über zwei getrennte Aufrufe lieferte folgende Zeiten.

| Abschnitt | Median | Beispiel mit vier Klicks | Beispiel mit fünf Ziehbewegungen |
|---|---:|---:|---:|
| Eingabeplan | 101 ms | 207 ms | 1.066 ms |
| Absichtliche Pause vor dem Bildabruf | 90 ms | 180 ms | 95 ms |
| Gesamt bis zur Rückgabe der Vorschau | 312 ms | 480 ms | 1.232 ms |

Die Mediane wurden für jede Zeile einzeln berechnet. Die Pause wird in der Gesamtzeit mitgezählt. Erfasst wurden erfolgreiche Aufrufe mit zurückgegebenem Bild. Die Zahlen enthalten weder die Denkzeit des Agenten zwischen Folgen noch abgebrochene Versuche, den Spielstart oder separate Zustandsprüfungen. Sie eignen sich nicht zur Bestimmung einer Erfolgsquote oder für einen direkten Vergleich mit X11. [Anonymisierte Zeiten](../benchmarks/results/interactive.json)

Der [zweite, getrennte Messblock](../benchmarks/results/interactive-followup.json) umfasst 191 weitere abgeschlossene Folgen mit 248 Schritten. Der Median betrug 87 ms für die Eingabe, 108 ms für die eingestellte Pause und 289 ms bis zum Bild. Zusammen sind damit **276 Folgen mit 374 Schritten** erfasst. Der zweite Block enthält andere Aufgaben und entstand während mehrerer Änderungen. Die Differenz von 312 zu 289 ms lässt sich keiner einzelnen Verbesserung zuordnen. Das [Whitepaper](../paper/main.pdf) verwendet weiterhin nur den ersten interaktiven Block. So bleiben die ursprünglichen Tabellen und Prüfwerte reproduzierbar.

### Prüfsummen der Bildziele

SkyUse prüft weiterhin 16 × 16 Pixel große Kacheln. Es verarbeitet die RGB-Zeilen jetzt direkt und spart die Kopie in ein eigenes Bildobjekt pro Kachel. Im isolierten Vergleich mit synthetischen JPEGs auf Windows ARM64 wurden beide Verfahren abwechselnd je neunmal auf demselben dekodierten Bild ausgeführt. Die Prüfsummen stimmten für jede Kachel überein. Das ist nur der Zeitanteil für die Erzeugung des Index.

| Ausgabegröße | Alte Methode | Zeilen direkt verarbeiten |
|---|---:|---:|
| 307 × 188 | 1,341 ms | 0,570 ms |
| 1.024 × 577 | 15,261 ms | 6,022 ms |
| 931 × 1.024 | 23,483 ms | 10,713 ms |

Mit dem installierten SkyUse-Python im vollständigen Quellarchiv lassen sich die Tabellen nachrechnen und die Indexzeiten lokal neu messen.

```sh
python -I -B benchmarks/receipts.py
python -I -B benchmarks/receipts.py --index
```

Der folgende optionale Windows-Test aktiviert zwei nacheinander geöffnete, eigene Fenster und bewegt die echte Maus. Nur auf einem freien Desktop mit ausdrücklicher Freigabe und neuem Ausgabepfad ausführen. Bei manueller Übernahme gestoppt lassen.

```powershell
& "$env:LOCALAPPDATA\SkyUse\pipeline-venv\Scripts\python.exe" -I -B test\feedback_lab.py --apply --out windows-feedback.json
```

## Ein Bild, mehrere mögliche Schritte

```json
{
  "session": "000000000000000000000000",
  "region": [40, 100, 800, 360],
  "assessments": [
    "Den Ordner Einstellungen öffnen.",
    "Zur Übersicht zurückkehren.",
    "Die Beschriftung prüfen."
  ],
  "timeout_ms": 1000
}
```

Bis zu 16 unterschiedliche Vorschläge mit je 180 Zeichen und insgesamt höchstens 2.000 Zeichen sind möglich. Eine lokale Anfrage verarbeitet alle Vorschläge mit demselben Bild und Ziel. `assessment.items` enthält Zustände und Wahrscheinlichkeiten in der Reihenfolge der Vorschläge, beginnend mit `index=0`. Es erfolgt keine Eingabe. `ACT` ist eine Einschätzung für die sichtbare Situation. Prüfe bei mehreren Treffern, ob der nächste Schritt eindeutig und beauftragt ist. `assess` und `assessments` schließen sich aus.

### Laufend mehrere Möglichkeiten prüfen

Mit `assessments` bei `skyuse_start` bewertet SkyUse dieselbe Liste auf fortlaufend aktualisierten Bildern. Verwende entweder `model_watch` für einen Schritt oder `assessments` für eine Liste. Das Modell prüft hier pro Bild drei Vorschläge gemeinsam. Für die Verarbeitung verschiedener Bildstände sind höchstens acht Anfragen gleichzeitig zugelassen.

```json
{
  "window": "12345.6789",
  "goal": "In der Ansicht Darstellung die Farbauswahl finden.",
  "assessments": [
    "Die Einstellungen öffnen.",
    "Zur Ansicht Darstellung wechseln.",
    "Im geöffneten Bereich den Eintrag Farbmodus prüfen."
  ],
  "model_region": [40, 100, 800, 360],
  "parallel": 8,
  "stagger_ms": 50,
  "latency_target_ms": 780,
  "activate": false
}
```

Ersetze Kennung und Bildausschnitt mit Werten der tatsächlich sichtbaren App im Vordergrund. `skyuse_status` mit `session` liefert die letzten Hinweise unter `model_stream.latest.items`, ohne eine neue Modellanfrage auszulösen. Prüfe `state`, `generation` und `age_ms`. Nur aktuelle Ergebnisse im passenden Fenster sind verwendbar. Die laufende Bewertung allein löst keine Eingabe aus. `skyuse_stop` beendet sie mit der Sitzung.

## Aufeinanderfolgende Bilder

Der ASUS-Client verwendet die folgenden Werte. Bei eigenen Verbindungen sendet SkyUse ohne weitere Einstellungen eine Anfrage gleichzeitig. [So speicherst du dein eigenes Profil](models.md). Füge diese Felder beim Start mit `model_watch` oder `assessments` sowie in einen Aufruf von `skyuse_control` ein. Die Einstellungen gelten jeweils für diesen Aufruf. Bei laufender Steuerung pausiert die Hintergrundbewertung.

```json
{
  "parallel": 8,
  "stagger_ms": 50,
  "latency_target_ms": 780
}
```

| Parameter | Wirkung |
|---|---|
| `parallel` | Maximal 1–16 lokale Anfragen gleichzeitig. Ohne Profil und weitere Vorgaben 1. Externe Dienste sind auf 1 beschränkt. |
| `stagger_ms` | Mindestabstand der Bildübergaben von 0 bis 3.000 ms. Standard 0. Es wird nur ein neuer Bildstand je Anfrage ausgewählt. |
| `latency_target_ms` | Optionales Ziel für das Alter des Bildes beim Eintreffen der Antwort. 50 bis 3.000 ms, bei Steuerung maximal `max_age_ms`. |
| `max_age_ms` | Nur für `control`. Harte Altersgrenze von 100 bis 3.000 ms, Standard 1.600 ms. Ein spätes Ergebnis verlängert diese Frist nicht. |

Mit einem Latenzziel beginnt die Steuerung mit einer Anfrage. Bei mehreren schnellen Antworten erhöht sie die Zahl der gleichzeitig zulässigen Anfragen. Übersteigt das gemessene Bildalter das Ziel, sinkt diese Zahl. Antworten aus der vorherigen Einstellung bestimmen die neue Grenze nicht mit. Das Ziel ist keine garantierte Frist. Für eine bewusst feste Obergrenze von 8 oder 16 ohne diese Regelung lässt du `latency_target_ms` weg. Langsame Hardware profitiert häufig schon von einer kleinen Obergrenze.

Sind alle Plätze belegt, überspringt SkyUse das Bild. Sobald ein Platz frei wird, nimmt es einen aktuellen Bildstand. Es gibt keine Warteschlange gespeicherter Bildschirmbilder. Eine ältere Antwort verdrängt keine neuere. Eine bereits übernommene Stoppentscheidung für die Steuerung bleibt wirksam. Die Hintergrundbewertung schaltet bei Quellenwechsel um oder pausiert bei einem auf das vorige Fenster begrenzten Ausschnitt.

`requests` im Ergebnis bzw. `model_stream.requests` zeigt die Obergrenze, `sent` für die an die Verarbeitung übergebenen Bilder, `max_active` für die höchste Belegung und `older_discarded` für überholte Rückmeldungen. `increases`, `reductions` und `limit_at_end` zeigen die Anpassung. `processed` zählt übernommene Bewertungen. In einem kurzen Intervall kann die neueste Antwort mehrere Rückmeldungen ersetzen. Inaktive oder alte Ergebnisse dürfen keine Eingaben rechtfertigen.

Beim Modellserver steuert `--max-num-seqs` die Anzahl der Sequenzen pro Berechnungsschritt. Die im Versuch verwendete Serverkonfiguration erlaubt 16 Sequenzen. Das verändert keinen bereits laufenden oder selbst betriebenen Server. Vergleiche die [vLLM-Parameter](https://docs.vllm.ai/en/stable/configuration/engine_args/) und die [Hinweise zur Optimierung](https://docs.vllm.ai/en/stable/configuration/optimization/).

## Gemessen auf einer NVIDIA RTX Spark N1X

Diese Stichproben mit lokalem Clef-Flash unter vLLM dienen als Orientierung. Kein echter Desktop, keine Eingabe, keine Cloud. Takt, Temperatur, Bildgröße, Optionslänge und laufende Anwendungen verändern die Ergebnisse.

### Bewegte Markierung mit 320 × 180 Pixeln

Je 32 Modellanfragen nach dem Aufwärmen. Zeiten vom Anfordern eines künstlichen Bildes bis zur Antwort, einschließlich Bildaufbereitung und Transport. Die letzte Spalte zählt überholte Rückmeldungen. Für die Rate zählen Antworten mit steigender Bildnummer, unabhängig vom Inhalt. Die Rate misst keine erfolgreichen Klicks.

| Obergrenze | Antworten/s nach Sortierprüfung | Median | 95. Perzentil | Mittlere vLLM-Wartezeit | Überholt |
|---:|---:|---:|---:|---:|---:|
| 1 | 4,79 | 212 ms | 221 ms | 0,04 ms | 0 |
| 2 | 5,49 | 364 ms | 380 ms | 0,02 ms | 0 |
| 4 | 6,65 | 500 ms | 585 ms | 0,03 ms | 4 |
| 8 | 6,60 | 887 ms | 977 ms | 0,02 ms | 7 |
| 16 | 4,52 | 1.746 ms | 1.962 ms | 0,04 ms | 14 |

Die Warteschlange war kurz. Die übrige Verarbeitung beanspruchte den größten Teil der Zeit. Bei acht parallelen Anfragen passten 6 von 25 noch in Reihenfolge eingetroffenen Entscheidungen beim Empfang zur inzwischen bewegten Markierung. Bei einer Anfrage passten 25 von 32. Die Zeit bis zur ersten korrekten Reaktion hängt auch von der Bewegung ab.

Ein separater Test mit gleichzeitig gestarteten, voneinander unabhängigen Bildern erreichte mit 16 Plätzen 8,12 Antworten/s. Alle 16 Ergebnisse lagen im Median nach 1.972 ms vor. Bei acht Plätzen waren es 1.109 ms. Die Ergebnisse sind für voneinander unabhängige Aufgaben nützlich.

In einem weiteren Versuch mit acht laufenden Bewertungen und komplexerem Auftrag meldete SkyUse für das letzte der acht Bilder 3.823 ms Alter und entsprechend `stale`. Der Wechsel zu einem anderen Fenster entfernte das Ergebnis. Beim Richtungswechseltest verpasste die feste Einstellung von acht Plätzen einen Wechsel. Mit dem oben gezeigten Latenzziel wurde auf zwei Plätze erhöht, anschließend auf einen reduziert und beide Richtungen wurden erkannt.

### Ein gemeinsames Bild mit 480 × 240 Pixeln

Vier Varianten je Anzahl mit veränderten Schaltflächenpositionen und Reihenfolgen. Der pro Aufruf gemeinsam ausgewertete Zielvorschlag wurde jeweils viermal richtig gewählt, kein anderer Vorschlag wurde als `ACT` eingestuft. Das belegt nur das Verhalten auf dieser kleinen Auswahl.

| Vorschläge pro Anfrage | Median für alle Antworten |
|---:|---:|
| 1 | 216 ms |
| 2 | 228 ms |
| 4 | 288 ms |
| 8 | 410 ms |
| 16 | 787 ms |

### Vorbereitete Richtungswechsel

In einem 12-Sekunden-Versuch mit einem künstlichen bewegten Kreis erkannte die direkte Steuerung 9 von 10 Seitenwechseln rechtzeitig vor dem nächsten Wechsel oder dem Ende. Der Median bis zur ersten passenden Ausgabe betrug 764 ms. Mit `anticipate` waren es 10 von 10, davon neun mit vorbereiteter Umschaltung. Der Median betrug 1,35 ms, der langsamste Wechsel 1.050 ms. Diese Zeit beginnt erst beim bereits gelieferten ersten Bild jenseits der Übergangszone. Aufnahme, Bildschirmaufbau und physische Tastatur sind hier ausgeklammert.

Das Modell brauchte für die Vorbereitung 598 ms und anschließend im Median 585 ms pro Bildentscheidung. Von 674 ausgewerteten Bildständen enthielten 408 die richtige Richtung, 266 blieben ohne Ausgabe. Keine Ausgabe zeigte in die falsche Richtung. Eine Vorbereitung deckt nur eine genau definierte Achsenbewegung ab. Die [Funktionsgrenzen](control.md) gelten weiterhin.

## Selbst messen

Für eine kurze Messung im entpackten Paket nutze `setup.cmd check --parallel 8` oder `setup.cmd check --parallel 16`. Mit dem npm-Launcher funktioniert `skyuse check --parallel 8`.

Die folgenden ausführlichen Tests im Quellpaket oder Repository mit laufendem lokalen Modell und einer Python-Umgebung mit den Projektabhängigkeiten ausführen. Die Messskripte erzeugen nur künstliche Bilder. Die Ausgabepfade können frei gewählt werden. Der npm-Launcher enthält keine Testprogramme.

```powershell
python -I -B benchmarks\batch_sweep.py --out parallel.json --sizes 1 2 4 8 16
python -I -B benchmarks\shared_context.py --out vorschlaege.json
python -I -B benchmarks\measure_prediction.py --out wechsel.json
python -I -B test\check_control_model.py --parallel 8 --stagger-ms 50 --latency-target-ms 780
```

Die vLLM-Wartezeit wird nur am lokalen Beispielport 8101 mit verfügbaren Prometheus-Messwerten angezeigt. Für eine realistische Prüfung der Bedienung sind zusätzlich Fokus, Fenstertitel, physische Eingabe und sichtbares Endergebnis zu kontrollieren.
