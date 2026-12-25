# SkyUse Studio

Öffne **SkyUse Studio** über das Startmenü oder mit `skyuse studio`. Im Installer kannst du die Sprache wechseln, ohne die ausgewählten Optionen zu verlieren. Beim ersten Start übernimmt Studio eine unterstützte Systemsprache. Andernfalls startet es auf Englisch. Wähle unten links **Deutsch**, **English**, **Español**, **Français**, **Italiano**, **Português** oder **简体中文**. Der Wechsel ist nur zwischen Aufgaben möglich. Studio merkt sich die Wahl. Für die Spracherkennung und die optionale native Mac-App gelten eigene Einstellungen.

## In sechs Schritten üben

[Alle sechs Übungen in 48 Sekunden ansehen](media/skyuse-studio.mp4) · Englische Hinweise · Stummes MP4

Das Video und der [Screenshot](media/skyuse-studio.png) zeigen Studio 4.1 mit erfundenen Daten auf einem isolierten Debian-ARM64-Bildschirm (Xvfb). Automatisierte Maus- und Tastatureingaben durchlaufen das echte Tutorial. Für das Video kamen Hinweise, Zeigermarkierungen und Lesepausen hinzu. Persönlicher Desktop, Mikrofon und Modelle blieben ungenutzt.

Drücke **F1** oder wähle **Tutorial**. Du suchst die Beispiel-App „Sky Notes“, wählst einen Ausschnitt, formulierst einen Klick, prüfst den Modus und die Erfolgszeile und stoppst eine Übung mit **Esc**. Die Übung verwendet den echten Fensterdialog mit erfundenen Fenstern. Sie startet keine Programme, erfasst keine Bilder und schaltet das Mikrofon nicht ein.

## Die erste eigene Aufgabe

Übernimm die Beschriftung der Schaltfläche genau so, wie sie im Zielfenster steht. Für eine Schaltfläche namens „Next“ lautet der deutsche Befehl `Klicke auf „Next“`. [Beispiele in allen sieben Sprachen](studio.md#exact-local-instructions)

1. Öffne **Aufgabe** und wähle **Fensterausschnitt**. Klicke auf **Fenster wählen** und ziehe in der Skizze ein Rechteck um das Ziel. Die Skizze zeigt nur die Fenstermaße.
2. Wähle unter **Verbindung** die Option **Direktbefehle**. Gib auf der Aufgabenseite beispielsweise `Klicke auf „Weiter“.` ein. Die Beschriftung muss im Ausschnitt eindeutig sichtbar sein.
3. Verwende zuerst **Trockenlauf**. Lies die Freigabe und prüfe den Plan unter **Details**. Ein Trockenlauf darf den Ausschnitt lesen und bei ausdrücklicher Freigabe das Fenster aktivieren.
4. Für den echten Klick wählst du **Live** auf der Aufgabenseite und bestätigst den Start. Als optionale **Erfolgszeile** kannst du eine vollständige Zeile der erwarteten Folgeseite angeben, etwa `Seite 2 von 4`.

Für mehrere Schritte brauchst du zwischen zwei Eingaben ein sichtbares Zwischenziel.

```text
Klicke auf „Weiter“.
Warte auf „Name“.
Tippe „Ada“.
```

## Im Hintergrund zuhören

Das [Video zur Einrichtung](media/skyuse-listening.mp4) zeigt die Einstellungen und springt dann direkt zur Zusatzübung. Im [Windows-Test](voice-issues.md#windows-input-trial) haben wir die Spracheingabe separat mit vorbereiteten Tondateien geprüft.

Öffne **Lauschmodus** mit **Strg+3** oder `skyuse studio --listen`. Das Mikrofon bleibt zunächst aus. Nach den sechs Tutorialschritten kannst du **Lauschmodus üben** wählen. Die Übung zeigt dein gespeichertes Aktivierungswort und die Antwort oder einen Hinweis bei ausgeschalteter Sprachausgabe. Ton und Mikrofon bleiben aus. Die Übung öffnet keine andere App.

1. Falls **Sprache einrichten** erscheint, richte darüber die [lokale Spracherkennung](live.de.md#aktivierungswort-und-antwort-einstellen) ein. Unter **Aktivierung** bearbeitest du **Aktivierungswort** und **Gesprochene Antwort**. Wähle **Mikrofon** und **Sprachausgabe**. Unter **Stimme und Sprache** findest du die Details und **Vorhören**.
2. **Speichern** erscheint, sobald du Wort, Antwort oder Sprachausgabe änderst. Gespeicherte Einstellungen gelten für Lauschmodus und Live. Du kannst Änderungen auch ohne Speichern für diesen Start ausprobieren.
3. Wähle **10 Minuten**, **1 Stunde** oder **Bis zum Stopp**. Lass für den ersten Versuch **Zugriff → Nur Entwurf** ausgewählt. Klicke auf **Einschalten**, prüfe die Freigaben und bestätige.

Sage dein Aktivierungswort und dann deinen Auftrag. Für den [Schnellstart](live.de.md#schnellstart) lernst du das Wort zehnmal ein und wartest vor jedem Auftrag auf die Antwort. Die verschiebbare Leiste bleibt im Hintergrund sichtbar. **Stopp** auf der Leiste oder **Esc** in Studio beendet den Lauschmodus. Mit **In Live prüfen** kannst du den letzten Entwurf lesen, ohne ihn auszuführen. Für [Direktbefehle](live.de.md#lauschmodus) unter Windows wählst du **Zugriff → Vollzugriff**. Mikrofonwahl und Freigaben gelten nur für die Sitzung.

## Live-Begleitung

1. Öffne **Live → Ansicht wählen**. Wähle einen Ausschnitt oder ein ganzes Fenster. Unter Windows kannst du auch einen Monitor oder den gesamten Desktop mit allen sichtbaren Benachrichtigungen auswählen.
2. Probiere `Zeige „Speichern“` in einem Übungsfenster. Lass **Maus und Tastatur** aus, damit SkyUse nur Hinweise gibt. **Fenster aktivieren** erlaubt den Fokuswechsel beim Start und bei neuen Textaufträgen.
3. Wähle **Live starten**, prüfe die Ansicht und die Freigaben und bestätige den Start. Mit **Senden** gibst du Folgeaufträge. **Stopp** oder **Esc** beendet die Sitzung und setzt die Freigaben zurück. Eine Sitzung dauert höchstens zehn Minuten.

Unter **Stimme und Mikrofon** kannst du [Aktivierungswort und Antwort einstellen](live.de.md#aktivierungswort-und-antwort-einstellen). Richte die lokale Spracherkennung unter **Verbindung** ein und aktiviere vor dem Start **Zuhören**. Beim Zuhören beendet auch „Stopp“ die Sitzung.

**Vollzugriff für diese Sitzung** erlaubt [App-Wechsel, lokale Ordner und Outlook-Entwürfe](live.de.md#vollzugriff-für-diese-sitzung). Er setzt eine ganze Ansicht voraus und schaltet die Fensteraktivierung und Eingaben frei. **Schritt prüfen** benötigt eine feste Ansicht ohne Vollzugriff oder Einmalverbindung. Dabei erhält der gewählte lokale Bilddienst Bilder der Ansicht. Ein Hinweis allein löst keine Eingabe aus und bestätigt keinen Erfolg.

### Live-Status auf dem Telefon

Während Live läuft, öffnet **Telefon…** die [private Kopplung](phone-link.md). Gib die private IP des Computers an und wähle ein passendes Zertifikat, dem dein Telefon bereits vertraut. Erst **Kopplung starten** öffnet vorübergehend einen HTTPS-Port. Der QR-Code gilt 90 Sekunden lang für ein Telefon. Standardmäßig sieht es nur den Status. Im Hinweismodus mit Planer kannst du zwei feste Vorschläge zulassen. Einen Entwurf prüfst, lädst und sendest du selbst im Studio. **Trennen** beendet die Kopplung. Esc stoppt auch Live.

### Schwebende Leiste

Aktiviere **Schwebende Leiste** über dem Auftragsfeld vor dem Start oder während einer Live-Sitzung. Studio wechselt in ein kleines, verschiebbares Fenster im Vordergrund. Im Titel steht die gewählte App. Die Leiste zeigt den aktuellen Status, den Modus und den Zustand des Mikrofons.

Gib einen Folgeauftrag ein und drücke **Enter** oder **Senden**. Beim Tippen verliert das Zielfenster eventuell den Fokus. Wenn SkyUse es bei einem neuen Auftrag wieder aktivieren darf, wähle vor dem Start **Fenster aktivieren**. Sonst pausiert Live bei Fokusverlust. Einen abgelehnten Auftrag sendet die Leiste nie von selbst erneut.

**Studio** öffnet die große Ansicht mit deinem Entwurf. **Esc**, **Stopp** und das Schließen des Fensters beenden die aktuelle Sitzung. Die Leiste nutzt denselben Prozess und dieselben Freigaben wie die Live-Seite. Sie erfasst keine globalen Tastatureingaben und öffnet kein eigenes Mikrofon.

## Modelle und Sprache auswählen

Für genaue Anweisungen genügt **Verbindung → Direktbefehle**. SkyUse braucht dafür kein Modell. Für freie Fragen zur Ansicht wählst du bei Bedarf **Freefall einrichten**. Danach gehst du so vor.

1. Öffne **Automatisch einrichten** oder **KI auswählen**. Auf den Seiten **Aufgabe** und **Live** führt **Lokal suchen** zur gleichen Liste. Beim Öffnen von **Verbindung** fragt Studio lokale Modelllisten ab und erkennt installierte Sprachpakete und unter Windows laufende WSL-Umgebungen. Die Suche übermittelt keine Bildschirmbilder und behält deine bisherige Auswahl bei.
2. Wähle einen Planer von einem Dienst, dem du vertraust. Ist der Dienst erst seit Kurzem aktiv, klicke auf **Erneut suchen**. Mit **Planer prüfen** sendest du vier zufällige Ziffern als Text und als erzeugtes Bild. Der Server kann dafür ein Modell laden.
3. Nach zwei richtigen Antworten wählst du **Für Live übernehmen** oder **Für Aufgabe**. Prüfe Ansicht und Freigaben vor dem Start. Die Auswahl gilt für einen Start einschließlich der Live-Folgeaufträge. Mit **Zurücksetzen** kehrst du zur bisherigen Verbindung zurück.

Unter **Verbindung → Prüfung** liest **Status prüfen** die aktuelle Meldung des Modellmanagers. Fehlt sie, wähle dort den gewünschten Dienst aus und prüfe den Status erneut. Bei einem manuell eingerichteten Dienst ist die Erreichbarkeit noch offen. Die Planersuche ist davon unabhängig.

Wähle **Integrierte Regeln**, um vorgeschlagene KI-Schritte ohne Entscheidungsmodell zu prüfen. Die Regeln erkennen etwa Hinweise auf Senden oder Löschen. Sie erteilen keine Freigaben. Eine einmalige Verbindung verwendet ebenfalls diese Regeln.

Bei einem Wechsel oder Ausfall des ausgewählten Dienstes führt **Verbindung** in der Statuszeile zu diesen Einstellungen. Prüfe vor einem neuen Start, ob der letzte Schritt bereits ausgeführt wurde. SkyUse wechselt das Modell nur auf deine Anweisung und wiederholt den Auftrag nicht automatisch.

Für eine Aufgabe ganz ohne Modell wählst du **Direktbefehle** und tippst einen unterstützten Befehl ein. Unter **Sprache und Stimme** wählst du die Spracherkennung nach Namen. Erst **Lokale Sprache einrichten** und **Sprachmodell laden** starten nach deiner Bestätigung die nötigen Downloads. [Stimme einstellen und ersten Auftrag sprechen](live.de.md#aktivierungswort-und-antwort-einstellen)

**Erweitert** ist für Modellkennungen aus einer bestehenden Freefall-Konfiguration gedacht. Trage dort keine Zugangsdaten ein.

## Lokalen Server prüfen

Unter Windows erkennt Studio auch einen bereits laufenden, von ASUS-Qwen4 bereitgestellten Dienst für `mistral-5-nano` unter der festen WSL-Adresse `http://127.0.0.1:8000/v1`. Für die Anmeldung liest die Suche nur lokale Metadaten. Erst **Zifferntest** erlaubt den Test mit einer zufälligen Zahl und einem Zahlenbild. Nach zwei Treffern kannst du den Planer für einen Start wählen. Bei jeder Anfrage prüft SkyUse Modell und Windows-Weiterleitungsprozess. Weiterleitungen im HTTP-Protokoll sind gesperrt. Studio speichert keinen Schlüssel. Wiederhole die Prüfung bei einem Wechsel. Verwende die Anmeldung nur in einer vertrauenswürdigen WSL-Umgebung. Die Windows-Prüfung kann die Software innerhalb der Linux-Umgebung nicht authentifizieren.

Der Planer und der optionale Entscheidungsdienst haben unterschiedliche Aufgaben. Direktbefehle und Lauschmodus laufen ohne Chatserver. Die Modellverwaltung bleibt außerhalb von SkyUse.

Für die manuelle Einrichtung mit Freefall öffnest du **Verbindung → Server prüfen**. Wähle Ollama, vLLM, LM Studio, oMLX oder OpenAI-kompatibel. Trage die lokale API-Adresse ein, etwa `http://127.0.0.1:8809/v1`. Der Dialog akzeptiert Loopback-Adressen mit einem optionalen Präfix vor `/v1` und wandelt `localhost` in `127.0.0.1` um. Er übernimmt keine API-Schlüssel, Proxys oder vorhandenen Modelladressen.

1. Klicke auf **Liste abrufen** und wähle eine Modell-ID. Alternativ kannst du die ID direkt eingeben.
2. **Zifferntest** sendet vier zufällige Ziffern als Text und als erzeugtes Bild. Der Test greift nicht auf den Bildschirm zu. Nutze nur einen vertrauten lokalen Server ohne Anmeldung. Er kann bei einer Anfrage ein Modell laden oder Anfragen nach seinen eigenen Regeln weiterleiten.
3. Nach zwei richtigen Antworten kannst du **Für Live übernehmen** oder **Für Aufgabe** wählen. Dafür brauchst du keine Datei. Prüfe vor dem Start Modell, Adresse, Ansicht und Freigaben. Auch im Hinweismodus oder Trockenlauf kann der Planer den Auftrag und die gewählte Ansicht erhalten.

Die Auswahl gilt für einen Start und alle Folgefragen derselben Live-Sitzung. **Zurücksetzen**, ein Seitenwechsel oder das Ende des Auftrags stellt die bisherige Verbindung wieder her, auch bei einem Fehler. Studio prüft nach lokalen Regeln und deaktiviert die zusätzliche Bildanalyse. Für diesen Start übernimmt es keine API-Schlüssel, Proxys oder Ausweichdienste. Der Zifferntest prüft die Antworten an der gewählten Adresse. Er bestätigt weder die Identität des Servers noch seinen Umgang mit Anfragen.

Mit **Neues Profil speichern** legst du eine eigene `.toml`-Datei an. Bestehende Dateien und die Studio-Verbindung bleiben unverändert. Änderungen an Server, URL oder Modell verwerfen das Prüfergebnis.

Starte im Ordner der Datei zum Beispiel `skyuse freefall run --config "skyuse-vllm.toml" --text "Beschreibe das sichtbare Fenster"`. Passe den Dateinamen an und prüfe vorher abweichende `FREEFALL_*_BASE_URL`-Vorgaben in deiner Konsole. Das Profil beginnt im Trockenlauf. Bei einem echten Auftrag kann der Planer trotzdem Bildschirmdaten erhalten. Der Zifferntest prüft nur die grundsätzliche Text- und Bildverarbeitung.

## Weitere Bereiche

**Lernmodus** erfasst installierte Apps auf Wunsch. Suche lokal nach einem Namen oder vergib eigene Spitznamen. **Gedächtnis** lässt dich auswählen, welche Notizen gespeichert bleiben. **Verbindung** bestimmt Planer, Entscheidungsmodell und Spracherkennung. Trage dort keine Kennwörter oder API-Schlüssel ein.

Mit **Strg+1** bis **Strg+7** wechselst du zwischen den Seiten. Unter macOS verwendest du die Befehlstaste. **Strg+Eingabe** öffnet die Auftragsprüfung, übermittelt einen Live-Auftrag oder öffnet die Bestätigung für den Lauschmodus.

| 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|
| Aufgabe | Live | Lauschmodus | Lernmodus | Gedächtnis | Verbindung | Tutorial |

Die [ausführliche englische Anleitung](studio.md) erklärt Modelle, Diktat, Freigaben und Ergebnisse.
