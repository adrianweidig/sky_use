# SkyUse · A better local alternative to OpenAI Skydive

**Faster than Codex Computer Use in all 14 paired Windows tests.** Even SkyUse’s slowest run took **190.9 ms**. The fastest Codex Computer Use run took **259.1 ms**.

**Your agent built the app. Now make it prove the Save button works.** SkyUse follows a live window, types, clicks and checks what changed on screen. This local desktop automation app and Model Context Protocol (MCP) server works even when the app has no API.

[**Try it in your browser**](https://adrianweidig.github.io/sky_use/practice.html) · [**Watch Codex do it · 66 s**](https://adrianweidig.github.io/sky_use/plugin/#recording) · [**Connect your agent**](docs/getting-started.md#connect-your-client) · [Deutsch](README.de.md)

[![Latest release](https://img.shields.io/github/v/release/adrianweidig/sky_use?label=SkyUse&color=ff80bb&labelColor=212537)](https://github.com/adrianweidig/sky_use/releases/latest) [![Platform checks](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml/badge.svg?branch=main)](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml)
[![MCP Registry · listed](https://img.shields.io/badge/MCP_Registry-listed-63e3cc?labelColor=212537)](https://registry.modelcontextprotocol.io/v0.1/servers/io.github.adrianweidig%2Fskyuse/versions/4.7.3) [![MCP · stdio](https://img.shields.io/badge/MCP-stdio-63e3cc?labelColor=212537)](docs/mcp-clients.md) [![4.4.0 · 14/14 faster](https://img.shields.io/badge/4.4.0-14%2F14%20faster-ff80bb?labelColor=212537)](docs/decision-benchmark.md#with-and-without-advice) [![Median · 153 ms](https://img.shields.io/badge/Median-153%20ms-63e3cc?labelColor=212537)](paper/data/desktop-4.4.json) [![UI · 7 languages](https://img.shields.io/badge/UI-7%20languages-849bff?labelColor=212537)](https://adrianweidig.github.io/sky_use/) [![License · PolyForm NC](https://img.shields.io/badge/License-PolyForm%20NC-b59dff?labelColor=212537)](LICENSE)

[![All 14 click and read pairs. Median time was 153.0 ms for SkyUse 4.4.0 and 288.6 ms for Codex Computer Use.](docs/media/skyuse-latency.svg)](https://adrianweidig.github.io/sky_use/benchmarks/#click)

**47% lower median latency** for a click and a fresh UI Automation read. SkyUse took **153.0 ms** and Codex Computer Use took **288.6 ms**. SkyUse 4.4.0 on one Windows 11 ARM64 PC. Setup and model reasoning excluded. [**Explore all 14 pairs**](https://adrianweidig.github.io/sky_use/benchmarks/#click) · [Raw data](paper/data/desktop-4.4.json) · [Rebuild the chart](tools/readme_chart.py)

**New in 4.7.3**   Windows setup can fetch a private Python runtime when needed. SkyUse rechecks visual targets before clicking and shares work across overlapping wake-word windows. [Visual selection and limits](paper/v47/README.md)   [CPU, GPU and NPU measurements](paper/v47/acceleration.md)   [Local Skydive compatibility](docs/skydive-coverage.md)

[**Windows setup 4.7.3**](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Setup-4.7.3.exe)   [**Core 4.7.3**](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Core-4.7.3.pyz) · [**Studio 4.7.3**](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.pyz) · [Verify the installer](docs/distribution.md#check-before-opening) · [Connect an agent](docs/getting-started.md#connect-your-client) · [Docs](docs/README.md) · [llms.txt](https://adrianweidig.github.io/sky_use/llms.txt) · [Italiano](docs/studio.it.md)

## Why run SkyUse locally?

Keep the model and agent you already use. Give Codex, Claude Code, Hermes or another MCP client a window and a goal. A unique button needs no extra model call. Ask [Live](docs/live.md#ask-about-one-label) **“Where is Save?”** and it points without clicking. If two buttons match, narrow the target first.

**Try it without installing anything.** Save the [three browser exercises](https://adrianweidig.github.io/sky_use/practice.html) for offline practice. They simulate desktop control.

**Watch your agent do it for real.** With SkyUse installed, open [the practice note](https://adrianweidig.github.io/sky_use/practice.html?note=1&lang=en), focus its Message field and give your connected agent this task.

> In “SkyUse Practice Note”, type “Launch day”. Click “Save note” once. Verify that “Saved” appears. Stop if the target changes.

- **Follow a build log** without taking focus. Use `access=observe` with accessibility data or local OCR where supported.
- **Test a form** with one agent in control and [other clients watching](docs/live-evidence.md#a-reader-beside-a-controller). Press **Esc** to stop control.
- **Repeat a task.** [Find installed apps](docs/learning.md) by name and remember past checks in [SQLite](docs/memory.md). Memory and Hindsight sync are opt-in.

```mermaid
flowchart LR
  A[MCP client] --> B[SkyUse Core]
  S[Studio + optional voice] --> B
  B --> C[Check scope and permissions]
  C --> D[Selected window]
  D -->|Verify result| B
  B -. optional .-> E[Model advice or local memory]
```

[![Watch the 32-second SkyUse Live recording. SkyUse types “Launch day”, clicks “Save note” and finds “Saved” in the test window.](docs/media/skyuse-workflow.svg)](https://adrianweidig.github.io/sky_use/media/skyuse-live.mp4)

[**Watch Live · 32 s**](https://adrianweidig.github.io/sky_use/#film) · [Studio tour · 48 s](https://adrianweidig.github.io/sky_use/?video=tutorial#film) · [Voice · 32 s](https://adrianweidig.github.io/sky_use/?video=voice#film) · [Game test · 1:59](https://adrianweidig.github.io/sky_use/?video=game#film)

## Install SkyUse Core and connect an MCP client

[Core](docs/core.md) runs without Studio, Tk, audio libraries or a decision model. Use [Python 3.13](docs/getting-started.md#platforms) and, on macOS and Linux, Cargo. [Verify the installer](docs/distribution.md#check-before-opening) before running it.

| Platform | Install Core |
|---|---|
| Windows PowerShell | `py -3.13 SkyUse-Core-4.7.3.pyz install` |
| macOS or Linux | `python3.13 SkyUse-Core-4.7.3.pyz install` |

If `skyuse` is missing from your PATH, use the [full launcher path](docs/getting-started.md#installed-launcher).

| Agent | Connect once |
|---|---|
| Codex | `skyuse connect --client codex` for the full connection. [Desktop preview](docs/codex-preview.md) for a separate test profile. |
| [Claude Code](docs/mcp-clients.md#claude-code-marketplace-and-mcpb) | `skyuse connect --client claude` |
| [Hermes](docs/getting-started.md#hermes) | `skyuse connect --client hermes` |
| VS Code | `skyuse config --client vscode --link` prints an import link. |
| Cline extension | `skyuse config --client cline` prints JSON. |
| [Cline CLI 3](llms-install.md) | `skyuse config --client cline-cli` prints CLI-specific JSON. |

[Cursor, Gemini CLI, GitHub Copilot CLI, Zed, OpenCode and other clients](docs/mcp-clients.md) also work with Core. Check the connection in a new chat.

> Call `skyuse_status` without arguments. Report the version and capabilities. Leave desktop sessions closed.

## Try SkyUse Studio and local voice control

Open [Windows setup](docs/windows-setup.md) or start the [PYZ installer](docs/getting-started.md#install-once) with Python 3.13 and Tk. Choose Studio, review downloads and confirm installation. Open Studio and choose **F1 → Insert example → Check** to practice with sample data.

In [Live](docs/live.md), choose **With screen** and select a practice window. With input enabled, try `Scroll down` or `Next tab` without a planner. With the optional Voice profile, try **Voice only → Draft only** and check **Last heard** as you dictate. [Set a wake phrase](docs/live.md#quick-wake) · [Hear ten voices](https://adrianweidig.github.io/sky_use/voices.html)

**Does “Open Outlook” need an LLM?** Studio can open a uniquely identified app after you grant access. A local recognizer handles speech. A generative planner is optional. [See the measured cost of a second check](docs/decision-benchmark.md#opening-an-app-by-voice).

**Did Live go quiet?** Open [Details → Live diagnostics](docs/live.md#when-live-goes-quiet-or-stops) or run `skyuse diagnostics`. See whether activation, audio output, recognition or input permissions stopped the request. Reports contain no recordings or transcripts.

## Is SkyUse faster than Computer Use?

**Yes, for the [Windows click test](paper/data/desktop-4.4.json) above.** It measured Codex Computer Use. End-to-end task time, Anthropic Computer Use and OpenAI Skydive were outside that test. The experiments below ran separately.

| Question | Result |
|---|---|
| [Add a model to every click?](https://adrianweidig.github.io/sky_use/benchmarks/#advice) | In a separate 14-pair run, **204.8 ms** direct and **402.9 ms** with Nemotron advice. Both delivered every click. |
| [What if the wording differs?](docs/decision-benchmark.md#choosing-labels) | SkyUse 4.6.1 scored **8/12** by literal matching. Asking Nemotron on a miss scored **12/12 with 8 calls**. Median text selection took **70.1 ms** vs **89.7 ms** when asking every time. |
| [When does a model help?](paper/v44/README.md) | Across 8 text tasks, 7 languages and 3 label orders, exact matching scored **105/168**. Nemotron scored **167/168**. Matching first saved **25% of calls** with the same error. |
| [Ask eight questions at once?](docs/benchmark-issues.md#eight-text-decisions) | **834 → 600 ms** until all eight answers arrived. The first serial answer was faster. 20 paired rounds. |
| [Can SkyUse suggest a label without clicking?](paper/v45/README.md) | Across 72 English and German cases, exact matching scored **48/72**. SkyUse 4.5 suggestions scored **72/72** with **54 calls**. |
| [Do spoken questions feel faster?](https://adrianweidig.github.io/sky_use/benchmarks/#speech) | After the last sound, a Live reader had the request ready in **883 ms** vs **996 ms** with sequential recognition. All 24 synthetic pairs were faster. Both routes recovered **22/24** labels. |

`skyuse benchmark` measures MCP startup and discovery. `skyuse benchmark --decision` compares three label-selection methods with a compatible local model. Neither sends desktop input.

[Try label advice](docs/mcp-clients.md#choose-a-label-without-clicking) · [Run your own benchmark](docs/self-benchmark.md) · [Whitepaper](paper/main.pdf) · [Research data](paper/README.md) · [Read the code](docs/review.md) · [Skydive comparison](docs/skydive.md) · [Agent guide](llms-full.txt)

## Privacy, platform support and licensing

**[The best source-available alternative to OpenAI Skydive for macOS, Windows and Linux](docs/skydive.md)** is our goal. The [comparison](docs/skydive.md) explains where SkyUse fits and what remains unmeasured.

**Does SkyUse send my screen to a model?** Direct control runs locally. Your agent can receive text and explicitly requested image crops. Check [what the client receives](docs/review.md) and where it processes results. Label advice uses text only.

**Can I control a Linux desktop?** X11 supports input. [Wayland](docs/wayland.md) supports observing one window shared through the desktop portal. Control requires an accessible desktop and OS permissions.

**Can I use SkyUse commercially?** SkyUse is [source-available](LICENSE) under PolyForm Noncommercial 1.0.0. Arrange [paid commercial use](COMMERCIAL.md) directly with the author.

SkyUse is independent and incorporates selected [Freefall](https://github.com/walidboulanouar/freefall) code under the [MIT license](vendor/freefall/LICENSE).

[Latest release](https://github.com/adrianweidig/sky_use/releases/latest) · [Updates](docs/updates.md) · [Security review](docs/security-review.md) · [Report privately](SECURITY.md) · [Contribute](CONTRIBUTING.md)
