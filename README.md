# SkyUse

**Control desktop apps from SkyUse Studio, Codex, Claude Code or Hermes.** Choose a window, describe your goal and optionally name the text that confirms success. SkyUse can click, type, drag, switch windows and check what changed. Press **Esc** to stop SkyUse window control.

[**Download setup**](https://github.com/adrianweidig/sky_use/releases/download/v4.0.0/SkyUse-4.0.0.pyz) · [Source ZIP](https://github.com/adrianweidig/sky_use/releases/download/v4.0.0/SkyUse-4.0.0.zip) · [Setup & permissions](docs/getting-started.md) · [Deutsch](README.de.md) · [Two-minute demo](https://github.com/adrianweidig/sky_use/releases/download/v4.0.0/skyuse-demo.mp4)

[![SkyUse Studio with a selected window crop, dry run and optional completion label](docs/media/skyuse-studio.png)](docs/studio.md)

## Install

Use Python 3.13 with Tk. Check [platform requirements](docs/getting-started.md#platforms) and [verify the download](docs/distribution.md). Run `py -3.13 SkyUse-4.0.0.pyz` on Windows or `python3.13 SkyUse-4.0.0.pyz` on macOS and Linux. Choose Studio and any clients you want.

Prefer the terminal? Extract the ZIP. On Windows run

```powershell
.\setup.cmd install --with-freefall --shortcut --client codex
```

On macOS or Linux run

```sh
sh setup.sh install --with-freefall --shortcut --client codex
```

Replace `codex` with `claude` or `hermes`. Omit `--client codex` for standalone use. Open **SkyUse Studio** or start a fresh agent session.

| What you want | Where to start |
|---|---|
| Work in a selected window | [Studio and Pilot](docs/studio.md) |
| Try a form with a local model or exact commands | [Practice window and 4.0 measurements](docs/validation-v4.md) |
| Find apps by name or nickname | [Learning mode](docs/learning.md) |
| Use voice, Guide, Background or existing Freefall commands | [Freefall integration and platform limits](docs/freefall-coverage.md) |
| Connect a local or hosted model | [Model setup](docs/getting-started.md#optional-models) |

Windows and Linux X11 support window input. Physical Mac validation is pending. The SkyUse Wayland adapter is view-only. [Permissions and autonomy](docs/getting-started.md#delegate-a-task) follow the authorized task across steps.

## Measurements

| Median click and follow-up on one Windows machine | Time |
|---|---:|
| SkyUse 3.2 | 127.8 ms |
| Computer Use | 271.5 ms |

These 14 paired trials exclude agent thinking time. [Paper](paper/main.pdf) · [Data](paper/README.md) · [Detailed comparison](README.de.md#skyuse-und-computer-use-im-direkten-vergleich)

SkyUse incorporates [Freefall](https://github.com/walidboulanouar/freefall) under its [MIT license](vendor/freefall/LICENSE).
