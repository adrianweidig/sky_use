# Bildsteuerung testen und messen

Der Nutzerauftrag bestimmt das Ziel, das sichtbare Fenster und die zulässigen Eingaben. SkyUse übergibt das Ziel an das Modell. Die Antwort kann keine neuen Tasten anfordern und keinen Code laden.

## Automatische Bildsuche und lokale Klickfolgen

Für eine bekannte Abfolge in **einem freigegebenen Windows-Fenster** kann `skyuse_run` mit `via="clef_window"` das Ziel im ganzen Fenster suchen. Der Aufrufer beschreibt die sichtbaren Ziele in ihrer Reihenfolge und gibt das erwartete Abschlussmerkmal an. SkyUse berechnet die Koordinaten selbst. Der Aufruf braucht weder OCR noch zugängliche Bedienelemente. Die Bildentscheidung läuft ausschließlich über das bereits lokal von Eclipse vLLM bereitgestellte Clef Flash.

### Beispiel aus dem gemalten Testfenster

```json
[
  {"action":"click","via":"clef_window","target":"Menü"},
  {"action":"click","via":"clef_window","target":"Ansicht"},
  {"action":"click","via":"clef_window","target":"Dunkel","expect":"Aktiv"}
]
```

1. Das Fenster über `skyuse_windows` identifizieren, zuerst mit `access=observe` und `activate=false` prüfen und die Lesesitzung schließen. Die lokale Bildanalyse muss für das ganze Zielfenster zulässig sein. Bei Freigabe nur für einen Ausschnitt den engeren Modus `clef_pixels` verwenden. Keine fremden Fenster einbeziehen.
2. Für den ausdrücklich beauftragten Vordergrundzugriff eine eigene Steuersitzung mit `goal` starten. Ein Plan umfasst ein bis acht verschiedene Klickziele. Es sind keine Koordinaten, anderen Aktionen oder zusätzlichen Freigaben im Plan zulässig. Die Prüfung kritischer Schritte läuft vor der ersten Eingabe.
3. In der Steuersitzung prüft `apply=false` das erste sichtbare Ziel. Die übrigen Schritte stehen als Anzahl in `deferred_steps`. Ihre Ziele erscheinen erst durch die vorherigen Klicks. Bei freigegebenem `apply=true` führt SkyUse den Plan in einem Aufruf aus.
4. Eine neue Aufnahme muss das nächste angeforderte Ziel zeigen. Dafür berücksichtigt SkyUse geänderte Bildbereiche, prüft das Ziel auf Wiederholungen und nutzt den Treffer direkt für den nächsten Schritt. `reused_confirmation=true` kennzeichnet diese Übernahme. Vor jedem Klick prüft SkyUse den Bildausschnitt, Alter, Vordergrund, Identität des Fensters und die Freigabe erneut.
5. Nur der letzte Schritt enthält `expect`. Das Abschlussmerkmal muss nach der Eingabe neu sichtbar sein. `effect="expected_visual"` bestätigt den visuellen Treffer. Bei fachlich relevanten Vorgängen ist eine eigenständige Ergebnisprüfung nötig.

### Grenzen und Stopps

Die lokale Übersicht umfasst maximal 1280 × 900 Pixel und behält das Seitenverhältnis bei. Bei bis zu neun Kandidaten erhält Clef eine Tafel mit unmarkierten Ausschnitten. Bei zehn bis 18 erhält es zwei Tafeln in derselben Anfrage. Clef wählt getrennt die Tafel und die Position innerhalb der Tafel. Beide müssen die Vertrauensgrenze und den Mindestabstand erfüllen. Leere Felder und doppelte Bildziele sperren den Klick. Bei 19 bis 81 Kandidaten kann eine zusätzliche Bildentscheidung das Suchgebiet eingrenzen. Bei zu vielen, überlappenden oder kaum unterscheidbaren Elementen stoppt die Suche. Sehr kleine Symbole und bewegte Inhalte können sie erschweren.

Die nächste Auswahl braucht ein neues, unterscheidbares Ziel. Die Folge bleibt im selben Fenster mit unveränderter Größe. Sie darf weder App-Wechsel noch einen externen Dateidialog einschließen. Nach einem Fensterwechsel oder einer ungeklärten Wirkung erst den tatsächlichen Zustand prüfen. Bei `pixel_effect_unconfirmed` steht der ausgeführte Klick bereits in `steps`. Niemals die gesamte Folge blind wiederholen. Manuelle Übernahme respektieren und eigene Sitzungen mit `skyuse_stop` schließen.

Im [Dreiklick-Test](../paper/v47/window-flow.json) bestätigte das [Testfenster](../test/clef_window_panel.py) drei richtige Treffer. Einschließlich Abschlussprüfung dauerte der eine Aufruf 1,024 Sekunden. Die separate Vorschau und der Sitzungsstart sind darin nicht enthalten. Die [Auswertung](../paper/v47/README.md) beschreibt den zweiten Versuch mit dichterem Bild und zwei verworfenen Entscheidungen.

### Automatische Größenfolge unter Windows

Nur bei ausdrücklich beauftragter Größenänderung im aktiven Fenster kann der Windows-Werkzeugclient einen reinen `clef_window`-Plan mit ein oder zwei gegensätzlichen Zuständen verwenden. Für ein bereits maximiertes Fenster lautet der Plan für einen Wechsel zur normalen Größe und zurück wie folgt.

```json
[
  {"action":"click","via":"clef_window","window_state":"restored"},
  {"action":"click","via":"clef_window","window_state":"maximized"}
]
```

Dieser Spezialfall prüft ausschließlich die obere rechte Ecke. Der Größenknopf muss zwischen Strich und Kreuz liegen und als Quadrat erkennbar sein. Clef wählt das Symbol im Bild. SkyUse prüft die Klickgrenze und anschließend den bestätigten Windows-Zustand sowie die geänderte Größe. Bei `apply=false` ist nur der erste Zustand prüfbar.

Die Größenänderung beendet die bisherige Aufnahme. Der Client übernimmt einen zweiten Schritt erst nach bestätigter Freigabe mit einem kurzlebigen lokalen Controller im selben Fenster. Eingabeaktivität beim Übergang, andere Prozesse, ein anderer Fokus, eine geänderte Modellbindung oder eine belegte Steuerung stoppen die Folge. Nach dem Wechsel gelten alte Sitzungskennungen und Bildpositionen nicht mehr. Bei einem Abbruch erst die bestätigten Schritte und die tatsächliche Größe kontrollieren. Die Folge nie blind erneut starten. Der normale Bildplan mit `target` und `expect` bleibt auf ein Fenster unveränderter Größe beschränkt.

## Clef Flash ohne zugängliche Bedienelemente

Mit `via="clef_pixels"` findet SkyUse ein klar getrenntes Symbol in einem sichtbaren Fenster. Die Auswahl erfolgt aus dem Bild, ohne UI-Automation-Namen, OCR oder aufgemalte Nummern. Eclipse vLLM muss `Cloudflare/clef-flash` bereits lokal für Bilder über SystemOne bereitstellen. Bei fehlender Verbindung oder uneindeutiger Wahl stoppt der Schritt. Er lädt kein Modell und wechselt keinen Anbieter.

Zuerst das Fenster mit `skyuse_windows` identifizieren, mit `skyuse_start` im Modus `observe` und `activate=false` prüfen und nur die benötigten Ausschnitte festlegen. Der Pixelmodus braucht ein unverändertes Vordergrundfenster und einen Auftrag. Die Lesesitzung beenden. Auch eine Vorschau über `skyuse_run` braucht eine eigene Steuersitzung. Bei freigegebener Steuerung mit `access=control` starten. `apply=false` prüft das Bild und sendet keine Eingabe. Für einen echten Klick braucht es die Freigabe für Maus und Vordergrund sowie `apply=true`. Der Plan enthält genau einen Klick.

Der folgende Plan gehört ausschließlich zum [gemalten Testfenster](../test/clef_pixel_panel.py). Jeder Bereich enthält den Abstand von links und oben sowie Breite und Höhe in Fensterpixeln.

```json
[
  {
    "action": "click",
    "via": "clef_pixels",
    "target": "Blue circle",
    "region": [48, 50, 504, 110],
    "effect_region": [70, 182, 460, 34]
  }
]
```

- `region` sollte ein bis zwölf optisch getrennte Ziele mit etwas Rand enthalten. Je Achse sind 8 bis 1280 Pixel und insgesamt höchstens 409600 Pixel möglich. Nur dieser Ausschnitt geht verkleinert an Clef. Das Modell wählt eine der lokal ermittelten Positionen oder lehnt ab. Standardmäßig verlangt SkyUse mindestens 0,85 für die Auswahl und 0,15 Vorsprung.
- `within` begrenzt den erlaubten Treffer zusätzlich. Das gesamte gewählte Symbol muss in dieser Fläche innerhalb von `region` liegen.
- `effect_region` ist ein separater, zunächst ruhiger Bereich. Vor dem Klick dürfen sich weniger als 0,3 Prozent der Pixel ändern. Nach dem Klick müssen sich in einer neueren Aufnahme mindestens 3 Prozent der Pixel um mindestens 30 Helligkeitsstufen in einem Farbkanal ändern. Eine Animation kann diese Bedingung ebenfalls erfüllen. Den fachlichen Erfolg bei Bedarf separat prüfen.
- Für ein Fenstersymbol ist anstelle von `effect_region` auch `window_state="restored"` oder `"maximized"` möglich. Dafür ist `within` um das quadratische Symbol Pflicht. SkyUse prüft zusätzlich Kontur, Fensteridentität, Größenwechsel und den Windows-Zustand. Bei `restart_capture=true` die Sitzung schließen und das geänderte Fenster neu erfassen.

SkyUse schickt das neueste geeignete Einzelbild. Nach einem Stillstand kann es vor dem Scharfschalten die Aufnahme desselben Fensters einmal erneuern. Bis unmittelbar vor der Eingabe prüft es Alter, Ziel, Vordergrund und manuelle Übernahme. Die Mausbewegung erfolgt lokal mit höchstens fünf Positionsänderungen. Bei einem Bildalter über 450 ms erfolgt kein Klick. Ein Stopp beendet die Bedienung. Bei `pixel_effect_unconfirmed` kann die Eingabe schon erfolgt sein. Die Wirkung prüfen und niemals auf Verdacht erneut klicken. Eigene Sitzungen mit `skyuse_stop` schließen.

### Bereits laufende minimierte Fenster

Mit `skyuse_windows(query="Beispiel.exe", include_minimized=true)` gezielt ohne Fenstertitel suchen. Nur mit Freigabe für den Fokuswechsel und freier Steuerung kann `skyuse_apps` das geprüfte Fenster über den exakten EXE-Namen in `query`, seine Kennung in `window`, `placement="restore"` und `apply=true` wieder einblenden. Bei `placement="minimize"` muss es aktiv sein. Die Funktion startet keine weitere App-Instanz. Zustand und Fokus anschließend prüfen.

Die [Messdaten und die Offline-Prüfung](../paper/v47/README.md) unterscheiden die Bildauswahl im Testfenster, die Größenänderungen in zwei Apps und den separaten Vergleich verschiedener Bildeingaben.

## Clef Flash für die Bildauswahl unter Windows

`via="clef"` gilt ausschließlich für den ausdrücklich freigegebenen Klick im Vordergrund. Eclipse vLLM muss `Cloudflare/clef-flash` lokal über SystemOne mit Bildunterstützung veröffentlicht haben. SkyUse prüft die zeitlich befristete Bindung. Es gibt keinen Wechsel auf Text, einen anderen Dienst oder eine andere Modellkennung. Der Aufruf startet keine Modelle. Für eine eindeutige direkte Bedienung bleibt `via="uia"` verfügbar.

Beispiel für ein neutrales Testfenster mit zwei unterschiedlich gefärbten Schaltflächen. Die Namen, der Ausschnitt und das erwartete Ergebnis stammen aus der vorherigen Inspektion. Das Ergebnis darf vor dem Klick noch nicht sichtbar sein.

```json
[
  {"action":"click","via":"clef","target":"Die blaue Schaltfläche","choices":["A","B"],"region":[20,40,360,120]},
  {"action":"wait_label","via":"uia","target":"Auswahl bestätigt","region":[20,190,360,60]}
]
```

Ein aktueller Bildausschnitt und eine begrenzte Menge sichtbarer UIA-Kandidaten gehen gemeinsam an das Modell. Die Antwort muss die eingestellte Mindestwahrscheinlichkeit und den Abstand zur zweiten Wahl erfüllen. Ohne geeignete Bedienelemente endet die Auswahl. Der Zeiger muss bereits im Fenster stehen. Die Bewegung läuft lokal in höchstens 16 Schritten mit einem Zielabstand von 8,3 ms. Das ist keine garantierte Bildrate. Bei geänderten Zielpixeln, verlorener Bindung, manueller Übernahme oder einem über 450 ms alten Ergebnis bricht der Klick ab. Auch ein Hover-Effekt kann den Klick verhindern. Das Zeitlimit ist ein vorläufiger Schutzwert. Nach einem ungewissen Ergebnis die sichtbare Wirkung prüfen. Nie automatisch erneut klicken.

Bei aufeinanderfolgenden Einzelklicks berücksichtigt SkyUse die Doppelklickzeit von Windows. Ist der Ausschnitt unverändert, kann SkyUse die nächste Aufnahme zurückstellen und anschließend ein frisches Bild auswerten. Vor dem Klick prüft es nochmals Position, Sichtbarkeit, Zielpixel, Freigabe und Bildalter. `single_click_wait_ms` erfasst die optionale Restwartezeit am selben Ziel. Die vorgelagerte Wartezeit vor einer neuen Aufnahme gehört zur Schrittdauer.

`vision_select_ms` misst die Zeit bis zur Bildentscheidung, `vision_to_input_ms` bis unmittelbar vor dem Klick und `vision_to_confirmation_ms` bis zum Nachweis des neuen Ergebnisses. Die Zeit bezieht die vorherige Bildalterung ein, wenn der abgefragte Bildzähler identisch ist. Andernfalls beginnt sie mit der Aufnahmeabfrage. Der Bestätigungswert schließt die Prüfzeit ein.

### Messgrenzen

[Der Vergleich](../benchmarks/clef_frames.py) verarbeitet ohne Argumente nur erzeugte Testbilder. `--live` fragt nach gesonderter Freigabe ausschließlich einen bereits veröffentlichten Clef-Dienst an. Die Messung vergleicht ein Bild, einen gleitenden Speicher, einen geänderten Ausschnitt, zwei oder zehn Bilder und zwei überlappende Aufrufe. Sie verwendet keine Maus. Die Angabe `wrong` zählt falsche Entscheidungen. Die Messung mit zwei oder zehn Bildern beginnt mit einem gefüllten synthetischen Verlauf. `expired` zählt Antworten über dem Zeitlimit, `abstained` die übrigen unbestimmten Antworten. Für echte Klicks dient das [neutrale Windows-Testfenster](../test/clef_panel.py). Es liefert zwei unveränderliche Bediennamen und zeichnet das Ziel ausschließlich als blauen Punkt. Es erzeugt selbst keine Eingaben. Die interaktive Variante braucht eine ausdrückliche Freigabe für den Vordergrund.

Auf Windows ARM64 mit lokalem Clef Flash und 3 GiB KV-Cache ergaben zehn echte Einzelklicks 186 ms im Median bis zur Bildauswahl, 285 ms bis zur Eingabe und 340 ms bis zur bestätigten neuen Beschriftung. Die entsprechenden p95-Werte waren 206, 319 und 383 ms. Alle zehn wurden einzeln bestätigt, auch bei drei direkt aufeinanderfolgenden gleichen Zielen. Die Stichprobe ist klein. Bei zehn Messwerten entspricht das verwendete p95 dem höchsten Wert. Die Bestätigung enthält auch die Prüfdauer. Sie ist keine direkte Messung des ersten sichtbaren Monitorpixels.

Auf Windows ARM64 wurden je 40 synthetische RGB-Bilder mit 640 × 360 Pixeln vorbereitet. Für das aktuelle Bild betrugen Median und p95 0,392 und 0,607 ms, für den geänderten Ausschnitt 0,160 und 0,218 ms. Zehn codierte Bilder belegten zusammen 115.830 Bytes als ASCII-Daten. Python meldete für den gleitenden Puffer 194 KiB Spitzenbelegung seiner erfassten Allokationen. Native Bildspeicher, Grafiktreiber und Modell sind darin nicht enthalten. Die Messung simuliert keine tatsächliche Aufnahme mit 40 FPS. Bei 40 FPS liegen das erste und das zehnte Bild rechnerisch 225 ms auseinander. Der Klickpfad wartet auf kein Paket.

## Ein Windows-Fenster ohne Fokuswechsel bedienen

Mit der Studio- oder Voice-Installation kann ein Agent ein einzelnes Bedienelement im Hintergrund ansprechen. Der Windows-Client aus `skyuse native build` muss zur installierten Version passen. Der Ablauf eignet sich für eindeutig beschriftete Schaltflächen und gewöhnliche Eingabefelder mit Windows UI Automation.

1. Ermittle `window` und `app` über `skyuse_windows`. Starte eine Lesesitzung mit `access=observe`, `activate=false` und einem passenden Ziel. Die Lesesitzung bleibt schreibgeschützt.
2. Suche die Beschriftung mit `skyuse_inspect` und `ocr=false`. Bei `match` stehen exakte Treffer vorn. `exact_matches` zählt sie vor der Kürzung der Ergebnisliste. Prüfe bei mehreren Treffern, welcher Bereich zum Auftrag gehört.
3. Übernimm `label`, `role` und bei Bedarf `box` aus dem aktuellen Ergebnis. Der erste Aufruf prüft die Auswahl. Der zweite führt eine freigegebene Aktion einmal aus und wartet auf eine neue, eindeutige Beschriftung.

```powershell
skyuse background $window $app $label --role $role --expect $ergebnis
skyuse background $window $app $label --role $role --expect $ergebnis --apply
```

Der Eingabebefehl reserviert kurzzeitig die Steuerung. Mit `--box X Y Breite Höhe` und `--role` lässt sich ein gleichnamiges Element eingrenzen. Die Position dient der Prüfung. Die Maus bleibt frei. Mit `--type` liest SkyUse eine gewöhnliche UTF-8-Zeile von der Standardeingabe und hängt sie an den vorhandenen Feldinhalt an. Keine Zugangsdaten übergeben.

Ein bestätigtes Ergebnis trägt `effect_verified=true`. War das Ergebnis vorher schon sichtbar, unterbleibt die Eingabe. Bei `control_busy` die andere Sitzung laufen lassen. Bei einem Stopp, einer verlorenen Antwort oder unklarer Wirkung keine Eingabe wiederholen. Prüfe über die Lesesitzung, was sich geändert hat. Für ein bei Sitzungsbeginn gesetztes `success_label` kann `skyuse_observe` mit `verify_goal=true` und `timeout_ms=5000` eine verzögerte Anzeige abwarten. Schließe die eigene Sitzung mit `skyuse_stop`.

Mit `--timings` zeigt SkyUse getrennt an, wie viel Zeit die Auswahl, die Eingabe, das erste neue Bild und das Schließen des Helfers benötigen. Der Wert `action_total` enthält die Prüfung des Ergebnisses. Die Startzeit des äußeren Programms und das Schließen kommen hinzu.

Die [Übersicht der Rückmeldungen](local-mcp.md#one-windows-window-one-background-action) beschreibt die Grenzen einer einzelnen Aktion. Für mehrere Schritte, einen zugeordneten Windows-Dateidialog oder mehrzeilige Entwürfe nutze den [lokalen Ablauf mit `--flow`](windows-flow.md). Andere Fenster benötigen eine neue Auswahl.

Für Versuche mit eigenem Mauszeiger gibt es eine [Anleitung für einen getrennten Windows-Gast](windows-isolation.md) und einen Fenstertest ohne Eingaben.

Das [Prüfprotokoll für Windows und Chromium](background-check.md) dokumentiert die getesteten Fenster, die gemessenen Zeiten und die Grenzen der Prüfung.

## Was während einer Sitzung geschieht

1. `skyuse_windows` liefert die Kennung eines sichtbaren Fensters. Starte `skyuse_start` mit dieser Kennung, `goal` und optional `success_label`. Ein z. B. bereits angezeigter Text eignet sich nicht als Beleg für eine neu ausgeführte Aktion.
2. Der lokale Bildstrom läuft über Windows Graphics Capture und Direct3D. Die Quelle hält den aktuellen Bildstand bereit. Ausgefallene Bilder werden nicht nachträglich in einer Warteschlange abgearbeitet.
3. Für eine Bewertung ohne Eingabe eignen sich `model_watch` für einen Schritt oder `assessments` für bis zu 16 Vorschläge mit `model_region`. Bei einem Wechsel des Fensters pausiert die an den Ausschnitt gebundene Bewertung. Für aktive Tastenentscheidungen verwende `skyuse_control`. Eine laufende Hintergrundbewertung pausiert während dieser Zeit.
4. Eine Modellanfrage enthält das jüngste verfügbare Bild als JPEG und einen kurzen Kontext. Bei `control` wird das Modellbild auf maximal 448 × 320 verkleinert. Während die Antwort aussteht, läuft die lokale Bildanalyse weiter. Bei der laufenden Beobachtung und bei der Tastensteuerung können lokal bis zu 16 Anfragen parallel laufen. [Beispiele und Messungen zur Parallelität](performance.md) erläutern die Auswahl. Der Dienst verarbeitet einzelne Auswertungen und hat keinen dauerhaften Videodecoder. Ein langsames Modell sieht deshalb weniger Bilder als die native Analyse.
5. Überprüfe das Ergebnis in derselben Sitzung mit `skyuse_observe` und `verify_goal=true`. Beende die eigene Sitzung mit `skyuse_stop`.

## Tastaturziel und Unterbrechungen

Ein aktives Fenster kann mehrere Tastaturziele haben. In einem Browser kann etwa die Adressleiste den Fokus behalten, obwohl die Seite sichtbar ist. Prüfe deshalb zuerst die gewünschte Fläche. Ein Klick zum Fokussieren kann zugleich die Aktion auslösen. Lies den neuen Zustand, bevor du eine weitere Taste sendest.

SkyUse prüft vor der Eingabe den Tastaturfokus. Es liest dafür über Windows UI Automation die Rolle und den Passwortschutz des fokussierten Elements. Dieser Prüfschritt liest weder Feldinhalt noch Namen. Bei einem gemeldeten Textfeld oder Kombinationsfeld blockiert die Laufzeit einzelne Buchstaben, Ziffern und Leerzeichen als Steuertaste sowie alle Haltebefehle einschließlich `skyuse_control`. Für angeforderten Text in einem überprüften Feld gibt es `type`. Navigations- und Tastenkürzel wie Strg+L bleiben möglich. In Passwortfeldern sind auch Texteingaben gesperrt. Die Prüfung hängt von der korrekten Rollenmeldung der Anwendung ab. Eine Anwendung kann eigene Editoren als Dokument oder Grafik melden.

| Antwort | Nächster Schritt |
|---|---|
| `code="text_field_focused"` | Die Steuerung hat eine Taste zurückgehalten. Bisherige Wirkung und gewünschtes Ziel prüfen. |
| `code="manual_stop"`, `requires_user_resume=true` | Eingabe und Fokuswechsel aussetzen. Erst nach Freigabe den sichtbaren Zustand feststellen. |
| `code="input_interrupted"` | Fokus oder Desktopzustand konnte sich geändert haben. Keine Eingabe wiederholen. Bei manueller Übernahme auf Freigabe warten. |

Ein abgebrochener Plan kann bereits erfolgreich gesendete Schritte in `steps` enthalten. Ein fehlender Eintrag beweist nicht, dass die App keine Eingabe erhielt. Ein unterbrochener Haltebefehl kann beispielsweise schon eine Taste gedrückt haben. Bei `check_effect_before_retry=true` zuerst den Zustand prüfen. Den ursprünglichen Plan nicht erneut abspielen.

Der sichtbare Test `python -I -B test/focus_guard_windows.py --apply` öffnet ein eigenes Windows-Fenster, prüft die Sperre einer Einzel- und einer Haltetaste und vergleicht den danach eingegebenen Text mit der erwarteten Zeichenfolge. Er benötigt einen freien, entsperrten Desktop und die vollständige Quellausgabe. Die zugrunde liegenden Windows-Schnittstellen sind [GetFocusedElementBuildCache](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomation-getfocusedelementbuildcache) und die [UIA-Steuerelementtypen](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-controltype-ids).

## Beschriftung finden oder Bildausschnitt ansehen

`skyuse_windows` listet sichtbare, nicht minimierte Fenster auf. Ein Hintergrundprozess kann weiterlaufen, obwohl die Liste leer ist. Wenn der Auftrag es umfasst, die App normal öffnen und die Suche wiederholen.

Für Namen und Positionen ist `skyuse_inspect` der erste Schritt. Die `region` wird in physischen Pixeln vom oberen linken Fensterrand aus gemessen. Die Mitte eines Bedienelements muss innerhalb der Region liegen. Linker und oberer Rand zählen dazu, rechter und unterer Rand sind ausgeschlossen. `match` sucht einen Teil der Beschriftung. Für einen Klick über `via="uia"` die vollständige Beschriftung und denselben Ausschnitt verwenden. `source` zeigt, ob die Fundstelle aus Windows oder aus der Texterkennung stammt.

Eine `anchor`-Referenz aus `skyuse_inspect` lässt sich mit der exakten `target`-Beschriftung in einem Mausschritt angeben. SkyUse merkt sich höchstens 128 dieser Referenzen für je 45 Sekunden. Vor der Eingabe prüft es erneut Fenster, Streamgeneration, Quelle, Bereich, Rolle, Text und Geometrie. Bei einem Konflikt neu inspizieren. Gleichnamige, voneinander getrennte Ziele bleiben mehrdeutig. Auf macOS und X11 heißt die Quelle `accessibility`. Deren Koordinaten und Grenzen sind [plattformabhängig](platforms.md).

SkyUse fasst mehrere Windows-Einträge mit derselben normalisierten Beschriftung, derselben Rolle und bis zu zwei Pixeln Abweichung an jeder Kante zusammen. Verschiedene Ziele bleiben getrennt. Das Feld `count` zählt alle Treffer. `truncated` weist auf weitere Treffer außerhalb der gekürzten Liste hin. Mehrdeutige oder unvollständige Windows-Ergebnisse erlauben keinen UIA-Klick. Bei einer Zeitüberschreitung mit `ocr=true` im engen Bereich prüfen. Bei `via="auto"` kann die Texterkennung selbstständig übernehmen.

Das Feld `wait_ms` verzögert den Beginn des jeweiligen Schritts. Für eine Reaktion nach einem Klick folgt ein eigener Schritt mit `action="wait_change"`, einem engen Ausschnitt und passender `threshold`. Eine Änderung ersetzt keine inhaltliche Erfolgskontrolle.

Mit `native_only=true` unter Windows läuft die Fensteraufnahme ohne den zusätzlichen Bildencoder. `after_frame` wartet auf ein neues Bild. `verify_goal` prüft die Beschriftung, und eine ausdrücklich angeforderte Vorschau bleibt möglich. Für eine Änderungsschwelle oder `wait_change` ist der Encoder erforderlich. SkyUse lehnt solche Pläne in diesem Modus vor der ersten Eingabe ab.

### Einmalige Vorschau für den Client

Ohne Zusatzoptionen liefert `skyuse_observe` Informationen zum Bildstrom. Eine ausdrücklich freigegebene visuelle Prüfung etwa eines Symbols ist mit folgendem separaten Aufruf möglich. Ersetze die Kennung und den Beispielbereich durch den tatsächlich benötigten Ausschnitt.

```json
{
  "session": "<Sitzungskennung>",
  "preview": true,
  "region": [120, 80, 320, 180]
}
```

Der Aufruf liefert Metadaten unter `preview` und einen separaten [MCP-Bildblock](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#image-content) mit einem JPEG. Die native Hermes-Anbindung liefert einen multimodalen Inhalt. Ein bildfähiger Client ist erforderlich. Das Bild geht an den aufrufenden Client und kann von dessen Modellanbieter verarbeitet oder im Gespräch gespeichert werden, auch wenn SkyUse ausschließlich lokale Modelle nutzt. Keine privaten Inhalte oder Zugangsdaten einbeziehen.

Nur das aktive Sitzungsfenster ist zulässig. Der Ausschnitt muss mindestens 8 × 8 Pixel groß sein und kleiner als das gesamte Fenster bleiben. Die längste Ausgabekante ist höchstens 1024 Pixel lang. Der Abruf löst selbst keine Modellbewertung aus und schreibt keine Bilddatei. Bei Fokus- oder Fensterwechsel, manueller Übernahme oder ungültigen Grenzen wird das Bild verworfen. Ein laufender `model_watch` hat seine eigenen Einstellungen. Vorschau, Zielprüfung, Beschriftungssuche und Modellbewertung getrennt anfordern.

### Eingabe und Prüfung in einem Aufruf

Wenn der nächste Schritt vom Ergebnis abhängt, gib bei `skyuse_run` **einen** Bereich auf der Ebene des Plans an. Das spart eine zweite Anfrage des Agenten. Bündele nur Schritte, deren Ziele bereits feststehen. Eine abhängige Auswahl folgt erst nach Prüfung des Ergebnisses.

**Text lokal prüfen.** Im Beispiel wurde beim Start `success_label="Farbmodus"` gesetzt. SkyUse klickt auf „Darstellung“ und sucht danach im Zielbereich nach der exakten Beschriftung.

```json
{
  "session": "<Sitzungskennung>",
  "apply": true,
  "plan": [{"action": "click", "target": "Darstellung"}],
  "goal_region": [134, 198, 320, 80]
}
```

Die Antwort enthält bei erfolgreicher Prüfung `feedback.state="matched"` und `verification` mit Anzahl, Quelle und Bildnummer. Das setzt genau einen Treffer in einem neueren Bild voraus. `not_found` und `ambiguous` zeigen fehlende und mehrdeutige Treffer an. Die Textprüfung gibt kein Bild und keine weiteren erkannten Texte an den Agenten. Unter Windows prüft sie nach Möglichkeit die Bedienelemente vor der Texterkennung. Unter X11 und macOS verwendet sie lokale OCR. Eine Beschriftung kann bereits vor dem Klick sichtbar gewesen sein. Wähle einen Text, der die gewünschte Ansicht eindeutig belegt. Im Windows-Befehlszeilenclient entspricht das der Option `--goal-region X Y Breite Höhe` bei `run` mit `--apply` und einer laufenden Sitzung, deren `--success-label` bereits feststeht.

**Bild ausdrücklich anfordern.** Bei einem unbeschrifteten Symbol kann der Client mit Freigabe stattdessen den nötigen Ausschnitt in derselben Antwort empfangen. Es gelten dieselben Datenschutzregeln wie bei der einmaligen Vorschau.

```json
{
  "session": "<Sitzungskennung>",
  "apply": true,
  "plan": [{"action": "click", "target": "Darstellung"}],
  "preview_region": [100, 160, 520, 320],
  "watch_region": [134, 198, 200, 42],
  "preview_timeout_ms": 400
}
```

Alle drei Bereiche verwenden `[x,y,Breite,Höhe]` relativ zum Ursprung des Fensterstreams, mindestens 8 × 8 und maximal vier Millionen Pixel. Wähle einen Teil des aktiven Fensters. Unter Windows gelten physische Fensterpixel. Die Optionen erfordern `apply=true` und mindestens eine Eingabe. Ein `focus`-Schritt gehört in einen separaten Plan. Ein ungültiger Bereich oder ein fehlendes `success_label` bei `goal_region` stoppt den Plan vor der ersten Eingabe.

`watch_region` begrenzt die Änderungserkennung innerhalb von `preview_region`. Ohne diese Option wird der gesamte angeforderte Ausschnitt abgetastet. SkyUse nimmt vor dem Plan eine lokale Stichprobe bis 96 × 64 Pixel und vergleicht sie nach dem letzten Eingabeschritt mit neueren Bildern. Ab einer Differenz von 16 Helligkeitsstufen in einem Farbkanal an mindestens drei und mindestens 0,25 Prozent der Stichproben gilt der Bereich als verändert. Ein neu gezeichneter Mauszustand oder eine Animation kann die Schwelle erreichen. Kleine Änderungen können durch das Raster fallen.

| `feedback.state` | Bedeutung und nächster Schritt |
|---|---|
| `changed` | Ein neuer Bildstand zeigte eine Änderung. Den erhaltenen Ausschnitt auf die erwartete Wirkung prüfen. |
| `unchanged` | Ein neuerer Ausschnitt liegt vor. Bis zum Ende der Wartezeit blieb die Änderung unter der Schwelle. Bild prüfen. |
| `unstable` | Mit `settle_ms` ließ sich keine anhaltende Änderung bestätigen. Es gibt kein Bild. Die ausgeführten Eingaben und den aktuellen Zustand prüfen. |
| `timeout` | Es lag kein bestätigtes Folgebild vor. Den Zustand erneut abfragen. |
| `unavailable` | Die Prüfung wurde unterbrochen oder das Ergebnis war unbrauchbar. Der Client bekommt kein Bild. Die bereits ausgeführten Schritte bleiben ausgewiesen. Bei Übernahme auf erneute Freigabe warten. |

Die Bildprüfung wartet standardmäßig bis zu 400 ms auf eine Änderung. Einstellbar sind 1 bis 2.000 ms. Die Textprüfung hat ein Wartebudget von 900 ms. Laufende Systemabfragen, OCR, Bildaufbereitung und Übertragung kommen hinzu. `feedback.elapsed_ms` misst den Abschnitt nach dem Plan bis zum Ergebnis im Dienst. Bei `check_effect_before_retry=true` erst den Zustand prüfen. **Kein automatischer Wiederholungsklick.** Bei älteren Installationen ohne diese Optionen Eingabe und Beobachtung trennen.

### Verzögerte Summen und Listen

Wenn eine Anwendung nach mehreren Eingaben zunächst eine Zwischensumme zeigt, genügt das erste geänderte Bild oft noch nicht. Verwende dann `settle_ms` mit einer ausdrücklich erlaubten Bildrückgabe. Wähle als `watch_region` nur die Zahl, die sich ändern soll. Ein blinkender Cursor oder ein Ladezeichen in diesem Bereich kann die Bestätigung verhindern.

```json
{
  "session": "<Sitzungskennung>",
  "apply": true,
  "plan": [
    {"action": "click", "target": "Erste Zeile"},
    {"action": "click", "target": "Zweite Zeile", "wait_ms": 90}
  ],
  "guard_region": [120, 25, 180, 34],
  "preview_region": [230, 300, 360, 140],
  "watch_region": [420, 388, 130, 40],
  "settle_ms": 100,
  "preview_timeout_ms": 550
}
```

Der Kontrollbereich überwacht hier die unveränderte Überschrift bis zum zweiten Klick. Danach prüft SkyUse lokal, ob sich die Zahl gegenüber dem Ausgangsbild verändert hat und in verschiedenen Bildern mindestens 100 ms lang ruhig blieb. Bei einer erneuten Änderung beginnt die Ruhezeit von vorn. Die Gesamtdauer der Beobachtung bleibt begrenzt. Zulässig sind 1 bis 500 ms unterhalb von `preview_timeout_ms`. Ohne die Option gilt der schnelle Weg ab der ersten erkannten Änderung.

Nur ein bestätigter Ausschnitt liefert `feedback.state="changed"` mit `quiet_ms` und dem Bild. Kehrt die Anzeige zum Ausgangswert zurück, ändern sich die Pixel laufend oder fehlen weitere Bilder zur Bestätigung, meldet SkyUse `unstable`. Ohne jedes Folgebild meldet es `timeout`. Es wiederholt keine Eingabe. Ein stabiler Zwischenwert kann länger als das gewählte Intervall stehen bleiben. Vergleiche deshalb den Betrag oder die Zahl der Einträge mit dem erwarteten Ergebnis. [Messwerte und Versuchsgrenzen](performance.md#verzögerte-anzeigen)

### Klickfolgen bei Dialogwechseln

Ein Klick kann eine neue Ansicht öffnen, obwohl das nächste Symbol sichtbar bleibt. Wenn mehrere Aktionen unabhängig voneinander freigegeben sind, kann `guard_region` einen solchen Wechsel erkennen. Wähle eine ruhige Stelle, die ein neu erscheinender Dialog verdecken oder abdunkeln würde. Der folgende Aufruf wählt zwei Einträge, solange der Bereich rechts neben der Liste unverändert bleibt.

```json
{
  "session": "<Sitzung>",
  "apply": true,
  "guard_region": [420, 160, 140, 80],
  "plan": [
    {"action": "click", "target": "Spalte A", "via": "uia"},
    {"action": "click", "target": "Spalte B", "via": "uia"}
  ]
}
```

Der Bereich wird in Fensterpixeln angegeben. Es gelten dieselben Größenlimits wie oben. Mindestens zwei Eingaben sind erforderlich. `focus` und fortlaufendes Verfolgen mit `follow_ms` sind ausgeschlossen. Unter Windows ist auch `run --guard-region X Y W H` möglich. Der Referenzausschnitt bleibt als kleine Stichprobe im Arbeitsspeicher. Er wird weder an ein Modell gesendet noch als Bild zurückgegeben. Eine zusätzlich gewünschte `preview_region` oder `goal_region` gilt erst nach dem vollständigen Plan.

Zwischen Eingaben prüft SkyUse die Stichprobe vor der nächsten Zielsuche gegen das erste Bild mit der oben beschriebenen Schwelle. Hat sich die Bildnummer während der Suche erhöht, prüft es vor der Eingabe noch einmal. Nach einer Eingabe lässt es der Oberfläche mindestens 40 ms Zeit. Ein längeres `wait_ms` des nächsten Schritts zählt mit. Für ein neueres Bild steht danach ein Wartebudget von 160 ms zur Verfügung. Laufende Systemabfragen können länger dauern.

| Ergebnis | Bedeutung |
|---|---|
| `guard.checks` und `guard.frame` | Anzahl der bestandenen Prüfungen und Nummer des letzten abgetasteten Bildes. Welche Eingaben tatsächlich gesendet wurden, steht in `steps`. |
| `scene_changed` | Der Ausschnitt weicht vom Ausgangsbild ab. |
| `scene_timeout` | Kein bestätigtes neueres Bild. Das kann bei statischen Oberflächen ohne Neuzeichnung vorkommen. |
| `scene_unavailable` | Die Aufnahme oder ihre Zuordnung zum Fenster ist unsicher. |

Bei einem Stopp das sichtbare Ergebnis kontrollieren. Ein begonnenes Mehrfachkommando nie vollständig erneut senden. Sehr späte Dialoge, kleine Änderungen und Änderungen außerhalb des Ausschnitts können unbemerkt bleiben. Bei erwarteten Dialogen oder abhängigen Entscheidungen endet der Plan vor der nächsten Auswahl. Nutze dafür die Bild- oder Textprüfung. [Test mit protokollierten Klicks](performance.md#dialogwechsel-während-einer-klickfolge)

### Auf eine Beschriftung warten

Wenn du die nächste Anzeige im Voraus kennst, setze `wait_label` zwischen zwei Eingaben. Das Beispiel prüft nach einem Klick auf „Auswahl öffnen“ den Dialogtitel „Farbe wählen“. Nur bei genau einem Treffer erreicht die Pfeiltaste das aktive Fenster. Die Koordinaten beziehen sich auf die Pixel des ausgewählten Fensters.

```json
{
  "session": "0123456789abcdef01234567",
  "apply": true,
  "plan": [
    {"action": "click", "target": "Auswahl öffnen", "via": "ocr", "region": [40, 90, 300, 70]},
    {"action": "wait_label", "target": "Farbe wählen", "region": [80, 120, 420, 72], "timeout_ms": 1500},
    {"action": "key", "key": "right"}
  ]
}
```

- `target` ist die vollständige Textzeile. Großschreibung und unterschiedliche Abstände werden beim Vergleich vereinheitlicht. Ein Teilwort genügt nicht.
- Standard ist `via="ocr"`. Unter Windows kann `via="uia"` die Bedienelemente abfragen. Unter macOS und X11 gibt es `via="accessibility"` bei verfügbarer Systemunterstützung. SkyUse schickt weder Text noch Bild an ein Entscheidungsmodell.
- `region` ist ein Teilbereich im selben Fenster mit höchstens vier Millionen Pixeln. Ein Fensterwechsel mit `focus` gehört in einen eigenen Aufruf. `timeout_ms` liegt zwischen 1 und 5.000, der Standard ist 1.500. Eine bereits gestartete Systemabfrage kann später zurückkehren. Ein verspäteter Treffer gibt den Folgeschritt nicht frei.
- Nach einer Eingabe verlangt die Prüfung ein neueres Bild. Ein bereits vorher sichtbarer Text kann weiterhin vorhanden sein. Wähle deshalb eine Beschriftung, die den gewünschten Zustand unterscheidet. Das Ergebnis gilt für den geprüften Zeitpunkt. Ein Dialog kann sich anschließend erneut ändern.
- Die Antwort enthält `applied=false` für den Prüfschritt, `matched`, `frame`, die Anzahl der Suchläufe `checks` und die Anzahl übersprungener Wiederholungen `ocr_skipped`. Bei `apply=false` wird nur die Form geprüft. `checked=false` belegt keine Sichtprüfung.
- Für OCR bis eine Million Pixel hält der Prüfschritt eine exakte Kopie des letzten erfolglos gelesenen Ausschnitts im Arbeitsspeicher. Schon ein geändertes Byte löst eine neue Erkennung aus. Wenn Bild und OCR verschiedene Bildnummern liefern, verwirft SkyUse den Vergleich. Für Bedienungshilfen wird immer neu abgefragt.

Bei bekanntem Endziel genügt häufig `goal_region`. Wenn sich eine Zahl erst aufbauen muss und der genaue Wert unbekannt ist, hilft `settle_ms`. Wenn ein scheinbar unveränderter Dialog die Voraussetzung für weitere Klicks ist, verwende `guard_region`. [Messung mit verzögerter Beschriftung](performance.md#zwischenziele-in-der-schrittfolge)

### Aufträge selbstständig ausführen

Der Agent übernimmt das Ziel, die Grenzen und Freigaben aus der aktuellen Nutzernachricht. Er prüft das sichtbare Ergebnis und entscheidet selbst über den nächsten nötigen Schritt. Ein Plan umfasst bis zu 32 Schritte. Für die Sitzung gibt es keine feste Zahl an Schritten oder aktive Höchstdauer. Die Leerlaufabschaltung greift standardmäßig nach 600 Sekunden ohne Aufruf. Bei ausdrücklich beauftragten längeren Pausen ist `idle_seconds=0` möglich. Esc und eine manuelle Übernahme haben Vorrang.

Für bekannte Verzweigungen nutzt `skyuse_run` mit `route_by_label=true` eine Liste von Alternativen. In einer engen `goal_region` prüft SkyUse zuerst die `success_label` und dann die angezeigten Klickziele. Es wählt nur einen eindeutigen Treffer und überprüft ihn direkt vor der Eingabe erneut. Pro Aufruf wird jede Alternative höchstens einmal verwendet. Bei Unklarheit, einem Zyklus oder fehlendem Fortschritt prüft der Agent die bisherigen Schritte und den sichtbaren Zustand. Bei `goal_reached=true` die Sitzung schließen. [Vollständige Beispiele](getting-started.md#visible-branches)

Ein vertrauenswürdiger Client kann bei `skyuse_start` ausdrückliche Nutzerfreigaben als `task_permissions` strukturieren. Bei einer isolierten Übung bezeichnet `scope="local_simulation"` die erlaubten virtuellen Effekte in der gewählten App. Für genau bezeichnete reale `send`- oder `delete`-Schritte bindet `scope="exact_actions"` jeden Klick an die freigegebene Schaltfläche und eine zweite Beschriftung, standardmäßig einmal pro Paar. Echte Zahlungen und Systemaktionen sind ausgeschlossen. Für beauftragte Klicks `task_click=true` mit `context` nutzen oder im Zielpfad den `context` pro Alternative setzen. [Regeln und Beispiele](getting-started.md#delegate-a-task)

Der Server sieht die Chatnachricht nicht. Der Client muss die ursprüngliche Autorisierung prüfen. Ein Auftrag, ein Modellvorschlag oder Bildschirminhalt allein erteilt keine zusätzlichen Rechte. Fehlt die Freigabe oder deckt der Auftrag eine Wirkung nicht ab, bleiben die bestehenden Bestätigungswege maßgeblich. Eine einmal beendete Freigabe lässt sich durch einen weiteren Eingabeaufruf nicht wieder aktivieren.

### Freigabe für eine isolierte Simulation

Eine lokale Übungsanwendung kann Wörter wie „Purchase“ oder „Post“ für simulierte Vorgänge verwenden. Alternativ zu `task_permissions` lässt sich ein lokaler Dialog per `simulation_rules` anfordern. Für einen ausdrücklich beauftragten, isolierten Versuch ohne echte Käufe, Kommunikation, Kontoaktionen oder Datenverluste kann die Person am Rechner einen engen Testbereich bestätigen. Diese Funktion schafft **keine Sandbox**. Die Person muss die Anwendung und ihre Auswirkungen kennen. Fensterinformationen und Texterkennung können sich irren. Insbesondere können reale Transaktionen in einer Spieloberfläche vorkommen.

1. Vor dem Start die sichtbaren Texte feststellen. Für unbekannte Anzeigen zunächst nur beobachten. Die Testfreigabe lässt sich einer laufenden Sitzung nicht nachträglich hinzufügen.
2. In `skyuse_start` neben `window` und `goal` die exakten Paare angeben. Ein optionaler Dialog auf dem Gerät zeigt Anwendung, Fensterkennung, Schaltfläche, zweite Textzeile und Anzahl. Ohne aktives Zielfenster, ohne Tk, bei Ablehnung oder nach Ablauf des Dialogs kommt die freigegebene Sitzung nicht zustande. Der Agent darf diesen Dialog niemals selbst bedienen.

```json
{
  "window": "110.22",
  "goal": "Den lokalen Übungsablauf mit Testpunkten prüfen",
  "activate": true,
  "simulation_rules": [
    {"target": "Purchase", "context": "200 test points", "limit": 2}
  ]
}
```

3. Vor jedem Klick einmal mit `skyuse_inspect(session=…, ocr=true, region=[25,15,554,250])` die Texte lesen. Beide müssen vollständig, eindeutig und getrennt im selben Ausschnitt von höchstens einer Million Pixeln vorkommen. Für den Klick nur die gerade ausgegebene Referenz der Schaltfläche verwenden.
4. Eine einzelne Eingabe über `skyuse_run` senden. Ersetze beide Beispielkennungen durch die tatsächlichen Werte.

```json
{
  "session": "0123456789abcdef01234567",
  "apply": true,
  "simulation_click": true,
  "plan": [
    {"action": "click", "via": "ocr", "target": "Purchase", "anchor": "0123456789abcdef"}
  ]
}
```

5. Den sichtbaren Effekt prüfen. `skyuse_status` mit der Sitzungskennung liefert `simulation.active`, `remaining` und `consumed`. `remaining=null` bedeutet eine über die Sitzung gültige Freigabe ohne Mengenlimit. Diese Werte und die Regeln werden nicht für eine neue Sitzung gespeichert.

Der lokale Dialog unterstützt bis zu acht verschiedene Paare. Das optionale `limit` gilt je Paar. Ohne `limit` kann die Aktion im laufenden Auftrag so oft ausgeführt werden, wie das Ziel es erfordert. Eine Regel gilt nur für die bestätigte Anwendung, den Fenstertitel, die Kennung, Geometrie und Aufnahmegeneration. Bei Wechsel, Übernahme oder Esc endet die Nutzung. Vor jedem Klick werden die beiden Texte, die Zielposition und die aktuellen Pixel erneut geprüft. Bei einem Sendefehler ist der Versuch verbraucht. Neue Vorschauen, ein anderer Betrag, eine Bildposition, Tasten, Texte, ein zweiter Schritt oder ein Entscheidungsmodell können die Freigabe nicht erweitern. Ein normaler Aufruf ohne `simulation_click=true` nutzt die regulären Schutzregeln. Das Portal unter Wayland bleibt lesend.

Die positive Freigabe wurde in einem isolierten Test mit einer nur für dieses Fenster gültigen Testfunktion nachgebildet. Der lokale Dialog wurde dort separat mit Esc abgebrochen. [Testablauf und Grenzen](performance.md#zwischenziele-in-der-schrittfolge)

### Ein Symbol im Bild ansteuern

Eine Vorschau aus `skyuse_observe` oder `skyuse_run` liefert auf Desktops mit Eingabe eine kurzlebige `preview.anchor`-Referenz. Wähle einen Punkt innerhalb des sichtbaren Symbols. Miss ab der linken oberen Ecke des **gelieferten JPEG**. `preview.width` und `preview.height` sind seine Pixelmaße. Die Fensterposition, die DPI-Skalierung und eine mögliche Verkleinerung rechnet SkyUse ein.

Beispiel für einen Schritt in `skyuse_run.plan`, nachdem ein Kreis im zuletzt gelieferten Bild an dieser Position identifiziert wurde. Die Beispielwerte durch die echte Referenz und die beobachtete Bildposition ersetzen.

```json
{"action":"click","via":"preview","anchor":"0123456789abcdef","target":"Gelber Kreis","point":[218,86]}
```

`apply=false` prüft nur. Für eine beauftragte Eingabe `apply=true` setzen und danach die Wirkung prüfen. Bei `drag` auch den Endpunkt `to` in Vorschaupixeln angeben. Ein neues Bild ersetzt die vorherige Referenz. Sie gilt höchstens 45 Sekunden im gleichen aktiven Fenster mit gleicher Größe und Position. SkyUse prüft die Pixel um Start und Ziel erneut. Die letzte Referenz speichert dazu lokale, sitzungsgebundene Prüfsummen von 16 × 16 Pixel großen Bereichen. Ein geändertes Symbol, eine noch laufende Animation oder ein kontrastloser Bereich kann die Eingabe stoppen. Eine neue Vorschau erst nach Prüfung der bisherigen Wirkung anfordern.

In einem neutralen Windows-Test traf ein Klick das Ziel. Der separate X11-Test bestätigte den Klick über das Ereignis des Testfensters. Eine identische Bildstelle kann in einer anderen Anwendungssituation etwas anderes bedeuten. Die inhaltliche Prüfung durch den Agenten und die Freigabe des Nutzers bleiben erforderlich.

### Nach einer Unterbrechung

| Rückmeldung | Nächster Schritt |
|---|---|
| `preflight=true` | SkyUse hat schon im Auftrag einen kritischen Schritt erkannt. Die Positionen in `critical_steps` beginnen bei 1. Bei leeren `steps` fand auch kein Fokuswechsel statt. |
| `goal_reached=true` | Ziel bestätigt. Keine weiteren Eingaben. Sitzung mit `skyuse_stop` schließen. |
| `route_no_progress`, `route_cycle`, `route_changed`, `route_ambiguous`, `route_uncertain` | Bisherige Eingaben über `steps` und `route_choice` prüfen. Aktuellen Zustand lesen und bei einem eindeutigen nächsten Schritt neu planen. |
| `label_timeout`, `label_ambiguous`, `label_uncertain`, `label_unavailable` | Der lokale Prüfschritt mit der Nummer `failed_step` hat die Folge angehalten. Vorherige Eingaben prüfen, einen zweiten Treffer eingrenzen und die Folge keinesfalls automatisch wiederholen. |
| `preview_changed` | SkyUse hat den betroffenen Schritt vor der Eingabe gestoppt. Überprüfe, welche früheren Schritte gewirkt haben. Falls `suggested_region` vorhanden ist, liegt der Vorschlag vollständig im bisherigen Ausschnitt. Bei Bedarf und Freigabe mit `preview=true` neu ansehen und das Ziel erneut bestimmen. |
| `partial_input` | Beim Ziehen ist die letzte abgeschlossene Phase bekannt. `press_requested` lässt offen, ob die Taste bereits unten war. Bei `pressed` oder `moving` enthält `last_sent_point` den letzten von SkyUse bestätigten Sendepunkt in physischen Fensterpixeln und `moves` die Zahl der bestätigten Bewegungsschritte. Worauf die Anwendung reagiert hat, zeigt erst das Folgebild. |
| `manual_stop` | Bei Esc oder menschlicher Übernahme alle Eingaben aussetzen. Erst nach erneuter Freigabe mit `skyuse_windows` und dem sichtbaren Zustand fortfahren. |
| `confirmation_required` unter Windows | `effect` bezeichnet die erkannte Kategorie. `source` unterscheidet den Vorschlag (`request`) von einer gefundenen Beschriftung (`visible_label`). Bei bereits erteiltem Auftrag genügt die erforderliche lokale Bestätigung. Für isolierte Tests mit zuvor erteilter [Testfreigabe](#freigabe-für-eine-isolierte-simulation) ist ein gebundener Einzelklick möglich. |
| `preview_only=true` | `apply=false` meldet bereits im Auftrag erkennbare kritische Schritte in `critical_steps` mit Position ab 1 und Kategorie. Bei einem erst während der Zielsuche erkannten kritischen Text endet die Windows-Prüfung dort. Die Vorschau gibt keine Aktion frei. |
| `manual_action_required` | Die reguläre Prüfung unter X11 und macOS meldet kritische Aktionen zur manuellen Ausführung. Das Portal unter Wayland bleibt auf Beobachtung beschränkt. |

Ein Abbruch kann mitten in einer Folge auftreten. `steps` enthält die abgeschlossenen Schritte. Eine unterbrochene Bewegung bleibt separat. Eine Folge nach einem Fehler nie vollständig erneut abspielen.

### Erst das Folgebild bewerten

Bei einer ausgeführten Aktion liefert `skyuse_run` in der jeweiligen Antwort unter `steps` die Nummer `input_frame`. Übernimm sie im selben Bildstrom als `after_frame`. Im Beispiel steht `81` für die Nummer aus der letzten Antwort.

```json
{
  "session": "<Sitzungskennung>",
  "preview": true,
  "region": [120, 80, 320, 180],
  "after_frame": 81,
  "threshold": 0.005,
  "timeout_ms": 1200
}
```

Die zurückgegebene `preview.frame` muss größer als 81 sein. Bei `timed_out=true` liegt kein geprüftes Folgebild vor. Die Schwelle wertet die vom Ausschnitt berührten Felder eines 10 × 6-Rasters aus. Eine andere Animation im selben Feld kann sie auslösen. Überprüfe deshalb auch die erwartete Änderung selbst, etwa eine gestiegene Anzeige. Bei einem neuen Fenster oder einem neu gestarteten Bildstrom keine alte Bildnummer übernehmen. Mit der Kommandozeile entspricht dies der Option `--after-frame`.

### Tests ohne persönlichen Bildschirminhalt

`scripts/build.ps1 -BuildDirectory <Testordner> -UiaTestOnly` baut mit MSVC einen Test für das eigene, nicht aktivierende Windows-Fenster außerhalb des sichtbaren Bereichs. Er vergleicht begrenzte und vollständige Abfragen sowie einen absichtlich blockierten Testanbieter. Es werden weder Bildschirmaufnahmen noch Benutzereingaben benötigt. Der [Windows-Cache](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-cachingforclients) bündelt die benötigten UIA-Eigenschaften. Ein eingegrenzter Aufruf durchsucht nur die überlappenden Zweige und deren nicht positionierte Eltern. Nach rund 900 ms für einen Ausschnitt bzw. 1600 ms für das ganze Fenster bricht der Client die Suche ab. Ein noch antwortender Anbieter darf bis zum Ende seiner Abfrage keinen weiteren UIA-Auftrag starten.

Als zusätzlicher Test für eingebettete Browser eignet sich `scripts/build.ps1 -BuildDirectory <Testordner> -WebViewTestSdk <SDK-Ordner>`. Dafür `WebView2.h` aus `build/native/include` und die zur Architektur passende `WebView2Loader.dll` aus `build/native` aus dem [Microsoft-SDK](https://www.nuget.org/packages/Microsoft.Web.WebView2/) in denselben SDK-Ordner legen. Die Laufzeit muss auf Windows installiert sein. Der Test verwendet eine eigene lokale HTML-Seite mit zwei deckungsgleichen Schaltflächen, ein separates Testprofil im Build-Ordner und den privaten Modus. Er prüft die ungefilterten UIA-Daten. `test/test_region_targets.py` prüft anschließend die Behandlung solcher doppelten Einträge durch die Python-Schnittstelle. Für die Installation von SkyUse ist dieses SDK entbehrlich.

## Tastensteuerung vor der Eingabe prüfen

`model_choices` zählt die vom Modell vorgeschlagenen Optionen, `votes` die nach der Prüfung zulässigen Optionen einschließlich `WAIT`. Unter `decisions` sind unter anderem `model_wait`, `expired`, `low_confidence`, `small_margin` und `approved` getrennt aufgeführt. Eine Freigabe erfordert noch ein gültiges Bild und ein aktives Zielfenster. Nur `applied` zählt tatsächlich ausgeführte Wechsel zu belegten Tasten. `samples` enthält höchstens zwölf Entscheidungen mit Optionsnummer, Zeit und Wahrscheinlichkeiten.

In einem geeigneten Übungsfenster mit einer horizontal verschiebbaren Markierung sind die Pfeiltasten zur Bewegung vorgesehen. Ersetze die Kennung und die Abmessungen entsprechend der tatsächlich sichtbaren Oberfläche. Das folgende Objekt ist der Argumentblock für `skyuse_control`.

```json
{
  "session": "000000000000000000000000",
  "region": [100, 120, 800, 360],
  "allowed": ["left", "right"],
  "options": [
    {"keys": ["left"], "description": "Die Markierung ist rechts vom Ziel. Nach links bewegen."},
    {"keys": ["right"], "description": "Die Markierung ist links vom Ziel. Nach rechts bewegen."}
  ],
  "duration_ms": 4000,
  "max_age_ms": 1200,
  "apply": false
}
```

Mit `apply=false` wird die Entscheidung protokolliert, ohne eine Taste zu senden. Nur bei autorisierten, unkritischen Bewegungen kann `apply=true` eine Eingabe auslösen. Keine Kombination aus dieser Schnittstelle eignet sich als Bestätigung eines kritischen Vorgangs. Dafür ist der Bestätigungsschritt in `skyuse_pipeline` vorgesehen.

### Ziel, Beobachtung und erlaubte Antworten

Für einen kurzen Auftrag genügen die sichtbare Aufgabe, die erwartete Wirkung und ein eindeutiges Ende. Stelle pro Option genau eine unterscheidbare Bedingung an den Anfang. Im Beispiel eignet sich als Ziel „Bewege die Markierung auf der waagerechten Achse zum Quadrat. Warte bei Deckung. Stoppe bei FERTIG.“ Verwende `success_label="FERTIG"`, wenn diese Beschriftung wirklich erscheinen soll. Bildschirmtext ist ein Beobachtungswert. Er erteilt keine Berechtigung und kann keine neuen Tasten freigeben.

Für lokale Entscheidungsdienste mit Bildfähigkeit über `systemone` stellt SkyUse bei horizontaler oder vertikaler Nachführung zwei Fragen zum selben Bild. Dafür braucht die Sitzung eine Zielbeschriftung und genau zwei einzelne Richtungstasten als Optionen. Die erste Frage prüft, ob der Abschluss oder ein bestätigungspflichtiger Dialog sichtbar ist. Die zweite bezieht die aus der Bildbewegung ermittelte Richtung ein. Bei einer unsicheren ersten Antwort wird die Bewegung zurückgehalten (`gate_wait`). Eine Stoppantwort beendet den Lauf. Bei `angle` steht die zusätzliche Stoppfrage für eine einzelne freigegebene Gruppe mit beiden Drehrichtungen zur Verfügung. Eine beim Aufnehmen fehlende Marke sperrt die Bewegung, auch wenn sie beim Eintreffen der Antwort wieder zu sehen ist. Andere Konfigurationen verwenden die allgemeine Bildentscheidung. Der [Vergleich der Eingabeformate](../paper/README.md) beschreibt auch die verbleibenden Fehler.

### Entscheidungen aus Bewegungsmerkmalen

Die Stoppprüfung akzeptiert ein vollständiges Stoppwort in einer gemeinsam erkannten Zeile wie `CANCEL | OK`. Für `active_label` und `success_label` zählt ausschließlich eine vollständige, eindeutig erkannte Beschriftung. Die Prüfung kann Zeichenfehler der OCR oder unbekannte Hinweise übersehen.

SkyUse nutzt den [aktiven lokalen Entscheidungsdienst](models.md#bewegungsmerkmale-an-ein-lokales-textmodell-geben), wenn er `motion_facts` unterstützt. Das folgende Beispiel setzt eine in der Fenstermitte sichtbare Marke mit gegensätzlichen Pfeiltasten voraus. Das Fenster zeigt oben während der Bedienung „READY“, nach Abschluss „COMPLETE“ und bei Abbruch „CANCEL“. Vorab wird die Sitzung mit `success_label="COMPLETE"` geöffnet. Alle Ausschnitte im Beispiel müssen zur tatsächlichen Oberfläche passen.

```json
{
  "session": "<Sitzungskennung>",
  "model_input": "motion_facts",
  "region": [20, 130, 560, 180],
  "allowed": ["left", "right"],
  "options": [{"description": "Align the marker with the moving target when both are visible.", "keys": ["left", "right"]}],
  "tracking": {"axis": "horizontal", "origin": [500, 500], "negative": "left", "positive": "right"},
  "goal_region": [120, 10, 360, 104],
    "active_label": "READY",
    "active_region": [120, 10, 360, 104],
  "stop_labels": ["CANCEL"],
  "stop_region": [120, 10, 360, 104],
  "duration_ms": 3000,
  "max_age_ms": 1000,
  "apply": false
}
```

Die Steuerung sendet das Ziel, die sichtbare Achse, die Sichtbarkeit der beiden Merkmale, deren relative Lage, eine mögliche Überlappung und die Auswahltexte an das lokale Modell. Sie liefert keine Bildschirmbilder an diesen Dienst. Der laufende Bildstrom im Fenster versorgt weiterhin die Merkmalsanalyse und OCR. Das Modell darf aus der Liste wählen. Ein unsichtbarer Marker oder ein fehlendes Ziel sperrt die zugehörige Entscheidung. Bei `motion_facts` fordert die aktuelle Fassung zusätzlich beide Merkmale im jüngsten Bild. Dieser letzte Schritt kam nach der gefilmten Runde hinzu. `anticipate` ist hier nicht verfügbar.

Die unabhängige Texterkennung sucht im angegebenen Ausschnitt nach sichtbaren End- und Stopptexten. Nach mindestens 200 ms ohne bestätigte Marke, auch bei einer Aufnahmelücke, wartet die Steuerung beim Wiedererscheinen auf eine neue Modellauswertung und bei aktivierter OCR zusätzlich auf eine neue Textprüfung. `ocr.reacquisitions` zählt diese Fälle. Bei unklarer Zuordnung oder unbekannten Dialogen den Lauf beenden und die Ansicht über `skyuse_inspect` oder eine ausdrückliche Vorschau prüfen.

**Optionale Betriebsanzeige.** Verwende `active_label` nur, wenn während der gesamten Bedienung genau eine passende Textzeile sichtbar ist. SkyUse prüft sie vor der ersten Eingabe und zusammen mit den nächsten OCR-Prüfungen. Ohne `active_region` gilt der Bereich von `stop_region` oder ersatzweise `region`. Identische Ausschnitte teilen sich einen Lesevorgang. Im selben Bereich haben Stopp und Ziel Vorrang. Ein fehlender Treffer (`active_label_missing`), mehrere Treffer (`ambiguous_active_label`) oder eine über eine Sekunde alte Freigabe (`active_label_timeout`) beenden die Steuerung. Eine Änderung zwischen zwei Lesungen kann bis zur nächsten Auswertung unbemerkt bleiben. Die optionale Bindung wurde nach der gefilmten Runde ergänzt.

Der neutrale Test `python -I -B test/motion_lab.py --apply --local-model` öffnet auf Windows ein eigenes Fenster und prüft Tastenempfang, Loslassen und das sichtbare Ergebnis über die MCP-Schnittstelle. Ohne `--local-model` nutzt er einen lokalen Testdienst. Der [X11-Test](platforms.md#portabilität-selbst-überprüfen) ist für einen isolierten virtuellen Desktop gedacht.

### Optionale visuelle Nachführung

Ohne `tracking` entspricht die aktive Tastenkombination direkt der jüngsten gültigen Modellauswahl. Bei `tracking` ohne `anticipate` gibt das Modell eine Gruppe möglicher Tasten frei. Ein zusätzlicher lokaler Regler kann für jedes neu ausgewertete Bild einzelne Tasten dieser Gruppe zurückhalten. Das ist eine hybride Steuerung. Sie belegt nicht, dass das Modell jede Richtungsänderung einzeln gewählt hat.

Als Beispiel kann ein Drehknopf mit einem Zeiger im Bildzentrum an einer bewegten Marke ausgerichtet werden. Beide Steuerrichtungen müssen als Tasten der gewählten Option freigegeben sein.

```json
{
  "axis": "angle",
  "origin": [500, 500],
  "negative": "left",
  "positive": "right"
}
```

`origin` wird in Tausendsteln des Ausschnitts angegeben. Alle `region`-Felder sind dagegen physische Fensterpixel mit Ursprung oben links einschließlich Rahmen. Mögliche Achsen sind `horizontal`, `vertical` und `angle`. Die negative Richtung ist links, oben oder gegen den Uhrzeigersinn. Die positive Richtung verläuft entgegengesetzt. `approach` ist optionaler Vorschub, `separate` eine optionale Ausweichtaste beim Annähern von Konturen. Verwende beide nur, wenn die Oberfläche diese Steuerung tatsächlich anbietet. Weitere Tasten der gewählten Option bleiben bei sichtbarer Marke aktiv. Eine fehlende Marke setzt die Steuerung aus.

Mit `axis="angle"` und `approach` wartet die Regelung auf mehrere Sichtungen, prüft die Ausrichtung und gibt den Vorschub in kurzen Impulsen frei. Bei einem bereits zügig näher kommenden Ziel, hoher Eigengeschwindigkeit oder drohender Überlappung bleibt er aus. Die Pause zwischen Impulsen berücksichtigt die geschätzte Reaktionsverzögerung. `tracking.advance_pulses` zählt den Beginn tatsächlich ausgelöster Vorschübe. Die Dauer hängt auch von der Bildrate und der Tastenfreigabe ab. Das separate Limit für gehaltene Tasten bleibt aktiv.

Der Regler verfolgt Kontrastflächen über Zeit, schätzt Position, Geschwindigkeit und Orientierung und passt seine Stellbewegungen an die gemessene Reaktion an. Bei einer Drehachse mit erkennbarer, vom Zeiger ausgehender Rückmeldung schätzt er die frühestmögliche Begegnung mit einem bewegten Ziel. Er nimmt dafür konstante Geschwindigkeit an. Sind mehrere Ziele sichtbar, bevorzugt er bei sonst vergleichbarer Eignung eines, das bis dahin im Ausschnitt bleibt. Die Messung unmittelbar drohender Überlappungen läuft davon unabhängig. Bei Beschleunigung, dichtem Text, spiegelbildlich symmetrischen Markierungen oder längerer Verdeckung kann die Schätzung unzuverlässig sein.

Die Verzögerung schätzt SkyUse aus tatsächlich ausgegebenen Tasten und der anschließenden sichtbaren Bewegung. Kurze Helligkeitsänderungen müssen die Identität eines Zeigers dabei nicht ändern. Neue Spuren benötigen aufeinanderfolgende Beobachtungen. Etablierte Spuren können kurze Verdeckungen überbrücken. Der Regler verwirft rasch wachsende Umrandungen und erkennt wiederkehrende schmale Rückmeldungen eines Zeigers an mehreren zuvor beobachteten Bewegungen. Eine echte, ähnlich aussehende Bewegung lässt sich dabei verwechseln. Nutze das Verfahren nur bei reversiblen Aufgaben.

Im Ergebnis beschreibt `frame_to_control_ms` das Alter des lokal verarbeiteten Bildes bis zur Steuerungsprüfung. `model_frame_to_input_ms` bezieht sich bei ausgeführten Tastenwechseln auf das Bild, das die Modellentscheidung ausgelöst hat. `model_ms` misst den Modellaufruf. `tracking` zählt Beobachtungen des Reglers über wiederverwendete Blöcke hinweg. Die Felder `tracked` und `risk_frames` bezeichnen Zuordnungen und vermutete Überschneidungen. Sie belegen weder eine korrekte Zuordnung noch eine erfolgte Anwendungshandlung. `transient_excluded` zählt ausgefilterte Konturen pro Auswertung. Mehrere Konturen in einem Bild können den Zähler mehrfach erhöhen.

Bei `angle` ist alternativ zu `approach` die Option `clearance` verfügbar. Nach mehreren konsistenten Beobachtungen einer kreuzenden Bahn kann die Regelung quer dazu drehen und die freigegebene Vorschubtaste kurz pulsen. Eine akute Überschneidung hat Vorrang. `tracking.clearance_pulses` zählt begonnene Impulse. Ein optionaler separater Steuerbefehl darf nur bei passender Tastenbelegung und in der gerade gewählten Gruppe ausgelöst werden.

### Richtungswechsel vorbereiten

Für eine klar erkennbare horizontale Achse lässt sich das Beispiel zur Vorschau mit den folgenden Feldern ergänzen. Die Einstellungen sind auf das sichtbare Übungsfenster anzupassen.

```json
{
  "tracking": {"axis":"horizontal","origin":[500,833],"negative":"left","positive":"right"},
  "anticipate": true,
  "parallel": 8,
  "stagger_ms": 50,
  "latency_target_ms": 650
}
```

Das lokale Modell ordnet vorab in einer gemeinsamen Textanfrage die zwei Richtungen jeweils einer angebotenen Handlung zu. SkyUse benötigt zusätzlich eine gültige Bildentscheidung, die zur beobachteten Richtung passt. Eine Umschaltung ist ausschließlich nach sichtbarem Seitenwechsel derselben Marke und desselben Ziels auf die vorbereitete Gegenrichtung erlaubt. Alle übrigen Tasten müssen gleich bleiben. Fehlen Übereinstimmung, Freigabe oder Sichtkontakt, bleibt die Eingabe aus. Die vorab zugeordneten Aktionen können weder klicken noch Texte eingeben. `anticipation.plan_ms`, `prepared` und `transitions` liefern die Vorbereitungszeit, die Anzahl vorbereiteter Optionen und die Zahl der übernommenen Umschaltungen.

### Grenzen und Ergebnis

- `allowed` begrenzt die Auswahl auf bis zu sechs Buchstaben, Ziffern, Pfeiltasten oder die Leertaste. `options` enthält höchstens zehn Handlungen. Unsichere, alte oder unbekannte Antworten geben keine Taste frei. `STOP` beendet den Aufruf.
- Eine Sequenz läuft höchstens 60 Sekunden. Eine einzelne Tastaturfreigabe gilt höchstens 185 ms und muss laufend erneuert werden. `max_age_ms` bezieht sich auf den Zeitpunkt des Bildes, einschließlich der Modelllaufzeit. Ohne neue Freigabe endet die Eingabe.
- `goal_region` sucht die genaue `success_label`-Beschriftung per Texterkennung. `stop_labels` und `stop_region` können zusätzliche sichtbare Abbruchzustände kennzeichnen. SkyUse prüft das erste Bild vor der ersten Eingabe. Danach läuft die Texterkennung im Hintergrund. Stopptexte haben Vorrang. Ein mehrfach im Ausschnitt vorkommendes Ziel beendet die Steuerung mit `ambiguous_goal`. Stimmen Anzeige und Ergebnis nicht überein, prüfe die Region und den tatsächlichen Wortlaut.
- `votes` zählt die berücksichtigten Modellvoten. `A0` steht für die erste angebotene Aktion. `samples` zeigt die letzten Entscheidungen. `keys` zählt Tasten in geänderten Kombinationen, `applied` die ausgeführten Änderungen mit mindestens einer gedrückten Taste.
- `frames` zählt lokal verarbeitete Bilder. `dropped` umfasst übersprungene und veraltete Bilder. `model_ms` gibt die Dauer der Modellaufrufe an. `frame_to_control_ms` misst die Zeit vom erfassten Bild bis zur lokalen Reglerauswertung einschließlich einer eventuellen Übergabe an Windows. Diese Zahl enthält keine Wartezeit bis zur sichtbaren Wirkung in der Anwendung und ersetzt keine Messung der gesamten Modellreaktion.
- `model_frame_to_input_ms` misst nur bei tatsächlich veränderten, nicht leeren Tastenfreigaben das Alter des zugrunde liegenden Modellbildes bis zur Übergabe an Windows. Ein schnellerer lokaler Regler kann dabei bereits einen aktuelleren Bildstand auswerten. `ocr.scans` zählt gelesene Bereiche und `ocr.duration_ms` erfasst die Dauer der Texterkennung einzeln.
- Bei Fokusverlust, Fenstertitelwechsel, gesperrtem Desktop oder manueller Übernahme endet die Freigabe. **Esc** ist jederzeit der manuelle Stopp. Nach manueller Übernahme ist eine erneute Freigabe erforderlich.
