# SkyUse desktop plugin preview for Codex

[Watch the local test](https://adrianweidig.github.io/sky_use/plugin/#recording) · [Practice windows](https://adrianweidig.github.io/sky_use/plugin/support.html) · [Privacy](https://adrianweidig.github.io/sky_use/plugin/privacy.html) · [Terms](https://adrianweidig.github.io/sky_use/plugin/terms.html)

**For regular use**, install [SkyUse Core](core.md) and run `skyuse connect --client codex`. That connection has the full MCP tools available in your chosen profile. This page describes an additional, narrower desktop plugin for review. It has its own version and does not establish a listing or approval in the OpenAI directory. Install one connection named `skyuse` per client profile.

## What the preview can do

One local Node.js process talks to an existing SkyUse installation over standard input and output. It includes no package installer, account sign-in, model configuration, microphone, image export, arbitrary commands or general-purpose action plan. Text returned to the calling agent can reach its provider. Keep private details and secrets out of the selected window.

| Task | Tools and limits |
|---|---|
| Check installation | `skyuse_status` lists the installed version and offered access modes. Desktop permission and control availability are checked separately. |
| Choose a window | `skyuse_windows` uses a narrow query. Titles are opt-in. `skyuse_start` binds one returned reference to a goal, permission and optional success label. |
| Read | `skyuse_inspect` takes a search phrase or a region in window pixels. A crop is at least 4 × 4 on Windows and 8 × 8 on other systems. Maximum area is 36 million pixels. |
| Act | `skyuse_click` and `skyuse_scroll` take a single-use target from the latest inspection. `skyuse_type` enters one line in the intended focused field. On macOS and Linux use printable text and ordinary spaces. |
| Check and finish | `skyuse_verify` checks the success label. Require `verified=true`. With SkyUse 4.6 or later, ambiguous or incomplete evidence can be `uncertain`. Inspect the current state before any further input. End your own session with `skyuse_stop`. |

A window or target reference expires after 45 seconds. One session runs per connection with a 120-second idle timeout. Esc interrupts control. If another agent has control, leave its session alone. On Wayland there are six observation tools. The window lookup offers the system picker, then the user selects one window at start. Use the system sharing indicator to stop if the tool cannot confirm shutdown.

## Build and verify the preview offline

Use Python 3.13 from a checkout. The builder reads ten explicitly selected output entries. It never installs or launches anything. Replace the first command with the [release ZIP download](https://github.com/adrianweidig/sky_use/releases/latest) if you are checking a matching release checkout. Choose the file named `SkyUse-Codex-preview.zip`, separate from the SkyUse source archive.

```sh
python -I -B distribution/build_codex.py SkyUse-Codex-preview.zip
python -I -B distribution/build_codex.py --check SkyUse-Codex-preview.zip
```

[Manifest](../distribution/codex/plugin.json) · [Local configuration](../distribution/codex/mcp.json) · [Tool schemas](../distribution/codex/server/contract.cjs) · [Session checks](../distribution/codex/server/session.cjs) · [Archive checks](../test/test_codex_package.py)

### Try it with an isolated Codex profile

1. Install SkyUse Core or Studio 4.5 or later in the 4.x series on the machine with the desktop. Use Node.js 18 or later. Close any other SkyUse connections in this test profile. Keep the usual tool approvals.
2. Unpack the preview to a permanent, user-owned directory. A local plugin host resolves `${PLUGIN_ROOT}` to that directory. To try the MCP interface alone, add an entry in the test profile's Codex configuration with `command = "node"` and an absolute path to the unpacked `server/index.cjs` as its sole argument. Do not copy the plugin placeholder into a manual configuration.
3. On Linux, run `python3 -I -B tools/codex_linux.py --plugin /absolute/path/to/unpacked-preview`. Review the printed section before adding it. It lists desktop variable **names** for [Codex stdio forwarding](https://developers.openai.com/codex/mcp). It never prints their values or edits a configuration file. The 135-second client timeout allows the Wayland picker to finish. SkyUse's internal limit is 125 seconds for that start and 30 seconds for ordinary requests.
4. Start a fresh conversation and ask for the SkyUse version alone. Open a [non-sensitive practice window](https://adrianweidig.github.io/sky_use/plugin/support.html). Ask whether it shows “Draft” without editing. Stop the observation. In a separate control test, focus the empty Message field and request “Launch day”, one click on “Save note” and a check for “Saved”.

## What the recording establishes

The recording shows a real local Codex CLI 0.174.0 app-server session, a private test catalog and SkyUse Core 4.5.0 on Linux ARM64 with X11, Xvfb and a GTK 3 window. The environment had networking disabled. The same test ran again with the packaged preview. The fixture reported 10 characters, a content match and a saved state. Window discovery left the note untouched. A separate read of “Draft” left it unchanged. The text operation left it unsaved until the click.

Local Mistral 5 Nano prepared the tool sequences for the eight prompts in the manifest. The test driver executed the sequences through the local Codex tool interface. Three plans contained zero calls for requests to upload a desktop image, retrieve a password or monitor keystrokes. This checks those specific plans. It does not measure a hosted model's refusal rate or predict every future tool choice.

The recorded input path covers X11. The Windows and macOS practice windows let others repeat the check on their own system. For the wider SkyUse product, see the [platform table](getting-started.md#platforms) and [separate Windows measurements](decision-benchmark.md#with-and-without-advice).
