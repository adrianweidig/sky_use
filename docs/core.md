# SkyUse Core

Run the local MCP server without Studio, Tk, Freefall, audio libraries or a language model. The same code handles session ownership, screen capture, input checks, local OCR and the visible stop indicator. **Headless means no Studio window.** Acting on an app still requires a real, accessible desktop and the operating system's permission.

## Install once

Get the **SkyUse-Core** file from the [latest release](https://github.com/adrianweidig/sky_use/releases/latest) and check its digest against the release. Replace `VERSION` in the filename with the downloaded version. Use Python 3.11 or later. Python 3.13 is tested. macOS and Linux need Cargo to build the local native library. See [platform requirements](platforms.md).

| Action | PowerShell | macOS or Linux shell |
|---|---|---|
| Verify contents without installing | `py -3.13 SkyUse-Core-VERSION.pyz --verify` | `python3.13 SkyUse-Core-VERSION.pyz --verify` |
| Install for this user | `py -3.13 SkyUse-Core-VERSION.pyz install` | `python3.13 SkyUse-Core-VERSION.pyz install` |
| Connect a supported native client | `py -3.13 SkyUse-Core-VERSION.pyz connect --client claude` | `python3.13 SkyUse-Core-VERSION.pyz connect --client claude` |
| Print a configuration | `py -3.13 SkyUse-Core-VERSION.pyz config --client cline` | `python3.13 SkyUse-Core-VERSION.pyz config --client vscode` |

Using [uv](https://docs.astral.sh/uv/guides/scripts/)? With Python 3.13 available, the same installer works through `uv run --no-project --python 3.13 python SkyUse-Core-VERSION.pyz install`. No package name on a public Python index is required.

## Choose a profile

| Profile | Full installer command suffix | What is installed |
|---|---|---|
| Core | `install --profile core` | MCP, CLI, window tools, optional app index, SQLite memory and the local benchmark |
| Studio | `install --profile studio --shortcut` | Adds the graphical app and tutorial. Requires Python with Tk. No speech engine is started. |
| Voice | `install --profile voice --shortcut` | Includes Studio and the isolated companion with speech dependencies. Use 64-bit Python 3.12 or 3.13 with Tk. Model downloads and microphone access remain separate. |

The full installer can install every profile. The smaller Core download contains no Studio or voice sources. To upgrade a portable Core installation in place, run the full installer with the Studio or Voice profile. The installer refuses a Core downgrade over an existing Studio installation. It preserves profiles, user settings and locally modified files. Existing managed installations use their own signed-update checks.

## First check

Run `benchmark --json` instead of `install` to measure a local MCP connection after setup. Run `capabilities` to see the tools exposed on this platform. The Windows demo requires Studio. Wayland grants view-only access through the system portal. Real input requires a compatible session and a user-authorized task.

[Connect your agent](mcp-clients.md) · [Benchmark](self-benchmark.md) · [Review the install code](../bootstrap.py) · [Licensing](../COMMERCIAL.md)
