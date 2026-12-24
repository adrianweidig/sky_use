# SkyUse

**Give your agent a desktop task and a visible finish line.** SkyUse connects Codex, Claude Code, Hermes and other MCP clients to a live window stream. The agent can click, type, drag, switch windows and check what changed. Press **Esc** to stop.

[**Download 3.5.0**](https://github.com/adrianweidig/sky_use/releases/download/v3.5.0/SkyUse-3.5.0.zip) · [Setup & permissions](docs/getting-started.md) · [Deutsch](README.de.md) · [Research paper](paper/main.pdf)

[![Watch the two-minute desktop demo with live input and elapsed time](docs/media/skyuse-poster.jpg)](https://github.com/adrianweidig/sky_use/releases/download/v3.5.0/skyuse-demo.mp4)

## Install

Extract the ZIP. Use Python 3.11 or later. On macOS and Linux, install [Rust and the desktop dependencies](docs/getting-started.md#platforms) first. Run the command for your platform.

```powershell
# Windows
.\setup.cmd install --client codex
```

```sh
# macOS or Linux
sh setup.sh install --client codex
```

Replace `codex` with `claude` or `hermes`, or repeat `--client`. Open a new agent session and try this prompt in a practice window.

> Use SkyUse to open the appearance settings. Stop when you see “Color mode”. Leave the selected theme unchanged.

## How it works

The agent carries your permissions across steps and checks the result. A local OCR route can choose the next visible button without another model call. There is no fixed task-wide click or runtime quota. Explicit user limits, app boundaries and manual stops still apply. [See the permission model](docs/getting-started.md#delegate-a-task).

Windows and Linux X11 support input. The macOS adapter still needs validation on a physical Mac. Wayland is view-only. A [decision model](docs/getting-started.md#optional-models) is optional.

## Measurements

| Median click and follow-up on one Windows machine | Time |
|---|---:|
| SkyUse 3.2 | 127.8 ms |
| Computer Use | 271.5 ms |

These 14 paired trials exclude agent thinking time. [Method and data](paper/README.md) · [Detailed comparison](README.de.md#skyuse-und-computer-use-im-direkten-vergleich)
