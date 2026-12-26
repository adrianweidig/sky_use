# SkyUse

**[The best source-available alternative to OpenAI Skydive for macOS, Windows and Linux](docs/skydive.md)**

[![Latest release](https://img.shields.io/github/v/release/adrianweidig/sky_use?label=SkyUse&color=ff80bb&labelColor=212537)](https://github.com/adrianweidig/sky_use/releases/latest) [![Platform checks](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml/badge.svg?branch=main)](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml)
[![MCP Registry · listed](https://img.shields.io/badge/MCP_Registry-listed-63e3cc?labelColor=212537)](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.adrianweidig%2Fskyuse/versions/4.4.0) [![MCP · stdio](https://img.shields.io/badge/MCP-stdio-63e3cc?labelColor=212537)](docs/mcp-clients.md) [![4.4.0 · 14/14 faster](https://img.shields.io/badge/4.4.0-14%2F14%20faster-ff80bb?labelColor=212537)](docs/decision-benchmark.md#with-and-without-advice) [![Median · 153 ms](https://img.shields.io/badge/Median-153%20ms-63e3cc?labelColor=212537)](paper/data/desktop-4.4.json) [![UI · 7 languages](https://img.shields.io/badge/UI-7%20languages-849bff?labelColor=212537)](https://adrianweidig.github.io/sky_use/) [![License · PolyForm NC](https://img.shields.io/badge/License-PolyForm%20NC-b59dff?labelColor=212537)](LICENSE)

Give your agent a window and a goal. SkyUse reads live changes, clicks or types with permission and checks what happened. **Esc** stops control.

**47% lower median latency than Codex Computer Use.** A click and a fresh accessibility read took **153.0 ms vs 288.6 ms** on one Windows ARM64 PC. SkyUse 4.4.0 was faster in [all 14 pairs](docs/decision-benchmark.md). Setup and agent thinking time were excluded.

[**Core 4.4.0**](https://github.com/adrianweidig/sky_use/releases/download/v4.4.0/SkyUse-Core-4.4.0.pyz) · [**Studio 4.4.0**](https://github.com/adrianweidig/sky_use/releases/download/v4.4.0/SkyUse-4.4.0.pyz) · [Verify the installer](docs/distribution.md#check-before-opening) · [Connect an agent](docs/getting-started.md#connect-your-client) · [Docs](docs/README.md) · [llms.txt](https://adrianweidig.github.io/sky_use/llms.txt) · [Deutsch](README.de.md) · [Italiano](docs/studio.it.md)

[![Watch the 32-second SkyUse Live recording. SkyUse types “Launch day”, clicks “Save note” and finds “Saved” in the test window.](docs/media/skyuse-workflow.svg)](https://adrianweidig.github.io/sky_use/media/skyuse-live.mp4)

[**Watch Live · 32 s**](https://adrianweidig.github.io/sky_use/#film) · [Studio tour · 48 s](https://adrianweidig.github.io/sky_use/?video=tutorial#film) · [Voice · 32 s](https://adrianweidig.github.io/sky_use/?video=voice#film) · [Game test · 1:59](https://adrianweidig.github.io/sky_use/?video=game#film)

## Start with your agent

[Core](docs/core.md) runs without Tk, speech or a model. [Connect Codex, Claude Code, Cline, VS Code, Hermes or another agent](docs/mcp-clients.md). Ask it to call `skyuse_status` first. Use `access=observe` to read. [Wayland](docs/wayland.md) supports observation only.

```mermaid
flowchart LR
  A[MCP client] --> B[SkyUse Core]
  S[Studio + optional voice] --> B
  B --> C[Check scope and permissions]
  C --> D[Selected window]
  D -->|Verify result| B
  B -. optional .-> E[Model advice or local memory]
```

## First result in Studio

Download the [verified setup](docs/distribution.md#check-before-opening). Use Python 3.13 with Tk and check the [platform requirements](docs/getting-started.md#platforms).

| Windows | macOS and Linux |
| --- | --- |
| `py -3.13 SkyUse-4.4.0.pyz` | `python3.13 SkyUse-4.4.0.pyz` |

Choose **Install → Open Studio**, then **F1 → Insert example → Check**. The tutorial uses sample data. [Live](docs/live.md) adds scrolling and tab changes. Try a [wake phrase](docs/live.md#quick-wake), [10 voices](https://adrianweidig.github.io/sky_use/voices.html), [shared sessions](docs/sessions.md), [app discovery](docs/learning.md) or [SQLite and Hindsight](docs/memory.md).

## What the tests measured

| Question | Result |
|---|---|
| [Add a model to every click?](docs/decision-benchmark.md#with-and-without-advice) | In a separate 14-pair run, **204.8 ms** direct and **402.9 ms** with Nemotron advice. Both delivered every click. |
| [When does a model help?](paper/v44/README.md) | Across 8 text tasks, 7 languages and 3 label orders, exact matching scored **105/168**. Nemotron scored **167/168**. Matching first saved **25% of calls** with the same error. |
| [Ask eight questions at once?](docs/benchmark-issues.md#eight-text-decisions) | **834 → 600 ms** until all eight answers arrived. The first serial answer was faster. 20 paired rounds. |

[Try label advice](docs/mcp-clients.md#choose-a-label-without-clicking) · [Run your own benchmark](docs/self-benchmark.md) · [Whitepaper](paper/main.pdf) · [Research data](paper/README.md) · [Read the code](docs/review.md) · [Skydive comparison](docs/skydive.md) · [Agent guide](llms-full.txt)

SkyUse is [source-available](LICENSE) under PolyForm Noncommercial 1.0.0. Arrange [paid commercial use](COMMERCIAL.md) directly with the author.

SkyUse is independent and incorporates selected [Freefall](https://github.com/walidboulanouar/freefall) code under the [MIT license](vendor/freefall/LICENSE).

[Latest release](https://github.com/adrianweidig/sky_use/releases/latest) · [Updates](docs/updates.md) · [Security review](docs/security-review.md) · [Report privately](SECURITY.md) · [Contribute](CONTRIBUTING.md)
