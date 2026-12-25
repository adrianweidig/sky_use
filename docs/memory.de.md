# Gedächtnis auf diesem Gerät

[Studio](studio.de.md) · [English](memory.md) · [Berechtigungen](control.md) · [Regressionstests](../test/test_memory.py)

**Öffne in Studio die Seite „Gedächtnis“.** Bei der ersten Installation ist das Gedächtnis ausgeschaltet. Du kannst es vor Ort ausprobieren. Dazu brauchst du weder ein Modell noch eine Internetverbindung oder Hindsight.

## Was SkyUse beim nächsten Auftrag weiß

Angenommen, SkyUse hat die gesuchte Beschriftung in einem Editor zweimal über die Bedienungshilfen und einmal über die Texterkennung gefunden. Bei einer neuen Editor-Aufgabe sieht der Agent für jede Methode die Anzahl der Treffer und die Uhrzeit der letzten Prüfung in UTC. Das hilft ihm, eine geeignete Prüfmethode auszuwählen. Er muss das aktuelle Fenster trotzdem prüfen und sich an deine aktuellen Anweisungen halten.

Eine erfolgreiche Prüfung erfordert ein einzelnes passendes Ergebnis von `skyuse_observe` mit `verify_goal=true`. Jede `skyuse_start`-Sitzung fließt höchstens einmal ein. Der gespeicherte Datensatz enthält ein allgemeines Thema, die Methode, einen Zählwert und Zeitstempel. Ziel, Beschriftung, Fensterkennung, URL, Eingaben, Bilder, Audio, Freigaben und Modellgespräche bleiben bei der automatischen Zählung außen vor.

Du kannst auch von Hand eine kurze Notiz schreiben. Sie sollte für die lokale Suche geeignet sein und vertrauliche Daten auslassen. Ein Filter weist viele typische Zugangsdaten, Kontaktdaten, Pfade und lange Kennungen zurück. Er erkennt jedoch nicht jede Art personenbezogener Informationen. Eine Notiz erteilt keine Berechtigung und löst keine Aktion aus.

## Probiere es im Terminal aus

```sh
skyuse memory enable
echo "Check the visible result after typing in the practice editor." | skyuse memory add --topic editor
skyuse memory find --topic editor
skyuse memory status
```

Die Beispielnotiz ist öffentlich. Verwende das Studio-Formular für deine eigenen Notizen, damit sie nicht im Terminalverlauf landen. Jeder Eintrag hat eine ID. Suche bei einem verbundenen Agenten mit `skyuse_memory` und einem Thema oder einer Abfrage. Ohne Argumente gibt das Tool nur den Status zurück. Das MCP-Tool ist schreibgeschützt. Angeforderte Suchergebnisse sind für den anfordernden Client sichtbar, der ein gehostetes Modell verwenden könnte.

## Verbinde Hindsight

Du kannst die API-Adresse von Hindsight aus der lokalen Hermes-Konfiguration übernehmen.

```sh
skyuse memory enable --hindsight-hermes
skyuse memory sync
skyuse memory find "practice editor" --semantic
```

Für einen separaten lokalen Dienst verwende `skyuse memory enable --hindsight http://127.0.0.1:8888`. Verwende den tatsächlichen Port. SkyUse liest nur die Adresse aus der Hermes-Konfiguration. Es importiert niemals Hermes-Erinnerungen, Authentifizierungstokens oder Bank-Einstellungen. Die Verbindung akzeptiert eine lokale HTTP-Adresse mit fest angegebenem Port und folgt keinen Weiterleitungen. SkyUse startet weder den Dienst noch seine Modelle.

Der [Adapter](../scripts/skydive_pipeline/memory_hindsight.py) erstellt bei Bedarf eine eigene `skyuse`-Bank. Eine neue Bank verwendet Chunks und deaktiviert die Generierung von Beobachtungen. Notizen, Thema, Art, Zeitstempel und zufällig erzeugte Dokumentkennungen werden beim Spiegeln gesendet. Semantische Abfragen gehen ebenfalls an diesen Dienst. Prüfe vor der Verbindung, wo der Dienst Embeddings berechnet und Daten speichert. Auch eine lokale API kann externe Dienste nutzen.

SQLite bleibt maßgeblich. Hindsight-Treffer werden nur verwendet, um die IDs von Notizen zu priorisieren, die noch lokal vorhanden sind. Der zurückgegebene Text stammt immer aus SQLite. Wenn Hindsight offline ist, fällt die Suche auf lokale Treffer zurück und meldet den Status von Hindsight. Ausstehende Änderungen bleiben auf dem Datenträger. Ein verifiziertes Ziel kann eine Hintergrundsynchronisierung auslösen. Nutze nach der Bearbeitung **Abgleichen** und prüfe, ob Änderungen oder Löschungen ausstehen.

## Prüfen und entfernen

| Ziel | Vorgehen |
|---|---|
| Aufzeichnung und Suche pausieren und Daten behalten | `skyuse memory disable` |
| Einen lokalen Eintrag löschen | `skyuse memory forget ID` |
| Alle lokalen Einträge löschen | `skyuse memory clear --confirm` |
| Ausstehende Entfernungen auf Hindsight anwenden | Gedächtnis aktivieren und `skyuse memory sync` ausführen, bis die Anzahl der Löschungen null ist |
| Gespiegelte Dokumente dieser Installation entfernen und die Verknüpfung aufheben, SQLite behalten | `skyuse memory disconnect --confirm` |

Trenne die Verbindung, bevor du zu einem anderen Dienst wechselst. Eine fehlgeschlagene Trennung lässt die Bindung für einen weiteren Versuch bestehen. Persönliche Sicherungen oder Kopien außerhalb von SkyUse haben eigene Aufbewahrungsregeln.

Die SQLite-Datei liegt im Unterverzeichnis `SkyUse/memory/skyuse.sqlite3`. Der Ausgangsordner ist unter Windows das lokale App-Datenverzeichnis, unter macOS „Application Support“ und unter Linux das XDG-Zustandsverzeichnis (standardmäßig `~/.local/state`). Die Datei liegt außerhalb des Git-Verzeichnisses. Die `.gitignore` schließt SQLite-Dateien und die zugehörigen Transaktionsdateien aus. Der Zugriffsschutz beruht auf deinem Benutzerkonto. Der Datenbankinhalt ist nicht zusätzlich verschlüsselt.

Der [Anwendungsindex](learning.md), der CLI-Aufgabenverlauf von Freefall und Diagnoseprotokolle haben eigene Speicherorte. Sie bleiben beim Löschen des SkyUse-Gedächtnisses erhalten.
