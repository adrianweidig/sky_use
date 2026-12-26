# SkyUse licensing and third-party notices

SkyUse's own code is available under [PolyForm Noncommercial 1.0.0](LICENSE). See [commercial licensing](COMMERCIAL.md) for a separate paid agreement with the maintainer.

Required Notice: Copyright 2026 SkyUse contributors (https://github.com/adrianweidig/sky_use)

## Third-party notices

The project website includes [Manrope](https://github.com/google/fonts/tree/main/ofl/manrope), copyright 2018 The Manrope Project Authors, under the [SIL Open Font License 1.1](docs/site/OFL-Manrope.txt). It is served from the repository.

SkyUse includes [Freefall 0.3.1](https://github.com/walidboulanouar/freefall/tree/3e3ff81aa4eb66c88b6e5cfe7e66a194e7bd8209), copyright © 2026 Freefall contributors, under the [MIT license](vendor/freefall/LICENSE). The source and runtime distributions retain the complete copyright and permission notice. See the [integration notes](docs/freefall-coverage.md). This notice applies to Freefall. It does not change the license of SkyUse or third-party models, services or dependencies.

The optional companion has its own [Python dependencies](vendor/freefall/pyproject.toml) and the native clients have a [Cargo lockfile](vendor/freefall/clients/Cargo.lock). Their upstream licenses apply. Weights and access to provider accounts are separate. Python packages are installed by the user's package manager.

Freefall describes [its pointer step scheduler](vendor/freefall/src/freefall/point/dexter.py) as a port of the [Dexter step player](https://github.com/Steelman-Labs/dexter/blob/5a22b339994bf4da106f709d2dfdc27c900ce743/src/interfaces/vla_client/session.py#L470-L532) from Steelman Labs. The [Apache License 2.0 text](vendor/freefall/LICENSE-Dexter) accompanies that component. No Dexter server or model weights are bundled.

SkyUse omits the upstream voice recordings in the `voice` and `voice-bench` test directories. Upstream describes macOS speech synthesis in [the voice tests](vendor/freefall/tests/test_voice_e2e.py) and [the speed benchmark](vendor/freefall/scripts/bench_speed.py). The exact voice rights could not be established for redistribution. See [Apple's system voice terms, section 2 F](https://images.apple.com/legal/sla/docs/macOS27.pdf#page=3). These fixtures are optional and have no role in the installed application.

## Lizenzverzeichnis für die Pipeline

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
- Der [Frameworkvergleich](docs/handbook.de.md#weitere-werkzeuge-für-desktopsteuerung) verweist auf unabhängige Projekte. Ihre Implementierungen wurden nicht in SkyUse kopiert. Die Demo zeigt eine externe, lokal vorhandene Anwendung. Der Quellcode dieser Anwendung ist kein Teil von SkyUse.

## Supertonic 3

SkyUse implements the [Supertone ONNX interface](https://github.com/supertone-oss-archive/supertonic/blob/main/py/helper.py). The [reference software](https://github.com/supertone-oss-archive/supertonic/blob/main/LICENSE) carries the notice below. The model weights and presets are a [separate opt-in download](docs/voices.md) subject to [OpenRAIL-M](https://huggingface.co/supertone-oss-archive/supertonic-3/blob/aafc6e32416a594460b32413efc49d7fe4ce6d46/LICENSE). Identify speech generated with these presets as AI-generated.

```text
MIT License

Copyright (c) 2025 Supertone Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
