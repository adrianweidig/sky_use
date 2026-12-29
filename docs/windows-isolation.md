# Windows mit eigenem Mauszeiger testen

Damit der Zeiger auf dem Arbeitsrechner frei bleibt, müssen SkyUse, der Aufnahmedienst und die Testanwendung **in derselben interaktiven Gastsitzung** laufen. Ein Agent auf dem Arbeitsrechner darf dafür keine Klicks an das Vorschaufenster des Gastes senden. Ein Fenster, das nur auf dem Arbeitsrechner geöffnet ist, bleibt außerhalb des Tests. Auch ein Konto, ein Mikrofon oder eine Freigabe wird nicht automatisch übernommen.

## Welche Umgebung passt?

| Aufgabe | Umgebung | Grenze |
| --- | --- | --- |
| Ein neues Windows-Fenster unter definierten Bedingungen prüfen | [Windows Sandbox](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-overview) | Beim Schließen gehen Programme und Daten des Gastes verloren. |
| Wiederholt Windows-Programme, Dialoge und Eingaben prüfen | Eigene Windows-VM mit Testkonto und lokalem SkyUse. [Windows 11 für Arm in Hyper-V](https://learn.microsoft.com/en-us/windows/arm/iso) | Der Gast braucht eine eigene Windows-Installation, passende Lizenz und eine aktive grafische Sitzung. |
| Linux-Anwendungen ohne physischen Bildschirm testen | [Xvfb](https://manpages.debian.org/bookworm/xvfb/Xvfb.1.en.html) in einer Linux-Umgebung, etwa WSL2 | [WSLg](https://learn.microsoft.com/en-us/windows/wsl/tutorials/gui-apps) bindet Linux-Fenster in den Windows-Desktop ein. Ein eigener X-Server stellt den getrennten Linux-Bildschirm bereit. |

Der vorhandene [Linux-Test](../test/native_xvfb.sh) startet einen eigenen X-Server und D-Bus mit temporärem Benutzerverzeichnis. Er enthält Eingabetests. Ein getrennter Bildschirm allein schützt keine Dateien oder Anmeldedaten.

## Windows Sandbox vorbereiten

Microsoft dokumentiert die [Voraussetzungen einschließlich ARM64](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-install/) und die [Optionen für WSB-Dateien](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file). Die Basiskonfiguration [SkyUse-Labor.wsb](../test/SkyUse-Labor.wsb) öffnet bei manuellem Start ein leeres Windows mit 8.192 MB RAM und Softwaregrafik. Netzwerk, Mikrofon, Kamera, Drucker und gemeinsame Zwischenablage sind deaktiviert. Es gibt keine Ordnerfreigabe und keinen Startbefehl.

Das optionale Testpaket fügt einen einzigen schreibgeschützten Ordner hinzu. Er enthält ausschließlich den [Fenstertest](../test/sandbox_probe.cpp) und die zur Prozessorarchitektur passende SkyUse-Bibliothek. Den Ordner `Guest` nicht für andere Dateien verwenden. Auch später hinzugefügte Dateien wären im Gast lesbar. Das Profil enthält den lokalen absoluten Pfad zum Ordner. Nach dem Verschieben das Paket in einem neuen Verzeichnis erzeugen.

### Erzeugen ohne Start

Die Befehle setzen eine passende 64-Bit-Windows-Entwicklungsumgebung mit MSVC, Windows SDK und Python sowie eine gebaute `stream-31.dll` voraus. Der erste Befehl kompiliert den Test. Der zweite legt ein neues Verzeichnis an. Beide lassen die Sandbox geschlossen.

```powershell
.\scripts\build.ps1 -BuildDirectory "$env:TEMP\SkyUseProbe" -LabProbeOnly
python -I -B test\make_windows_lab.py "$env:TEMP\SkyUseProbe" "$env:TEMP\SkyUse-Labor"
```

### Getrennter Test nach Freigabe

1. `SkyUse-Fenstertest.wsb` aus dem neuen Verzeichnis öffnen. Bei fehlender Dateizuordnung zuerst die Verfügbarkeit der Sandbox klären. Der Host bleibt außerhalb des Tests.
2. **Im Gast** `C:\SkyUseLab\SkyUse-Fenstertest.exe` öffnen. Der Test läuft ohne SkyUse-Installation, Konten oder Modell. Er zeigt nacheinander Rot, Grün und Blau im eigenen Fenster und liest über die normale SkyUse-Bibliothek die mittleren 32 × 32 Pixel verkleinert aus. Er verwirft alle Bilddaten nach der Prüfung und erzeugt keine Eingaben.
3. Das Ergebnis im Testfenster lesen. Nur drei passende Bilder mit steigender Bildnummer gelten als Erfolg. Bei fehlenden Bildern das Fenster sichtbar lassen und die Ursache prüfen. Die Anzeige `driver_request` bezeichnet die angeforderte Treiberart. Windows kann selbst eine Softwareimplementierung wählen.
4. Zum Beenden das Testfenster und danach die Sandbox schließen. Es gibt keinen Rückkanal zum Host.

Ein positives Ergebnis belegt die Aufnahme und Skalierung dieses Fensters. Für die spätere Eingabeprüfung braucht es einen **separat freigegebenen** Versuch mit einem Agenten im Gast. Dabei zuerst ein lokales Testfenster und einen Dateidialog verwenden. Zeiger, Fokus und Zwischenablage auf dem Host müssen unverändert bleiben. Einen echten Stopp als Ende behandeln und die Gastsitzung bei Verbindungsverlust anhalten. Sichtbare, verdeckte und getrennte Sitzungen einzeln prüfen. Eine gesperrte Sitzung darf keine Eingabe ausführen.

## Was offline geprüft werden kann

`scripts/build.ps1 -BuildDirectory BUILD -GraphicsTestOnly` prüft die Auswahl des [WARP-Geräts](https://learn.microsoft.com/en-us/windows/desktop/direct3d11/overviews-direct3d-11-devices-create-warp), die WinRT-Verbindung, die Shader-Erstellung und künstliche BGRA-Daten. Beide Aufnahmemodule versuchen WARP nur bei `DXGI_ERROR_UNSUPPORTED` beim Erstellen des Hardwaregeräts. Die Windows-Zugriffsprüfung und die Wahl des Fensters bleiben gleich. [Die Profiltests](../test/test_windows_isolation.py) prüfen die Konfiguration, den Inhalt der Freigabe und den Schutz vorhandener Ordner. Diese Prüfungen benötigen weder einen laufenden Gast noch eine Bildschirmaufnahme.
