# Das eigene Entscheidungsmodell verbinden

**SkyUse verwendet pro Sitzung einen Entscheidungsdienst.** Der Modellmanager übernimmt Auswahl, Start, Speicher und Stopp. Ohne laufenden Dienst kannst du Fenster bedienen, klicken, tippen, Bilder verfolgen und Text lokal erkennen. Du brauchst keine zweite Verbindung, wenn ein Dienst Bild und Text unterstützt.

Für ein **Aktivierungswort** brauchst du keinen Entscheidungsdienst. Beim [Schnellstart](live.de.md#schnellstart) vergleicht SkyUse den Klang mit zehn eigenen Beispielen. Das Ergebnis ist Ja oder Nein. Erst nach einem Treffer und der gewünschten Antwort verarbeitet die lokale Spracherkennung deinen Auftrag. Trainiere das Wort mit deiner eigenen Stimme und dem Mikrofon, das du später verwendest. [Vergleich mit vortrainierten Worterkennern](../paper/v42/spoken-keywords.md)

Unter Windows gelten die Befehle im entpackten Ordner. Ersetze `setup.cmd` auf macOS und Linux durch `sh setup.sh`. Nach einer npm-Installation lautet der Befehl auf allen Plattformen `skyuse`.

Unter **Studio → Verbindung → Prüfung** wählst du **Integrierte Regeln** oder **Lokales Entscheidungsmodell**. Ist die zweite Option grau, prüfe zuerst, ob Freefall eingerichtet ist. Wähle im Modellmanager einen Dienst aus und klicke in Studio auf **Status prüfen**. Ein laufender Server allein stellt noch keine Verbindung her.

**Status prüfen** und `skyuse companion status --decision` lesen den Verbindungsstatus, ohne Modelle zu starten. `ready` ist eine aktuelle Meldung des Modellmanagers. `configured` bezeichnet einen manuell eingerichteten, noch ungeprüften Dienst. `missing` bedeutet, dass SkyUse keine Verbindung vorliegt. Bei einem Ausfall wechselt SkyUse den Anbieter nur auf deine Anweisung.

| Verbindung | Einrichtung | Geeignet für |
|---|---|---|
| Eclipse vLLM oder kompatibler lokaler Modellmanager | Automatisch, sobald eine gültige Verbindung vorliegt | Je nach gemeldeter Fähigkeit Text, Bilder oder Bewegungsmerkmale |
| Lokaler SystemOne-Dienst, z. B. Clef-Flash | `model --protocol systemone` | Bild und Text über `/v1/systemone`, lokal auch strukturierte Bewegung |
| Eigener lokaler Auswahldienst | `model --protocol decide` | Textauswahl und Bewegungsmerkmale über `/v1/decide` |
| Vision-Sprachmodell, etwa über vLLM oder Ollama | `model --protocol openai` | Chat-API mit `image_url` und überprüfbaren JSON-Antworten |
| Externer Bilddienst | Manuelle Verbindung, HTTPS und ausdrückliche Bildfreigabe | Einzelne freigegebene Ausschnitte, maximal eine laufende Modellanfrage |

## Automatische Verbindung

1. Wähle im Modellmanager einen Entscheidungsdienst aus. Die verwendete Version muss die unten beschriebene Übergabedatei bereitstellen.
2. Prüfe `skyuse_status` ohne Sitzungskennung. `models.decision` enthält `source`, `state`, `model`, `protocol`, `capabilities` und `ready`. `model_management` steht auf `external`. Bei automatischer Auswahl gibt der Status die aktuelle Bereitschaftsmeldung des Managers wieder.
3. Starte die SkyUse-Sitzung mit dem Ziel. Ein späterer Modellwechsel erfordert eine neue Sitzung. Eine Verlängerung derselben Verbindung ist während der Sitzung möglich.

Eine selbst eingerichtete `model.json` hat Vorrang. Mit `setup.cmd model --automatic` entfernst du diese manuelle Verbindung und kehrst zur Erkennung zurück. `--reset` ist gleichbedeutend. Bleibt die Datei im Einsatz, fällt SkyUse bei Ausfällen auch nicht auf einen anderen Server zurück. Eine ältere `motion.json` wird seit Version 3.3 ignoriert und bleibt unangetastet.

| Fähigkeit des Dienstes | Verwendung |
|---|---|
| `choice` und `text` | Mit `skyuse_observe` die vorgeschlagene Aktion in `assess` und eine kurze eigene Beobachtung in `facts` übergeben. Nur lokal. Die Bewertung ist ein Hinweis. |
| `image` | `model_watch`, `assess` mit Bild, lokale Sammelfragen und `model_input="image"` |
| `motion_facts` | `skyuse_control` mit lokal erkannter Bewegung, erlaubten Tasten, Zielregion und Stopptexten |

Ohne `image` wertet SkyUse keine Pixel mit diesem Dienst aus. Bei `skyuse_control` hat der Bildweg standardmäßig Vorrang. Ein reiner Textdienst kann bei geeigneter Konfiguration die Bewegungsmerkmale nutzen. Ist eine ausdrücklich verlangte Fähigkeit nicht verfügbar, stoppt der betreffende Aufruf. Ein Modell kann keine Freigabe erteilen.

### Übergabe für eigene Modellmanager

Der Anbieter ersetzt eine höchstens 8 KiB große UTF-8-Datei atomar. Der Benutzer des Clients benötigt Lesezugriff. Unter Windows lautet der Standardpfad `%LOCALAPPDATA%\io.github.adrianweidig.eclipse-vllm\decision.json`. Setze für einen anderen Speicherort oder ein anderes Betriebssystem `SKYUSE_DECISION_FILE` auf einen absoluten lokalen Dateipfad. Verwende für die Datei und ihren Ordner nur vertrauenswürdige lokale Speicherorte. SkyUse schreibt diese Datei nie.

Beispiel für einen Anbieter. Erzeuge `expires_at` für jede Bereitschaftsmeldung neu, üblicherweise mit der aktuellen Unix-Zeit plus 45 Sekunden. Die gezeigte Zahl dient nur als Formatbeispiel.

```json
{
  "schema": 1,
  "state": "ready",
  "url": "http://127.0.0.1:8101",
  "model": "Cloudflare/clef-flash",
  "protocol": "systemone",
  "capabilities": ["choice", "text", "image", "motion_facts"],
  "auth_ref": "none",
  "expires_at": 1800000000
}
```

- Erlaubt sind genau die gezeigten Felder, eine ganzzahlige Ablaufzeit höchstens 60 Sekunden in der Zukunft und `http://127.0.0.1:<Port>` ohne Pfad. Der Anbieter erneuert die Meldung während des Betriebs. Für den ausgeschalteten Zustand genügt `{"schema":1,"state":"off"}`.
- Die automatischen Protokolle sind `systemone` und `decide`. Beide brauchen `choice` und `text`. Bei `decide` ist `image` unzulässig. Nur tatsächlich verfügbare Fähigkeiten melden. Die Datei enthält ausschließlich den Verweis auf eine Anmeldung.
- `auth_ref="none"` ist für einen lokalen Dienst ohne Anmeldung vorgesehen. Für `env:ECLIPSE_DECISION_API_KEY` muss der Benutzer zusätzlich `SKYUSE_TRUSTED_DECISION` im Client als `http://127.0.0.1:PORT|MODELL-ID|PROTOKOLL` exakt festlegen. Diese Bindung gehört außerhalb der Übergabedatei in die vertrauenswürdige Umgebung des Clients.
- `asus-engine` ist ausschließlich unter Windows für `http://127.0.0.1:8002`, `nemotron-decision` und `decide` reserviert. Die Antwort muss zusätzlich den Checkpoint `nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4` bestätigen. Eigene Anbieter wählen `none` oder die gebundene Umgebungsvariable.
- Bei `missing`, `off`, `expired`, `invalid` oder `untrusted` steht keine automatische Verbindung bereit. SkyUse prüft die Bindung vor der Anfrage und vor Annahme der Antwort. Bei einem Wechsel wird die alte Antwort verworfen. Ein bereits übertragener Ausschnitt lässt sich dadurch nicht zurückholen.

Die Tests in [test_service_connection.py](../test/test_service_connection.py) verwenden nur temporäre Beispieldateien und synthetische Antworten.

## Bereits laufender Server

Öffne `setup.cmd model`. Option 1 verwendet die automatische Erkennung. Wähle für eine eigene Verbindung Option 2 für SystemOne, 3 für lokale Textentscheidungen oder 4 für eine OpenAI-kompatible Bild-API. Gib dann die Basisadresse und die genaue Modellkennung ein. Bei `systemone` und `openai` darf eine manuell konfigurierte Adresse mit `/v1` enden. Bei einem lokalen Server zeigt dieser Befehl die Modellnamen an, sofern keine Anmeldung erforderlich ist.

```powershell
(Invoke-RestMethod 'http://127.0.0.1:8101/v1/models').data.id
```

`setup.cmd check` prüft die gewählte Verbindung mit zwei künstlichen Beispielen. Ein Bilddienst erhält zwei Kreisbilder. Ein Textdienst erhält zwei synthetische Beobachtungen. Der Prüfbefehl liest keine Desktopinhalte und sendet keine Tastatureingaben. Eine geänderte Verbindung gilt ab der nächsten SkyUse-Sitzung.

## Clef-Flash lokal bereitstellen

Richte vLLM auf dem Rechner ein, der das Modell ausführen soll. Wähle das passende Verfahren für GPU, Treiber und Plattform in der [vLLM-Installationsanleitung](https://docs.vllm.ai/en/stable/getting_started/installation/gpu/). Die [Anleitung für strukturierte Entscheidungen](https://docs.vllm.ai/en/latest/models/structured_decisions_models/) beschreibt die verfügbaren Modelltypen und Fragen. Der folgende Aufruf ist für eine bereits eingerichtete vLLM-Umgebung mit SystemOne-Unterstützung gedacht. Beim ersten Start kann der Server die Gewichte herunterladen.

```sh
vllm serve Cloudflare/clef-flash --host 127.0.0.1 --port 8101 --max-model-len 16384 --max-num-seqs 16
```

In Windows im entpackten SkyUse-Ordner ausführen, wenn der Dienst unter dieser lokalen Adresse erreichbar ist.

```powershell
.\setup.cmd model --protocol systemone --url http://127.0.0.1:8101 --name Cloudflare/clef-flash
.\setup.cmd check
```

Mit `--max-num-seqs 16` lässt der Server bis zu 16 Sequenzen pro Berechnungsschritt zu. Speicher und Rechenzeit hängen auch von Bildgröße und Modell ab. Die [Anleitung zur Parallelität](performance.md) enthält Messwerte für 1, 2, 4, 8 und 16 gleichzeitige Anfragen sowie Beispiele für ein gemeinsames Bild mit bis zu 16 Fragen.

Bei WSL muss der lokale Port aus Windows erreichbar sein. Für einen anderen Rechner ist eine abgesicherte HTTPS-Verbindung mit expliziter Freigabe vorgesehen. SkyUse ändert weder Firewall noch Portfreigaben. SkyUse steuert keine Docker-Container.

## Parallelität pro Modell speichern

Für lokale Dienste kannst du die Einstellungen zusammen mit der Modellverbindung speichern. Dieser Aufruf legt eine Obergrenze von 16 gleichzeitigen Anfragen, 50 ms Startabstand und ein Latenzziel von 780 ms fest. Die Lastregelung startet mit einer Anfrage.

```powershell
.\setup.cmd model --protocol systemone --url http://127.0.0.1:8101 --name Cloudflare/clef-flash --parallel 16 --stagger-ms 50 --latency-target-ms 780
.\setup.cmd check --parallel 8
```

`check --parallel 8` prüft zuerst die zwei Einzelbilder, dann acht verschiedene zusätzliche Testbilder gleichzeitig. Mit `--parallel 16` sind es 16 zusätzliche Bilder. Angezeigt werden die richtigen Antworten, der Median, die Dauer bis zur letzten Antwort und die Anzahl unter einer Sekunde. Die Zusatzprüfung verweigert externe Ziele vor dem ersten Netzwerkzugriff. Verwende für die normale Verbindungsprüfung mit einem freigegebenen externen Dienst `setup.cmd check` ohne weitere Argumente.

`skyuse_status` ohne Sitzung zeigt die gespeicherte Einstellung unter `live_defaults`. Sie gilt für die laufende Beobachtung und die Tastensteuerung. Gibt ein Aufruf selbst einen der drei Werte an, nutzt er diese Vorgabe und für nicht angegebene Felder die neutralen Werte 1, 0 und kein Latenzziel. Das vermeidet ungewollte Kombinationen aus Profil und Auftrag. Die harte Grenze `max_age_ms` der Steuerung hat Vorrang. Die Messdaten zur Auswahl des Profils findest du unter [Parallelität](performance.md).

## Eigenes Vision-Modell am lokalen Chat-Endpunkt

Wähle ein bildfähiges Modell, das eine JSON-Antwort mit allen Auswahlwerten liefern kann. Die [vLLM-Dokumentation zu multimodalen Eingaben](https://docs.vllm.ai/en/stable/features/multimodal_inputs/) und die [Ollama-Dokumentation zur kompatiblen API](https://docs.ollama.com/api/openai-compatibility) erklären die Bildübergabe. Verwende den tatsächlich laufenden Port und die vom Server gelieferte ID.

```powershell
$server = 'http://127.0.0.1:11434'
(Invoke-RestMethod "$server/v1/models").data.id
$modell = Read-Host 'Modell-ID mit Bildverständnis'
.\setup.cmd model --protocol openai --url "$server/v1" --name "$modell"
.\setup.cmd check
```

Bei `openai` sendet SkyUse zur Bildbewertung den Zustand und ein Bild in einer Chat-Anfrage mit `response_format={"type":"json_object"}`. Der Dienst muss unter `/v1/models` die verwendete ID anbieten und sie bei der Antwort als `model` zurückgeben. Server, die ausschließlich andere API-Pfade anbieten oder den Modellnamen ohne Vorankündigung ändern, benötigen einen kompatiblen Adapter. Die Antwort muss pro Frage alle vorgegebenen Optionen enthalten. Dieses Beispiel zeigt die Struktur für eine Frage mit zwei Möglichkeiten.

```json
{
  "answers": {
    "side": {
      "choice": "LEFT",
      "confidence": 0.96,
      "probabilities": {"LEFT": 0.96, "RIGHT": 0.04}
    }
  }
}
```

Die optionale Vorbereitung von Achsenbewegungen mit `anticipate` benötigt zusätzlich eine rein textbasierte Mehrfachfrage an ein lokales Modell. `assessments` und `anticipate` sind bei externen Endpunkten deaktiviert.

Die Werte eines Chat-Modells sind Selbsteinschätzungen. Ein bestandener Anschlusstest belegt weder eine kalibrierte Sicherheit noch ausreichende Geschwindigkeit für interaktive Steuerung.

**Kurze lokale Bildhinweise.** Wenn dein lokales Modell einzelne Buchstaben und die zugehörigen Token-Wahrscheinlichkeiten liefern kann, probiere diese Option mit deiner Modell-ID und deinem Port aus. Die Einstellung ersetzt die manuelle Verbindung.

```powershell
.\setup.cmd model --protocol openai --url http://127.0.0.1:8088/v1 --name mein-vision-modell --compact-vision
.\setup.cmd check --parallel 2
```

Nur für die lokale Chat-API an `127.0.0.1` oder `[::1]` mit festem Port. Der Server muss `logprobs` und `top_logprobs=20` unterstützen. Verwende bei vLLM die [rohen Log-Wahrscheinlichkeiten](https://docs.vllm.ai/en/latest/configuration/engine_args/#--logprobs-mode). Für den Bildtest und eine einzelne Bewertung per `assess` fragt SkyUse nach einem Buchstaben. Bei `X`, fehlenden Optionen, abgebrochener Ausgabe oder zu geringer Wahrscheinlichkeit verwirft SkyUse die Antwort ohne erneute Anfrage. Unter `skyuse_status` zeigt `models.decision.compact_vision` die aktive Option.

Ein Hinweis mit `advisory_only` gibt keine Eingabe frei und bestätigt keinen Erfolg. Die Token-Werte messen keine verlässliche Trefferquote. Für Aktionsprüfungen, Zielauswahl und Mehrfachfragen muss das Modell weiterhin vollständiges JSON liefern. Zum Ausschalten wiederhole den Modellbefehl ohne `--compact-vision`. Teste die Antwortzeit unter deiner üblichen Last. Mehr parallele Anfragen können die Wartezeit pro Bild erhöhen.

## Externer Dienst mit API-Schlüssel

Ohne ausdrückliche Freigabe bleiben Bilder lokal. Ein externer Dienst kann den Bildausschnitt, das Ziel, die Erfolgsvorgabe, Aktionsarten und Auswahltexte erhalten. Vermeide Dokumente, Passwörter und private Fenster. Laufende Anfragen können Kosten verursachen. Die Freigabe gilt für den konfigurierten Dienst über einzelne Sitzungen hinaus.

1. Hinterlege den Schlüssel in einer für den jeweiligen Client sichtbaren Umgebungsvariable, beispielsweise `SKYUSE_API_KEY`. Verwende die Windows-Einstellungen für Umgebungsvariablen oder die Geheimnisverwaltung des Clients. Übergib ausschließlich den Variablennamen an SkyUse. Starte den Client nach einer Änderung der Umgebung neu.
2. Ersetze die Beispieldaten. Die reservierte Testdomain ist kein Dienst. Eine eigene Modell-ID kann vom Namen im Kundenportal abweichen.

```powershell
.\setup.cmd model --protocol openai --url https://api.example.invalid/v1 --name mein-vision-modell --token-env SKYUSE_API_KEY --allow-remote-images
.\setup.cmd check
```

3. Nutze einen ausdrücklichen Ausschnitt im aktiven Zielfenster. Für `skyuse_observe` mit `assess`, `skyuse_control` und `via=decision` heißt er `region`. Die fortlaufende Beobachtung verwendet `model_region`. Die automatische Zielsuche wechselt nicht selbständig in die Cloud. Der Planer und die getrennte visuelle Lokalisierung verbleiben bei ihren lokalen Profilen.
4. Zum Rücksetzen die laufende Sitzung mit `skyuse_stop` schließen und `.\setup.cmd model --reset` aufrufen. Das entfernt die ausgewählte eigene Verbindung. Den bei Bedarf nicht mehr benötigten Schlüssel verwaltest du getrennt.

Die Datei `%LOCALAPPDATA%\SkyUse\model.json` gehört zum Benutzerkonto. `SKYUSE_MODEL_CONFIG` kann einen eigenen Dateipfad pro Client vorgeben. Bei falscher Konfiguration bricht SkyUse ab. Die Datei enthält die Modellverbindung, Einstellungen zur Parallelität und den Namen der Schlüsselvariable. Sie wird beim Update nicht ersetzt. Proxy-Umgebungsvariablen und HTTP-Weiterleitungen werden beim Modellzugriff ignoriert.

## Fehlersuche

| Beobachtung | Prüfschritt |
|---|---|
| Server nicht erreichbar | Ist `/v1/models` aus Windows erreichbar und die Schlüsselvariable im Client vorhanden? |
| Andere Modell-ID | Die ID aus der Antwort verwenden. Auf Aliasse oder Versionssuffixe achten. |
| HTTP 400 oder 404 | Modelltyp, Protokoll und Unterstützung für Bilder und JSON prüfen. Nur die Basisadresse eingeben. |
| Gute Bilderkennung, keine Eingabe | Prüfe `apply`, Vordergrund, Bildalter und Modellvertrauen. Bei Stopp, unklarem Fenster oder manueller Übernahme nicht wiederholen. |
| Ständige Warteentscheidung | Auswahltexte verkürzen und den Bildausschnitt auf das Ziel begrenzen. Antwortdauer mit `max_age_ms` vergleichen. |

## Ein Modell für Bilder und Bewegungsdaten

Ein lokaler [Clef-Flash](https://huggingface.co/Cloudflare/clef-flash) kann beide Arten von Anfragen bearbeiten. Bei automatischer Erkennung überspringst du die erste Zeile. Für einen eigenen laufenden Dienst reicht eine Verbindung.

```powershell
.\setup.cmd model --protocol systemone --url http://127.0.0.1:8101 --name Cloudflare/clef-flash --parallel 8 --stagger-ms 50 --latency-target-ms 780
.\setup.cmd check
.\setup.cmd check --motion
```

Beide Wege nutzen `/v1/systemone`. Bei `model_input="image"` enthält die Anfrage ein Bild. Bei `model_input="motion_facts"` bleibt `images` leer. SkyUse sendet den lokal beobachteten Zustand, die Aufgabe und erlaubte Antworten. Die visuelle Zielerkennung und die Stoppprüfung laufen lokal weiter.

Für dynamische Aufgaben lassen sich die Einstellungen beim einzelnen Aufruf von `skyuse_control` anpassen. Für die erprobte Bewegungsauswahl sind `parallel=8`, `stagger_ms=170` und `latency_target_ms=350` mögliche Ausgangswerte. Acht gleichzeitig gestartete Anfragen lieferten auf dem Testgerät oft schon veraltete Antworten. Die [Empfehlungen und Messungen](handbook.de.md#welches-modell-passt-zu-welcher-aufgabe) unterscheiden Entscheidungen zu einem Bild von getrennten Anfragen zu verschiedenen Zeitpunkten.

Bei zwei entgegengesetzten Einzeltasten kann SkyUse die lokale Beobachtung mit einer eindeutigen Richtung verbinden. Beide Optionen, die tatsächliche Tastenbelegung und die Zustände für Warten und Stopp bleiben getrennt. Für den Textweg ist die zusätzliche Erkennung eines sichtbaren Statusbereichs wichtig. Der reine Text verrät dem Modell keine neuen Einblendungen.

## Bewegungsmerkmale an ein lokales Textmodell geben

Ein lokaler Dienst mit `/v1/decide` eignet sich für strukturierte Textfragen, beispielsweise mit [NVIDIA Nemotron Decision](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4). Die Bildverfolgung bleibt auf dem Rechner. Der Dienst erhält einen kurzen Zieltext, eine Beobachtung in Worten und eine geschlossene Liste von Optionen inklusive Warten und Stoppen. Die zusätzliche lokale Texterkennung benötigt ein sichtbares Ergebnis und Abbruchtexte. [Ablauf und Grenzen](control.md#entscheidungen-aus-bewegungsmerkmalen)

So verbindest du einen eigenen Server ohne Modellmanager. Setze Modellkennung und optionalen Checkpoint gemäß der Antwort deines Dienstes. Bei manueller Konfiguration erscheint vor dem Funktionstest `state="configured"` mit `ready=false`. Dieser Weg setzt keine Modellliste unter `/v1/models` voraus.

```sh
sh setup.sh model --protocol decide --url http://127.0.0.1:8002 --name mein-modell --checkpoint meine-version
sh setup.sh check --motion
```

Das Protokoll erwartet `POST /v1/decide` auf einer **numerischen Loopback-Adresse** mit explizitem Port. Dafür ist ein passender Dienst oder Adapter erforderlich. Der Pfad ist keine allgemeine vLLM-Chat-Schnittstelle. Die Adresse kommt aus der geprüften lokalen Konfiguration. Weder der Agent noch die beobachtete Anwendung können über MCP eine URL, einen Schlüssel oder eine ausführbare Funktion einreichen. Bei Bedarf verweist `--token-env` auf eine Umgebungsvariable mit einem Bearer-Token. Die optionale Angabe `--checkpoint` muss mit der Antwort übereinstimmen.

Beispiel für einen gekürzten Testaufruf und die zugehörige Antwort

```json
{
  "context": "Align the marker. Both shapes are visible. Target on the right.",
  "question": "Which option is permitted by the visible evidence?",
  "options": ["Move right", "Wait", "Stop"],
  "type": "choice"
}
```

```json
{
  "model": "mein-modell",
  "checkpoint": "meine-version",
  "type": "choice",
  "choice_index": 0,
  "choice": "Move right",
  "probabilities": [0.98, 0.01, 0.01]
}
```

Die Wahrscheinlichkeiten müssen in derselben Reihenfolge wie die Optionen zurückkommen und zusammen eins ergeben. Rang, Text, Index, Modellkennung, optionaler Checkpoint, Mindestvertrauen und Abstand zur nächsten Option werden geprüft. Die lokale Steuerung darf nur Tasten aus einer erlaubten Gruppe freigeben. Die Texte und das Ziel dürfen keine Geheimnisse enthalten.

`check --motion` überprüft zwei künstliche Beobachtungen einschließlich der lokalen Freigaberegel. Ein OpenAI-kompatibler Chatdienst oder eine externe Bild-API unterstützt diesen Modus in SkyUse derzeit nicht. Ohne passende Verbindung bleibt die Funktion aus.
