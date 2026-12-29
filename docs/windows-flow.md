# Windows-Abläufe mit SkyUse

## Einmal prüfen und lokal weiterarbeiten

Starte über `skyuse_windows` und `skyuse_start` eine Lesesitzung mit `access=observe` und `activate=false`. Übernimm aus `skyuse_inspect` mit `ocr=false` die exakten Beschriftungen, Rollen und Rechtecke. Die Rechtecke verwenden physische Pixel relativ zum Fenster. Sie schränken die Auswahl ein und lösen keinen Mausklick aus. Die folgenden Werte sind Beispiele für ein Testfenster.

Bei einem Auftrag mit Lesesitzung das Feld `reader` auf der obersten Ebene beider Beispielobjekte ergänzen. Der Wert ist die 24-stellige hexadezimale `session` aus `skyuse_start`. Nur über die Standardeingabe übergeben und aus Protokollen heraushalten. Die Sitzung muss schreibgeschützt sein und zu Fenster und Position passen. Bei Verlust, Stopp oder Wechsel der Sitzung bricht die Folge ab. `requires_user_resume` verlangt eine neue Freigabe. Ohne `reader` kann der Helfer den Abbruch einer getrennten Lesesitzung nicht erkennen.

Der Befehl `skyuse background WINDOW APP --flow` liest ein JSON-Objekt über die UTF-8-Standardeingabe. Ohne `--apply` prüft er alle Schrittformate und das erste erreichbare Ziel. Die Prüfung weiterer Ziele erfolgt erst, wenn sie im laufenden Ablauf erscheinen. `--timings` ergänzt Laufzeiten in Millisekunden. Mit `--wait-ms` lässt sich das Zeitfenster für den jeweiligen Nachweis von 250 bis 15.000 ms ändern. Die private Sitzung endet spätestens nach 90 Sekunden. Der eigene Windows-Hintergrundhelfer mit automatischem `--apply` ist **keine Vorschau**.

```json
{
  "recipient": {"label": "Lab room", "role": "button", "box": [18, 60, 154, 38]},
  "steps": [
    {"action": "press", "label": "Prepare", "role": "button", "expect": "Prepared"},
    {
      "action": "attach", "label": "Add file", "title": "Open", "open": "Open",
      "path": "C:\\Lab\\Fixture.txt"
    },
    {
      "action": "draft", "label": "Draft message", "role": "multiline",
      "box": [202, 182, 364, 210], "text": "Erster Absatz.\n\n```text\nBeispiel\n```"
    }
  ]
}
```

Der Ablauf umfasst höchstens acht Schritte und 64 KiB Eingabedaten. Es gibt keine Modellrunde zwischen den Schritten. Die Eingabe erfolgt nur im bestätigten Fenster. Beende die eigene Lesesitzung mit `skyuse_stop`, nachdem du die Wirkung geprüft hast.

- `press` verlangt ein neues, eindeutiges `expect`. Eine bereits sichtbare Beschriftung stoppt den Plan vor der Eingabe. Ein Bildwechsel allein reicht nicht aus.
- `recipient` bezeichnet den eindeutig zugeordneten Empfänger in der aktiven Kopfzeile. Ein gleichzeitig sichtbarer Eintrag in einer Kontaktliste genügt dafür nicht. Die Anwendung muss ein eindeutiges, stabiles Ziel liefern. Für Anhänge und die Prüfung eines Uploads ist diese Bindung Pflicht. Für Nachrichtenentwürfe sollte sie ebenfalls gesetzt sein.
- `attach` darf nur für einen ausdrücklich freigegebenen Dateianhang verwendet werden. Schon die Auswahl kann einen Upload auslösen. SkyUse prüft eine vorhandene lokale Datei, den neu geöffneten Windows-Dialog, seinen Besitzer, den Programmpfad, die Prozessidentität und die Schaltfläche für das Öffnen. Ein anderer Prozess derselben Anwendung ist möglich. Der Dateiname muss zunächst leer sein. SkyUse liest den eingetragenen Pfad vollständig zurück und erwartet anschließend den Dateinamen neu im Ausgangsfenster. Unterstützt wird ein Anhang pro Plan. Bei eigener Dateiansicht der Anwendung oder mehrdeutigem Dialog bricht der Ablauf ab.
- `draft` ist der letzte Schritt. Er verwendet ein leeres Feld mit der beobachteten Rolle `input` oder `multiline` und einem beschreibbaren Windows-Wert. Ein einziger Schreibvorgang übergibt bis zu 8.192 UTF-16-Einheiten einschließlich Absätzen und Tabulatoren. Die Prüfung gleicht den gesamten Text ab und vereinheitlicht CRLF und LF. Keine Tastenkombination, keine Zwischenablage. Bei unklarer Wirkung den Feldinhalt prüfen und die Eingabe nicht automatisch wiederholen.
- Eine Nachricht wird über diesen Plan nicht abgeschickt. Für einen separat beauftragten Versand gelten die bestehenden Freigaben und die Windows-Einzelbestätigung. Keine Passwörter oder vertraulichen Inhalte in den Plan aufnehmen.

## Ergebnis eines Uploads prüfen

Eine eigene `verify_delivery`-Anfrage liest nur. Das gilt auch beim privaten Helfer. Der Bereich `region` muss eng um eine einzelne Nachricht liegen. Die Prüfung muss den laufenden Upload noch sehen. Ein schon beim ersten Lesen vorhandener Downloadlink reicht nicht als Nachweis eines neuen Versands.

```json
{
  "recipient": {"label": "Lab room", "role": "button", "box": [8, 8, 100, 32]},
  "steps": [{
    "action": "verify_delivery", "file": "Report.txt", "progress": "Uploading",
    "message": "Updated report", "link": "Download", "region": [16, 300, 540, 108]
  }]
}
```

Der Nachweis verlangt im selben Ausschnitt eine eindeutige Textmarke der Nachricht, den erwarteten Dateinamen und einen aktiven Link. Die Fortschrittsanzeige muss verschwunden sein. Die Prüfung ruft den Link nicht auf. Das Ergebnis belegt den sichtbaren Zustand der App. Es belegt weder einen erfolgreichen Download noch den Empfang auf einem anderen Gerät.

## Livebild und Sitzungen

`fps` ist der Mittelwert der Windows-Aufnahme ab dem ersten Bild des aktuellen Fensters. `age_ms` beschreibt das Alter der letzten dargestellten Aufnahme. Bei einem statischen Fenster kann dieser Wert steigen. `recent_presentation` meldet, ob das letzte Bild jünger als eine Sekunde ist. `vision_stream.processed_last_second` zählt lokal ausgewertete Bilder des aktuellen Fensters in der letzten Sekunde. Diese Werte messen keine Renderleistung des Spiels und keine Modellgeschwindigkeit.

Bei `dialog_pending` das blockierte Hauptfenster im Hintergrund lassen. `modal.window` erscheint nur bei eindeutig zugeordnetem Windows-Dialog. Eine andere Sitzung mit `control_busy` bleibt unberührt. `release_pending` bedeutet, dass die Freigabe der eigenen Sitzung noch nicht bestätigt ist. Ein echter manueller Stopp erfordert die erneute Freigabe. Frühere Schritte nie auf Verdacht wiederholen.

Für eine ausdrücklich freigegebene Vordergrundsitzung unter Windows gibt es in `skyuse_run` ebenfalls `action="draft"`. Verwende `target` für den exakten Feldnamen und `region` für das bei der Inspektion gelieferte Rechteck. Das leere Feld muss dabei bereits fokussiert sein. Der bisherige Befehl `type` bleibt einzeilig.
