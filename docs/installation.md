# SkyUse unter Windows einrichten

Für macOS und Linux gibt es eine [separate Plattformanleitung](platforms.md).

## Auswahl im Windows-Setup 4.7.3

1. Lade [SkyUse-Setup-4.7.3.exe](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Setup-4.7.3.exe) herunter, [prüfe die Datei](distribution.md#check-before-opening) und öffne sie. Du brauchst vorab kein Python. Falls eine passende lokale Laufzeit fehlt, zeigt das Setup Quelle und Größe an. Erst **Python herunterladen** lädt die Laufzeit von python.org und richtet sie im Benutzerordner von SkyUse ein.
2. Wähle **Agent-Plugin**, **SkyUse Studio** oder **SkyUse Voice** in der gewünschten Kombination. Unter **Erweitert** findest du die Optionen für Startmenü und Freefall.
3. Klicke auf **Weiter**. Prüfe die Quellen, Pakete und gegebenenfalls das Sprachmodell. Mit **Zurück** änderst du die Auswahl. Erst **Downloads erlauben und installieren** startet die Paketinstallation.

Die EXE enthält den SkyUse-Programmcode einschließlich der integrierten Freefall-Module. Python, externe Python-Pakete, die Microsoft-Laufzeit und Sprachmodelle werden separat bezogen. Das Setup verwendet eine funktionierende Python-Version 3.12 oder 3.13 mit Tcl/Tk, venv und ensurepip in der passenden Architektur. Andernfalls prüft es das [offizielle Windows-Archiv](https://www.python.org/ftp/python/index-windows.json) anhand der hinterlegten SHA-256-Prüfsumme und legt es unter `%LOCALAPPDATA%\SkyUse\runtimes` ab. Der Windows-Suchpfad bleibt unverändert. Eine abgebrochene Komponentenauswahl lässt eine zuvor bestätigte Laufzeit für den nächsten Start verfügbar.

Python-Pakete kommen von PyPI. Voice setzt 64 Bit voraus und benötigt zusätzlich [ONNX Runtime](https://onnxruntime.ai/docs/install/). Fehlt die passende [Microsoft Visual C++ Laufzeit](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/), führt das Setup nach der Freigabe den signierten Microsoft-Installer aus. Windows kann eine Administratorbestätigung verlangen. Für die Spracherkennung verwendet SkyUse die gespeicherte Wahl oder bei einer Neueinrichtung Parakeet V3 von Hugging Face mit rund 671 MB. Ein vorhandenes passendes Modell wird wiederverwendet.

Die alternative Datei `SkyUse-4.7.3.pyz` und der Quellstarter `setup.cmd` setzen weiterhin einen vorhandenen Python-Interpreter voraus. Auf einem neuen Windows-PC verwende die EXE.

| Komponente | Ergebnis |
| --- | --- |
| Agent-Plugin | Die erkannten Befehle für Codex, Claude Code, Hermes und Cline CLI erscheinen zur Auswahl. Wähle nur die gewünschten Agenten. Ohne erkannten Client entsteht eine `mcp.json` für den manuellen Import. Die reine Plugin-Installation enthält weder grafische Oberfläche noch Sprachlaufzeit. |
| SkyUse Studio | Aufgaben, Fenster und Einstellungen. Die lokale Spracherkennung und die Registrierung bei Agenten sind separat wählbar. |
| SkyUse Voice | Sprachlaufzeit mit Freefall und Start direkt in **Nur Stimme**. Voice verwendet dieselben Bedienelemente wie Studio. Bei alleiniger Auswahl sind Live und Verbindung verfügbar. Der separate Studio-Starter entfällt. |

Ein Update behält installierte Komponenten. Es entfernt keine gewählten Agenten oder vorhandenen Einstellungen. Bei verwalteten ARM64-Installationen erscheinen die bereits eingerichteten Komponenten gesperrt. Der vorhandene Aktualisierungsweg verwendet PowerShell 7, Codex und Hermes. Während einer laufenden Steuerungs- oder Sprachsitzung wartet das Setup auf einen späteren Versuch.

### Agent verbinden

Öffne nach der Installation eine neue Agentensitzung. Lass den Agenten `skyuse_status` ohne Argumente aufrufen. Erst ein erfolgreicher Werkzeugaufruf bestätigt die Einbindung in dieser Sitzung. Das Setup entfernt keine anderen Werkzeuge des Agenten und überschreibt keine fremden Registrierungen. Für andere Clients siehe [MCP-Profile](mcp-clients.md).

### Eigenes lokales Entscheidungsmodell

Öffne **Verbindung → Entscheidungsmodell hinzufügen**. Die Auswahl verwendet die laufenden lokalen Dienste und die Modelle der vorhandenen Erkennung für Ollama, LM Studio und kompatible Server. Wähle ein Modell und klicke auf **Prüfen und hinzufügen**. SkyUse stellt zwei künstliche Farbfragen ohne Bild oder Ton. Nur wenn beide Antworten stimmen, übernimmt SkyUse die Verbindung. Diese Prüfung bewertet die Textauswahl. Sie sagt nichts über die Bilderkennung aus.

Unter **Eigener Server** kannst du lokale Adresse und Modell-ID angeben. Unterstützt sind die Protokolle `openai`, `systemone` und `decide`. Wenn dein Dienst einen Schlüssel braucht, gib nur den Namen der Umgebungsvariable ein. Ein vom Modellmanager bereitgestellter Dienst behält seine zeitliche Freigabe. **Automatisch erkennen** entfernt auf Wunsch eine eigene lokale Bindung. Ein aktiver Planer bleibt erhalten. Wähle **Direktbefehle** und **Lokales Entscheidungsmodell**, um die Prüfung für direkte Aufträge zu verwenden.

### Stimme einrichten

Öffne **SkyUse Voice** oder **Live → Nur Stimme**. Das Setup hat die lokale Spracherkennung bereits eingerichtet. Über **Sprache einrichten** kannst du bei Bedarf ein anderes Modell auswählen und seinen Download bestätigen. Das Mikrofon bleibt bis zum Einschalten aus. Bei einem bereits gelernten Wort öffnet ein Klick auf den Pfeil am Wort die Einstellungen für Aktivierungswort und Antwort. Wähle für den ersten Test **Nur Entwurf**. Vollzugriff gilt nur für die bestätigte Sitzung.

Wenn du eine andere Stimme möchtest, öffne **Stimme und Sprache → KI-Stimmen …**. Das [optionale Paket](voices.de.md) bietet zehn Stimmen in 31 Ausgabesprachen. Du kannst erst **Vorhören** und dann **Speichern**. Deine Befehlssprache bleibt erhalten.

[Einrichtung im Video · 32 s](media/skyuse-listening.mp4) · [Noah und Mira im Studio · 27 s](media/skyuse-voices-de.mp4) · [Mikrofon und Stimme testen](live.de.md#aktivierungswort-und-antwort-einstellen)

## Bestehende Installation aktualisieren

Wer bereits die verwaltete ASUS-Installation mit dem lokalen Codex-Katalog verwendet, aktualisiert sie im entpackten Ordner über PowerShell 7 mit `.\Install.ps1 -WithFreefall -LocalSpeech -Shortcut -Commands`. Die optionalen Befehle `skyuse` und `freefall` nutzen dabei das vorhandene Hermes-Befehlsverzeichnis. Bereits vorhandene Fremdbefehle bleiben erhalten. Für einen anderen Rechner gilt die portable Installation im folgenden Abschnitt.

## Voraussetzungen

- Windows 11 mit einer interaktiven Benutzersitzung und Python ab 3.11. Empfehlenswert ist [Python 3.13 für Windows](https://www.python.org/downloads/windows/) mit dem Python Launcher. Das Paket liefert ARM64, x64 und x86. Die Architektur des laufenden Python-Prozesses bestimmt die verwendeten DLLs.
- Für eine Verbindung mit Codex, Claude Code oder Hermes muss das jeweilige Kommandozeilenprogramm eingerichtet sein. Weitere MCP-Clients können den erzeugten JSON-Block übernehmen.
- Bei der ersten Einrichtung werden die Pakete aus `requirements-core.txt` per pip in eine eigene Python-Umgebung installiert. Die Bildaufnahme und die schnelle Bildanalyse sind vorkompiliert. Für SkyUse brauchst du weder ein bestimmtes GPU-Modell noch Docker. Dein Modellserver kann eigene Anforderungen haben.

## Aktualisierung aus dem ZIP-Archiv

Lade das [ZIP-Archiv für 4.7.3](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.zip) von GitHub und entpacke es vollständig. Führe das Setup mit den bisher verwendeten Clients aus. Das Setup prüft verwaltete Dateien vor dem Austausch. Bei einer eigenen Änderung meldet es den Konflikt. Die verwaltete ASUS-Installation und die portable Version nutzen jeweils eine eigene Installationskennung. Wechsle den Installationsweg nur nach einer bewussten Migration. Behalte den bisherigen Weg bei, um doppelte Servereinträge zu vermeiden.

Öffne nach der Installation eine neue Clientsitzung. `skyuse_status` meldet die Version. Unter Windows sollten die Werkzeugbeschreibungen jetzt `task_permissions` bei `skyuse_start` sowie `route_by_label` und `task_click` bei `skyuse_run` enthalten. [Beispiele](getting-started.md#delegate-a-task) Für den lokalen Freigabedialog ist Python mit Tk nötig. Bei fehlendem Tk bleiben normale Sitzungen verfügbar.

## Doppelklick oder Kommandozeile

Entpacke das ZIP vollständig. Öffne `setup.cmd` und gib die gewünschten Clients ein. Alternativ genügt in diesem Ordner eine der folgenden Zeilen.

```powershell
.\setup.cmd install --client codex
.\setup.cmd install --client claude
.\setup.cmd install --client hermes
.\setup.cmd install --client codex --client claude --client hermes
```

Eine Installation ohne `--client` richtet nur die lokale Laufzeit ein. Später ergänzt `.\setup.cmd connect --client claude` einen Client. Die Installation ändert keine systemweiten Rechte. Sie legt den Server, einen lokalen Plugin-Katalog und die Python-Umgebung unter `%LOCALAPPDATA%\SkyUse` an. Der Client muss nach der Registrierung eine neue Sitzung öffnen. Bereits geladene Werkzeuglisten können veraltet sein.

### Codex und Claude Code

Das Setup registriert den lokalen Katalog `skyuse-local` über die CLI und installiert `skyuse@skyuse-local`. Codex nutzt `.agents/plugins/marketplace.json`, Claude Code nutzt `.claude-plugin/marketplace.json`. Die Plugin-Ordner enthalten die Client-Manifeste, den MCP-Anschluss und eine kurze Bedienanleitung. Die native [Claude-Code-Referenz](https://code.claude.com/docs/en/plugins/manifest-reference) erklärt die Struktur.

```powershell
codex plugin list -m skyuse-local --json
claude plugin details skyuse@skyuse-local
claude mcp list
```

Eine Vertrauensentscheidung für einen Ordner trifft der Nutzer im Client. SkyUse schaltet solche Abfragen nicht ab. Falls ein anderer Client wie eine Desktop-App für Claude ausschließlich lokale MCP-Server importiert, verwende den nachstehenden JSON-Weg. Der getestete Plugin-Client ist Claude Code.

### Hermes

Bei einem neuen Profil und bei Neuinstallationen unter Windows ARM64 verwendet `--client hermes` die direkte MCP-Verbindung mit dem SkyUse-Skill. Wähle die freigegebenen Werkzeuge in der Hermes-Abfrage. `hermes mcp test skyuse` prüft die Verbindung. Das Setup erkennt einen bestehenden passenden Eintrag. Ein abweichender oder deaktivierter Eintrag bleibt erhalten. Die bestehende verwaltete ASUS-Integration bleibt ebenfalls erhalten.

Auf anderen bereits eingerichteten Systemen oder mit `--client hermes-plugin` installiert das Setup ein portables Agent-Plugin mit `plugin.json`, `mcp.json`, `launch.cmd` und einem Skill. Die Aktivierung erfolgt über `hermes plugins enable skyuse`. Der Aufbau entspricht dem [portablen Plugin-Format von Hermes](https://github.com/NousResearch/hermes-agent/blob/main/hermes_cli/agent_plugins.py). Für ein bestimmtes Profil vor dem Aufruf dessen `HERMES_HOME` setzen. Falls keine Variable gesetzt ist, wird eine bestehende Windows-Installation unter `%LOCALAPPDATA%\hermes` mit Konfiguration erkannt. Sonst wird `~/.hermes` verwendet.

Richte Hermes vorab vollständig ein. Bei der allerersten Aktivierung kann Hermes selbst eine neue Umgebung benötigen. Meldet dieser Schritt auf ARM64 einen Build-Fehler, prüfe die Hermes-Umgebung mit `hermes pm doctor`. Ist das Plugin inaktiv, kannst du mit `.\setup.cmd connect --client hermes-mcp` auf den integrierten MCP-Anschluss mit Skill wechseln. Nur einen Weg pro Profil aktivieren. Wenn du allein den MCP-Anschluss manuell einrichten möchtest, nutze folgende Befehle.

```powershell
.\setup.cmd install
$sky = Get-Content -Raw "$env:LOCALAPPDATA\SkyUse\mcp.json" | ConvertFrom-Json
$server = $sky.mcpServers.skyuse
$argumente = $server.args
hermes mcp add skyuse --command $server.command --args @argumente
```

Die [Hermes-Dokumentation zu MCP](https://github.com/NousResearch/hermes-agent/blob/main/skills/autonomous-ai-agents/hermes-agent/references/native-mcp.md) beschreibt die Registrierung und Werkzeugauswahl. Der ASUS-Adapter `skyuse` wird von `Install.ps1` verwaltet. In einer neuen Unterhaltung sollen nur Werkzeuge mit dem Präfix `skyuse_` und gegebenenfalls `freefall_` erscheinen. [Gleichzeitige Sitzungen](sessions.md) und [Updates](updates.md) sind getrennt konfigurierbar. Das portable Setup vermeidet dort eine zweite Registrierung.

## Weitere Clients

```powershell
.\setup.cmd install
.\setup.cmd config
```

Übernimm nur den Eintrag `mcpServers.skyuse` aus der Ausgabe oder aus `%LOCALAPPDATA%\SkyUse\mcp.json` in die vorhandene Konfiguration. Andere Server müssen erhalten bleiben. Das Protokoll ist JSON-RPC über Standardein- und -ausgabe. Der Befehl für den manuellen Start ist `.\setup.cmd mcp`. Ein wartendes Terminal ist dabei normal.

## Lokales npm-Paket

Das kleine npm-Archiv enthält die Laufzeit, die Pluginvorlagen und das Whitepaper einschließlich der tabellarischen Messdaten. Für die verlinkte Videoaufnahme, eigene Messungen und Anwendungstests verwende das vollständige Quellarchiv. Der Installer kopiert die Videodateien nicht ins Benutzerprofil.

Mit Node.js ab 18 kannst du direkt das mitgelieferte Archiv oder einen lokalen Checkout benutzen. Ein Paket aus einer öffentlichen Registry wird dafür nicht benötigt. Bei einem Checkout legt `npm install -g .` eine Verknüpfung zum Ordner an. Verwende das Archiv für eine vom Checkout unabhängige Installation.

```powershell
npm install --global .\skyuse-4.7.3.tgz
skyuse install --client codex
skyuse model
skyuse check
# Optional bei einem lokalen Modell
skyuse check --parallel 8
```

## Eigene Modelle und erster Test

Über `.\setup.cmd model` kannst du ein lokales oder externes Modell auswählen. [Anleitung zur Modellverbindung](models.md). Für eine erste Bedienprobe genügt die Anweisung „Zeige mir eine SkyUse-Mausdemo“. Sie läuft in einem eigenen Fenster. Mit **Esc** kannst du sie abbrechen.

`setup.cmd check` prüft den verbundenen Dienst mit künstlichen Daten. `setup.cmd check --motion` prüft gezielt Bewegungsmerkmale. [Verbindung und verfügbare Eingaben](models.md).

## Update und Entfernung

- Entpacke die neue Version und rufe `setup.cmd install` mit den gewünschten Clients erneut auf. Unveränderte Dateien bleiben liegen. Bei abweichenden lokalen Änderungen an verwalteten Dateien stoppt die Installation. Das Modellprofil ist getrennt gespeichert. Beende eigene SkyUse-Sitzungen vor dem Austausch nativer Module.
- Entferne das Plugin zuerst über die Pluginverwaltung des jeweiligen Clients. Deaktiviere es bei Hermes mit `hermes plugins disable skyuse`. Entferne einen manuell eingerichteten MCP-Eintrag separat. Bei npm lässt sich der Launcher mit `npm uninstall --global skyuse` entfernen.
- Entferne den benutzereigenen Ordner `%LOCALAPPDATA%\SkyUse` erst, wenn kein Client den Server mehr verwendet. Sichere bei Bedarf die eigene Verbindung in `model.json`. Eine ältere `motion.json` wird ab Version 3.3 nicht mehr gelesen. Für die verwaltete ASUS-Installation mit `managed-install.json` gilt dieser portable Deinstallationsschritt nicht.
