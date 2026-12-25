# SkyUse Studio

Öffne **SkyUse Studio** über das Startmenü oder mit `skyuse studio`. Beim ersten Start übernimmt Studio eine unterstützte Systemsprache. Andernfalls startet es auf Englisch. Wähle unten links **Deutsch**, **English**, **Español**, **Français**, **Português** oder **简体中文**. Der Wechsel ist nur zwischen Aufgaben möglich. Studio merkt sich die Wahl. Für die Spracherkennung und die optionale native Mac-App gelten eigene Einstellungen.

## In sechs Schritten üben

[Alle sechs Übungen in 48 Sekunden ansehen](media/skyuse-studio.mp4) · Englische Hinweise · Stummes MP4

Das Video und der [Screenshot](media/skyuse-studio.png) zeigen Studio 4.1 mit erfundenen Daten auf einem isolierten Debian-ARM64-Bildschirm (Xvfb). Automatisierte Maus- und Tastatureingaben durchlaufen das echte Tutorial. Für das Video kamen Hinweise, Zeigermarkierungen und Lesepausen hinzu. Persönlicher Desktop, Mikrofon und Modelle blieben ungenutzt.

Drücke **F1** oder wähle **Tutorial**. Du suchst die Beispiel-App „Sky Notes“, wählst einen Ausschnitt, formulierst einen Klick, prüfst den Modus und die Erfolgszeile und stoppst eine Übung mit **Esc**. Die Übung verwendet den echten Fensterdialog mit erfundenen Fenstern. Sie startet keine Programme, erfasst keine Bilder und schaltet das Mikrofon nicht ein.

## Die erste eigene Aufgabe

Übernimm die Beschriftung der Schaltfläche genau so, wie sie im Zielfenster steht. Für eine Schaltfläche namens „Next“ lautet der deutsche Befehl `Klicke auf „Next“`. [Beispiele in allen sechs Sprachen](studio.md#exact-local-instructions)

1. Öffne **Aufgabe** und wähle **Fensterausschnitt**. Klicke auf **Fenster wählen** und ziehe in der Skizze ein Rechteck um das Ziel. Die Skizze zeigt nur die Fenstermaße.
2. Lass unter **Verbindung** die Planung für einen Direktbefehl leer. Gib beispielsweise `Klicke auf „Weiter“.` ein. Die Beschriftung muss im Ausschnitt eindeutig sichtbar sein.
3. Verwende zuerst **Trockenlauf**. Lies die Freigabe und prüfe den Plan unter **Details**. Ein Trockenlauf darf den Ausschnitt lesen und bei ausdrücklicher Freigabe das Fenster aktivieren.
4. Für den echten Klick wählst du **Live** auf der Aufgabenseite und bestätigst den Start. Als optionale **Erfolgszeile** kannst du eine vollständige Zeile der erwarteten Folgeseite angeben, etwa `Seite 2 von 4`.

Für mehrere Schritte brauchst du zwischen zwei Eingaben ein sichtbares Zwischenziel.

```text
Klicke auf „Weiter“.
Warte auf „Name“.
Tippe „Ada“.
```

## Live-Begleitung

Die Seite **Live** begleitet dich unter Windows, macOS und X11 bis zu zehn Minuten lang. Wähle ein Fenster mit Ausschnitt und probiere `Zeige „Speichern“`. SkyUse erfasst das Fenster lokal und wertet nur den gewählten Bereich aus. Du kannst im selben Fenster weitere Aufträge senden.

- **Fenster aktivieren** erlaubt den Fokuswechsel beim Start und bei weiteren Textaufträgen.
- **Mikrofon** setzt lokale Spracherkennung voraus. SkyUse hört abschnittsweise zu, wenn das Ziel im Vordergrund ist. Beginne mit „SkyUse“. Bei der Erkennung und während der Aufgaben pausiert das Mikrofon. Sag beim Zuhören „Stopp“ oder drücke jederzeit **Esc**.
- **Maus und Tastatur** erlaubt Eingaben für diese Sitzung und ihre Folgeaufträge. Ohne die Freigabe erhältst du Hinweise.
- **Bildanalyse** lässt einen aktiven lokalen Bilddienst den nächsten Schritt beurteilen. Eine Empfehlung allein löst keine Eingabe aus.

**Stopp** oder **Esc** beendet die Sitzung. Überprüfe vor einem neuen Versuch den Zustand des Zielfensters. Beim Beenden setzt Studio die Live-Freigaben zurück.

### Live-Status auf dem Telefon

Während Live läuft, öffnet **Telefon…** die [private Kopplung](phone-link.md). Gib die private IP des Computers an und wähle ein passendes Zertifikat, dem dein Telefon bereits vertraut. Erst **Kopplung starten** öffnet vorübergehend einen HTTPS-Port. Der QR-Code gilt 90 Sekunden lang für ein Telefon. Standardmäßig sieht es nur den Status. Im Hinweismodus mit Planer kannst du zwei feste Vorschläge zulassen. Einen Entwurf prüfst, lädst und sendest du selbst im Studio. **Trennen** beendet die Kopplung. Esc stoppt auch Live.

### Schwebende Leiste

Aktiviere **Schwebende Leiste** über dem Auftragsfeld vor dem Start oder während einer Live-Sitzung. Studio wechselt in ein kleines, verschiebbares Fenster im Vordergrund. Im Titel steht die gewählte App. Die Leiste zeigt den aktuellen Status, den Modus und den Zustand des Mikrofons.

Gib einen Folgeauftrag ein und drücke **Enter** oder **Senden**. Beim Tippen verliert das Zielfenster eventuell den Fokus. Wenn SkyUse es bei einem neuen Auftrag wieder aktivieren darf, wähle vor dem Start **Fenster aktivieren**. Sonst pausiert Live bei Fokusverlust. Einen abgelehnten Auftrag sendet die Leiste nie von selbst erneut.

**Studio** öffnet die große Ansicht mit deinem Entwurf. **Esc**, **Stopp** und das Schließen des Fensters beenden die aktuelle Sitzung. Die Leiste nutzt denselben Prozess und dieselben Freigaben wie die Live-Seite. Sie erfasst keine globalen Tastatureingaben und öffnet kein eigenes Mikrofon.

## Lokalen Server prüfen

Öffne nach der Einrichtung von Freefall **Verbindung → Lokalen Server prüfen**. Wähle Ollama, vLLM, LM Studio, oMLX oder OpenAI-kompatibel. Trage die lokale API-Adresse ein, etwa `http://127.0.0.1:8809/v1`. Der Dialog akzeptiert Loopback-Adressen mit einem optionalen Präfix vor `/v1` und wandelt `localhost` in `127.0.0.1` um. Er übernimmt keine API-Schlüssel, Proxys oder vorhandenen Modelladressen.

1. Klicke auf **Liste abrufen** und wähle eine Modell-ID. Alternativ kannst du die ID direkt eingeben.
2. **Zifferntest** sendet vier zufällige Ziffern als Text und als erzeugtes Bild. Der Test greift nicht auf den Bildschirm zu. Nutze nur einen vertrauten lokalen Server ohne Anmeldung. Er kann bei einer Anfrage ein Modell laden oder Anfragen nach seinen eigenen Regeln weiterleiten.
3. Nach zwei richtigen Antworten kannst du **Für Live übernehmen** oder **Für Aufgabe** wählen. Dafür brauchst du keine Datei. Wähle Fenster und Ausschnitt und prüfe vor dem Start die genaue Modell-ID und Adresse. Fensteraktivierung, Mikrofon und Steuerung gibst du einzeln frei. Auch im Hinweismodus oder Trockenlauf kann der Planer den Auftrag und den gewählten Ausschnitt erhalten.

Die Auswahl gilt für einen Start und alle Folgefragen derselben Live-Sitzung. **Zurücksetzen**, ein Seitenwechsel oder das Ende des Auftrags stellt die bisherige Verbindung wieder her, auch bei einem Fehler. Studio prüft nach lokalen Regeln und deaktiviert die zusätzliche Bildanalyse. Für diesen Start übernimmt es keine API-Schlüssel, Proxys oder Ausweichdienste. Der Zifferntest prüft die Antworten an der gewählten Adresse. Er bestätigt weder die Identität des Servers noch seinen Umgang mit Anfragen.

Mit **Neues Profil speichern** legst du eine eigene `.toml`-Datei an. Bestehende Dateien und die Studio-Verbindung bleiben unverändert. Änderungen an Server, URL oder Modell verwerfen das Prüfergebnis.

Starte im Ordner der Datei zum Beispiel `skyuse freefall run --config "skyuse-vllm.toml" --text "Beschreibe das sichtbare Fenster"`. Passe den Dateinamen an und prüfe vorher abweichende `FREEFALL_*_BASE_URL`-Vorgaben in deiner Konsole. Das Profil beginnt im Trockenlauf. Bei einem echten Auftrag kann der Planer trotzdem Bildschirmdaten erhalten. Der Zifferntest prüft nur die grundsätzliche Text- und Bildverarbeitung.

## Weitere Bereiche

**Lernmodus** erfasst installierte Apps auf Wunsch. Suche lokal nach einem Namen oder vergib eigene Spitznamen. **Gedächtnis** lässt dich auswählen, welche Notizen gespeichert bleiben. **Verbindung** bestimmt Planer, Entscheidungsmodell und Spracherkennung. Trage dort keine Kennwörter oder API-Schlüssel ein.

Mit **Strg+1** bis **Strg+6** wechselst du zwischen den Seiten. Unter macOS verwendest du die Befehlstaste. Die [ausführliche englische Anleitung](studio.md) erklärt Modelle, Diktat, Freigaben und Ergebnisse.
