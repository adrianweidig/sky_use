# SkyUse · Handbuch und Messungen

[English overview](../README.md) · [Auftragsfreigaben und Zielpfade](control.md#aufträge-selbstständig-ausführen) · [Freefall-Funktionsvergleich](freefall-coverage.md)

**Sichtbare Apps in SkyUse Studio, Codex, Claude Code und Hermes bedienen** · Windows, Linux und macOS · Version 4.7.3

Unter Windows führt dich [SkyUse-Setup-4.7.3.exe](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Setup-4.7.3.exe) durch die [Einrichtung](installation.md). Die EXE kann bei Bedarf nach deiner Zustimmung eine eigene Python-Laufzeit installieren.

Mit dem [grafischen Installer](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.pyz) wählst du Studio, die Freefall-Erweiterung und deine Clients aus. Prüfe die [Datei](distribution.md) und die [Systemvoraussetzungen](getting-started.md#platforms). Nutze Python 3.13 mit Tk. Starte die Datei unter Windows mit `py -3.13 SkyUse-4.7.3.pyz`, unter macOS oder Linux mit `python3.13 SkyUse-4.7.3.pyz`.

Öffne **SkyUse Studio** und wähle **Lernmodus**. Beim ersten Scan liest SkyUse die lokalen Programmregistrierungen. Blättere durch die Liste oder tippe einen Namen ein. Unter **Spitznamen** kannst du eigene Namen speichern und einzeln entfernen. Der Index enthält keine Dokumente, Bildschirmbilder oder Browserchronik. Du kannst ihn vollständig löschen. [Lernmodus](learning.md) · [Fenstersteuerung und Modelle](studio.md)

![Lernmodus mit fiktiven Beispielprogrammen](media/skyuse-learning.png)

Mit **Fenster wählen** gelangst du vom markierten Eintrag direkt zur Auswahl eines sichtbaren Fensters. Für eindeutige Beschriftungen wähle **Verbindung → Direktbefehle**. Dafür brauchst du keinen Planer. Im [Übungsfenster](../benchmarks/pilot_fixture.py) funktioniert beispielsweise `Klicke auf „Begin“. Warte auf „Reference“. Tippe „ALOE“.` Als Erfolgszeile dient `CONFIRMED`. [Messwerte und Anleitung für 4.0](validation-v4.md)

[**Version 4.7.3 herunterladen**](https://github.com/adrianweidig/sky_use/releases/tag/v4.7.3) · [Installation](#in-drei-schritten-starten) · [Neue Funktionen](#was-sich-aus-dem-spieltest-ergeben-hat) · [Arbeitsablauf](#ablauf)

SkyUse bedient ein ausgewähltes Fenster mit Maus und Tastatur. Der Agent startet die Sitzung mit einem konkreten Ziel und prüft nach einer Eingabe die sichtbare Wirkung. Ein beauftragter Fensterwechsel behält das Ziel bei. Unter Windows markieren ein blauer Lichtsaum und eine kleine Statusanzeige den aktiven Monitor. **Esc** beendet die Sitzung. Der Umfang hängt vom Desktop ab. Unter Wayland gibt es aktuell nur die Beobachtung eines freigegebenen Fensters.

[Modellwahl und Messwerte](#welches-modell-passt-zu-welcher-aufgabe) · [Zum direkten Vergleich mit Computer Use](#skyuse-und-computer-use-im-direkten-vergleich) · [Vergleich mit Peekaboo, Cua und weiteren Werkzeugen](#weitere-werkzeuge-für-desktopsteuerung) · [Whitepaper](../paper/main.pdf) · [Plattformen und Teststand](platforms.md)

[![SkyUse steuert im sichtbaren Chrome-Fenster eine laufende Runde. Aufnahme mit blauem Rahmen, Status, Zeit, Wellenanzeige und Tasteneingaben.](media/skyuse-poster.jpg)](media/skyuse-demo.mp4)

**[Video abspielen oder herunterladen](media/skyuse-demo.mp4)** · 1:59,2 Minuten · Full HD · 9,21 MB · [Zeitmarken und Einbettung](video.md)

SkyUse erreichte in dieser Runde Welle 10 mit 29.370 Punkten. Vom Startauftrag bis zur Bestätigung des sichtbaren Ziels vergingen 15 Minuten und 52 Sekunden. Der Film zeigt eine durchgehende Runde im Zeitraffer. Der blaue Rahmen und die Statusleiste wurden aus dem aktiven SkyUse-Renderer mit den aufgezeichneten Zuständen eingeblendet. [Wie das lokale Modell und die Bildverfolgung zusammenarbeiteten](#belastungstest-mit-einem-sichtbaren-chrome-fenster)

## Was sich aus dem Spieltest ergeben hat

Seit 3.5 arbeiten Agenten mit demselben Ziel über beliebig viele Aufrufe hinweg. Die Zahl der Aktionen und die aktive Laufzeit haben kein festes Gesamtlimit. Ein `route_by_label`-Aufruf kann selbstständig zwischen sichtbaren Alternativen wählen. Der Agent prüft unbekannte Zustände und setzt den Auftrag mit einem passenden Plan fort. Nach bestätigtem Ziel, Abbruch oder manueller Übernahme enden weitere Eingaben. Die [Anleitung mit Beispielen](getting-started.md#delegate-a-task) beschreibt, wie der Client Nutzervorgaben übernimmt.

Die Frage im Test war, ob ein Agent eine unbekannte Oberfläche auch über mehrere Dialoge hinweg bedienen kann. Zwei Beobachtungen waren besonders wichtig. Die Anwendung zeigte zunächst eine plausible Zwischensumme, und eine simulierte Stellenanzeige trug dieselbe Aufschrift wie eine Schaltfläche für eine echte Veröffentlichung.

| Situation | Was SkyUse jetzt tut |
|---|---|
| Der nächste Dialog erscheint später als erwartet. | [`wait_label`](control.md#auf-eine-beschriftung-warten) wartet zwischen Eingaben auf einen eindeutigen Text. Bis dahin bleibt die nächste Taste aus. Für identische Ausschnitte entfällt eine erneute OCR-Prüfung. |
| Ein Betrag wechselt nach dem ersten Bild noch einmal. | [`settle_ms`](control.md#verzögerte-summen-und-listen) wartet auf eine anhaltende Änderung im gewählten Ausschnitt. Bei bekanntem Endwert prüft `wait_label` die exakte Textzeile. |
| Ein späterer Schritt im Plan benötigt eine Freigabe. | [`preflight`](control.md#nach-einer-unterbrechung) nennt alle bereits erkennbaren kritischen Schritte ab Position 1. Der gesamte Plan hält vor der ersten Eingabe. Erst am Bildschirm erkennbare Risiken stoppen den betreffenden Schritt. |
| Dieselbe simulierte Aktion ist mehrmals nötig. | Die [lokale Testfreigabe](control.md#freigabe-für-eine-isolierte-simulation) gilt für den Auftrag. Eine Zahl wird nur bei ausdrücklicher Begrenzung gesetzt. Der Client kann virtuelle Aktionen bei Sitzungsbeginn aus der ausdrücklichen Nutzerfreigabe übernehmen. Ein verbrauchter Verweis funktioniert kein zweites Mal. |

**Ein Durchlauf pro Variante unter Linux ARM64.** Das neutrale Fenster protokollierte Klick, neue Beschriftung, Tastendruck und Loslassen in genau dieser Reihenfolge. Der Vergleich identischer Ausschnitte reduzierte die Zahl der OCR-Aufrufe von vier auf zwei. Die Zeit für den gesamten Aufruf betrug 407 bzw. 372 ms einschließlich 180 ms Verzögerung in der Anwendung. Aus zwei Durchläufen lässt sich kein allgemeiner Geschwindigkeitsvorteil ableiten. [Daten, Testaufbau und Einschränkungen](performance.md#zwischenziele-in-der-schrittfolge)

## Ein aktiver Entscheidungsdienst

**SkyUse ist ein Client.** Der Modellmanager wählt das Modell, lädt es und gibt den Speicher frei. Auf dem ASUS kann Eclipse vLLM die aktive Verbindung bereitstellen. SkyUse liest sie beim Sitzungsstart. Wenn du im Manager auf „Aus“ stellst, bleiben Fensterzugriff, Maus, Tastatur, lokale Bildverfolgung und OCR verfügbar. Weder ein neuer Auftrag noch eine Statusabfrage startet einen Modellserver.

| Aktive Auswahl im Modellmanager | Text und Auswahl | Bild | Bewegungsmerkmale |
|---|---|---|---|
| Clef-Flash über SystemOne | Ja | Ja | Ja |
| NVIDIA Nemotron Decision über decide | Ja | Nein | Ja |
| Anderer kompatibler Dienst | Gemäß Verbindung | Bei `image` | Bei `motion_facts` |
| Aus | Keine Modellanfrage | Keine Modellanfrage | Nur lokale Messung |

`skyuse_status` zeigt unter `models.decision` Quelle, Bereitschaft, Modell-ID, Protokoll und Fähigkeiten. Ein neuer Dienst wird erst in einer neuen Sitzung verwendet. Eine eigene, bewusst eingerichtete Verbindung hat Vorrang. [Automatische Erkennung und eigener Endpunkt](models.md)

## Beschriftungen vergleichen

Ab SkyUse 4.5 kann ein Agent in einer laufenden Sitzung zwei bis acht freigegebene Beschriftungen vergleichen. Beispiel für `skyuse_observe` mit der eigenen Sitzungskennung

```json
{
  "session": "0123456789abcdef01234567",
  "suggest": {
    "goal": "Wie sah das Dokument vor der letzten Änderung aus?",
    "labels": ["Druckvorschau", "Versionsverlauf", "Wortanzahl"]
  }
}
```

Der Wert `suggestion.index = 1` verweist auf „Versionsverlauf“. Die Zählung beginnt bei null. Bei `null` gibt es keine Empfehlung. Ein exakter Treffer braucht kein Modell. Bei Bedarf fragt SkyUse den lokal verbundenen Dienst höchstens zweimal. Eine widersprüchliche Antwort führt zur Enthaltung. Die Auswahl löst keinen Klick aus. Sichtbarkeit und Freigabe müssen vor einer Eingabe geprüft werden. Keine vertraulichen Texte übergeben. [Messwerte und Grenzen](../paper/v45/README.md)

## In drei Schritten starten

1. Entpacke das [ZIP der Version 4.7.3](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.zip) oder klone dieses Repository. Installiere Python ab 3.11. Für macOS und Linux sind außerdem Rust mit Cargo und die [Systempakete des jeweiligen Desktops](platforms.md) erforderlich.
2. Unter Windows `setup.cmd` doppelklicken. Unter macOS oder Linux `sh setup.sh` ausführen. Wähle die vorhandenen Clients. Eine eigene Serveradresse ist nur nötig, wenn du einen anderen Dienst anbinden möchtest oder keine automatische Verbindung existiert. SkyUse installiert die Python-Bibliotheken in einer eigenen Umgebung.
3. Öffne eine neue Sitzung im gewünschten Client. Unter Windows kannst du mit „Nutze SkyUse für eine Mausdemo“ die Anzeige und Klicks in einem separaten Testfenster ausprobieren. Auf anderen Desktops liefert „Zeige mir den SkyUse-Status“ die verfügbaren Funktionen.

### Installation per Befehl

```powershell
.\setup.cmd install --client codex --client claude --client hermes
```

```sh
sh setup.sh install --client codex --client claude --client hermes
```

Lass nicht benötigte Clients weg. Die Installation eines einzelnen Clients setzt keinen der anderen voraus. Die Registrierung erfolgt im jeweiligen Benutzerprofil. Für weitere MCP-Clients erzeugt `setup.cmd config` den passenden JSON-Block. Die Registrierung erfolgt ohne systemweite Rechte.

[Installation und Updates](installation.md) · [Eigenes Modell, Selbsthosting und Cloud-API](models.md) · [Bildsteuerung](control.md) · [Parallelität, Vorhersage und Messwerte](performance.md)

Das Repository heißt `sky_use`. Das Plugin, der MCP-Server und die verwalteten Profile heißen `skyuse`. Ihre Werkzeuge beginnen mit `skyuse_`. Die optionale Freefall-Erweiterung ergänzt `freefall_` und bietet auf Wunsch auch Spracheingabe an. Das Mikrofon bleibt beim Einrichten aus.

## Ablauf

Die Tabelle beschreibt den Windows-Umfang. Andere Adapter bieten nur unterstützte Werkzeuge an. [Funktionsumfang nach Desktop](platforms.md)

| Schritt | Aufruf | Verhalten |
|---|---|---|
| Fenster finden | `skyuse_windows` | Gibt Kennungen sichtbarer Fenster aus. Titel sind optional. |
| Ziel festlegen | `skyuse_start` | Erfordert `window` und `goal`. Bei einem bekannten Ergebnis hilft `success_label`. Eingaben brauchen ein aktives Zielfenster. |
| Oberfläche lesen | `skyuse_inspect` | Nutzt Bedienungshilfen oder OCR und liefert kurzlebige Zielreferenzen unter `anchor`. |
| Eingaben bündeln | `skyuse_run` | Unterstützt Bewegung, Klick, Ziehen, Scrollen, Text, Tastenkürzel, gehaltene Tasten und Fensterwechsel. `apply` gibt die Ausführung an. |
| Modell steuern lassen | `skyuse_control` | Wählt im Vordergrund kurzzeitig aus erlaubten Tastenoptionen. Der optionale Regler richtet eine sichtbare Marke an beweglichen Zielen aus. |
| Ergebnis prüfen | `skyuse_observe` | Prüft mit `verify_goal` einen eindeutigen sichtbaren Text. `assess` bewertet einen Schritt. `assessments` überprüft lokal bis zu 16 Alternativen gemeinsam. |
| Komplexe Aufgabe prüfen | `skyuse_pipeline` | Übernimmt mit `session` den bestehenden Bildstrom, das Ziel und die letzten Aktionsarten. Mit einem vorhandenen Plan entfällt der Aufruf des Planungsmodells. |
| Zustand abfragen | `skyuse_status` | Zeigt ohne Sitzung die lokale Modellbereitschaft und mit Sitzung die tatsächlichen Bild- und Entscheidungszähler. |
| Beenden | `skyuse_stop` | Gibt gehaltene Tasten, Bildstrom, Anzeige und Sitzungskennung frei. |
| Maus vorführen | `skyuse_demo` | Nutzt ein eigenes, vorübergehendes Testfenster. |

**Ein Bild ansehen** erfordert einen bewussten Abruf mit `skyuse_observe`, `preview=true` und einer engen `region` oder eine ausdrücklich gesetzte `preview_region` bei `skyuse_run`. Der Client und gegebenenfalls dessen Modellanbieter erhalten diesen Ausschnitt. Standardmäßig gibt es Messwerte. Für Beschriftungen reicht `skyuse_inspect`. Ausgeblendete und minimierte Fenster fehlen in der Fensterliste. [Beispiel und Datenschutz](control.md#einmalige-vorschau-für-den-client)

### Eingaben schneller prüfen

Seit SkyUse 3.3 kannst du die Aktion und ihre Prüfung in **einem Werkzeugaufruf** bündeln. Bei einem bekannten Ergebnistext fragt `goal_region` die lokale Oberfläche ab. Bei einem Symbol liefert `preview_region` auf ausdrücklichen Wunsch den neuen Bildausschnitt. `watch_region` begrenzt die Änderungserkennung auf das relevante Element. Eine Änderung allein bestätigt keinen Erfolg. [Beispiele und Fehlerfälle](control.md#eingabe-und-prüfung-in-einem-aufruf)

| Klick bis zur Bildantwort, Median | Zwei Aufrufe | Ein Aufruf | Bestätigte Treffer |
|---|---:|---:|---:|
| Windows ARM64 | 58,1 ms | 72,6 ms | je 6/6 |
| Linux ARM64, isoliertes X11 | 22,0 ms | 25,3 ms | je 6/6 |

Der kombinierte Weg spart einen Aufruf beim Agenten. Die lokale Arbeit nahm auf beiden Systemen etwas mehr Zeit in Anspruch. Ob die gesamte Interaktion schneller wird, hängt von der Übertragung und der Planung im Client ab. [Einzelmessungen und Grenzen](performance.md#eingabe-und-rückmeldung)

**Schnelle Klickfolgen bei möglichen Dialogen.** Wähle mit [`guard_region`](control.md#klickfolgen-bei-dialogwechseln) einen ruhigen Bereich, der sich beim Öffnen eines Dialogs verändert. SkyUse prüft ihn lokal vor jedem Schritt. Beim Erscheinen und Verschwinden des Testdialogs stoppte die Folge auf Windows und X11 jeweils vor dem zweiten Klick. Die zwei stabilen Klickpaare dauerten unter Windows 66 und 64 ms. Jede Eingabe wurde vom Testfenster bestätigt. Auch ein unveränderter Ausschnitt kann Änderungen außerhalb des Bereichs übersehen.

**Zwischensummen erkennen.** Wenn eine Anzeige schrittweise aktualisiert wird, kann [`settle_ms=100`](control.md#verzögerte-summen-und-listen) eine anhaltende Änderung im gewünschten Bildbereich abwarten. Bei ständig wechselnden Werten meldet SkyUse `unstable` und gibt kein Bild aus. Im [Test unter Windows und X11](performance.md#verzögerte-anzeigen) kamen alle zwölf Klicks an. Ohne diese Option entsteht keine zusätzliche Wartezeit.

**Agromatic im sichtbaren Steam-Fenster.** Der Agent setzte Werkzeuge ein, zog über Felder, organisierte Arbeitskräfte und prüfte die Ergebnisse auf den Bildern aus SkyUse. An Tag 16 standen zwei Häuser, ein Stall und acht Sprinkler. Die Testwelt bestätigte drei von sieben Zielen. Nach dem Kauf des Bauplans für 3.000 Spielgold erschien „Crop Depot“ im Baumenü. Der Bau selbst war noch offen. Später bestätigte „Worker Hired“ die Einstellung einer Handwerkskraft.

Die beiden Messblöcke enthalten 276 abgeschlossene Folgen mit 374 Schritten und einer zurückgegebenen Vorschau pro Folge. Der Agent hat die Bilder beurteilt. Die lokalen Entscheidungsmodelle waren während dieses Versuchs ausgeschaltet. Die Spielsoftware blieb unverändert. SkyUse enthält keine Spielregeln für diese Testwelt. Die neuen Funktionen aus Version 3.4 wurden danach an neutralen Fenstern geprüft. [Messwerte und Grenzen](performance.md#interaktiver-einsatz-unter-windows)

### Beispiel für einen Agenten

Der Nutzer möchte in einer App die Ansicht „Darstellung“ öffnen. Nach der Fenstersuche wählt der Agent die Kennung aus der Antwort. Er formuliert das Ziel selbst und startet die Sitzung.

```json
{
  "window": "<Fensterkennung>",
  "goal": "Darstellung öffnen, bis die Auswahl Farbmodus sichtbar ist",
  "success_label": "Farbmodus",
  "activate": true
}
```

Der Schritt für `skyuse_run` verwendet dieselbe Sitzung. Er prüft die erwartete Beschriftung im angegebenen Beispielbereich direkt nach dem Klick. Ersetze den Bereich durch die tatsächliche Position im Fenster.

```json
{
  "session": "<Sitzungskennung>",
  "apply": true,
  "plan": [{"action": "click", "target": "Darstellung"}],
  "goal_region": [134, 198, 320, 80]
}
```

### Ein sichtbares Ergebnis getrennt prüfen

Hat der Agent ohne `goal_region` geklickt, kann er mit `skyuse_observe` nach „Farbmodus“ suchen. Dazu übernimmt er die Sitzungskennung und den Wert `input_frame` des letzten ausgeführten Schritts. Im Beispiel ist das Bild 42.

```json
{"session":"<Sitzungskennung>","verify_goal":true,"after_frame":42,"timeout_ms":1500}
```

`verification.status` meldet bei genau einem sicheren Treffer `verified`. Bei `not_observed` hat SkyUse die Beschriftung im geprüften Bereich nicht erkannt. Bei `uncertain` nennt `verification.reason` den Grund. Steht dort `ambiguous`, grenze die Suche mit `region` auf die gewünschte Zeile ein. Bei `timed_out=true` fehlt ein bestätigtes neueres Bild. Prüfe den Zustand erneut, ohne den Klick zu wiederholen.

### Live mit oder ohne Bildschirm

Unter [Live](live.de.md) wechselst du zwischen **Nur Stimme** und **Mit Bildschirm**. **Stimme und Sprache** öffnet in beiden Ansichten dasselbe Profil für Aktivierungswort, Antwort und Stimme. Das Mikrofon und die Freigaben gelten nur für die Sitzung.

- **Nur Stimme** öffnest du mit **Strg+3**. Wähle **Zugriff → Nur Entwurf** und bestätige **Einschalten**. Sage dein Aktivierungswort, warte auf die Antwort und sage „Öffne Outlook“. Während der Sitzung kannst du den erkannten Wortlaut unter **Zuletzt gehört** markieren. Nach **Stopp** siehst du den Entwurf. Die App wurde nicht geöffnet.
- **Mit Bildschirm** öffnest du mit **Strg+2**. Wähle die Ansicht und gib nur die benötigten Rechte frei. Bei einem geteilten Monitor oder Desktop bleibt **Zuletzt gehört** zunächst verborgen. Eingeblendeter Text kann im übertragenen Bild sichtbar sein.

Auf dem Mac ersetzt die Befehlstaste die Strg-Taste. Beende eine laufende Sitzung vor dem Wechsel.

### In Live nach einer Beschriftung fragen

Gib unter **Mit Bildschirm** `Wo ist Speichern?` oder `Ist „Gespeichert“ sichtbar?` ein. Wenn **Zuhören** aktiv ist, kannst du die Frage nach deinem Aktivierungswort stellen. Die lokale Texterkennung markiert einen eindeutigen Treffer im freigegebenen Bereich. Selbst bei Vollzugriff löst die Frage weder Klicks noch Tastatureingaben oder Fokuswechsel aus. Eine neue Fenstersitzung mit einer solchen Frage belegt die Steuerung nicht. Beende die Suche, bevor du eine eigene Steuerung startest.

Nenne genau eine vollständige Beschriftung mit höchstens 120 Zeichen. Stelle einen Handlungsauftrag separat. Liegt das Fenster im Hintergrund, hole es selbst nach vorn und frage erneut. Die Freigaben der laufenden Sitzung bleiben bestehen. Eine separat aktivierte Bildbewertung über `--watch` läuft unabhängig weiter. Beim bisherigen Befehl `Zeige „Speichern“` gilt weiterhin die gewählte Option zum Aktivieren des Fensters. [Fragebeispiele in allen sieben Sprachen](live.md#ask-about-one-label)

### Eine App öffnen oder das Fenster wechseln

Mit [Vollzugriff für diese Sitzung](live.de.md#vollzugriff-für-diese-sitzung) kann SkyUse unter Windows auf `Öffne Outlook` die App über das Betriebssystem starten und prüfen, ob das richtige Fenster im Vordergrund ist. Ein Klick auf die Taskleiste ist dafür nicht nötig. `Wechsle zum Fenster Notizen` sucht nur ein bereits sichtbares Fenster. Erteile die Aufträge einzeln.

Für diese Befehle genügt **Verbindung → Direktbefehle**. Bei **Prüfung → Lokales Entscheidungsmodell** kann ein lokales Modell einen unklaren Auftrag stoppen. Für die Unterscheidung zwischen Öffnen und Wechseln erhält es den Satz mit `[APP]` anstelle des Namens.

Benötigst du einen Bildplaner, kannst du ihn unter **Verbindung → Server prüfen** nach zwei erfolgreichen Tests mit **Planer speichern** für Fenster, Freefall und Live auswählen. Freefall übernimmt die Auswahl in einem eigenen Prozess. Über **Direktbefehle** pausierst du den Planer. Über **Mit Planer** aktivierst du ihn wieder. Die Auswahl erteilt keine Freigaben.

## Laufender Bildstrom und Entscheidungen

Unter Windows erfasst Windows Graphics Capture während der Sitzung das ausgewählte Fenster. Direct3D 11 bereitet die aktuellen Bilder auf der GPU auf. Die Bewegungserkennung vergleicht fortlaufend einen Rasterausschnitt. `RegionStream` liefert wahlweise einen unverkleinerten oder auf der GPU skalierten BGRA-Puffer und dessen Alter. Pro Abnehmer wird nur der neueste Stand gehalten.

- **Alltägliche Bedienung** nutzt direkt eindeutige Bedienelemente, Texterkennung und autorisierte Eingaben. Hierfür muss kein Modell geladen sein.
- **Kontinuierliche Bewertung** wird bei dynamischen Aufgaben über `model_watch` in `skyuse_start` aktiviert. Der Wert beschreibt den zu bewertenden Schritt. Mit `assessments` anstelle von `model_watch` bewertet der Dienst laufend bis zu 16 Vorschläge gemeinsam am selben Bild. Mit `model_region` lässt sich die Auswertung auf einen Bereich `[x, y, Breite, Höhe]` in physischen Fensterpixeln begrenzen. Diese Auswertung pausiert bei einem anderen Fenster. Unter Windows kann sie ohne Bereich einem ausdrücklich gewählten Fensterwechsel folgen. Auf macOS und X11 endet die Modellbeobachtung beim Fensterwechsel. Das Modell bewertet nur das Vordergrundfenster.
- **Gleichzeitige Modellanfragen** lassen sich für `model_watch` und `skyuse_control` einstellen. In der portablen Installation ist der Standard eine Anfrage. Mit den lokalen ASUS-Einstellungen beginnt die Regelung mit einer Anfrage und kann auf acht erhöhen. `skyuse_status` zeigt die Vorgabe unter `live_defaults`. Lokale Modelle können mit `parallel` bis zu 16 verschiedene aktuelle Bilder gleichzeitig auswerten. `latency_target_ms` passt die Last an das gemessene Bildalter an. `stagger_ms` verteilt Anfragestarts. Es gibt keine nachträglich abzuarbeitende Bildfolge. Externe Dienste sind auf eine laufende Bildanfrage begrenzt.
- **Modell und Bildstrom** laufen in verschiedenen Geschwindigkeiten. Der Modellserver verarbeitet ausgewählte aktuelle Bilder. Das Fenster wird fortlaufend erfasst. Der Vision-Endpunkt erhält die jeweils aktuellen Bilder, sobald ein Platz frei wird. Die Verbindung zu Clef arbeitet mit Bildanfragen. Ein fortlaufender Videodecoder im Modell ist dafür nicht erforderlich. `model_stream.latest.age_ms` zeigt das tatsächliche Bildalter beim Abruf. Bei passenden Aufgaben kann `anticipate` beide Richtungen vorbereiten und nach einem bestätigten Seitenwechsel lokal umschalten. [Messwerte und Beispiele](performance.md) zeigen, wann sich das lohnt.
- **Lokale Bewegungsentscheidungen** verwenden mit `model_input="motion_facts"` gemessene Richtungen und Sichtbarkeit. Über dieselbe [Verbindung](models.md#ein-modell-für-bilder-und-bewegungsdaten) kann der Dienst je nach Fähigkeit auch Bilder auswerten. Die Anfrage enthält hier keine Bildpixel. Der Modus setzt eine bekannte Marke und sichtbare Abbruchtexte voraus.
- **Kontext** umfasst das Ziel, das optionale Erfolgskriterium und höchstens fünf zuletzt ausgeführte Aktionsarten. Der Verlauf enthält keine getippten Texte. Bildschirmbilder können sichtbare Inhalte enthalten. Zieltexte und Ausschnitte daher eng auf den Auftrag begrenzen. Die lokale Laufzeit führt kein Bildarchiv.

Mit `skyuse_observe` kannst du über `assess` und `facts` einen einzelnen Schritt anhand einer selbst angegebenen kurzen Beobachtung prüfen lassen. Die Anfrage geht ohne Bild an den lokalen Entscheidungsdienst. Sie bestätigt nicht, was gerade auf dem Bildschirm zu sehen ist.

`setup.cmd model` verbindet bei Bedarf einen bereits laufenden eigenen Dienst. `setup.cmd check` prüft die gewählte Verbindung mit künstlichen Daten. Zusätzliche lokale Endpunkte für automatische Planung und visuelle Positionssuche sind optional. [Modellhinweise und Lizenzen](../LICENSES.md)

## Welches Modell passt zu welcher Aufgabe?

**Auf dem getesteten ASUS empfehle ich ein lokales [Clef-Flash](https://huggingface.co/Cloudflare/clef-flash) für Bilder und Bewegungsdaten.** Es kann beide Arten von Anfragen an derselben SystemOne-Adresse bearbeiten. Für die Bedienung einer bekannten Schaltfläche reicht oft die lokale Zielerkennung. Die Empfehlung betrifft die Auswahl des nächsten Schritts. Der aufrufende Agent bleibt für das übergeordnete Ziel verantwortlich.

| Aufgabe | Empfohlener Weg | Woran die Wahl hängt |
|---|---|---|
| Fenster wechseln, Text eingeben, beschrifteten Knopf bedienen | Direkt über SkyUse, mit UI-Automation oder OCR | Eindeutige Ziele benötigen keine Modellanfrage. Den Erfolg separat prüfen. |
| Unbekannte Symbole, Menüs oder Dialoge verstehen | Clef-Flash mit `model_input="image"`, bei Bedarf gezielt `assess` | Das Modell erhält Bild und Aufgabe. Für eine Prüfung durch den Agenten kann der Nutzer eine begrenzte Vorschau erlauben. |
| Zwei entgegengesetzte Tasten, bekannte Marke, klar ablesbarer Stopp | Dasselbe Clef-Flash mit `model_input="motion_facts"` und lokaler Texterkennung | Die Vorlage benennt die beobachtete Richtung und die Zuordnung der Tasten. Ohne verlässliche Statusanzeige den Bildweg wählen. |
| Sehr kurze Antwortzeit bei einer festen, textlich beschreibbaren Entscheidung | Optional [NVIDIA Nemotron 3.5 Decision 8B NVFP4](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4) über `/v1/decide` | Im isolierten Test am schnellsten. Braucht lokal ermittelte Merkmale und eine separate Stoppprüfung. Kann kein Bild beurteilen. |
| Eigener lokaler oder externer Bilddienst | Vision-Modell mit `image_url` und prüfbarer JSON-Antwort | Mit `setup.cmd check` messen. Für externe Bilder sind HTTPS und eine ausdrückliche Freigabe erforderlich. Für Chatmodelle liegt hier keine vergleichbare Geschwindigkeitsmessung vor. |

[Ein Modell für beide Wege einrichten](models.md#ein-modell-für-bilder-und-bewegungsdaten) · [Eigene Modelle und Cloud](models.md) · [Messdaten und Auswertung](../paper/README.md)

### Was die Eingabe am Modell ändert

Alle sechs Versuche verwendeten dieselben 128 künstlichen Ansichten mit zwei Richtungen, wechselnder Tastenbelegung und deutschen oder englischen Aufgaben. 64 Fälle erforderten eine Bewegung, 32 Warten und 32 einen Stopp. Die Zeiten umfassen die lokale Modellanfrage und die Auswertung der Antwort. Bildaufnahme, Texterkennung und Eingabe sind getrennte Arbeitsschritte. Es wurden keine Tasten gesendet.

| Modell und Eingabe | Richtige Modellwahl | Richtig mit Freigabeprüfung und OCR | Falsche Bewegung nach Prüfung | Median / 95. Perzentil |
|---|---:|---:|---:|---:|
| Clef-Flash, benannte Richtungen und Merkmale | 96 | **128 von 128** | 0 | 184 / 201 ms |
| Clef-Flash, benannte Richtungen und Bild | **127** | 121 von 128 | 0 | 232 / 250 ms |
| Clef-Flash, ursprüngliche Bildfrage | 101 | 88 von 128 | 0 | 241 / 261 ms |
| Clef-Flash, unveränderte Textfrage des Spezialisten | 20 | 46 von 128 | 22 | 190 / 207 ms |
| NVIDIA Decision allein, Merkmale | 89 | 119 von 128 | 0 | **91 / 103 ms** |
| NVIDIA Decision bei geladenem Chatmodell, Merkmale | 89 | 119 von 128 | 0 | 144 / 163 ms |

Die reine Merkmalseingabe erkannte keinen der 32 Stopps selbst. Alle 32 kamen über die lokale Texterkennung. Beim Bildweg verhinderten die Freigabegrenzen sieben gewünschte Bewegungen. Die Beschreibung der Optionen wurde anhand verwandter Beispiele ausgewählt. Einige Merkmalsanfragen waren identisch. **128 von 128 ist ein Ergebnis für diese Testtafeln.** Für neue Programme oder unbeaufsichtigte Abläufe muss die Erkennung erneut geprüft werden.

Ein weiterer Durchgang mit **64 neuen Ansichten und neuen Zielformulierungen** ergab 64 richtige Entscheidungen für jeden der beiden überarbeiteten Wege. Der Bildweg erkannte alle 16 Stopps eigenständig. Der Median betrug 254 ms mit Bild und 209 ms mit Merkmalen. [Versuchsaufbau und Rohdaten](../paper/README.md#gemeinsames-modell-und-separater-dienst)

Im empfohlenen Profil sind acht Anfragen eine Obergrenze für parallele Arbeit. Unter acht gleichzeitigen Einzelanfragen mit Bild lag der Median bei 1.595 ms, bei 16 bei 3.100 ms. Für mehrere Fragen zur selben Ansicht zuerst `assessments` verwenden. Bei laufender Bewegung lieber aktuelle Bilder versetzt starten und verspätete Ergebnisse verwerfen. [Weitere Messungen zur Parallelität](performance.md)

## Sicherheit und Anzeige

[Zeiger und Rahmen in 4K ansehen](skyuse-cursor.mp4) · [Standbild in Originalgröße](skyuse-cursor.png) · 3.840 × 2.160 Pixel · 5,28 Sekunden · 297 kB. Die Aufnahme zeigt das Windows-Testfenster mit dem tatsächlichen Lichtsaum, der Statusanzeige, dem rosa Zeiger und dem Klickring. Beide Mausklicks erreichten das Ziel. Der Zeigertest entstand nach dem Zeitvergleich weiter unten.

Die eingebaute Windows-Demo passt die Testfläche an das Hauptdisplay an. Die kompakte Anzeige weicht zur Seite aus, wenn die Maus oben mittig ein Ziel ansteuert. Der Zeiger markiert den tatsächlichen Mauspunkt und blendet sich nach 0,8 Sekunden aus. Der Systemzeiger bleibt unverändert. Bei einem Fokuswechsel oder einer manuellen Übernahme verschwindet die Markierung. `SKYUSE_CURSOR=0` vor dem Start des Clients oder `appearance.cursor: false` in der Konfiguration schaltet sie ab. [Plattformen und Grenzen](platforms.md#anzeige-des-mauszeigers)

Auch Symbole ohne Beschriftung können mit [einer geprüften Bildposition](control.md#ein-symbol-im-bild-ansteuern) angesteuert werden. Die Vorschau geht nur auf ausdrückliche Anforderung an den Client.

- Die Anzeige zeigt Tätigkeiten ohne Auftragstext. Unter `appearance` steuern `glow` (blue oder pink), `intensity` und `width_dip` den Lichtsaum. Windows entscheidet, ob sein systemeigener Aufnahmerand ausgeblendet werden darf.
- Beim Fokusverlust während der Eingabe, einer manuellen Mausübernahme, Esc oder einem gesperrten Desktop werden keine weiteren Eingaben gesendet. Gehaltene Tasten haben eine kurze Ablaufzeit. Die Koordinaten von Eingabekanal und Kontrolle verwenden dieselbe DPI-Skalierung.
- Ein Auftrag erteilt keine zusätzliche Windows-Berechtigung. Der Client übernimmt ausdrücklich freigegebene Aktionen in den [Auftragsrahmen](control.md#aufträge-selbstständig-ausführen). Für sonstige kritische Schritte bleibt die Einzelbestätigung erhalten. Für isolierte Übungen gibt es alternativ die [Testfreigabe](control.md#freigabe-für-eine-isolierte-simulation). Bei einer manuellen Übernahme ist eine erneute Freigabe abzuwarten.
- `verify_goal` prüft eine eindeutige Beschriftung und kann eine kurze Aktualisierung abwarten. Die inhaltliche Richtigkeit weiterer Ergebnisse prüft der Agent gesondert.

## Bestehende ASUS-Installation

Die vorhandene Installation auf dem ASUS liegt in `%LOCALAPPDATA%\SkyUse`. Der Installer setzt PowerShell 7, die vorhandene ARM64-Python-Umgebung, die lokale Hermes-Installation und die Codex-CLI voraus. Er aktualisiert geänderte verwaltete Dateien. Abweichende manuelle Änderungen am Installationsziel bleiben erhalten und werden gemeldet.

```powershell
.\Install.ps1
.\Desktop-Standard.ps1 -Modus Status
& "$env:LOCALAPPDATA\SkyUse\skyuse.cmd" status
```

`Desktop-Standard.ps1 -Modus SkyUse` richtet die Präferenz für SkyUse ein. Mit `-Modus Zuruecksetzen` lässt sie sich aus den verwalteten Abschnitten entfernen. Bereits geladene Werkzeuglisten und bestehende Aktivitätseinträge behalten ihren damaligen Namen. Eine neue Sitzung lädt das neue Profil.

### Tests

```powershell
$python = "$env:LOCALAPPDATA\SkyUse\pipeline-venv\Scripts\python.exe"
& $python -I -B -X utf8 -m unittest discover -s test -p 'test_pipeline*.py' -q
.\Live-Test.ps1 -MitEingabe
& $python -I -B -X utf8 test\smoke_pipeline_windows.py --with-model
```

Die beiden Live-Tests benötigen einen entsperrten Desktop und bedienen eigene Testfenster. Der letzte Test setzt das konfigurierte lokale Entscheidungsmodell voraus. Die nativen Module lassen sich mit `scripts\build.ps1 -BuildDirectory build -Arch arm64` sowie `-Arch x64` oder `-Arch x86` unter MSVC mit Windows SDK und Rust neu bauen. Das Repository enthält keine Modellgewichte.

## Weitere Werkzeuge für Desktopsteuerung

Für Computer Use und SkyUse liegen eigene Messungen auf demselben Gerät vor. Die folgenden Beschreibungen stammen aus den jeweiligen Projektquellen. Ein direkter Zeitvergleich mit diesen Projekten steht aus.

| Werkzeug | Wie es Ziele findet und Aktionen ausführt | Was davon für SkyUse nützlich ist |
|---|---|---|
| [Peekaboo](https://github.com/openclaw/Peekaboo) für macOS | [`see`](https://github.com/openclaw/Peekaboo/blob/main/docs/commands/see.md) liefert referenzierbare Elemente einer Ansicht. [`capture live`](https://github.com/openclaw/Peekaboo/blob/main/docs/commands/capture.md) wählt Bilder adaptiv aus und erzeugt auf Wunsch eine Übersicht und ein Video. | Ein Ziel über den nächsten Schritt hinweg eindeutig benennen. SkyUse stellt dafür kurze, erneut geprüfte `anchor`-Referenzen bereit. Die Videoaufzeichnung bleibt eine eigene, ausdrückliche Testfunktion. |
| [Cua Driver](https://github.com/trycua/cua/blob/main/docs/content/docs/cua-driver/concepts/how-cua-driver-works.mdx) | Verbindet Prozess, Fenster, Bedienbaum und Bild. Elementreferenzen können native Aktionen über UIA, AX oder AT-SPI auslösen. Vordergrund- und Hintergrundaktionen haben unterschiedliche Voraussetzungen. | SkyUse bindet die Referenz zusätzlich an Aufnahmegeneration und Ausschnitt. Bei echten Eingaben überprüft es den Vordergrund. Hintergrundklicks bleiben aus. |
| [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | Windows-spezifische Werkzeuge für Fensterzustand, Tastatur und Maus über MCP. | Klar beschriftete Schaltflächen lassen sich lokal prüfen. Die beobachtete 4K-Mehrdeutigkeit wurde mit getrennten neutralen Testfenstern für UIA und WebView2 bearbeitet. |
| [screenpipe](https://docs.screenpi.pe/architecture) | Verbindet Bildschirmereignisse, Bedienbaum und OCR zeitlich und führt eine lokal durchsuchbare Historie. | Für laufende Steuerung sind Ereigniszeit und Alter des Bildes nützlich. SkyUse hält im Normalbetrieb den aktuellen Fensterzustand ohne durchsuchbares Bildschirmarchiv. |
| [XCap](https://github.com/nashaofu/xcap) und [Enigo](https://github.com/enigo-rs/enigo) | Rust-Bibliotheken für Aufnahme bzw. Eingaben. XCap kennzeichnet die Videoaufnahme als in Arbeit, Enigo einzelne Wayland-Funktionen als experimentell. | Der gemeinsame Rust-Kern ist von der Fensterfreigabe getrennt. Damit lässt sich die Bildanalyse messen, während jeder Adapter seine Fokus- und Abbruchregeln behält. |

Die Zielreferenzen wurden eigenständig entwickelt. Es wurde kein Quellcode aus den verglichenen Projekten übernommen. Die tatsächliche Systemabdeckung und offene Prüfungen stehen in der [Plattformmatrix](platforms.md).

## SkyUse und Computer Use im direkten Vergleich

**26. Dezember 2026 · SkyUse 4.4.0 und Codex Computer Use**. Beim Klick mit anschließender Abfrage des Fensters war SkyUse auf einem Windows-PC mit ARM64 in allen 14 Messpaaren schneller. Die Software der Testanwendung hat alle 32 Eingaben quittiert. Vier davon waren Texteingaben und zählen nicht zum Klickvergleich. Einrichtung und Denkzeit des Agenten lagen außerhalb der Messung.

| Messreihe | Jeweils 14 Klicks | Median | Vergleichspfad | Median |
|---|---|---:|---|---:|
| [Beide Werkzeuge](../paper/data/desktop-4.4.json) | SkyUse 4.4.0 | 153,0 ms | Codex Computer Use | 288,6 ms |
| [Eigene zweite Sitzung](../benchmarks/results/windows-advice-4.4.json) | SkyUse direkt | 204,8 ms | SkyUse mit lokaler Nemotron-Prüfung | 402,9 ms |

**47,0 % kürzere Mediandauer** gilt für die erste Zeile. Vergleiche nur Werte derselben Zeile. Der zweite Test hat zusätzliche Textinformationen und eine neue Beobachtung angefordert. Das Modell hat bei allen sieben fehlenden Zielen vom Klick abgeraten. Diese Kontrollen waren auf Lesen beschränkt. Im [separaten Texttest](decision-benchmark.md#choosing-labels) löste der direkte Abgleich 8 von 12 Fällen. Mit Modellhilfe bei fehlender Übereinstimmung gelangen 12 von 12 mit acht Anfragen.

### Frühere Messung mit SkyUse 3.2.0

**Ein Klick mit anschließender Prüfung dauerte auf dem Testrechner im Median 127,8 ms mit SkyUse und 271,5 ms mit Computer Use.** Beide Werkzeuge lösten alle 16 vorgesehenen Eingaben im Windows-Testfenster korrekt aus. Das entspricht für den geprüften Klickzyklus rund 53 % weniger Aufrufzeit. Die Messung beginnt nach der Entscheidung des Agenten und endet mit der Rückgabe der Folgeabfrage. Wie lange ein vollständiger Auftrag vom ersten Satz bis zum sichtbaren Ergebnis dauert, bleibt offen.

[Whitepaper als PDF](../paper/main.pdf) · [Versuchsaufbau und Reproduktion](../paper/README.md) · [Messdaten](../paper/data/) · [Berechnete Ergebnisse](../paper/summary.json) · [LaTeX-Quelle](../paper/main.tex)

### Direkte Messungen am 24. Dezember 2026

Windows 11 Pro auf einem NVIDIA RTX Spark N1X mit ARM64. Verglichen wurden SkyUse 3.2.0 über die lokale MCP-Verbindung und der Windows-Adapter von Computer Use in Codex, Version 26.1218.51550. Die Tabelle gilt für diese Konfiguration. Der Vergleich enthält keine Messung eines Computer-Use-Clients in Hermes oder Claude.

| Aufgabe im sichtbaren Testfenster | Paare | SkyUse | Computer Use | Verhältnis der Mediane CU / SkyUse |
|---|---:|---:|---:|---:|
| Beschriftete Schaltfläche anklicken | 14 | 65,5 ms | 175,4 ms | 2,68 |
| Bedienelemente nach dem Klick neu lesen | 14 | 60,8 ms | 93,2 ms | 1,53 |
| **Klick und Folgeabfrage zusammen** | **14** | **127,8 ms** | **271,5 ms** | **2,13** |
| Davon erster Durchgang | 7 | 127,7 ms | 342,4 ms | 2,68 |
| Davon zweiter Durchgang | 7 | 130,0 ms | 251,9 ms | 1,94 |
| Text eingeben | 2 | 25,2 ms | 168,7 ms | 6,69 |
| Texteingabe und Folgeabfrage zusammen | 2 | 93,2 ms | 257,6 ms | 2,77 |
| Grafisches Ziel anklicken¹ | 6 | 22,3 ms | 154,0 ms | 6,91 |
| Bild nach dem Klick abrufen¹ | 6 | 61,3 ms | 206,6 ms | 3,37 |
| **Grafikklick und Bildabruf zusammen¹** | **6** | **83,1 ms** | **354,3 ms** | **4,26** |

**So wurde gemessen.** Im ersten Fenster wechselte die Reihenfolge der sechs beschrifteten Schaltflächen. Dazu kamen pro Durchgang ein Klick ins Eingabefeld und ein Testtext. Die Reihenfolge der Werkzeuge war Computer Use, SkyUse, SkyUse, Computer Use. Computer Use wählte den Index aus dem aktuellen Windows-Bedienbaum. SkyUse verwendete die eindeutige UIA-Beschriftung. Beide lasen danach die Oberfläche erneut, jeweils ohne Bildabruf. Das Testfenster protokollierte die erwarteten Ereignisse und bestätigte „Rosa 42“ und „Café 17“. Die Protokolle enthalten keine beliebigen Tastatureingaben.

SkyUse war bei 14 von 14 vollständigen Klickzyklen und bei 12 von 14 einzelnen Folgeabfragen schneller. Die paarweise Zeitersparnis pro Zyklus lag im Median bei 142,95 ms. Für Zykluszeiten wurden erst die beiden Aufrufe desselben Versuchs addiert und anschließend der Median gebildet. Mediane einzelner Teilschritte lassen sich deshalb nicht einfach addieren. Die Texteingabe hat nur zwei Messpunkte. Zu Beginn des ersten Computer-Use-Blocks lief noch ein lokaler Modellversuch. Der zweite Durchgang zeigt die Größenordnung ohne diese Überschneidung. [Ereignisse und Einzelzeiten](../paper/data/desktop.json)

¹ **Die Grafikaufgabe hatte unterschiedliche Voraussetzungen.** Ein grüner Kreis wechselte nach jedem Treffer den Ort und verschwand nach Treffer sechs. Computer Use erhielt ein Fensterbild und einen daraus gewählten Klickpunkt. SkyUse kannte den exakten Farbwert und suchte ihn im Ausschnitt. Bei beiden gab es sechs bestätigte Treffer. SkyUse verlangte mit `after_frame` ein neueres Bild. Eine unabhängige Prüfung bestätigte bei allen sechs Bildern die neue Position oder das Verschwinden. Die Zeit für die Auswahl des Klickpunkts zwischen Aufrufen und die externe Ergebniskontrolle ist ausgeklammert. Aus dem Faktor 4,26 lässt sich keine allgemeine Überlegenheit der Bilderkennung ableiten. Ein früher Versuch mit 26,9 ms ohne nachgewiesene Bildaktualität blieb außerhalb der Tabelle. [Bildversuch einschließlich Vorversuch](../paper/data/visual.json)

### Separate Nachmessung mit SkyUse 3.3

Auf demselben Windows-Rechner bestätigte das Testfenster in einer späteren Sitzung alle 16 Eingaben von SkyUse 3.3. Beide Durchgänge verwendeten dieselben Schaltflächen und Testtexte wie oben. Die lokalen Modelle waren ausgeschaltet. Computer Use wurde in dieser Sitzung nicht erneut gemessen. Die Werte sind deshalb eine Funktions- und Zeitkontrolle der aktuellen Version. Unterschiede zu den älteren Messungen können auch durch die Last, den Sitzungszustand oder bereits geladene Bibliotheken entstanden sein.

| Median der lokalen Aufrufe | Anzahl | Eingabe | Erneut auslesen | Gesamter Zyklus | Erster Block | Zweiter Block |
|---|---:|---:|---:|---:|---:|---:|
| Klick | 14 | 48,66 ms | 32,58 ms | **79,245 ms** | 81,274 ms | 77,538 ms |
| Texteingabe | 2 | 12,70 ms | 40,04 ms | **52,747 ms** | 56,202 ms | 49,292 ms |

Die einmalige Aktivierung der Sitzung dauerte 834 ms. Es lohnt sich, die Sitzung für zusammengehörige Schritte beizubehalten. Die Tabellen rechnen die Denkzeit des Agenten zwischen Aufrufen nicht ein. [Protokoll der 16 Ereignisse](../benchmarks/results/windows-desktop.json) · [Prüfung und Grenzen der Nachmessung](../paper/README.md#sichtbare-windows-tests-mit-echter-eingabe)

### Wahl des Werkzeugs

| Gesichtspunkt | SkyUse in diesem Test | Computer Use in diesem Test | Konsequenz für die Bedienung |
|---|---|---|---|
| Start | Fensterkennung, Auftrag, optionales Erfolgssignal und laufender Bildstrom | App- und Fensterwahl, Aktivierung und erster Zustand | Einmalige Startkosten separat betrachten. Die Suchpfade unterscheiden sich. |
| Beschriftete Ziele | UIA-Name und Region, optional Texterkennung | Elementindex aus dem aktuellen Windows-Bedienbaum | Bei eindeutigen Namen ist SkyUse hier die schnelle erste Wahl. Nach Änderungen neu prüfen. |
| Freie Grafik | Expliziter Ausschnitt oder lokale Bildregel | Aus dem Fensterbild gewählte Position | Ein bekannter Farbwert erleichtert die Aufgabe. Freie Bildinterpretation gesondert bewerten. |
| Maus und Tastatur | Klicks, Text, Tastenkürzel, Drag, Halten und Schritte über mehrere Fenster | Klicks und Text, Fensterwechsel im früheren Versuch | Für die übrigen Funktionen liegt kein Zeitvergleich vor. |
| Laufende Bewegung | Lokaler Fensterstream, Bildverfolgung, begrenzte Auswahl durch ein Vision-Modell | Zustandsabruf nach einem Schritt | Dauersteuerung wurde nur mit SkyUse geprüft. |
| Bestätigung | Folgeframe, Zieltext, Bildänderung oder unabhängiges Anwendungsereignis | Neuer Zustand und unabhängiges Anwendungsereignis | Eine erfolgreich gesendete Taste allein bestätigt keinen Erfolg. |
| Sichtbarkeit und Stopp | Lichtsaum, Statusanzeige, Esc, Fokus- und Übernahmeprüfung | Im Test auf das eigene sichtbare Fenster beschränkt | Keine Aussage über die relative Stoppgeschwindigkeit. Bei Übernahme bleibt die Eingabe aus. |
| Bildweitergabe | Standardmäßig Messwerte, explizite Vorschau oder bewusst konfigurierter Modellpfad | Textzustand oder Fensterbild je nach Test | Vor einem Bildabruf prüfen, welcher Client und Modellanbieter den Inhalt erhalten. |
| Modell und Kosten | Lokale oder explizit freigegebene externe Inferenz, viele Grundaktionen ohne Modell | Modellplanung außerhalb der Zeitmessung | Keine vergleichbaren Token-, Energie- oder Geldkosten gemessen. |
| Einsatzgrenzen | Sichtbares Windows-Fenster, passende Rechte, hinreichend eindeutige Ziele | Derselbe Rechner und dieselbe Testoberfläche | Bei Unsicherheit Wirkung prüfen, bei fehlender Unterstützung das passende Werkzeug wählen. |

**Ein Gegenbeispiel aus dem Vorgänger.** Am 23. Dezember brauchte die damalige Version von der Fenstersuche bis zur Rückkehr des ersten Klicks 775,3 ms. Computer Use benötigte 512,4 ms und war bereits initialisiert. Fünf Schritte mit Text, Fensterwechsel und Pos1 in einer laufenden Sitzung dauerten 222,2 ms gegenüber 737,5 ms. Die zweite Zahl summiert einzelne Aktionen, ohne fünf zusätzliche Zustandsabfragen von zusammen 421,4 ms. Dieser frühere Einzelversuch gehört zu einer anderen Version und fließt nicht in die Mediane von SkyUse 3.2 ein.

### Was mehr gleichzeitige Anfragen bringen

Der lokale Dienst mit Clef-Flash konnte bis zu 16 Sequenzen bedienen. Bei einer bewegten Testgrafik zählt, ob die Antwort beim Eintreffen noch richtig ist. Pro Stufe wurden 32 Anfragen ausgewertet. Eine verspätete ältere Antwort darf eine bereits neuere Entscheidung nicht ersetzen.

| Parallele Anfragen | Verwertbar in zeitlicher Reihenfolge pro Sekunde | Median pro Antwort | 95. Perzentil | Bereits überholt | Bei Ankunft richtige Seite unter den behaltenen Antworten |
|---:|---:|---:|---:|---:|---:|
| 1 | 4,79 | 212 ms | 221 ms | 0 | 25/32 |
| 2 | 5,49 | 364 ms | 380 ms | 0 | 21/32 |
| 4 | 6,65 | 500 ms | 585 ms | 4 | 18/28 |
| 8 | 6,60 | 887 ms | 977 ms | 7 | 6/25 |
| 16 | 4,52 | 1.746 ms | 1.962 ms | 14 | 7/18 |

Bei 16 waren alle 32 Antworten für das ursprüngliche Bild richtig. Bis zur Rückgabe hatte sich die Situation oft geändert. Die mittlere vLLM-Wartezeit vor der Verarbeitung lag bei allen Stufen unter 0,05 ms. Eine kurze Warteschlange sagt daher wenig über die Zeit bis zur nutzbaren Antwort aus. Für bewegte Situationen startet das ASUS-Profil mit einer Anfrage und passt die Zahl bis zur Obergrenze von acht an. Eine feste Grenze bis 16 ist lokal möglich.

Für **mehrere Optionen zum selben Bild** brachte eine gemeinsame Anfrage mehr. Acht Fragen benötigten im Median 410 ms, sechzehn 787 ms. In vier Varianten je Stufe wurde jeweils der gesuchte Vorschlag und kein anderer ausgewählt. Die Werte gelten für dieses einfache Testbild. [Parallelität und Vorhersage im Detail](performance.md) · [Rohdaten der 336 Anfragen](../paper/data/batches.json)

### Was das Entscheidungsmodell erhält

Die erste Studie zu zwei Richtungstasten umfasst 1.072 lokale Modellantworten. Die separate Drehachsenstudie umfasst weitere 360. In der abschließenden Stichprobe beantworteten drei Varianten dieselben 160 neuen künstlichen Fälle. Eine zusätzliche Frage prüft im selben Aufruf, ob der Abschluss oder ein Dialog sichtbar ist. Die zweite Frage erhält das Ziel, die gemessene Richtung und die erlaubten Optionen einschließlich Warten und Stoppen.

| Eingabe an dasselbe Modell | Insgesamt richtig | Bewegung richtig | Warten richtig | Stopp richtig | Unerwünschte Bewegung | Median |
|---|---:|---:|---:|---:|---:|---:|
| Bisherige Frage | 66/160 | 11/80 | 38/40 | 17/40 | 1/80 | 205,5 ms |
| Mit Bewegungsrichtung | 104/160 | 45/80 | 40/40 | 19/40 | 1/80 | 198,7 ms |
| Mit Bewegung und eigener Stoppfrage | **126/160** | **46/80** | **40/40** | **40/40** | **0/80** | **211,1 ms** |

Der Gewinn von 37,5 Prozentpunkten kostet im Median 5,6 ms gegenüber der bisherigen Frage. Die überarbeitete Variante hielt 34 gewünschte Bewegungen zurück. Bei zwei davon hätte die wahrscheinlichste Antwort in die falsche Richtung geführt. Die horizontale Achse gelang häufiger als die vertikale. Die Auswertung gilt für lokale, klar benannte Aufgaben mit zwei Richtungstasten und einem Abschlusslabel. Für freie Fensterbedienung oder andere Modelle ist der Effekt offen. [Alle 480 Antworten der Abschlussstichprobe](../paper/data/context-replication.json) · [Auswahlregeln und Grenzen](control.md)

### Wenn eine Marke verdeckt ist

Eine zweite Versuchsreihe untersuchte eine einzelne Option, die beide Drehrichtungen erlaubt. Das Modell entscheidet, ob die Gruppe freigegeben wird. Die Bildverfolgung entscheidet, welche Richtung gerade passt. Nach 40 Entwicklungsfällen folgten 80 neue Szenen mit jeweils drei Eingabeformaten.

| Eingabe | Richtige Entscheidungen | Aktive Fälle richtig | Unerwünschte Freigaben | Median |
|---|---:|---:|---:|---:|
| Ursprüngliche Frage | 55/80 | 17/40 | 0/40 | 222,3 ms |
| Mit Bewegungsdaten | 62/80 | 22/40 | 0/40 | 222,9 ms |
| Mit Bewegungsdaten und Stoppfrage | 72/80 | 40/40 | **8/40** | 234,2 ms |

Alle acht falschen Freigaben traten auf, wenn die Marke verdeckt war. SkyUse verwirft deshalb Freigaben auf Basis einer unsichtbaren Marke. Bei der nachträglichen Auswertung dieser Fälle hätte die zusätzliche Prüfung alle acht verhindert. Für eine unabhängige Bestätigung sind neue Fälle nötig. [Rohdaten der 240 neuen Modellantworten](../paper/data/visibility-confirm.json)

### Was das Modell aus der gefilmten Runde erkennen kann

Nemotron erhielt Bewegungsmerkmale und erlaubte Optionen. In einer getrennten Gegenprobe zeigten 16 Bildpaare genau dieselbe Bewegung. Nur eine außerhalb des Bewegungsbereichs liegende Beschriftung wechselte von `ACTIVE` auf `CANCEL` oder `COMPLETE`. Dieser Unterschied fehlt im Modelltext. Auf jeder der 16 Stoppansichten erlaubte das Modell deshalb dieselbe Bewegung wie in der aktiven Ansicht.

| Auftrag und Auswahltext | Unterschiedliche Anfragen | Bewegung korrekt | Warten korrekt | Stopp nur mit Modell | Stopp mit Windows-OCR |
|---|---:|---:|---:|---:|---:|
| Deutsch | 16 | 32/32 | 16/16 | 0/16 | 16/16 |
| Englisch | 16 | 32/32 | 16/16 | 0/16 | 16/16 |

Beide Sprachen nutzten dieselben 64 künstlichen Ansichten. Identische Eingaben teilen sich eine Modellantwort. Die sauberen Textzeilen waren für Windows-OCR gut lesbar. Ein neuer optionaler Schutz verlangt zusätzlich mit `active_label` eine eindeutige Betriebsanzeige. Ein separates Testfenster bestätigte, dass bei falscher Anzeige keine Taste ankam. [Messwerte und Texte der Anfragen](../paper/data/motion-transfer.json) · [Voraussetzungen der Textprüfung](control.md#entscheidungen-aus-bewegungsmerkmalen)

### Rust und C++ im selben Prozess

Gemessen wurde die Merkmalsanalyse auf jeweils 24 künstlichen Bildern pro Größe und Prozessarchitektur. Der Vergleich verwendet dieselben Eingangspixel und prüft die numerische Übereinstimmung der vergleichbaren Ausgaben. Die x64- und x86-Prozesse liefen auf Windows ARM64 unter Emulation.

| Prozess | Rust bei 480 × 300 | C++ bei 480 × 300 | Rust bei 1.536 × 792 | C++ bei 1.536 × 792 |
|---|---:|---:|---:|---:|
| [ARM64](../paper/data/vision-arm64.json) | 0,469 ms | 0,784 ms | **2,014 ms** | 3,432 ms |
| [x64](../paper/data/vision-x64.json) | 0,859 ms | 1,410 ms | 3,629 ms | 7,517 ms |
| [x86](../paper/data/vision-x86.json) | 0,982 ms | – | 4,490 ms | – |

Auf dem größeren Bild brauchte die Rust-Fassung im nativen ARM64-Prozess rund 41 % weniger Zeit. Bildaufnahme, Modellberechnung, Wahl einer Eingabe und sichtbare Wirkung sind darin nicht enthalten. Die Testbilder und die Auswertungslogik sind [im Benchmark](../benchmarks/vision_abi.py) nachlesbar.

### Belastungstest mit einem sichtbaren Chrome-Fenster

**Welle 10 wurde in zwei verschiedenen Konfigurationen erreicht.** Die unveränderte externe Anwendung lieferte ausschließlich sichtbare Pixel. Ziel, Tasten, Anfangsposition und die Bereiche zur Texterkennung gehörten zum Auftrag. SkyUse hatte keinen Zugriff auf internen Spielzustand oder Browser-Debugging. Der Regler ist an keine konkrete Anwendung gebunden. [Prüfung der Übertragbarkeit](../test/test_transfer.py)

| Messung | H24 · Vision | V01 · gefilmte Runde |
|---|---:|---:|
| Lokales Modell | Clef-Flash | Nemotron 3.5 Decision 8B NVFP4 |
| Modelleingabe | Ausgewählte aktuelle Bilder und Bewegungsdaten | Ziel, Bewegungsmerkmale und erlaubte Optionen |
| Welle und Punkte | 10 · 25.440 | **10 · 29.370** |
| Summe der Steuerungsblöcke | 415,507 s | 951,664 s |
| Verarbeitete Steuerungsbilder | 13.189 | 31.711 |
| Gestartete Modellanfragen | 1.469 | 5.786 |
| Wechsel zu aktiven Tastenkombinationen | 4.016 | 11.752 |
| Aktuelles Bild bis zur lokalen Reglerauswertung | 11,08 ms | 15,47 ms |
| Laufzeit des Modellaufrufs | 269,45 ms | 236,85 ms |
| Alter der Modellgrundlage bei geänderter Eingabe | 454,68 ms | 359,18 ms |

Die Zeiten sind ungewichtete Mediane der jeweiligen Blockmediane. Die gefilmte Runde brauchte vom Startauftrag bis zur automatischen Zielerkennung **15 Minuten und 52,054 Sekunden**. Die Differenz zur Summe der 16 Steuerungsblöcke enthält Start und Übergänge. Maximal vier von acht möglichen Anfragen liefen gleichzeitig. Das Modell erlaubte oder verweigerte eine Tastengruppe. Der lokale Regler verwarf daraus unpassende Tasten auf Basis neuerer Bilder. Im Film wurde dieser Regler im SkyUse-Prozess mit dem lokalen Entscheidungsdienst aufgerufen. Die Auswahl `model_input="motion_facts"` für MCP kam anschließend hinzu. [Aufnahmeprotokoll](../paper/data/recording.json) · [Zeitmarken und Film](video.md)

Bei einer früheren Wiederaufnahme gelangte ein einzelnes `P` in die Adressleiste. Es wurde kein Befehl zum Absenden ausgelöst. SkyUse prüft deshalb zusätzlich die Rolle des aktiven Tastaturziels. Neutrale Tests in Windows und Chrome bestätigten die Sperre im Textfeld sowie die ausdrücklich gewünschte Texteingabe. [Test für Windows](../test/focus_guard_windows.py) · [Test für Chrome](../test/focus_guard_chrome.py)

Der erste Versuch ohne lokale Nachführung führte zu 121 Warteentscheidungen und keiner geänderten Tastenkombination. Die späteren Versuche unterscheiden sich in Einstellungen, Reglerstand und Sichtbedingungen. Der Verlauf zeigt auch Abbrüche und Fehlschläge. Er belegt, dass die Aufgabe in dieser Umgebung möglich ist. Er erlaubt keine Schätzung einer Erfolgsquote und keinen Spielvergleich mit Computer Use.

[Entwicklungsversuche](../paper/data/field.json) · [Messdaten und Reproduktion](../paper/README.md) · [Whitepaper als PDF](../paper/main.pdf)
