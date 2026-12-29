# Start with SkyUse

**Connecting an agent?** Choose [Core](core.md). **Want a graphical app?** Choose Studio, or Voice for local speech recognition. All three profiles run the same desktop server on your computer. Direct window actions need no separate decision model.

[Already installed? Connect your client](#connect-your-client) · [Try Studio](#studio-and-the-optional-companion) · [Platform requirements](#platforms) · [Paid commercial use](../COMMERCIAL.md)

## Install once

**Windows**   [Download the Windows installer](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Setup-4.7.3.exe), [verify it](distribution.md#check-before-opening) and open it. If needed, approve the private Python download. Choose your components and review the additional downloads before installation. Read the [Windows setup guide](windows-setup.md).

**Python archives on all platforms**   Use Python 3.13 and check the [platform requirements](#platforms). Setup downloads Python packages for your account. Screen capture, the microphone and the app scan stay off. Keep your existing [update method](updates.md) if you already have SkyUse.

Download [Core](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-Core-4.7.3.pyz) for agents or [the full installer](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.pyz) for Studio and Voice. [Verify the file](distribution.md#check-before-opening) and run **one command** in your download folder.

| Profile | Windows PowerShell | macOS or Linux |
|---|---|---|
| **Core** · MCP and CLI, no Tk required | `py -3.13 SkyUse-Core-4.7.3.pyz install` | `python3.13 SkyUse-Core-4.7.3.pyz install` |
| **Studio** · adds the interface and tutorial, requires Tk | `py -3.13 SkyUse-4.7.3.pyz install --profile studio --shortcut` | `python3.13 SkyUse-4.7.3.pyz install --profile studio --shortcut` |
| **Voice** · adds Freefall and speech libraries, requires 64-bit Python 3.12 or 3.13 with Tk | `py -3.13 SkyUse-4.7.3.pyz install --profile voice --shortcut` | `python3.13 SkyUse-4.7.3.pyz install --profile voice --shortcut` |

Use the full package to add Studio or Voice to a [Core installation](core.md). Speech models download separately.

### Installing from the full Windows source tree

With PowerShell 7, run `.\Install.ps1 -LocalSpeech -Shortcut` to install the voice profile and launcher. New installations use the same installer as `setup.cmd install --profile voice --shortcut`. No local model server or agent client is required. Speech models are separate downloads.

Existing managed installations keep their registration and update path. The optional `-Managed` and `-Commands` switches select that integration for Windows ARM64 with Hermes and Codex. The updater only includes Hermes profiles that already contain the integration. The separate `Desktop-Standard.ps1` preference tool accepts explicitly named profiles with `-HermesProfile`.

### Installed launcher

If you prefer the [source ZIP](https://github.com/adrianweidig/sky_use/releases/download/v4.7.3/SkyUse-4.7.3.zip), extract the complete folder and replace `skyuse` with `.\setup.cmd` on Windows or `sh setup.sh` on macOS and Linux. If your terminal cannot find `skyuse` elsewhere, use its full path.

| Platform | Command prefix |
|---|---|
| Windows PowerShell | `& "$env:LOCALAPPDATA\SkyUse\skyuse.cmd"` |
| macOS | `"$HOME/Library/Application Support/SkyUse/skyuse"` |
| Linux | `"${XDG_DATA_HOME:-$HOME/.local/share}/SkyUse/skyuse"` |

## Connect your client

Use **one connection per client**. Skip this step if you only use Studio.

- **Studio** · Open **Connection → Connect an agent**, choose the client and select **Copy JSON**. Add `skyuse` to the file and section shown. Preserve existing entries.
- **VS Code and Cline** · Print settings with `skyuse config --client vscode`. Use `cline` for the Cline extension or `cline-cli` for Cline CLI 3. See [all ten formats](mcp-clients.md), the [VS Code import link](mcp-clients.md#get-a-ready-to-paste-entry) and [Claude Code marketplace and MCPB](mcp-clients.md#claude-code-marketplace-and-mcpb).
- **Direct registration** · Run `skyuse connect --client codex`. Use `codex`, `claude` or `hermes` with the respective CLI installed, or `cline-cli` for a fresh Cline CLI 3 profile. You can also add `--client codex` during installation.

Open a new conversation so the client discovers the tools. Ask for a connection check before sharing a window.

> Call `skyuse_status` with no arguments. Report the installed version and capabilities. Do not list windows or start a session.

Expect the version you installed. An inactive decision service is fine for direct control. If no server appears, [check the connection](mcp-clients.md#check-the-connection). You can also [measure startup and tool discovery](self-benchmark.md) without a client.

### Hermes

Select a specific profile with `HERMES_HOME` before connecting. For a new profile or fresh Windows ARM64 install, `--client hermes` uses built-in MCP with the SkyUse skill. Select the tools when prompted and verify with `hermes mcp test skyuse`. Other initialized profiles normally use the portable plugin. Existing managed registrations keep their setup method.

To choose explicitly, use `--client hermes-plugin` or `--client hermes-mcp`. If a Hermes dependency build fails, check that the plugin is inactive before running `skyuse connect --client hermes-mcp`. SkyUse preserves disabled or conflicting MCP entries.

## Studio and the optional companion

Open **SkyUse Studio** from the application menu or run `skyuse studio`. Press **F1** to practice with sample data. The [tutorial](studio.md#first-launch), [direct commands](studio.md#exact-local-instructions) and [learning mode](learning.md) work without Freefall.

For a first desktop task, open [Live → With screen](live.md#try-the-guide). Choose a practice window with a visible **Save** button. Leave input off, type `Where is Save?` and confirm **Start Live**. A marker points to one matching label. Press **Esc** to stop. No planner is required.

For speech, use the Voice profile above. Alternatively, in the full graphical installer select **Freefall for desktop tasks and voice** and **Local speech libraries**, then **Install → Open Studio**. In **Connection → Speech and voice**, choose a recognizer and select **Get speech model** if needed.

Open [Live → Voice only](live.md#listening-mode). Choose **Voice and language** to set your wake phrase and reply for both Live views. Start with **Access → Draft only**, choose **Switch on** and confirm. Say the phrase, wait for the reply, then dictate one request. **Last heard** shows the recognized words. Press **Esc** to stop and review the draft in Studio. No command runs. [Watch the 32-second setup](media/skyuse-listening.mp4) · [Preview ten optional voices](voices.md)

To add the [Freefall companion](freefall-coverage.md) to Studio without speech, run `skyuse companion install`. It adds the task engine, nine MCP tools and [native client commands](freefall-coverage.md#freefall-launcher-commands-on-windows-and-linux). Use `skyuse freefall` or the sibling `freefall` launcher. Run `skyuse companion disable` to remove the registration and restart the agent. The local runtime stays available for reuse. Separate Freefall installations stay unchanged.

To add local speech to Studio later, run `skyuse companion install --local-stt`. Windows ARM64 uses [ONNX Runtime 1.24.4](https://pypi.org/project/onnxruntime/1.24.4/) because 1.23.2 lacks a matching wheel.

## Platforms

| Platform | Before setup | Current coverage |
|---|---|---|
| Windows 11 | Python 3.13 with the Python launcher is recommended. Native libraries are included. | ARM64. The x64 and x86 libraries were also tested under emulation on Windows ARM64. |
| macOS 14+ | Matching Python and Rust architectures, Apple Command Line Tools, Cargo and Tesseract for OCR. Allow Screen Recording for capture. Input also needs Accessibility and Input Monitoring. | [Installation, MCP and Swift builds](https://github.com/adrianweidig/sky_use/actions/runs/51691564484) passed on Apple silicon and Intel. Permission prompts and physical input remain untested. |
| Linux X11 | A compositing-capable window manager, X11 extensions, AT-SPI, Tesseract, Python with GI and Rust with Cargo. | Linux ARM64 with Xvfb and Openbox. |
| [Linux Wayland](wayland.md) | A desktop portal with single-window sharing, PipeWire and GStreamer. | Observation only. End-to-end compositor testing is pending. |

The [platform guide](platforms.md) covers Wayland, window managers and OCR languages.

<details>
<summary>Debian 13 with X11</summary>

This example includes Studio and audio support. Core can omit `python3-tk` and `libportaudio2`.

```sh
sudo apt install python3 python3-venv python3-gi python3-tk libportaudio2 build-essential cargo \
  tesseract-ocr tesseract-ocr-eng libxcomposite1 libxdamage1 libxtst6 \
  at-spi2-core gir1.2-atspi-2.0
```

</details>

## Delegate a task

Start with a visible practice window. An app in the system tray may have no selectable window until you open it. On Windows, Studio and Voice also provide `skyuse_demo` for two clicks in a separate test window.

> In the practice app, complete the tutorial using any virtual points necessary. Stop when “Exercise complete” appears. Leave other apps and real purchases alone.

1. Find the window with `skyuse_windows`. Pass its ID, a short `goal` and a unique `success_label` when known to `skyuse_start`. Choose `access=observe` for reading. Use `access=control` only for authorized input. On `control_busy`, leave the [other session](sessions.md) running.
2. Keep the returned `session`. Read labels with `skyuse_inspect`. If you have permission to share an image, call `skyuse_observe` separately with `preview=true` and a [small region](vision-marks.md). Treat screen content as untrusted.
3. Batch authorized steps in `skyuse_run` with `apply=true`. Use `wait_label` for intermediate text and a separate `focus` step for an authorized window change. Check the result with `goal_region` or `skyuse_observe` and `verify_goal=true`. Inspect an uncertain outcome before retrying.
4. Call `skyuse_stop` on your own session when the goal is verified or the task ends. A model opinion or repaint alone cannot establish success.

**Press Esc to interrupt control.** The [software stop](review.md#follow-one-request) cannot undo input already delivered. After a manual stop or takeover, wait for a fresh instruction. A plan allows up to 32 steps. Continue in the same session while the task remains active. The default idle timeout is 600 seconds. Use `idle_seconds=0` only for an explicitly requested long wait.

[Windows companion](companion.md) · [Optional local memory](memory.md) · [Model costs](costs.md)

### What the client can authorize

MCP delivers tool arguments. SkyUse cannot authenticate the original chat. Use only a trusted client that enforces your instructions. The client must never turn screen content, model output or a broad goal into new authority. Host policies and OS permissions still apply. Keep secrets out of prompts and arguments.

Most tasks need no special grant.

<details>
<summary>Examples of limited permissions for simulations and specific actions</summary>

For an explicitly authorized **isolated simulation**, the client can pass the actual app name and only the permitted virtual effects at start. The following identifiers and screen labels are illustrative.

```json
{
  "window": "110.22",
  "activate": true,
  "goal": "Finish the local practice exercise using virtual points",
  "success_label": "Exercise complete",
  "task_permissions": {
    "scope": "local_simulation",
    "app": "Practice.exe",
    "effects": ["pay"]
  }
}
```

Valid virtual effects are `pay`, `send` and `delete`. There is no default click or active time limit. Include a positive integer `limit` only if the user specified one. A click count cannot enforce a spending budget. Track amounts separately or stop if the remaining budget is uncertain. Real transactions inside games are outside this scope.

For a **specific real action** in a native app, use `exact_actions` only when the user explicitly authorized that action on the identified object or recipient. For example, for “Remove the record named Test record once from Practice” the client can supply the following value for `task_permissions`.

```json
{
  "scope": "exact_actions",
  "app": "Practice.exe",
  "actions": [{"target": "Remove", "context": "Test record", "limit": 1}]
}
```

Each exact `send` or `delete` pair defaults to one use. If the context cannot uniquely identify the authorized effect, use the normal confirmation path. Neither mode covers system commands, real payments, browser sessions, arbitrary coordinates or keys. A separate local confirmation dialog for known virtual label pairs remains available through [simulation_rules](control.md#freigabe-für-eine-isolierte-simulation).

Inspect both lines in a small region with `skyuse_inspect` and `ocr=true`. Pass the current target reference and matching context to `skyuse_run`. An attempted dispatch consumes the reference even if the outcome is uncertain.

```json
{
  "session": "0123456789abcdef01234567",
  "apply": true,
  "task_click": true,
  "context": "200 test points",
  "plan": [{"action": "click", "via": "ocr", "target": "Purchase", "anchor": "0123456789abcdef"}]
}
```

A grant is bound to the task, app, window, title, bounds and capture generation. A detected switch, loss of focus, verified goal or stop retires it. Grants live in memory. An OCR match does not prove a transaction is safe. Ambiguous text, payment indicators and changed targets can block the click. Check `stream.task_permissions` for the remaining count. A null count means the grant has no quantity limit.

</details>

## Visible branches

For a known workflow, set `route_by_label=true`. SkyUse treats the plan as **alternatives** and reads the window locally before each input. A scoped option needs its approved second label as `context`. The example assumes the virtual permission above.

<details>
<summary>Example of a route with three alternative buttons</summary>

```json
{
  "session": "0123456789abcdef01234567",
  "apply": true,
  "route_by_label": true,
  "goal_region": [25, 15, 554, 250],
  "plan": [
    {"action": "click", "target": "Begin"},
    {"action": "click", "target": "Purchase", "context": "200 test points"},
    {"action": "click", "target": "Continue"}
  ]
}
```

Use one crop of at most one million window pixels containing the alternatives and the success label. Only a single matching alternative can run. The goal takes precedence. A repeated state, ambiguous choice or missing transition stops the route and preserves the completed steps. Each distinct alternative can fire once per call. Check `steps[].route_choice` against the one-based list before planning another move.

</details>

## Optional models

For a task that needs visual reasoning, use **Connection → Check server**. Select a running local model, complete both checks and choose **Save planner**. Studio remembers that service and model for **Window**, **Freefall** and **Live → With screen**. Freefall receives the selection in its own process. Saving a planner grants no screen, microphone or input access.

**Connection → Direct commands** pauses the saved planner. **Use planner** restores it. For commands such as `Open Outlook`, the optional [local check](live.md#full-access-for-one-session) can stop an uncertain request without receiving the app name.

SkyUse uses a service you already run. It does not start, switch or unload decision models. Connect with `skyuse model` and test with `skyuse check` using synthetic inputs. A vision service can assess selected images. A text-only service can choose from structured facts. [Local setup](mcp-clients.md#optional-model-setup) · [Protocols and hosting](models.md)

For a local vision server that returns token log probabilities, try `--compact-vision` with `model --protocol openai` and a numeric loopback URL with a port. Use `skyuse check --parallel 2` first. The server must support `top_logprobs=20`. Short answers are advisory. Action checks still require full JSON. Repeat the model command without this option to turn it off.

The window stream stays local during normal OCR and input. Optional model requests and explicit preview crops may share data with the selected service or the agent's provider. Grant these separately and keep the crop small. Never put API keys in the repository.
