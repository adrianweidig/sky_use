# SkyUse Live auf Deutsch

Live zeigt dir Schaltflächen, nimmt auf Wunsch gesprochene Aufträge entgegen und kann Apps bedienen. Du bestimmst, was SkyUse sieht und welche Eingaben es ausführen darf. **Esc** beendet die Sitzung.

[English](live.md) · [Lauschmodus](#lauschmodus) · [Live in 32 Sekunden ansehen](media/skyuse-live.mp4) · [Testbedingungen und Messwerte](live-evidence.md)

## Eine Schaltfläche finden

1. Öffne ein unverfängliches Fenster mit einer sichtbaren Schaltfläche **Speichern**. Wähle in [Studio](studio.de.md) **Live → Ansicht wählen**.
2. Wähle die App. Ziehe in der Skizze ein Rechteck um die Schaltfläche und klicke auf **Ausschnitt übernehmen**. Die Skizze zeigt nur die Maße.
3. Gib `Zeige „Speichern“` ein. Übernimm die Beschriftung genau aus deiner App. Lass **Maus und Tastatur** und **Zuhören** ausgeschaltet.
4. Wähle **Live starten**. Prüfe den Bereich und die Freigaben, bestätige den Start und hole die App bei Bedarf in den Vordergrund. Eine rosa Markierung zeigt dir die Schaltfläche. Ob du klickst, entscheidest du.
5. Mit **Senden** gibst du einen Folgeauftrag. **Stopp** oder **Esc** beendet die Sitzung und setzt die Freigaben zurück. In Studio läuft eine Sitzung höchstens zehn Minuten.

Die lokale Texterkennung benötigt kein Modell. Falls die Markierung fehlt, prüfe, ob die Beschriftung im Ausschnitt vollständig und genau einmal sichtbar ist.

## Was SkyUse sehen darf

| Auswahl | Sichtbarer Bereich |
|---|---|
| **Ausschnitt übernehmen** | SkyUse erfasst das Fenster lokal und wertet nur dein Rechteck aus. |
| **Ganzes Fenster** | Das vollständige App-Fenster einschließlich aller sichtbaren Felder. |
| **Ganzer Monitor** unter Windows | Alles auf diesem Bildschirm, auch andere Apps und Benachrichtigungen. |
| **Gesamter Desktop** unter Windows | Alle Monitore zusammen. Schließe vorher vertrauliche Inhalte. |

Die Ansicht allein erlaubt keine Eingaben. **Fenster aktivieren** erlaubt SkyUse, das Zielfenster beim Start und bei neuen Textaufträgen nach vorn zu holen. **Maus und Tastatur** gibt Eingaben im gewählten Fenster bis zum Ende dieser Sitzung frei. Der Ausschnitt begrenzt die Bildsuche. Text landet im Feld mit dem Eingabecursor. Prüfe vor dem Tippen, welches Feld aktiv ist.

Bei einer Bildschirmansicht brauchst du für Eingaben [Vollzugriff](#vollzugriff-für-diese-sitzung). Ein eingeschalteter lokaler Bilddienst kann auch im Hinweismodus Bilder der gesamten gewählten Ansicht erhalten.

## Aktivierungswort und Antwort einstellen

1. Öffne **Verbindung**. Wähle bei Bedarf **Lokale Sprache einrichten**. Klicke unter **Sprache und Stimme** auf den Namen der Spracherkennung und wähle eine passende Variante. Fehlt das Modell, bestätige **Sprachmodell laden**. Für Direktbefehle brauchst du keinen zusätzlichen KI-Planer.
2. Öffne in **Live** oder **Lauschmodus** den Dialog **Stimme und Mikrofon**. Gib als **Aktivierungswort** zum Beispiel `Jarvis` und als **Antwort auf das Aktivierungswort** `Ja, Sir.` ein. Wähle als **Sprachausgabe** entweder **Nur die Antwort** oder **Antwort und Ergebnisse**.
3. Wähle **Deutsch** als Ausgabesprache und eine installierte deutsche Stimme. Stelle Tempo, Lautstärke und Wartezeit ein. **Vorhören** spielt die Antwort lokal ab. Das Mikrofon bleibt dabei aus. Klicke auf **Speichern**.
4. Für Live wählst du die Ansicht, aktivierst **Zuhören** und bestätigst **Live starten**. Möchtest du zunächst keine Ansicht teilen, nutze den [Lauschmodus](#lauschmodus).

Du kannst beides in einem Satz sagen, etwa **„Jarvis, zeige Speichern.“** Für eine Pause dazwischen geht es so.

| Wer | Was du hörst oder sagst |
|---|---|
| Du | „Jarvis“ |
| SkyUse | „Ja, Sir.“ |
| Du | „Zeige Speichern.“ |

Nach der Antwort hast du normalerweise zwölf Sekunden, um mit einem Auftrag zu beginnen. Für den nächsten Auftrag sagst du wieder das Aktivierungswort. Beim Zuhören reicht **„Stopp“** ohne Aktivierungswort. **Esc** funktioniert auch während der Ausführung.

Die Erkennungssprache und die Ausgabesprache sind unabhängig. Canary berücksichtigt eine Vorgabe für Deutsch, Englisch, Französisch oder Spanisch. Parakeet und Whisper erkennen die Sprache selbst. Falls du nichts hörst, prüfe den Ausgabemodus und probiere mit **Vorhören** eine andere installierte Stimme. Auf dem Mac regelst du die Lautstärke über das System.

Studio speichert die Stimmeinstellungen lokal in `SkyUse/live-voice.json`. Die Wahl des Mikrofoneingangs und die Freigabe zum Zuhören gelten nur für diese Sitzung. Bei der abschließenden Spracherkennung, bei Antworten und bei Aktionen pausiert das Mikrofon.

Unter **Mikrofon für diese Sitzung** kannst du den **Systemstandard** übernehmen oder einen Eingang auswählen. SkyUse prüft das gewählte Gerät beim Öffnen. Wird es getrennt oder unter einer anderen Kennung erkannt, wähle es erneut. Auch bei Stille kann das Mikrofon aktiv sein. Meldet die Leiste kein Sprachsignal, prüfe Eingang und Stummschaltung.

## Lauschmodus

[Ansicht in Studio](media/skyuse-listening.png) · [In Studio üben](studio.de.md#im-hintergrund-zuhören)

Im aktuellen Quellstand hat Studio eine eigene Seite **Lauschmodus**. Beim Start ist er aus. Während SkyUse auf das Aktivierungswort wartet, verarbeitet es den Ton lokal. Es nimmt dabei keine Bildschirmbilder auf und bedient weder Maus noch Tastatur. Ein KI-Planer ist daran nicht beteiligt.

1. Richte die lokale Spracherkennung unter **Verbindung** ein. Öffne **Lauschmodus** mit **Strg+3**, auf dem Mac mit **Befehlstaste+3**. Wähle dort unter **Stimme und Mikrofon** den Eingang und [stelle Aktivierungswort und Antwort ein](#aktivierungswort-und-antwort-einstellen). Wähle **Speichern**.
2. Wähle **10 Minuten**, **1 Stunde** oder **Bis zum Stopp**. Lass den Vollzugriff für den ersten Versuch aus. Klicke auf **Einschalten**, prüfe Mikrofon, Dauer und Freigaben und bestätige.
3. Lass Studio geöffnet. Du kannst in einer anderen App weiterarbeiten. Eine kleine verschiebbare Leiste zeigt den Zustand und **Stopp**. Dein Auftrag bleibt auf der Leiste unsichtbar. Verschwindet die Leiste, endet der Lauschmodus.
4. Sage **„Jarvis“**, warte auf **„Ja, Sir.“** und sage **„Öffne Notizen“**. Zunächst erscheint der Satz als Entwurf in Studio. Die App bleibt geschlossen. Jeder neue Auftrag ersetzt den letzten Entwurf.
5. Klicke auf **Stopp** in der Leiste oder drücke **Esc** in Studio. Unter Windows funktioniert Esc auch in einer anderen App. Beim Zuhören reicht das Wort **„Stopp“** ohne Aktivierungswort. Beim Schließen von Studio endet die Sitzung.

**Entwurf prüfen.** Wähle nach dem Stopp **In Live prüfen**, bevor du die Seite verlässt. Steht in Live schon Text, fragt Studio vor dem Ersetzen nach. Der Auftrag startet erst, wenn du Ansicht und Freigaben geprüft und den Start bestätigt hast. **Verwerfen** löscht den Entwurf. Die Entwürfe funktionieren unter Windows, macOS und Linux einschließlich Wayland. Für Live brauchst du Windows, macOS oder X11.

**Direktbefehle unter Windows.** Wähle vor dem Einschalten **Vollzugriff für Direktbefehle in dieser Sitzung** und bestätige die Freigabe. Nun kann jede Person in Hörweite nach dem Aktivierungswort einen unterstützten Befehl geben. SkyUse darf ohne weitere Rückfrage Apps und Ordner öffnen, Fenster wechseln, das aktive Fenster erfassen und darin Maus und Tastatur bedienen. Lass das Zielfenster beim Sprechen im Vordergrund. Prüfe bei einem Fokuswechsel oder unklarem Ergebnis das Fenster vor einem neuen Versuch.

Die [Grenzen für Ordner und Outlook](#vollzugriff-für-diese-sitzung) gelten auch hier. Weder Sprache noch Bildschirmtext können Vollzugriff einschalten. Für andere Rechte stoppst du die Sitzung und startest sie neu. Braucht dein Auftrag einen KI-Planer, nutze Live.

### Im Terminal zuhören

Dieses Beispiel öffnet das Mikrofon mit einem bereits installierten Sprachmodell für höchstens zehn Minuten. **Jeder Entwurf erscheint in der Terminalausgabe** und kann im Verlauf oder in umgeleiteten Protokollen stehen bleiben. Die schwebende Stoppleiste gehört zu Studio.

```sh
skyuse listen --mic --seconds 600 --stt canary:180m-flash --lang de --speech-language de --wake-word Jarvis --voice-language de --acknowledgement "Ja, Sir." --speak ack
```

Mit **Strg+C** brichst du ab. Die Voreinstellung `--seconds 0` läuft bis zum Stopp. Standardmäßig gibt `--speak replies` auch kurze Rückmeldungen. Ein Gerät wählst du mit [Nummer und Schlüssel](#befehle-im-terminal). Nur unter Windows kannst du mit allen drei Optionen `--full-access --activate --apply` Direktbefehle für diesen Aufruf freigeben.

## Vollzugriff für diese Sitzung

Wähle in **Aufgabe** die Schaltfläche **In Live öffnen** oder beginne deinen Text zum Beispiel mit „Du hast Vollzugriff, öffne Outlook“. Auch die Wahl eines Monitors oder des gesamten Desktops führt zur Prüfung in Live. Der Seitenwechsel löst keine Eingaben aus. Prüfe Ansicht und Zugriffsrechte und wähle **Live starten**. Ein gesprochener Auftrag kann die Rechte einer laufenden Sitzung nicht erweitern.

Wähle ein ganzes Fenster oder unter Windows einen Bildschirm. Aktiviere **Vollzugriff für diese Sitzung**. Bei einem Ausschnitt fragt Studio vorher, ob du das ganze Fenster freigeben möchtest. Schalte **Schritt prüfen** zunächst aus. Vollzugriff umfasst Fensteraktivierung, Maus und Tastatur. **Zuhören** gibst du gesondert frei.

Alternativ kannst du als ersten Textauftrag `Vollzugriff für diese Sitzung. Wechsle zum Fenster Notizen` eingeben. Prüfe die Freigabe vor dem Start. Während Live läuft, erweitern weder Folgeaufträge noch Sprache oder Bildschirmtext die Rechte. Für eine neue Freigabe beendest du die Sitzung und startest sie erneut.

| Auftrag | Was dabei wichtig ist |
|---|---|
| `Wechsle zum Fenster Notizen` | SkyUse sucht ein eindeutiges sichtbares Fenster und prüft nach dem Wechsel, ob es im Vordergrund ist. |
| `Öffne Outlook` | Zum Starten braucht SkyUse einen eindeutigen, startbaren Eintrag im [lokalen App-Verzeichnis](learning.md). |
| `Öffne den Unterordner Beispiele in Dokumente` | Der lokale Ordner muss schon bestehen und für dein Benutzerkonto zugänglich sein. Du kannst auch einen vollständigen lokalen Pfad angeben. Netzwerkfreigaben und Pfade mit `..` sind ausgeschlossen. Prüfe, welcher Ordner sich öffnet. |
| `Gib folgenden Text ein „Öffne Outlook.“` | SkyUse tippt den Text in Anführungszeichen einmal in das aktive Feld. Im gewählten Fenster genügt dafür **Maus und Tastatur**. |

Bei einer Bildschirmansicht trennt SkyUse die Aufnahme von der Eingabe. Für jeden Auftrag sucht es ein eindeutiges Vordergrundfenster innerhalb der freigegebenen Fläche. Wenn bereits ein anderer Client steuert, warte. Prüfe bei einem unklaren Ergebnis zuerst das Fenster, bevor du den Auftrag wiederholst.

### Einen Outlook-Entwurf unter Windows vorbereiten

Mit `Öffne Outlook und schreibe eine neue Mail an test@example.org mit dem Betreff „Planung“ und dem Text „Hallo zusammen!“` forderst du einen echten Entwurf an. Der Direktbefehl unterstützt einen Empfänger, einen Betreff und einfachen Text. Er versendet keine E-Mail. Dein Postfach kann den Entwurf speichern und synchronisieren.

Das klassische Outlook kann den Entwurf speichern und anzeigen. Bei eindeutiger Zuordnung kann SkyUse die Felder im neuen Fenster prüfen. Beim neuen Outlook kann SkyUse das Verfassen anfordern, die eingetragenen Werte über diesen Weg aber nicht zurücklesen. Wenn beide Versionen installiert sind, wähle zuerst das gewünschte Outlook-Fenster. Prüfe Empfänger, Betreff und Text selbst, bevor du weitermachst.

## Befehle im Terminal

`skyuse windows` listet sichtbare Fenster auf. Ersetze die Beispielkennung durch die Kennung deiner App. Hole sie selbst in den Vordergrund oder erlaube den Fokuswechsel mit `--activate`.

```sh
skyuse live --window 123.456 --share-window --whole-window --lang de --text 'Zeige „Speichern“'
```

Der erste Befehl listet Stimmen und Eingänge ohne Aufnahme auf. Der zweite spielt die Antwort vor. Der dritte startet eine Sitzung mit bereits installiertem Sprachmodell und Mikrofon.

```sh
skyuse voice --list
skyuse voice --preview --voice-language de --acknowledgement "Ja, Sir."
skyuse live --window 123.456 --whole-window --share-window --lang de --mic --stt canary:180m-flash --speech-language de --wake-word Jarvis --voice-language de --acknowledgement "Ja, Sir." --speak ack
```

Unter Windows listet `skyuse windows --screens` die verfügbaren Ansichten auf. Ersetze die Beispielkennung durch eine der angezeigten Kennungen für Monitor oder Desktop.

```sh
skyuse live --screen monitor-abcdef0123456789 --share-screen --lang de --text 'Zeige „Speichern“'
```

- Für einen Ausschnitt ersetzt du `--whole-window` durch beispielsweise `--region 20 24 650 280`. Die vier Zahlen stehen für Abstand von links, Abstand von oben, Breite und Höhe in Fensterpixeln.
- `--apply` erlaubt Eingaben im gewählten Fenster. Für Vollzugriff brauchst du eine ganze Ansicht und gemeinsam `--full-access --activate --apply`.
- Für ein bestimmtes Mikrofon ergänze beim Aufruf mit `--mic` beide Angaben `--mic-device INDEX --mic-device-key KEY`. Ersetze `INDEX` und `KEY` durch `index` und `key` aus demselben Eintrag unter `inputs` in der Ausgabe von `skyuse voice --list`. Die Auswahl gilt nur für diese Sitzung.
- Bei `skyuse live` aktiviert `--speak ack` die Antwort, `--speak replies` zusätzlich kurze Rückmeldungen. Ohne Angabe bleibt die Sprachausgabe bei `skyuse live` aus. Die Optionen gelten für diesen Aufruf.

[Weitere Optionen und Beispiele auf Englisch](live.md#terminal-examples) · [Lokale Modelle einrichten](studio.de.md#modelle-und-sprache-auswählen) · [Plattformen und Grenzen](platforms.md)
