# SkyUse

[![Tests](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml/badge.svg?branch=main)](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml) [![Release](https://img.shields.io/github/v/release/adrianweidig/sky_use?color=e95392)](https://github.com/adrianweidig/sky_use/releases/latest) [![Security review](https://img.shields.io/badge/security-review-364665)](docs/security-review.md) [![Freefall coverage](https://img.shields.io/badge/Freefall-evidence-364665)](https://adrianweidig.github.io/sky_use/freefall.html)

**Give a desktop task to SkyUse Studio, Codex, Claude Code or Hermes.** Choose a window, describe your goal and tell SkyUse what success looks like. It follows the live window stream, clicks, types and checks the result. Press **Esc** to stop.

[**Download setup**](https://github.com/adrianweidig/sky_use/releases/download/v4.1.1/SkyUse-4.1.1.pyz) · [Verify](docs/distribution.md) · [Install a plugin](docs/getting-started.md#connect-your-client) · [Docs](docs/README.md) · [Deutsch](README.de.md)

[![Watch SkyUse Live on a real test window](docs/media/skyuse-live.png)](https://adrianweidig.github.io/sky_use/#film)

[Watch Live · 32 s](https://adrianweidig.github.io/sky_use/#film) · [Studio tour · 48 s](https://adrianweidig.github.io/sky_use/?video=tutorial#film) · [Game test · 1:59](https://adrianweidig.github.io/sky_use/?video=game#film)

## Start here

Use Python 3.13 with Tk. Run `py -3.13 SkyUse-4.1.1.pyz` on Windows or `python3.13 SkyUse-4.1.1.pyz` on macOS and Linux. Select your clients, open Studio and start the tutorial. [Platform requirements](docs/getting-started.md#platforms) · [Other MCP clients](docs/mcp-clients.md) · [Updates](docs/updates.md)

| Goal | Guide |
| --- | --- |
| Run a task while another client watches | [Sessions](docs/sessions.md) · [Companion](docs/companion.md) |
| Find apps and remember preferences | [Learning](docs/learning.md) · [SQLite and Hindsight](docs/memory.md) |
| Use a local model or a hosted API | [Model setup](docs/getting-started.md#optional-models) · [Cost examples](docs/costs.md) |
| Use Live, voice, Guide or Background | [Optional Freefall integration](docs/freefall-coverage.md) · [Limits](docs/platforms.md) |

## Measurements

| Median click and follow-up on one Windows machine | Time |
| --- | ---: |
| SkyUse 3.2 | 127.8 ms |
| Computer Use | 271.5 ms |

These 14 paired trials exclude agent thinking time. The separate 4.1 study measures local decisions at five concurrency levels. [Whitepaper](paper/main.pdf) · [4.1 supplement](paper/v41/concurrency.pdf) · [Data](paper/README.md) · [Comparison](docs/handbook.de.md#skyuse-und-computer-use-im-direkten-vergleich)

SkyUse is independent and incorporates selected [Freefall](https://github.com/walidboulanouar/freefall) code under the [MIT license](vendor/freefall/LICENSE). [Contribute](CONTRIBUTING.md) · [Report privately](SECURITY.md)
