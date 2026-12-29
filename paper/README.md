# Freshness and control in a Windows desktop agent

**29 December 2026   SkyUse 4.7.3**   [Full paper](main.pdf)   [Study inputs and how to repeat the checks](../docs/decision-benchmark.md)   [Review the source](../docs/review.md)

The original study and the new experiments share a host. They remain separate estimates. This is a working paper based on project measurements. Independent replication and external review are outstanding.

| Appendix | Question | Observation | Check from the repository root |
|---|---|---|---|
| E | How fast is a click and a new read? | 153.0 ms vs 288.6 ms for Codex Computer Use. 14 Windows pairs. | `python -I -B paper/paired_checks.py --release 4.4.0` |
| F | When does parallelism help? | Eight answers in 599.6 ms vs 833.7 ms serially, with a higher delay for the first answer. Separate speech checks count word and activation errors. | [Request schedules](../docs/benchmark-issues.md#eight-text-decisions) · [Speech scoring](v42/score_commands.py) |
| G | What does an extra check cost? | A separate 14-pair experiment took 204.8 ms direct and 402.9 ms with a local text assessment. | `python -I -B benchmarks/check_advice.py` |
| H | When is a model useful? | A hybrid route scored 12/12 on fixed text cases with eight model calls. Matching alone scored 8/12. | `python -I -B -S benchmarks/check_semantic.py` |
| [I](v44/README.md) | Does label order matter? | 8 tasks in 7 languages and 3 orders. Both model routes made the same wrong choice in 1/168 trials. | `python -I -B -S paper/v44/transfer.py` |
| [I, follow-up](v45/README.md) | Does the new route ask twice? | No second request on 72 new examples. A separate replay of the known error declined after two calls. | `python -I -B -S paper/v45/selection.py` and `python -I -B -S paper/v45/regression.py` |
| [J](../docs/live-evidence.md#spoken-questions-after-the-wake-cue) | Can recognition start during the closing pause? | [24 synthetic pairs](https://adrianweidig.github.io/sky_use/benchmarks/#speech). From 995.7 to 882.7 ms at the median. Both paths recovered 22/24 labels. | `python -I -B -S benchmarks/spoken_questions.py --published` |
| [K](v47/README.md) | Can Clef select a painted item with no UI Automation target? | Ten correct clicks on one fixture. Median 236.7 ms to visual confirmation. Four window changes and two withheld attempts in a separate pilot. A local three-click plan with whole-window search and final verification took 1.024 s in one trial. | `python -I -B -S paper/v47/check.py` |
| [L](v47/acceleration.md) | Where did the accelerator help? | Across 48 generated two-detector trials the median fell from 112.62 to 45.33 ms on the CPU and to 43.22 ms with guarded DLA. The DLA won 24 pairs against the revised CPU. CPU or Direct3D won every visual-search comparison. | `python -I -B -S paper/v47/check_acceleration.py` |

For a strict check of the [4.4.0 replication code](https://github.com/adrianweidig/sky_use/tree/e7f4bb19aa067e451f44dffd2cf17d71b023403b), use `python -I -B paper/reproduce.py --check --require-source-commit` from a checkout with that commit. Without Git history, the default check still verifies data, the five recorded source hashes and the reported results. It prints a separate source verification notice. No history is downloaded.

These commands analyze the records offline. The original source files, machine assumptions and limitations are listed in the [reproduction guide](../docs/decision-benchmark.md#check-the-records-offline). The full paper includes exploratory cases where timeouts, occlusion and changing observations make the proposed action unusable.

**SkyUse 4.2** · [How fast is a voice trigger?](v42/wake-words.pdf) · [Personal keyword spotting, timing and false activations](v42/keyword-spotting.md) · [Three detectors on recorded speech](v42/spoken-keywords.md) · [Four local recognizers, file verification and 36 trials](v42/README.md)

**SkyUse 4.1** · [When parallel requests help](v41/concurrency.pdf) · [800 decisions, Live events and reproducible analysis](v41/README.md)

The earlier report below and its original inputs remain versioned independently.

[Englisches Whitepaper als PDF](main.pdf) · [Tabellenvergleich](../docs/handbook.de.md#skyuse-und-computer-use-im-direkten-vergleich) · [Ergebnisse als JSON](summary.json) · [LaTeX-Quelle](main.tex)

**Stand 24. Dezember 2026.** Dieser Preprint-Entwurf untersucht Computer Use in Codex und SkyUse 3.2.0 auf einem einzelnen Windows-Rechner. Die Anhänge C und D behandeln die separate Nachmessung mit SkyUse 3.3 und die Zuverlässigkeit der visuellen Rückmeldungen unter Windows und X11. Für die Bedienzeit zählt die bestätigte Eingabe. Bei bewegten Zielen kommt das Alter des Bildes hinzu. Die Modellstudie untersucht anschließend, wie sich das Auftragsziel, die gemessene Bewegung und eine gesonderte Stoppfrage auf die Entscheidung auswirken.

## Auswertung ohne Installation oder Desktopzugriff

Ab Python 3.10 reicht die Standardbibliothek. Die folgenden Befehle gelten ab dem Stammverzeichnis des Repositorys. Der Rechner benötigt dafür weder Windows noch eine GPU. Der Prüfmodus arbeitet offline und schreibt keine Dateien.

```powershell
python -I -B paper/reproduce.py --check
```

Der Prüflauf vergleicht 32 Anwendungsereignisse aus der Hauptstudie und die acht ergänzenden Dateien für Version 3.3. Er prüft außerdem die separaten Bildversuche, 1.072 Antworten auf lineare Aufgaben, 360 Antworten auf Drehaufgaben, 32 Antworten auf Bewegungsdaten, die Lastmessung und die Steuerungsintervalle. Er überprüft die Zuordnung der zehn Kapitel zu den Quellbildern sowie die Angaben zum Rust-Vergleich. Die neu berechneten Ausgaben und die Prüfsummen der Eingaben müssen mit den eingecheckten Fassungen übereinstimmen. Diese Prüfung der Daten benötigt keine Filmdatei. Sie kann weder fehlende Rohbilder noch nicht aufgezeichnete Einzelzeiten rekonstruieren.

Zum **Neuberechnen** nach beabsichtigten Änderungen an den Daten entfällt `--check`. Dabei werden nur [summary.json](summary.json), [measurements.tex](measurements.tex), [figures.tex](figures.tex) und [data.sha256](data.sha256) erneuert. Die Prüfsummen beziehen sich auf UTF-8-Text mit einheitlichen LF-Zeilenenden. Das ist bei Git-Installationen mit automatischer Zeilenumwandlung wichtig. Textlich erläuterte Ergebnisse im Manuskript und in der Projektübersicht sind zusätzlich zu prüfen.

Für die Anhänge C und D werden die Dateien aus [benchmarks/results](../benchmarks/results/) über das Offline-Modul [receipts.py](../benchmarks/receipts.py) eingelesen. Im ZIP und im npm-Paket ist die Verzeichnisstruktur enthalten. Das separate LaTeX-Archiv enthält die erzeugten Tabellen und sämtliche TeX-Quellen für den Satz.

## Weg von der Beobachtung zur Tabelle

| Abschnitt | Datengrundlage | Welche Schlussfolgerung sie trägt |
|---|---|---|
| 2 · Eingaben | [desktop.json](data/desktop.json) | Einzelzeiten und Ereignisse im selben Windows-Fenster. Der Median der paarweisen Differenzen ist eine andere Größe als die Differenz der Mediane. |
| 3 · Grafik | [visual.json](data/visual.json) | Ereignisse und Bildprüfung einschließlich eines ausgeschlossenen Vorversuchs. Nur SkyUse erhielt einen vorgegebenen Farbwert. |
| 4 · Auslastung | [batches.json](data/batches.json) | 160 fortlaufende und 176 gleichzeitig freigegebene Einzelanfragen. Ursprünglich nur aggregierte Zeiten. |
| 5 · Eingaben des Modells | [D1](data/context-dev.json), [D2](data/context-design.json), [C1](data/context-confirm.json), [D3](data/context-guards.json), [R](data/context-replication.json) | Die Entwicklungsserien enthalten dieselben 48 Szenen. C1 nutzt 80 weitere. R enthält 160 neue Szenen mit je drei Formulierungen. |
| 5.1 · Gegenprobe | [cue.json](data/cue.json) | Die geometrische Entscheidung stammt aus synthetischen Pixeln. Die Kombination mit gespeicherten Stoppantworten ist eine nachträgliche Rechnung. Die aktive Steuerung verlangt weiterhin eine autorisierte Aktion. |
| 5.2 · Sichtbarkeit | [Entwicklung](data/visibility.json), [neue Fälle](data/visibility-confirm.json) | Drei Fragenvarianten an 40 und anschließend 80 Szenen mit einer gemeinsamen Freigabe für beide Drehrichtungen. Der zusätzliche Sichtbarkeitstest wurde nach Kenntnis der Fehler gewählt. |
| 5.3 · Information im Modelltext | [motion-transfer.json](data/motion-transfer.json) | 32 verschiedene Modellanfragen für 64 Ansichten mit je zwei Auftragssprachen. Bei gleichen Bewegungen kann ein Stopptext außerhalb des Bewegungsausschnitts die richtige Entscheidung ändern. |
| 5.4 · Dienstwahl | [Getrennt](data/route-separate.json), [allein](data/route-solo.json), [gleicher Text](data/route-shared.json), [Bild](data/route-image.json), [benannte Merkmale](data/route-named-shared.json), [benanntes Bild](data/route-named-image.json), [neue Texte](data/transfer-facts.json), [neue Bildfragen](data/transfer-image.json) | 128 gemeinsame Tafeln, 64 neue Beispiele für die gewählten Formulierungen und Messungen mit acht und 16 parallelen Anfragen. |
| 6 · Regelung | [dial.json](data/dial.json), [prediction.json](data/prediction.json) | Deterministischer Zeigertest und simulierte Steuerung. Beim Vorhersagetest lief das echte lokale Modell, Tastatur und Vordergrundprüfung waren simuliert. |
| 7 und 7.1 · Feldversuche | [field.json](data/field.json) | H01 bis H24 in einer sichtbaren Browseranwendung. Für H17 bis H19 liegen unter `interim` weniger Messgrößen vor. Die Serie erlaubt keine Schätzung einer Erfolgsquote. |
| 7.2 · Gefilmte Runde | [recording.json](data/recording.json), [Einordnung der Aufnahme](../docs/video.md) | 16 Blöcke mit lokalem Nemotron und Bewegungsdaten. Ereigniszeiten, Zeitrafferauswahl, Tastenwechsel, sichtbarer Zielbeleg und SHA-256 der drei MP4-Dateien. |
| 7.3 · Portabilität | [ARM64](data/vision-arm64.json), [x64](data/vision-x64.json), [x86](data/vision-x86.json) | 48 künstliche Bilder je Windows-Prozessarchitektur. Auf x86 fehlt die C++-Referenz. [Plattformen und Testaufbau](../docs/platforms.md) |
| 7.4 · Andere Werkzeuge | [Projektvergleich](../docs/handbook.de.md#weitere-werkzeuge-für-desktopsteuerung) | Schnittstellen und Entwurfsentscheidungen nach der jeweiligen Primärdokumentation. Keine lokalen Latenztests dieser Projekte. |
| A · Mehrere Fragen | [shared.json](data/shared.json), [compact.json](data/compact.json) | Vier Anordnungen pro Umfang. Die gemeinsame Legende wurde für mehr als zwei Optionen eingeführt. |
| B · Umgebung und UIA | [platform.json](data/platform.json) | Versionen, einzelne Messungen an getrennten Testfenstern und ein gesondert ausgewiesener historischer Vergleich. |
| C · Nachmessung mit 3.3 | [Beschriftete Ziele](../benchmarks/results/windows-desktop.json), [Windows](../benchmarks/results/windows-feedback.json), [X11](../benchmarks/results/x11-feedback.json) | Unabhängige Messung mit 14 Klicks und zwei Texten. Einzelner und kombinierter Bildabruf über jeweils sechs wechselnde Positionen pro Plattform. Kein neuer gepaarter Versuch gegen Computer Use. |
| D · Dialogwechsel und Zwischenwerte | [Ereignisse und Zeiten](../benchmarks/results/), [Methodik](../docs/performance.md#dialogwechsel-während-einer-klickfolge) | Kontrollbereich und Ruhezeit in getrennten Testfenstern. Jede Tabellenzelle beruht auf einer Beobachtung. |

**Zeitbasis.** Bei den Desktopversuchen messen monotone lokale Uhren die Laufzeit der Aufrufe. Die Ereigniszeiten im Testfenster laufen seit dem Öffnen dieses Fensters. Diese Zeitachsen dürfen nicht einfach voneinander abgezogen werden. Die Messblöcke im Feldversuch enthalten Mediane und 95. Perzentile. Der Tabellenwert ist der ungewichtete Median der Blockmediane. Eine kumulative Zahl unter `tracking` wird nur aus dem letzten Block gelesen. Die übrigen Bild- und Aktionszähler werden über die Blöcke addiert. Ein Tastenwechsel ist keine neue Modellentscheidung.

## Versuche mit dem vollständigen Quellpaket wiederholen

Für die folgenden Abschnitte werden das Repository oder das ZIP mit `test` und `benchmarks`, die [Projektabhängigkeiten](../requirements-core.txt) und eine passende Windows-Python-Umgebung benötigt. Das npm-Paket enthält den Offline-Prüflauf und die Studie. Die Programme zum Erheben neuer Messungen gehören zum Quellpaket. Neue Ergebnisse in ein eigenes, leeres Verzeichnis schreiben. Vorhandene Studiendaten bleiben so unverändert.

### Bildverfolgung ohne Netzwerk

```powershell
python -I -B test/test_servo_response.py
python -I -B test/test_visual_clutter.py
python -I -B test/test_contact.py
python -I -B test/test_information_age.py
python -I -B benchmarks/cue_baseline.py --out cue-new.json
```

Der Drehzeiger hat eine externe Sollposition. Die Punktwertung verwendet die wirkliche simulierte Orientierung, während der Regler ausschließlich Pixel sieht. Der ursprüngliche Regler in Tabelle 5 stammt aus `46e3135`. Für die Gegenprobe der Richtung werden die Szenen aus R mit unveränderter Reihenfolge der Optionen rekonstruiert. Die Referenzantwort fließt erst in die Bewertung ein.

### Lokale Modellmessungen ohne Bildschirmaufnahmen

Die [Modellanleitung](../docs/models.md) beschreibt den Anschluss. Die Messung erfordert einen lokalen, bereits gestarteten SystemOne-Dienst mit Bildverständnis. Für den historischen Lauf wurden Clef-Flash, mindestens 0,65 Auswahlwahrscheinlichkeit und 0,15 Abstand zum zweiten Platz verwendet. Die [Testumgebung](data/platform.json) nennt Modellrevision und Bibliotheken. Für exakte Vergleichbarkeit sollten Host, Last, Modell und Softwarestand zusätzlich protokolliert werden.

```powershell
python -I -B benchmarks/batch_sweep.py --out sweep-new.json --sizes 1 2 4 8 16 --samples 32
python -I -B benchmarks/shared_context.py --out shared-new.json
python -I -B benchmarks/measure_prediction.py --out prediction-new.json --seconds 12
python -I -B benchmarks/context_ab.py --split dev --blocks 6 --styles original facts situated --out dev-new.json
python -I -B benchmarks/context_ab.py --split dev --blocks 6 --styles priority terse conditioned --out design-new.json
python -I -B benchmarks/context_ab.py --split confirm --blocks 10 --styles original conditioned --out confirm-new.json
python -I -B benchmarks/context_ab.py --split dev --blocks 6 --styles explicit checkpoint double --out guards-new.json
python -I -B benchmarks/context_ab.py --split replication --blocks 20 --styles original conditioned checkpoint --out replication-new.json
python -I -B benchmarks/visibility.py --blocks 5 --seed 6771 --out visibility-new.json
python -I -B benchmarks/visibility.py --blocks 10 --seed 19765 --out visibility-confirm-new.json
```

Der aktuelle Mehrfachtest verwendet die gemeinsame Legende. Die ungekürzte historische Fassung bleibt als Vergleichsdatensatz erhalten. Die ursprüngliche Lastmessung hat je 100 Alterswerte pro Antwortintervall gleich gewichtet. Neue Durchläufe speichern zusätzlich `elapsed_age_ms` mit zeitlicher Gewichtung und `trace` mit laufender Nummer, synthetischer Bildzeit in ms, Abschlusszeit in ms und Antwortklasse. Die älteren Aggregate enthalten diese Zeitstempel nicht. Aufwärmanfragen zählen nicht zu den Testfällen. Die drei Promptvarianten in R sind auf denselben Bildern gepaart. Die angegebenen Streubereiche beziehen sich auf Gruppen ähnlicher Fälle innerhalb des Generators.

### Bewegungsdaten, Textprüfung und nativer Vergleich

Für Tabelle 4d werden der [lokale Bewegungsdienst](../docs/models.md#bewegungsmerkmale-an-ein-lokales-textmodell-geben), Visual Studio mit MSVC und das Windows SDK benötigt. Das Prüfprogramm übergibt synthetische Bildzeilen über die Standardeingabe an die Windows-Texterkennung des Plugins. Es öffnet kein Fenster. Für Tabelle 7c müssen die Python- und Bibliotheksarchitekturen übereinstimmen.

```powershell
.\scripts\build.ps1 -Arch arm64 -BuildDirectory build -OcrTestOnly
python -I -B benchmarks/fact_transfer.py --ocr-panels build/ocr_panels.exe --out motion-transfer-new.json
.\scripts\build.ps1 -Arch arm64 -BuildDirectory build -CppReference
python -I -B benchmarks/vision_abi.py --rust scripts/features.dll --baseline build/features-cpp.dll --out vision-new.json
```

Ohne `--ocr-panels` erkennt [fact_transfer.py](../benchmarks/fact_transfer.py) die Zeilen mit lokal installiertem Tesseract. Damit entsteht ein eigener Versuchsaufbau. Für x64 ändern sich Architektur auf `x64` und Rust-Bibliothek auf `scripts/x64/features.dll`. Für die historische x86-Messung gilt `--rust scripts/x86/features.dll` ohne `--baseline`.

### Gemeinsames Modell und separater Dienst

Die Tabellen 4e und 4f vergleichen dieselben 128 Tafeln in derselben Reihenfolge mit je einer Aufwärmanfrage und vier zusätzlichen Gruppen gleichzeitig gestarteter Aufrufe. Erzeuge `build/ocr_panels.exe` wie oben beschrieben. Für `separate` wird der konfigurierte Textdienst mit `/v1/decide` gebraucht. Die beiden historischen Messungen nutzten ihn einmal mit zusätzlich geladenem Chatmodell und einmal allein. Die übrigen Wege benötigen den [lokalen Clef-Dienst](../docs/models.md#ein-modell-für-bilder-und-bewegungsdaten). Das Programm wechselt keine Dienste.

```powershell
python -I -B benchmarks/paired_routes.py --route separate --ocr-panels build/ocr_panels.exe --out text-new.json
python -I -B benchmarks/paired_routes.py --route shared --reference text-new.json --out shared-new.json
python -I -B benchmarks/paired_routes.py --route image --reference text-new.json --out image-new.json
python -I -B benchmarks/paired_routes.py --route named-shared --reference text-new.json --out named-facts-new.json
python -I -B benchmarks/paired_routes.py --route named-image --reference text-new.json --out named-image-new.json
python -I -B benchmarks/paired_routes.py --route named-shared --transfer --ocr-panels build/ocr_panels.exe --out transfer-facts-new.json
python -I -B benchmarks/paired_routes.py --route named-image --transfer --reference transfer-facts-new.json --out transfer-image-new.json
```

`--reference` übernimmt ausschließlich die lokale Stoppprüfung nach Vergleich der Fingerabdrücke. Der Zusatz `--transfer` verwendet 64 neue Bildfolgen und andere Zielformulierungen. Die Offline-Auswertung prüft die gespeicherte Wahl, die Mindestkonfidenz, die lokale Freigabe und die Stoppentscheidung. Die vollständigen Alternativwerte blieben bei den Achsentests ungespeichert. Für die zusätzliche Drehaufgabe enthält [shared-rotation.json](data/shared-rotation.json) alle Auswahlwerte in der Reihenfolge von `requests` aus [motion-transfer.json](data/motion-transfer.json).

Die erste Texterkennung übersah das zusammenhängend gelesene `CANCEL | OK`. Nach der Korrektur wurden nur die 16 betroffenen Ausschnitte erneut gelesen. Das frühere Ergebnis steht im Feld `before_grouped_stop`. Der Quellstand für die späteren Reihen enthält die Korrektur bereits. Die beiden neuen Zielformulierungen nutzen denselben Bildgenerator. Ein gutes Ergebnis lässt sich daraus nicht auf andere Oberflächen hochrechnen.

### Sichtbare Windows-Tests mit echter Eingabe

Für die separate Nachmessung aus Tabelle C1 öffnet `python -I -B test/feedback_lab.py --apply --desktop --out <neue-Datei>-desktop.json` ein neutrales Fenster und prüft beide Durchgänge. Das erfordert einen freien, entsperrten Windows-Desktop. Die grafischen Versuche für C2 verwenden denselben Aufruf ohne `--desktop`. Für D1 gilt `--guard`, für D2 `--settle`. Weitere Einzelheiten stehen im [Messprotokoll](../docs/performance.md#eingabe-und-rückmeldung).

Nur in einer freien, entsperrten Sitzung verwenden. Die Fenster enthalten ausschließlich neutrale Testdaten. Die Eingabe ist an Titel, Prozesskennung und Fenster gebunden. Bei manueller Übernahme den Lauf beenden und die tatsächliche Wirkung prüfen. Das erste Terminal öffnet ein Testfenster, zeigt dessen Prozesskennung und wartet. Das zweite Terminal startet die Messung mit dieser Kennung. Beide Terminals verwenden dasselbe Arbeitsverzeichnis. Für jede Wiederholung neue Dateinamen wählen.

```powershell
python -I -B test/desktop_panel.py --events input-new.jsonl --stop input-new.stop
```

```powershell
$panelId = [int](Read-Host 'Prozesskennung aus dem Testfenster-Terminal')
python -I -B test/desktop_sk.py --pid $panelId --events input-new.jsonl --out input-sk-new.json --apply
```

Für den gepaarten Vergleich zuerst Durchgang I mit Computer Use ausführen, anschließend beide SkyUse-Durchgänge und zuletzt Durchgang II mit Computer Use. Die jeweilige Reihenfolge steht in `TRIALS` in `test/desktop_panel.py`. Die Computer-Use-Seite erfordert einen installierten Windows-Client. Fenster aktivieren, den aktuellen Bedienbaum ohne Screenshot lesen, per aktuellem Index klicken bzw. den Testtext eingeben und erneut lesen. Die Dauer jedes Aufrufs getrennt messen. Die beiden Computer-Use-Blöcke sind kein automatischer Bestandteil des SkyUse-Skripts.

Für die Grafikmessung in Terminal eins `test/visual_panel.py --events visual-new.jsonl --stop visual-new.stop` ausführen. In Terminal zwei gelten `--events visual-new.jsonl --out visual-sk-new.json --visual --apply` und die neue Prozesskennung. Für Computer Use ein weiteres frisches Grafikfenster verwenden. Den grünen Kreis jeweils aus dem aktuellen Bild wählen, per Koordinate klicken und den hochgezählten Zähler im Folgebild prüfen. Die Auswertung zählt eine fehlende oder falsche Reaktion als Fehler. Die Testfenster lassen sich normal schließen. Alternativ reagiert jedes auf seine eigene Stoppdatei.

## PDF und Einreichungsunterlagen

[main.tex](main.tex) bindet alle Kapitel, Tabellen, selbst gezeichneten Vektorgrafiken und Quellen ein. Tectonic erzeugt das PDF aus dem Verzeichnis `paper`. Es braucht bei der ersten Verwendung Zugriff auf sein TeX-Paketarchiv. Alternativ ist das Manuskript in klassischem LaTeX gesetzt. Für die Druckfassung sind keine externen Bilder und keine Skriptaufrufe aus TeX nötig.

```powershell
Set-Location paper
tectonic --untrusted main.tex
```

Ein transportables Quellarchiv lässt sich aus demselben Verzeichnis mit dem folgenden Befehl erzeugen. Das Programm nimmt nur die eingebundenen TeX-Dateien auf und überschreibt keine vorhandene Datei. Mit `--check` prüft es ein bereits vorhandenes Archiv.

```powershell
python -I -B bundle.py SkyUse-Preprint-source.zip
```

Für das Quellarchiv genügen die verwendeten `.tex`-Dateien auf einer Ebene mit `main.tex` als Hauptdatei. Prüfe vor einer Einreichung die Namen und Beiträge der verantwortlichen Personen, tatsächliche Zugehörigkeiten, Nutzungsrechte, Offenlegung der KI-Unterstützung, Lizenz und Ergebnisse. Die Plattform beschreibt das Verfahren in der [Übersicht zur Einreichung](https://info.arxiv.org/help/submit/index.html) und [Anleitung zu TeX-Quellen](https://info.arxiv.org/help/submit_tex.html). Die Studie ist ein lokaler Entwurf ohne Begutachtung oder Veröffentlichung.
