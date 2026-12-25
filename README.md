# SkyUse

[![Latest release](https://img.shields.io/github/v/release/adrianweidig/sky_use?label=SkyUse&color=ff80bb&labelColor=212537)](https://github.com/adrianweidig/sky_use/releases/latest) [![Platform checks](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml/badge.svg?branch=main)](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml)

**Choose a desktop window and give SkyUse a task.** SkyUse tracks the window locally as it changes. With your permission, it clicks buttons, enters text and checks for the result you described. Use Studio on its own or connect Codex, Claude Code or Hermes over MCP. Press **Esc** to stop.

[**Download SkyUse 4.3.0**](https://github.com/adrianweidig/sky_use/releases/download/v4.3.0/SkyUse-4.3.0.pyz) · [Verify the installer](docs/distribution.md#check-before-opening) · [Connect an agent](docs/getting-started.md#connect-your-client) · [Docs](docs/README.md) · [llms.txt](https://adrianweidig.github.io/sky_use/llms.txt) · [Deutsch](README.de.md) · [Italiano](docs/studio.it.md)

[![Watch the 32-second SkyUse Live recording. SkyUse types “Launch day”, clicks “Save note” and finds “Saved” in the test window.](docs/media/skyuse-workflow.svg)](https://adrianweidig.github.io/sky_use/media/skyuse-live.mp4)

[**Watch Live · 32 s**](https://adrianweidig.github.io/sky_use/#film) · [Studio tour · 48 s](https://adrianweidig.github.io/sky_use/?video=tutorial#film) · [Voice · 32 s](https://adrianweidig.github.io/sky_use/?video=voice#film) · [Game test · 1:59](https://adrianweidig.github.io/sky_use/?video=game#film)

## First result in Studio

Use **Python 3.13 with Tk** and check the [platform requirements](docs/getting-started.md#platforms). Desktop access on Wayland is view-only. Run the installer from your download folder.

| Windows | macOS and Linux |
| --- | --- |
| `py -3.13 SkyUse-4.3.0.pyz` | `python3.13 SkyUse-4.3.0.pyz` |

1. Choose **Install**. Setup downloads the required packages and includes Studio.
2. Select **Open Studio**, press **F1** and choose **Insert example → Check**.
3. Look for **Search result · Sky Notes**. The [tutorial](docs/studio.md#first-launch) uses sample data. It needs no model and never captures or controls other windows.

**Using an agent?** In a fresh session, ask “Call `skyuse_status` and report the installed version.” For read-only tasks, use `access=observe`. Share [image previews](docs/vision-marks.md) only with a trusted client and provider.

| What you want to do | Where to start |
| --- | --- |
| Find a button or dictate a request | [Live](docs/live.md) · [Listening mode](docs/live.md#listening-mode) · [Teach a wake phrase](docs/live.md#quick-wake) · [Hear 10 voices](https://adrianweidig.github.io/sky_use/voices.html?lang=en) · [Setup](docs/voices.md) |
| Explore optional tools | [Freefall](docs/freefall-coverage.md) · [Coverage](https://adrianweidig.github.io/sky_use/freefall.html) |
| Let one client act while others watch | [Sessions](docs/sessions.md) · [Companion](docs/companion.md) · [Other MCP clients](docs/mcp-clients.md) |
| Find apps and remember preferences | [Learning](docs/learning.md) · [SQLite and Hindsight](docs/memory.md) |
| Choose a local model or hosted API | [Model setup](docs/getting-started.md#optional-models) · [Costs](docs/costs.md) · [Platform limits](docs/platforms.md) |

## What the tests measured

The [Live recording](docs/live-evidence.md) shows one save in a test window on an isolated Linux ARM64 desktop. Local text recognition found the new **Saved** label. [Event trace](paper/v41/live-trial.json) · [Reproduce the run without a model](docs/live-evidence.md#reproduce-the-recording)

| Experiment | Result and scope |
| --- | --- |
| [Windows click and follow-up read](paper/data/desktop.json) | Median **127.8 ms** with SkyUse **3.2** and **271.5 ms** with Computer Use. Fourteen paired trials on one machine excluded agent thinking time. [Comparison in German](docs/handbook.de.md#skyuse-und-computer-use-im-direkten-vergleich) |
| [4.1 concurrency study](paper/v41/concurrency.pdf) | Of five request patterns on one ARM64 host, sequential requests had the lowest median round trip (**144 ms**). Eight parallel requests yielded **16.42 answers/s** from a local text model. [Data and reproduction](paper/v41/README.md) |
| [Quick wake · PDF](paper/v42/wake-words.pdf) | **178 ms** median estimated reply onset in synthetic replay, excluding audio hardware. Two human digit splits yielded 167–218 hits per 260 probes and 3–6 false activations per 2,340 other digits. [Speech model comparison](paper/v42/README.md) |

These timings cover individual steps. [Whitepaper](paper/main.pdf) · [Research data](paper/README.md) · [Build results](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml)

SkyUse is independent and incorporates selected [Freefall](https://github.com/walidboulanouar/freefall) code under the [MIT license](vendor/freefall/LICENSE).

[Latest release](https://github.com/adrianweidig/sky_use/releases/latest) · [Updates](docs/updates.md) · [Security review](docs/security-review.md) · [Report privately](SECURITY.md) · [Contribute](CONTRIBUTING.md)
