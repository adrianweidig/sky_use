# Lizenzverzeichnis für die Pipeline

Die Tabelle nennt in Tests und optionalen lokalen Integrationen verwendete Modell-IDs.
SkyUse nutzt die vom Betreiber bereitgestellte Verbindung. Für zusätzliche Dienste und
Modelle gelten die jeweiligen Bedingungen des Anbieters.
Die Modellkarten und Lizenzdateien wurden am 23.12.2026 geprüft. Vor einer
Weiterverteilung sind Lizenztext, Copyright und gegebenenfalls NOTICE des
konkret verwendeten Checkpoints mitzuliefern. Modellgewichte sind nicht Teil
dieses Pakets.

| Modell | Lizenz | Quelle |
|---|---|---|
| vllm-sr/d3-flash | Apache-2.0 | https://huggingface.co/vllm-sr/d3-flash |
| Cloudflare/clef-flash | Apache-2.0 | https://huggingface.co/Cloudflare/clef-flash |
| eschatialabs/Deixis-4B | Apache-2.0 | https://huggingface.co/eschatialabs/Deixis-4B |
| ByteDance-Seed/UI-TARS-1.5-7B | Apache-2.0 | https://huggingface.co/ByteDance-Seed/UI-TARS-1.5-7B |
| Qwen/Qwen2.5-VL-32B-Instruct | Apache-2.0 | https://huggingface.co/Qwen/Qwen2.5-VL-32B-Instruct |

## Laufzeit

Die portable Installation verwendet requirements-core.txt. Die bestehende
ASUS-Installation verwendet die festgelegten Versionen aus requirements-pipeline.txt.
Die Angaben stammen aus den Metadaten der installierten Distributionen.

| Bibliotheken | Lizenz |
|---|---|
| pydantic, pydantic-core, pydantic-settings, annotated-types, typing-inspection | MIT |
| PyYAML, pyee | MIT |
| Playwright | Apache-2.0 |
| Pillow | MIT-CMU |
| greenlet | MIT AND PSF-2.0 |
| python-dotenv | BSD-3-Clause |
| typing-extensions, Python | PSF-2.0 |
| vLLM | Apache-2.0 |
| PyTorch | BSD-3-Clause |
| Transformers | Apache-2.0 |

Die Windows-Anbindung verwendet die vorhandenen System-APIs für
Graphics Capture, Direct3D und UI Automation. Diese Plattformbestandteile
gehören zu Windows und werden nicht als Open-Source-Bibliotheken ausgeliefert.
Die vorhandene Skydive-DLL wird für Aufnahme und Eingabe weiterverwendet.
Die Lizenzprüfung ersetzt keine Prüfung von Distributionspflichten für ein
konkretes Produkt.

Ein weiteres getestetes Entscheidungsmodell ist [NVIDIA Nemotron 3.5 Decision 8B NVFP4](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4). NVIDIA kennzeichnet diesen Checkpoint mit OpenMDW 1.1. Es werden weder Gewichte noch Anmeldedaten ausgeliefert.

## Bildkern und optionale Plattformabhängigkeiten

- [Rust](https://rust-lang.org/policies/licenses/) stellt Compiler und Standardbibliothek bereit. Der Bildkern enthält keine externen Cargo-Abhängigkeiten. Die eigene Bibliothek wird für Windows mitgeliefert und unter macOS und Linux vor Ort gebaut.
- [python-xlib](https://pypi.org/project/python-xlib/) ist als LGPL-2.1-or-later ausgewiesen. [PyObjC](https://pypi.org/project/pyobjc-core/) verwendet die MIT-Lizenz. pip installiert die jeweils benötigten Pakete.
- [Tesseract](https://github.com/tesseract-ocr/tesseract), [AT-SPI](https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/), PipeWire und [GStreamer](https://gstreamer.freedesktop.org/documentation/app/appsink.html) sind Funktionen der jeweiligen lokalen Umgebung. Der Installer liefert sie nicht mit. Die optionale Aufzeichnung nutzt ein separat installiertes FFmpeg.
- Der [Frameworkvergleich](README.de.md#weitere-werkzeuge-für-desktopsteuerung) verweist auf unabhängige Projekte. Ihre Implementierungen wurden nicht in SkyUse kopiert. Die Demo zeigt eine externe, lokal vorhandene Anwendung. Der Quellcode dieser Anwendung ist kein Teil von SkyUse.
