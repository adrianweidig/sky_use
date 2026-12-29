# SkyUse Live auf Deutsch

Öffne **Live** in SkyUse Studio. Wähle **Nur Stimme**, um einen Entwurf zu diktieren, oder **Mit Bildschirm**, um nach einer Schaltfläche zu fragen oder eine App zu bedienen. Beide Ansichten verwenden dieselben Stimmeinstellungen. Die Auswahl allein schaltet weder Mikrofon noch Bildschirmaufnahme ein. Prüfe vor dem Start die Freigaben. **Esc** beendet die Sitzung.

**Direkt ausprobieren.** Öffne die [Übungsnotiz](https://adrianweidig.github.io/sky_use/practice.html?note=1&lang=de) in einem eigenen Tab. Wähle unter **Mit Bildschirm** das Fenster aus und frage `Wo ist „Notiz speichern“?`. Eine neue Fenstersitzung mit dieser Frage liest nur. Sie zeigt den passenden Button, während die Steuerung für eine andere Sitzung verfügbar bleibt. Für Eingaben beendest du die Suche und startest Live mit der passenden Freigabe. Fragen während einer bereits laufenden Steuerung ändern deren Berechtigungen nicht.

[English](live.md) · [Nur Stimme](#lauschmodus) · [Live in 32 Sekunden ansehen](media/skyuse-live.mp4) · [Testbedingungen und Messwerte](live-evidence.md)

## Eine Schaltfläche finden

1. Öffne ein unverfängliches Fenster mit einer sichtbaren Schaltfläche **Speichern**. Wähle in [Studio](studio.de.md) **Live → Mit Bildschirm → Ansicht wählen**.
2. Wähle die App. Ziehe in der Skizze ein Rechteck um die Schaltfläche und klicke auf **Ausschnitt übernehmen**. Die Skizze zeigt nur die Maße.
3. Gib `Zeige „Speichern“` ein. Übernimm die Beschriftung genau aus deiner App. Lass **Maus und Tastatur** und **Zuhören** ausgeschaltet.
4. Wähle **Live starten**. Prüfe den Bereich und die Freigaben, bestätige den Start und hole die App bei Bedarf in den Vordergrund. Eine rosa Markierung zeigt dir die Schaltfläche. Ob du klickst, entscheidest du.
5. Mit **Senden** gibst du einen Folgeauftrag. **Stopp** oder **Esc** beendet die Sitzung und setzt die Freigaben zurück. In Studio läuft eine Sitzung höchstens zehn Minuten.

Wähle **Verbindung → Direktbefehle** und unter **Prüfung** die Option **Integrierte Regeln**. So arbeitest du ohne Planer und ohne Entscheidungsmodell. Falls die Markierung fehlt, prüfe, ob die Beschriftung im Ausschnitt vollständig und genau einmal sichtbar ist.

**Strg+2** öffnet **Mit Bildschirm**, **Strg+3** öffnet **Nur Stimme**. Auf dem Mac verwendest du die Befehlstaste statt Strg. Beende eine laufende Sitzung vor dem Wechsel.

## Nach einer Beschriftung fragen

Du kannst auch `Wo ist die Schaltfläche „Notiz speichern“?` eingeben. Sprich bei einer Schaltfläche mit der Aufschrift „Weiter“ zum Beispiel `Wo ist die Schaltfläche für Weiter?`. SkyUse markiert den erkannten Text. Die Texterkennung kann nicht bestätigen, welche Art von Steuerelement dahintersteht.

Für [schnellere gesprochene Rückfragen](live-evidence.md#spoken-questions-after-the-wake-cue) aktiviere **Zuhören**, wähle lokal Parakeet v3 und starte Live in einem Fenster mit einer eingetippten Frage. Sprich dein Aktivierungswort, warte auf das Signal und stelle die nächste Frage. Im Lesemodus arbeitet die Spracherkennung bereits in der Pause am Satzende. Sprichst du weiter, verwirft SkyUse den ersten Versuch. Falls zwei Wörter gleich klingen, gib die genaue Aufschrift in Anführungszeichen ein.

## Scrollen und Tabs wechseln

Wähle ein einzelnes Fenster mit Eingabefreigabe. Unter **Beispiel** kannst du einen Befehl einfügen, anpassen und selbst absenden. Für Tabs gibt es `Nächster Tab` und `Vorheriger Tab`. Probiere `Scroll nach unten` oder `Scroll ein Stück nach oben`. SkyUse versteht diese Befehle lokal ohne Modell. Pro Auftrag sind 1 bis 12 Mausradschritte möglich. Wie weit ein Schritt reicht, bestimmt die App.

Nach einem bestätigten Scrollen kannst du innerhalb von zehn Sekunden einmal `Noch ein Stück` oder `Weiter scrollen` sagen. Damit scrollt SkyUse genau einen Schritt in dieselbe Richtung. Das gilt nur für dasselbe aktive Fenster, denselben Ausschnitt und dieselbe Eingabefreigabe. Ein erkannter Fokuswechsel oder ein anderer Auftrag löscht die Richtung. Wechselt der Fokus zwischen zwei Prüfungen kurz weg und wieder zurück, kann das unbemerkt bleiben. Nenne in einem anderen Fenster die Richtung neu.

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

Richte die lokale Erkennung unter **Verbindung → Sprache und Stimme** ein. Wähle bei Bedarf **Lokale Sprache einrichten**. Wähle die Spracherkennung und bei fehlendem Modell **Sprachmodell laden**. Beide Downloads brauchen deine Bestätigung. Studio merkt sich eine ausdrücklich gewählte integrierte Spracherkennung in `studio-recognizer.json`. Fehlen die Dateien, lade sie oder wähle eine andere Erkennung. [Messwerte der vier Modelle](../paper/v42/README.md)

Öffne in einer der beiden Live-Ansichten **Stimme und Sprache**. Wähle unter **Mikrofon für diese Sitzung** einen Eingang aus. **Mikrofon testen** zeigt zunächst einen Hinweis. Erst **Test starten** öffnet den gewählten Eingang für fünf Sekunden. Sprich normal und beobachte die lokale Pegelanzeige. Mit **Stopp** oder **Esc** brichst du vorzeitig ab.

Studio meldet Stille, Übersteuerung oder ein belegtes Gerät. Der Test speichert und versendet keine Aufnahme und führt keine Befehle aus. Ein Ausschlag zeigt, dass Ton ankommt. Die Einstellung **Pegel** prüft ausschließlich die Lautstärke. [Beispiel mit simuliertem Signal](media/skyuse-input-test.png) · [Messverfahren](voice-issues.md#microphone-level-check)

Lege **Aktivierungswort** und **Antwort auf das Aktivierungswort** fest. Unter **Was SkyUse vorliest** wählst du **Nur die Antwort**, **Antwort und Ergebnisse** oder **Aus**.

SkyUse verwendet standardmäßig eine Systemstimme. Für [zehn optionale KI-Stimmen](voices.de.md) öffnest du **KI-Stimmen …** und liest die Lizenz unter **OpenRAIL-M**. Wenn du zustimmst, setze das Häkchen und wähle **Einrichten**. Wähle unter **Installierte Stimme** ein Profil. Stelle Tempo, Lautstärke und Wartezeit ein. Bei eingeschalteter Sprachausgabe spielt **Vorhören** deine Antwort ab, ohne das Mikrofon zu öffnen. Wähle **Speichern**.

**Sprache deiner Aufträge** und **Sprache der Antwort** sind unabhängig. Canary berücksichtigt eine Vorgabe für Deutsch, Englisch, Französisch oder Spanisch. Parakeet und Whisper erkennen die Sprache selbst. Bei Systemstimmen auf dem Mac regelst du die Lautstärke über das System.

Für gesprochene Aufträge zu einem Fenster wählst du **Mit Bildschirm → Ansicht wählen**, aktivierst **Zuhören** und bestätigst **Live starten**. Bei der normalen Erkennung kannst du Aktivierungswort und Auftrag zusammen sagen. Beim [Schnellstart](#schnellstart) wartest du auf die Antwort. Danach hast du normalerweise zwölf Sekunden, um mit dem Auftrag zu beginnen. Sage vor jedem neuen Auftrag wieder das Aktivierungswort. Bei der abschließenden Erkennung, bei Antworten und bei Aktionen pausiert das Mikrofon. Mit **Esc** beendest du die Sitzung. Der Schnellstart erkennt gesprochenes **„Stopp“** erst nach der Aktivierung.

### Den erkannten Wortlaut prüfen

Während einer Mikrofonsitzung zeigt **Zuletzt gehört** den jüngsten erkannten Satz, auch wenn er SkyUse nicht aktiviert hat. Du kannst den Text markieren und bei langen Sätzen seitlich scrollen. Beim Schnellstart erscheint für den Weckruf **Klangmuster erkannt**. Die Anzeige ist vom Eingabefeld für Folgeaufträge getrennt und schickt keinen Auftrag ab.

**Ausblenden** verbirgt den Wortlaut bis zum Klick auf **Anzeigen**. **Leeren** entfernt den aktuellen Wortlaut. Beides lässt die Mikrofonfreigabe und einen vorhandenen Entwurf unverändert. Beim Stopp wird die Anzeige geleert. Bei einem geteilten Monitor oder dem gesamten Desktop bleibt der Text zunächst verborgen, weil er sonst im geteilten Bild erscheinen kann.

### Wenn Live still bleibt oder abbricht

Öffne **Details → Live-Diagnose**. Die neueste Sitzung steht oben. Die Ereignisse bleiben auch nach einem Abbruch nachlesbar. Links steht die Zeit seit dem Start in Millisekunden. In Klammern steht der Abstand zum vorigen Ereignis. Ein langer Abstand beim Warten auf das Aktivierungswort kann einfach Stille sein.

Der Hinweis über der Zeitleiste erklärt das letzte Problem, das Studio zuordnen konnte. Mit `skyuse diagnostics` liest du die Ereignisse als Codes. Lies ab dem letzten `wake_match`. Steht dort etwa `wake_match` → `output_failed` → `rearm_required`, hat SkyUse das Wort erkannt, konnte aber die Antwort nicht abspielen. Prüfe den Lautsprecher und beginne einen neuen Versuch. Das Wort musst du dafür nicht neu einlernen.

| Letzter Schritt | Was du prüfen kannst |
|---|---|
| `mic_disabled` oder `microphone_busy` | Aktiviere **Zuhören** für die Sitzung oder beende deine andere Aufnahme. |
| `input_open_failed`, `input_overflow` oder `input_disconnected` | Prüfe das gewählte Mikrofon und die Systemfreigabe. Ein unvollständiger Auftrag wird verworfen. |
| `input_device_changed` oder `input_stalled` | Wähle das Gerät neu aus. SkyUse hat einen Gerätewechsel erkannt oder 2,5 Sekunden lang keinen vollständigen Block erhalten. |
| `input_short_block` oder `input_too_old` | Der Ton war unvollständig oder mehr als zwei Sekunden alt. Der Auftrag wurde verworfen. |
| `input_buffer_120ms`, `input_buffer_300ms`, `input_buffer_600ms` | So viel Ton stand mindestens zum Lesen bereit. Die höchste erreichte Stufe zählt. Einen Pufferüberlauf meldet der Treiber gesondert. |
| `wake_missed` | SkyUse hat ein Signal erkannt. Teste das Wort allein am ausgewählten Mikrofon. |
| `wake_steady_floor` | Ein gleichmäßiges leises Geräusch lag beim Start über der Sprachschwelle. SkyUse passt den Ruhepegel für diesen Eingang an. |
| `wake_filtered` | Der Klangvergleich konnte ein gleichmäßiges Hintergrundgeräusch an beiden Rändern abschätzen und dämpfen. |
| `wake_no_features`, `wake_duration`, `wake_distance` | Das Signal liefert kein brauchbares Muster, die Dauer weicht ab oder das Muster ist zu verschieden. Die optionale Wortprüfung kann noch folgen. |
| `wake_primary_veto`, `wake_secondary_veto`, `wake_other_word` | Die erste oder zweite Erkennung ließ kein eindeutiges einzelnes Aktivierungswort zu oder beide erkannten dasselbe andere Wort. |
| `acoustic_match` → `ack_within_250ms`, `ack_within_500ms`, `ack_within_1s` oder `ack_over_1s` | Beim persönlichen Aktivierungswort misst SkyUse die Zeit vom Treffer bis zum ersten Antwortblock. Der Wert erscheint nach erfolgreicher Ausgabe. Lautsprecher und Bluetooth können weitere Zeit benötigen. |
| `speech_worker_unavailable` oder `speech_worker_lost` | Der lokale Hilfsprozess konnte nicht starten oder wurde unterbrochen. Bei `rearm_required` warte auf die Bereitschaft und beginne erneut mit dem Aktivierungswort. |
| `wake_match` → `output_ok` → `waiting_command` | Warte auf die Aufforderung zum Sprechen. Sage jetzt den Auftrag. |
| `synthesis_failed` → `output_fallback` | Ein kurzer Ton ersetzt die gesprochene Antwort für diese Sitzung. Prüfe danach die Stimme über **Vorhören**. |
| `standby_failed` oder `output_failed` → `rearm_required` | Keine Folgeaufnahme. Prüfe den Lautsprecher und wiederhole das Aktivierungswort. |
| `transcribing` → `recognized` | Die Erkennung hat Text geliefert. Prüfe **Zuletzt gehört** vor dem Stopp. |
| Beim Sprechen nur `listening` | Wähle in **Stimme und Sprache** das Mikrofon für diese Sitzung und prüfe es mit **Mikrofon testen → Pegel**. Ein Ausschlag bestätigt nur, dass Ton ankommt. |
| `app_not_found` oder `ambiguous_target` | Der Auftrag kam bis zur App-Auswahl. Prüfe den installierten Namen oder wähle eines der passenden Ziele. |
| `full_access_required` oder `input_unavailable` | Prüfe die Freigabe und ob ein anderer Client die Steuerung belegt. Ein gespeicherter Planer erteilt keine Eingaberechte. |
| `missing_result` | Der Prozess endete ohne Abschlussmeldung. Prüfe die letzten Schritte und den Zustand der App, bevor du den Auftrag erneut erteilst. |

Studio speichert standardmäßig die Startzeit, die SkyUse-Version, Betriebsart, Freigabestufen, Zeitabstände und feste Statuscodes für bis zu sechs Live-Sitzungen im lokalen SkyUse-Ordner unter `diagnostics`. Bei langen Sitzungen bleiben der Start und die letzten 144 Einträge erhalten. Die Diagnose enthält weder Aufnahmen noch Transkripte, Bildschirmbilder, Fenstertitel, Dateipfade oder Modellantworten. Es erfolgt kein Upload. Unter **Live-Diagnose** kannst du die Speicherung ausschalten oder die Berichte löschen. Wenn du Hilfe brauchst, genügen meist die letzten betreffenden Schritte ohne Datum und Uhrzeit.

## Windows und Hintergrundbetrieb

Solange Studio läuft, zeigt Windows das SkyUse-Symbol im Infobereich neben der Uhr oder unter **∧**. Mit **In den Hintergrund** blendest du das Hauptfenster aus. Ein Klick auf das Symbol öffnet es wieder. Ein Rechtsklick bietet unter anderem **Mikrofon testen**, **Sitzung stoppen**, **Über SkyUse**, **Nach Updates suchen** und **Beenden**. Das Schließen des Hauptfensters beendet Studio. Das Symbol startet keine Sprachsitzung. Bei laufender Sprachsteuerung bleibt die Stoppleiste sichtbar.

Unter **Über SkyUse** siehst du die installierte Version, den Build und bei verwalteten Installationen die Einstellung für automatische Updates. Die manuelle Suche prüft die offizielle stabile Veröffentlichung auf GitHub. Sie installiert keine Dateien.

## Schnellstart

Für ein kurzes Aktivierungswort mit anschließender Antwort öffnest du **Live → Nur Stimme → Wort lernen**. Wähle am besten einen markanten Namen mit zwei oder drei Silben. Wenn du Name und Auftrag in einem Satz sprechen möchtest, verwende die normale Spracherkennung.

1. Wähle das Mikrofon aus. Gib dein Aktivierungswort und die gewünschte Antwort ein. Mit **Speichern** behältst du beides. Für den eigentlichen Auftrag brauchst du weiterhin eine lokale Spracherkennung.
2. Klicke auf **Wort lernen → Einlernen**. Sage das Wort fünfmal aus dem gewohnten Abstand zum Mikrofon. Lass jeweils etwa eine halbe Sekunde Pause. Wenn die Beispiele zu unterschiedlich sind, fragt SkyUse nach fünf weiteren. Du hast insgesamt 90 Sekunden. Falls das Einlernen scheitert, versuche es in ruhigerer Umgebung erneut.
3. Klicke auf **Wort testen** und sage den Namen einmal. Teste danach getrennt einen ähnlich klingenden Namen, auf den SkyUse nicht reagieren soll. Jeder Test wartet bis zu acht Sekunden und löst keinen Auftrag aus. [Dialog ansehen](media/skyuse-quick-wake.png)
4. Schließe den Dialog. Wähle **Nur Entwurf → Einschalten** und bestätige. Sage den Namen allein, warte das Ende der Antwort oder die Aufforderung auf der Leiste ab und diktiere einen Auftrag. Prüfe den Entwurf. Für den nächsten Auftrag sagst du den Namen erneut.

Der Haken bei **Schnellstart** gilt für dieses Wort in beiden Live-Ansichten. Entferne den Haken bei **In dieser Sitzung verwenden**, um wieder die normale Erkennung zu nutzen. Beim nächsten Start verwendet Studio das zum Namen passende Muster wieder. **Muster löschen** entfernt es auf diesem Gerät. Änderst du das Aktivierungswort, bleibt das bisherige Muster ungenutzt, bis du zum ursprünglichen Namen zurückkehrst oder ein neues Wort einlernst. Das Einlernen und das Speichern der Stimmeinstellungen sind getrennt.

**Früher weitersprechen.** Unter **Stimme und Sprache → Vorhören** kannst du prüfen, wie deine Stimme mit Satzzeichen umgeht. In einem [Test mit der deutschen Stimme Hedda](../paper/v42/keyword-spotting.md#three-names-in-three-voices) dauerte „Ja Sir.“ ohne Komma 825 ms, mit Komma 1.435 ms. Warte vor dem Auftrag auf das Ende der Antwort. SkyUse lädt den Erkenner bereits, während du sprichst. Im [Test mit längeren deutschen Aufträgen](../paper/v42/README.md#after-the-greeting) lag der Text bei geladenem Modell im Median 1,06 Sekunden nach Satzende vor. Prüfe Namen und Zahlen im Entwurf.

Unter Windows kann das Einschalten kurz dauern. Bei aktiver Sprachausgabe hält SkyUse ein geeignetes Ausgabegerät mit Stille bereit. Das kann mehr Strom verbrauchen. Warte vor dem Sprechen auf die Anzeige, dass SkyUse zuhört. Schaltest du die Sprachausgabe aus, genügt das Signal auf dem Bildschirm.

Beim Warten funktionieren **Stopp** auf der Leiste und **Esc** in Studio. Gesprochenes „Stopp“ versteht SkyUse im Schnellstart erst nach der Aktivierung. Eine zuvor freigegebene Ansicht bleibt beim Warten sichtbar. Das Einlernen erteilt keine Berechtigung. Auch eine andere Stimme oder eine abgespielte Aufnahme kann das Wort auslösen.

### Eigene Aktivierungswörter prüfen

Wähle unter **Stimme und Sprache** dein Aktivierungswort oder eine kurze Phrase aus bis zu fünf Wörtern. Verwende für einen ersten Versuch die normale lokale Spracherkennung. Sage zum Beispiel „Blaue Eule“ und warte auf die Antwort, bevor du den Auftrag sprichst. Unter **Nur Stimme → Wort lernen** kannst du ein Klangmuster einlernen und mit **Gegenprobe** einen verwechselbaren Namen testen.

Unter **Nur Stimme → Wort lernen** kannst du **Aktivierungswort zusätzlich lokal prüfen** einschalten. Das geht auch ohne Einlernen. SkyUse merkt sich die Auswahl für dieses Wort. Sie ist anfangs ausgeschaltet. Wähle **Wort testen** für eine Probe oder **Gegenprobe** für einen anderen Ausdruck. Im Test werden keine Aufträge ausgeführt.

Bei der lokalen Prüfung wartet SkyUse rund eine halbe Sekunde auf das Ende der Äußerung. Sehr kurze Geräusche beenden die Probe nicht. Bei fehlendem Text kann ein eindeutiger Treffer eines passenden Schlüsselwortmodells eine neue Sprachrunde öffnen. Ein einzelner schwacher Hinweis reicht nicht aus. Bei kurzen Namen mit bis zu vier Zeichen muss das Wort bestätigt sein oder es müssen zwei starke, voneinander unabhängige akustische Treffer vorliegen. Erkennt SkyUse beispielsweise „Nora“ statt „Nova“, gilt dieser ähnliche Name als Gegenbeleg.

Auch ohne Spezialmodell werden die eingestellte Phrase, ihre Groß- und Kleinschreibung und bei längeren Namen getrennte Silben berücksichtigt. Eine kurze Begrüßung oder eine bestätigte ähnliche Schreibweise kann nur einen neuen Sprachdurchgang anfordern. Warte dafür das Signal ab. Nur ein genau erkanntes Aktivierungswort darf einen Direktbefehl einleiten. Die Berechtigungen der Sitzung gelten weiterhin.

Falls lokal installiert, kann Canary Deutsch, Englisch, Französisch und Spanisch zusätzlich prüfen. Für eine einzelne kleine Schreibabweichung in einem längeren Wort kann der in SkyUse verbundene lokale Entscheidungsdienst herangezogen werden. Er erhält die gewählte Phrase, die ähnliche Schreibweise und die Sprache. Er muss mit einem Wert über 0,80 zustimmen. Der Dienst ist optional. SkyUse startet dafür keinen Server und übergibt den Ton keinem Cloud-Anbieter.

Optionale vortrainierte Modelle werden über `voice-trials/wake-models.json` ausschließlich ihrer eingetragenen Phrase und Erkennungssprache zugeordnet. Ein für ein anderes Wort trainiertes Modell wird übersprungen. Die Modelle werden beim Wechsel des Aktivierungsworts weder heruntergeladen noch umtrainiert.

Mit dem optionalen lokalen [Sherpa-Schlüsselwortmodell](https://k2-fsa.github.io/sherpa/onnx/kws/index.html) kann SkyUse auch neue Phrasen ohne eigene Wortdatei prüfen. Das Paket unter `voice-trials/sherpa` benötigt die Python-Laufzeit `sherpa_onnx`, `tokens.txt` und die zusammengehörigen Dateien `encoder`, `decoder` und `joiner` mit der Endung `-epoch-12-avg-2-chunk-16-left-64.int8.onnx`. Die Tokenfolge muss das ganze Wort abdecken. Die Aussprache hängt von der Sprache des Modells ab. Bei fehlendem Paket oder unbekannten Zeichen bleiben die übrigen Erkennungswege verfügbar.

SkyUse kann ein Windows-Mikrofon mit drei Eingangskanälen verwenden, wenn das Gerät Mono und Stereo ablehnt. **Muster lernen** hält den Eingang während der Lernbeispiele offen. Wenn das erste Beispiel abweicht, sucht SkyUse unter sechs oder sieben Proben nach fünf passenden. Zum Prüfen öffnet es das Mikrofon jeweils neu. Dabei gelten weiterhin die ursprünglichen Grenzwerte.

Über das Symbol neben der Uhr öffnest du **Mikrofon testen**. **Antwort anhören** verwendet nur den Lautsprecher. **Nur testen** zeigt die lokale Erkennung kurz an und führt keine Befehle aus. **Muster lernen** prüft nach dem Einlernen drei neue Beispiele. Bei mindestens zwei Treffern speichert es das neue Klangmuster. Wenn bereits ein Profil vorhanden ist, bleibt es erhalten. Das zusätzliche Profil liegt unter `wake-devices` und kann mit **Muster entfernen** für das gewählte Mikrofon gelöscht werden.

Im Modus **Nur Stimme** erscheint bei aktivem Schnellstart **Sprechen** in der Stoppleiste, solange SkyUse auf das Weckwort wartet. Ein Klick öffnet genau einen Sprachdurchgang. Warte die Antwort ab. Die Berechtigungen bleiben gleich. **Nur Entwurf** öffnet keine Programme. Zum Ausführen von „Öffne Outlook“ muss diese Sitzung die entsprechenden Rechte haben.

### Mikrofontest unter Windows

Bei einer lokalen Prüfung mit zwei synthetischen Stimmen erkannte die Wortprüfung „Nova“, „Computer“, „Luna“, „Hey Mira“, „Aurora“ und „Bonne étoile“ jeweils bei beiden Stimmen. Keine der zwölf Gegenproben mit anderer Zielphrase aktivierte die Erkennung. Die Probe kam ohne ein vortrainiertes Modell für diese Wörter aus. Beim reinen Klangvergleich löste „Nora“ das Muster für „Nova“ aus. Mit zusätzlicher lokaler Prüfung wurde „Nova“ angenommen, „Nora“ und „Nina“ wurden abgelehnt. Bei stark verändertem Sprechtempo ließ sich für „Computer“ kein stabiles Muster bilden und „Hallo Mira“ wurde einmal verfehlt. Diese Einzeltests erlauben keine Aussage über die Trefferquote bei anderen Stimmen, Mikrofonen oder Räumen.

**Freefall vergleichen** zeichnet für drei Sekunden denselben Standardmikrofoneingang parallel über WASAPI und MME im Arbeitsspeicher auf. Diese Schaltfläche erscheint nur bei eindeutig zugeordnetem und kompatiblem Windows-Standardmikrofon. Für jede Spur zeigt der Dialog die Lautstärke, den Text des gesamten Ausschnitts, den ersten erkannten Sprachabschnitt mit der SkyUse- und Freefall-Pausenerkennung und einen Versuch mit Tiefenabsenkung und angepasstem Pegel. Alle Zeilen verwenden dasselbe lokale Parakeet-Modell. Die Eingänge können unterschiedlichen Zeitversatz haben.

**Modelle vergleichen** prüft dieselben drei Sekunden mit den verfügbaren Erkennern für das eingestellte Aktivierungswort. Das Fenster führt keine Aktion aus, schaltet kein Modell für den Regelbetrieb um und löscht die Anzeige nach 45 Sekunden. Die optionalen Testmodelle liegen unter `voice-trials` außerhalb des verteilten Programms. Der Vergleich nutzt die in SkyUse integrierte [Freefall-Bibliothek](../vendor/freefall/SKYUSE.md). Für optionale Modelle wie [sherpa-onnx](https://k2-fsa.github.io/sherpa/onnx/kws/index.html) und [openWakeWord](https://github.com/dscripka/openWakeWord#license) gelten die jeweiligen Modelllizenzen.

SkyUse speichert lokal ein Klangmuster in `wake-pattern.json`. Behandle die Datei vertraulich. Es entsteht keine Tondatei. Beim rein akustischen Schnellstart läuft der Klangvergleich ohne Sprach- oder Bildmodell. Das Mikrofon pausiert während der Antwort und noch einen Moment danach, damit kein Echo zum Auftrag wird. Der erste Auftrag kann länger dauern, während die Spracherkennung lädt. [Messwerte und Fehlaktivierungen](../paper/v42/keyword-spotting.md) · [Terminalbefehle](live.md#quick-wake)

## Aktivierungswort testen

Hier prüfst du die normale Spracherkennung. Für ein eingelerntes Muster nimm **Schnellstart → Wort testen**.

1. Wähle **Mikrofon testen → Aktivierungswort**. Prüfe das angezeigte Wort und das Mikrofon. Klicke auf **Test starten**. Wenn die Anzeige dazu auffordert, sprich nur das Aktivierungswort und warte kurz. Nach fünf Sekunden schließt SkyUse das Mikrofon. Die lokale Erkennung prüft das Wort, ohne einen Auftrag zu starten.
2. Bleibt der Treffer aus, versuche es in ruhiger Umgebung. Bei einem einzelnen Namen aus mindestens fünf Buchstaben kannst du die Anzeige einer abweichenden Schreibweise einschalten. Wiederhole die Probe. Studio kann dann genau einen ähnlichen Namen anzeigen.
3. Wähle **Übernehmen** nur dann, wenn dieser Name ebenfalls als Weckruf gelten darf. Probiere das Wort erneut. Schließe den Test und wähle in den Stimmeinstellungen **Speichern**. Mit **Entfernen** und anschließendem Speichern löschst du die Variante. Ein neues Aktivierungswort hebt sie ebenfalls auf.

Die Variante gilt nur als einzelner Weckruf. Für einen angehängten Befehl brauchst du die ursprüngliche Form. Alle Personen in Hörweite können die aktiven Namen verwenden. [Ansicht](media/skyuse-wake-check.png) · [Messung und Grenzen](voice-issues.md#wake-phrase-test)

## Eigene Wörter

Öffne **Live → Stimme und Sprache → Eigene Wörter**. Gib pro Zeile einen Namen oder Begriff ein und wähle **Speichern**. Bei der nächsten lokalen Diktatsitzung übernimmt SkyUse die Groß- und Kleinschreibung exakter Treffer. Steht `SkyUse` in der Liste, wird aus dem einzelnen Wort `skyuse` wieder `SkyUse`. Die Liste bleibt auf diesem Gerät.

Bei einem Entwurf wählst du auf der Seite **Aufgabe** die Schaltfläche **Wörter prüfen**. Unter **Nur Stimme** erscheint sie nach dem Stoppen neben dem letzten Entwurf. Markiere die gewünschten Vorschläge und wähle **Übernehmen**. Nichts ist vorausgewählt. Die Vorschläge lösen keinen Direktbefehl aus. Auf der Aufgabenseite kannst du die Änderung mit **Strg+Z** rückgängig machen.

Die Liste fasst bis zu 64 Begriffe mit je höchstens 64 Zeichen und insgesamt 1.024 Zeichen. SkyUse schlägt bis zu fünf eindeutige Änderungen an Einzelwörtern vor. Mit **Liste leeren → Speichern** löschst du die Liste. [Grenzen und lokale Speicherung](voice-issues.md#personal-vocabulary)

## Lauschmodus

[Einrichtung im Video · 32 s](media/skyuse-listening.mp4) · [Frühere Ansicht in Studio](media/skyuse-listening.png) · [In Studio üben](studio.de.md#im-hintergrund-zuhören)

Öffne **Live → Nur Stimme** mit **Strg+3**, auf dem Mac mit **Befehlstaste+3** oder direkt mit `skyuse studio --listen`. Das Mikrofon bleibt zunächst aus. Erscheint **Sprache einrichten**, [richte die lokale Erkennung ein](#aktivierungswort-und-antwort-einstellen). Beim Warten auf das Aktivierungswort verarbeitet SkyUse den Ton lokal. Dabei gibt es keine Bildschirmaufnahme und keine Eingaben. Ein KI-Planer ist daran nicht beteiligt.

### Aktivierung einrichten

| Feld | Deine Wahl |
|---|---|
| **Aktivierungswort** | Gib ein bis fünf Wörter ein. „Stopp“ bleibt zum Beenden reserviert. |
| **Gesprochene Antwort** | Gib bis zu 100 Zeichen in einer Zeile ein. Bei leerem Feld gilt die Standardantwort in deiner gewählten Sprache. |
| **Mikrofon** | Behalte **Standardmikrofon** bei oder wähle einen Eingang für diese Sitzung. Nach dem Anschließen hilft **Neu suchen**. |
| **Sprachausgabe** | Wähle **Antwort und Ergebnisse**, **Nur die Antwort** oder **Aus**. Bei **Aus** ist das Antwortfeld deaktiviert. Der Status bleibt sichtbar. |

**Speichern** erscheint, wenn du Aktivierungswort, Antwort oder Sprachausgabe änderst. Damit speicherst du die Einstellungen für beide Live-Ansichten lokal in `SkyUse/live-voice.json`. Zum Ausprobieren wählst du **Einschalten** ohne vorheriges Speichern. Wechselst du mit ungespeicherten Änderungen zu **Mit Bildschirm**, fragt Studio nach, ob du sie speichern möchtest. Lehnst du ab, bleibt **Nur Stimme** geöffnet. Unter **Stimme und Sprache** findest du die gemeinsamen Einstellungen und **Vorhören**.

### Einschalten und beenden

1. Wähle **10 Minuten**, **1 Stunde** oder **Bis zum Stopp**. Lass für den ersten Versuch **Zugriff → Nur Entwurf** ausgewählt. Klicke auf **Einschalten**, prüfe Mikrofon, Dauer und Freigaben und bestätige.
2. Lass Studio geöffnet. Die verschiebbare Leiste zeigt auch über anderen Apps **Nur Entwurf** oder **Vollzugriff**, den aktuellen Zustand und **Stopp**. Dein Auftrag bleibt auf der Leiste unsichtbar. Verschwindet sie, endet der Lauschmodus.
3. Sage dein Aktivierungswort, warte auf die Antwort oder das Signal auf der Leiste und sprich einen Auftrag. Sage zum Beispiel `SkyUse`, warte auf `Ja, ich höre.` und sage dann `Öffne Outlook`. Im Modus **Nur Entwurf** behält Studio den Text, ohne die App zu starten.
4. Klicke auf **Stopp** in der Leiste oder drücke **Esc** in Studio. Unter Windows funktioniert Esc auch in einer anderen App. Beim Diktieren eines Auftrags genügt **„Stopp“**. Auch das Schließen von Studio beendet die Sitzung. Mikrofonwahl und Freigaben gelten nur für diese Sitzung.

**Entwurf prüfen.** Nach dem Stopp siehst du den letzten Entwurf. Wähle **In Live prüfen**, bevor du **Nur Stimme** verlässt. Studio übernimmt den Entwurf in **Mit Bildschirm** und fragt vor dem Ersetzen eines vorhandenen Texts nach. Prüfe Ansicht und Freigaben, bevor du den Auftrag startest. **Verwerfen** löscht den Entwurf. Entwürfe funktionieren unter Windows, macOS und Linux einschließlich Wayland. Für **Mit Bildschirm** brauchst du Windows, macOS oder X11.

**Direktbefehle unter Windows.** Wähle vor dem Einschalten **Zugriff → Vollzugriff** und bestätige die Freigabe. Dann kann jede Person in Hörweite nach dem Aktivierungswort unterstützte Befehle ohne weitere Rückfrage geben. SkyUse darf Apps und Ordner öffnen, Fenster wechseln, das aktive Fenster erfassen und darin Maus und Tastatur bedienen. Lass das Zielfenster beim Sprechen im Vordergrund. Prüfe ein unklares Ergebnis vor einem neuen Versuch.

Die [Grenzen für Ordner und Outlook](#vollzugriff-für-diese-sitzung) gelten auch hier. Weder Sprache noch Bildschirmtext können Vollzugriff einschalten. Für andere Rechte stoppst du die Sitzung und startest sie neu. Braucht dein Auftrag einen KI-Planer, nutze **Mit Bildschirm**.

Fehlt das Sprachsignal, prüfe Eingang und Stummschaltung. Auch bei Stille kann das Mikrofon aktiv sein. SkyUse prüft das gewählte Gerät beim Öffnen. Wird es getrennt oder unter einer anderen Kennung erkannt, wähle es erneut.

### Im Terminal zuhören

Dieses Beispiel öffnet das Mikrofon mit einem installierten Sprachmodell für höchstens zehn Minuten. Im Terminal gilt standardmäßig das Aktivierungswort `SkyUse`. Mit `--wake-word` und `--acknowledgement` kannst du Wort und Antwort für den Aufruf festlegen. **Jeder Entwurf erscheint in der Terminalausgabe** und kann im Verlauf oder in Protokollen stehen bleiben. Die schwebende Stoppleiste gehört zu Studio.

```sh
skyuse listen --mic --seconds 600 --stt canary:180m-flash --lang de --speech-language de --speak ack
```

Mit **Strg+C** brichst du ab. Die Voreinstellung `--seconds 0` läuft bis zum Stopp. Standardmäßig gibt `--speak replies` auch kurze Rückmeldungen. Ein Gerät wählst du mit [Nummer und Schlüssel](#befehle-im-terminal). Nur unter Windows kannst du mit allen drei Optionen `--full-access --activate --apply` Direktbefehle für diesen Aufruf freigeben.

## Vollzugriff für diese Sitzung

Wähle in **Aufgabe** die Schaltfläche **In Live öffnen** oder beginne deinen Text zum Beispiel mit „Du hast Vollzugriff, öffne Outlook“. Auch die Wahl eines Monitors oder des gesamten Desktops führt zur Prüfung unter **Live → Mit Bildschirm**. Der Seitenwechsel löst keine Eingaben aus. Prüfe Ansicht und Zugriffsrechte und wähle **Live starten**. Ein gesprochener Auftrag kann die Rechte einer laufenden Sitzung nicht erweitern.

Wähle ein ganzes Fenster oder unter Windows einen Bildschirm. Aktiviere **Vollzugriff für diese Sitzung**. Bei einem Ausschnitt fragt Studio vorher, ob du das ganze Fenster freigeben möchtest. Schalte **Schritt prüfen** zunächst aus. Vollzugriff umfasst Fensteraktivierung, Maus und Tastatur. **Zuhören** gibst du gesondert frei.

Alternativ kannst du als ersten Textauftrag `Vollzugriff für diese Sitzung. Wechsle zum Fenster Notizen` eingeben. Prüfe die Freigabe vor dem Start. Während Live läuft, erweitern weder Folgeaufträge noch Sprache oder Bildschirmtext die Rechte. Für eine neue Freigabe beendest du die Sitzung und startest sie erneut.

Erteile jeden Auftrag einzeln. Für das Öffnen einer App und den Fensterwechsel brauchst du Vollzugriff. Für einen Klick oder die Texteingabe im ausgewählten Fenster genügt **Maus und Tastatur**.

| Auftrag | Was dabei wichtig ist |
|---|---|
| `Wechsle zum Fenster Notizen` | SkyUse sucht ein eindeutiges sichtbares Fenster und prüft nach dem Wechsel, ob es im Vordergrund ist. |
| `Öffne Outlook` | Unter Windows kann SkyUse das vorhandene Fenster nach vorn holen oder Outlook über einen eindeutigen Eintrag im [lokalen App-Verzeichnis](learning.md) starten. SkyUse prüft anschließend den Fokus, ohne auf die Taskleiste zu klicken. Wurde nur der Start angefordert, prüfe das Fenster selbst. |
| `Öffne den Unterordner Beispiele in Dokumente` | Der lokale Ordner muss schon bestehen und für dein Benutzerkonto zugänglich sein. Du kannst auch einen vollständigen lokalen Pfad angeben. Netzwerkfreigaben und Pfade mit `..` sind ausgeschlossen. Prüfe, welcher Ordner sich öffnet. |
| `Klicke auf „Weiter“` | SkyUse klickt einmal auf die eindeutige Beschriftung im gewählten Bereich. |
| `Gib folgenden Text ein „Öffne Outlook.“` | SkyUse schreibt den Satz einmal in das aktive Feld. Der Text ist kein Auftrag zum Öffnen der App. |

**Öffnen und Wechseln zusätzlich prüfen.** Wähle unter **Verbindung** die **Direktbefehle** und unter **Prüfung** die Option **Lokales Entscheidungsmodell**. In **Mit Bildschirm** erhält das Modell für diese Prüfung den Wortlaut mit `[APP]` anstelle des App- oder Fensternamens. Ist der Auftrag unklar oder die Prüfung nicht verfügbar, stoppt SkyUse den Vorgang. Das Modell kann weder ein anderes Ziel auswählen noch zusätzliche Rechte erteilen. Wähle **Integrierte Regeln**, um ohne diesen Dienst zu arbeiten.

Bei einer Bildschirmansicht trennt SkyUse die Aufnahme von der Eingabe. Für jeden Auftrag sucht es ein eindeutiges Vordergrundfenster innerhalb der freigegebenen Fläche. Wenn bereits ein anderer Client steuert, warte. Prüfe bei einem unklaren Ergebnis zuerst das Fenster, bevor du den Auftrag wiederholst.

### Einen Outlook-Entwurf unter Windows vorbereiten

Mit `Öffne Outlook und schreibe eine neue Mail an test@example.org mit dem Betreff „Planung“ und dem Text „Hallo zusammen!“` forderst du einen echten Entwurf an. Der Direktbefehl unterstützt einen Empfänger, einen Betreff und einfachen Text. Er versendet keine E-Mail. Dein Postfach kann den Entwurf speichern und synchronisieren.

Das klassische Outlook kann den Entwurf speichern und anzeigen. Bei eindeutiger Zuordnung kann SkyUse die Felder im neuen Fenster prüfen. Beim neuen Outlook kann SkyUse das Verfassen anfordern, die eingetragenen Werte über diesen Weg aber nicht zurücklesen. Wenn beide Versionen installiert sind, wähle zuerst das gewünschte Outlook-Fenster. Prüfe Empfänger, Betreff und Text selbst, bevor du weitermachst.

## KI-Anbieter nach Aufgabe wählen

Unter Windows mit installiertem Freefall öffnest du **Verbindung → KI-Anbieter** oder **Live → KI-Anbieter**. Wähle einen Bereich, einen Anbieter und die Modell-ID deines Kontos. **Auswahl speichern** ändert nur den gewählten Bereich. Mit **Lokal · wie bisher** kehrst du dort wieder zu deiner lokalen Einrichtung zurück.

| Bereich | So verwendest du ihn | Was bei einem externen Anbieter ankommt |
|---|---|---|
| Textfragen | Gib im Dialog eine Frage ein und wähle **Fragen**. | Der eingegebene Text. Die Antwort löst keine Aktionen aus. |
| Bildfragen | Starte **Live** mit „Was siehst du?“ oder „Bildfrage: Woran erkenne ich den Fehler?“. Alternativ starte mit Mikrofon, leerem Auftrag und ohne Eingabe- oder Fokusfreigabe. | Pro Bildfrage der Fragetext und ein Bild der gewählten Ansicht. Die Freigabe gilt bis zum Ende dieser reinen Fragesitzung. |
| Fensteraufträge | Wähle unter **Aufgabe** ein Fenster, einen Ausschnitt und eine Aufgabe für die KI. | Der Auftrag und gegebenenfalls mehrere Bilder des gewählten Bereichs. Auch ein Trockenlauf kann Anfragen senden. |

**Codex · ChatGPT** verwendet unter Windows die signierte, über npm installierte Codex-CLI und deren vorhandene Anmeldung. Die Modell-ID `default` übernimmt die Auswahl der CLI. **Zugang prüfen** fragt die Anmeldung ab und prüft die Werkzeugbeschränkungen, ohne einen Modellauftrag zu starten.

Für **Google Gemini**, **OpenAI API**, **Anthropic Claude**, **OpenRouter**, **xAI Grok** und **DeepSeek** kannst du den Schlüssel des jeweiligen Dienstes im verdeckten Feld eingeben und **Schlüssel speichern** wählen. Die Windows-Anmeldeinformationsverwaltung hält ihn für dein Benutzerkonto vor. Alternativ akzeptiert SkyUse die im Dialog angezeigten Umgebungsvariablen. **Zugang prüfen** prüft bei diesen Diensten nur das Vorhandensein eines Schlüssels. Ob das Modell für dein Konto freigeschaltet ist, zeigt erst die Anfrage. Wähle für Bildfragen und Fensteraufträge ein Modell mit Bildeingabe.

Wähle einen möglichst kleinen Ausschnitt ohne vertrauliche Daten. SkyUse zeigt den Empfänger und den Umfang vor der Freigabe an. Das Aktivierungswort und die Sprachaufnahme werden lokal verarbeitet. Bei einem Fehler gibt es keinen automatischen Wechsel zu einem anderen externen Anbieter. Die gespeicherte lokale Verbindung bleibt erhalten.

## Einen lokalen Planer verwenden

Direktbefehle und Fragen nach einer Beschriftung brauchen keinen Planer. Für Aufgaben, die ein Bildmodell erfordern, richte Freefall ein und öffne **Verbindung → Server prüfen**. Wähle ein laufendes lokales Modell und nach beiden erfolgreichen Tests **Planer speichern**. Studio merkt sich Dienst und Modell für **Fenster**, **Freefall** und **Live → Mit Bildschirm**. Freefall erhält diese Auswahl in einem eigenen Prozess.

Wähle **Direktbefehle**, um den gespeicherten Planer zu pausieren. Wähle **Mit Planer**, um ihn wieder zu verwenden. Ist der Dienst nicht erreichbar, prüfe die Verbindung oder wähle **Direktbefehle**. Studio speichert keine Freigaben für Bildschirm, Mikrofon oder Eingaben.

## Befehle im Terminal

`skyuse windows` listet sichtbare Fenster auf. Ersetze die Beispielkennung durch die Kennung deiner App. Hole sie selbst in den Vordergrund oder erlaube den Fokuswechsel mit `--activate`.

```sh
skyuse live --window 123.456 --share-window --whole-window --lang de --text 'Zeige „Speichern“'
```

Der erste Befehl listet Stimmen und Eingänge ohne Aufnahme auf. Der zweite spielt die Antwort vor. Der dritte startet eine Sitzung mit bereits installiertem Sprachmodell und Mikrofon.

```sh
skyuse voice --list
skyuse voice --preview --voice-language de
skyuse live --window 123.456 --whole-window --share-window --lang de --mic --stt canary:180m-flash --speech-language de --speak ack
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
