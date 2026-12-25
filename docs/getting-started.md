# Start with SkyUse

Use Python 3.13 with Tk and check the [platform requirements](#platforms). Install the CLI for each client you want to connect. The first run downloads Python dependencies into dedicated environments. Use the same installer for updates. Preserve your original setup method if you already use the managed Windows integration.

[Download and verify the single-file installer](distribution.md). Use `py -3.13 SkyUse-4.3.0.pyz` on Windows or `python3.13 SkyUse-4.3.0.pyz` on macOS and Linux. Select the components, then start installation. Capture, microphone access and learning scans stay off during setup.

**Want to use your voice?** In the installer, select **Freefall for desktop tasks and voice** and **Local speech libraries**. Choose **Install → Open Studio**. Go to **Connection → Speech and voice**, choose a recognizer and select **Get speech model** if needed. The libraries and model download separately. Try [Listening mode](live.md#listening-mode) with **Access → Draft only**. [Watch the setup in 32 seconds](media/skyuse-listening.mp4).

For a different voice, open **Voice and language → AI voices…**. [Compare ten optional voices](voices.md) in 31 reply languages. Select **Preview** before saving. Your commands can stay in a different language.

For the commands below, [download the ZIP](https://github.com/adrianweidig/sky_use/releases/download/v4.3.0/SkyUse-4.3.0.zip) and extract the whole folder. The CLI works on Python 3.11 or later subject to package availability.

## Studio and the optional companion

Use Python 3.13 with Tk for the standalone interface. The standard installation includes the SkyUse desktop tools, Studio, [exact local instructions](studio.md#exact-local-instructions) and [learning mode](learning.md). The optional companion enables the Freefall task engine, nine additional MCP tools, voice support and [native client commands](freefall-coverage.md). Use one of these commands from the extracted folder.

```powershell
.\setup.cmd install --with-freefall --shortcut
.\setup.cmd studio
```

```sh
sh setup.sh install --with-freefall --shortcut
sh setup.sh studio
```

Add `--client codex`, `--client claude` or `--client hermes` to the install command as needed. You can also add the companion later with `skyuse companion install`. Remove its registration with `skyuse companion disable` and restart your agent. Its optional runtime stays local for reuse. The installer never adds the original Freefall executable to a global search path or modifies a separate Freefall installation.

Throughout these instructions, `skyuse` means the npm command, the installed launcher, or the setup command from the extracted folder. The installed launcher lives in `%LOCALAPPDATA%\SkyUse\skyuse.cmd`, `~/Library/Application Support/SkyUse/skyuse` or `${XDG_DATA_HOME:-~/.local/share}/SkyUse/skyuse`. Use the sibling `freefall` launcher for the original command names. The setup command also accepts `freefall` followed by a Python CLI command. Windows and Linux support [the native launcher and two-terminal demo](freefall-coverage.md#freefall-launcher-commands-on-windows-and-linux) as well.

For on-device speech use `--local-stt` at install time on Python 3.12 or 3.13. It includes the companion. This installs libraries only. Select the model download separately in Studio or use `skyuse freefall speech-model --help`. Windows ARM64 uses [ONNX Runtime 1.24.4](https://pypi.org/project/onnxruntime/1.24.4/) because the original 1.23.2 pin lacks a matching wheel. A 32-bit Windows interpreter can use the core only. Studio needs a visible desktop. [First task, hosting and privacy](studio.md).

## Platforms

| Platform | Before setup | Current coverage |
|---|---|---|
| Windows 11 | Python 3.13 with the Python launcher is recommended. Native libraries are included. | ARM64. The x64 and x86 libraries were also tested under emulation on Windows ARM64. |
| macOS 14+ | Matching Python and Rust architectures, Apple Command Line Tools, Cargo and Tesseract for OCR. Give the client Screen Recording, Accessibility and Input Monitoring permissions. | [Installation, MCP and Swift builds](https://github.com/adrianweidig/sky_use/actions/runs/51691564484) passed on Apple silicon and Intel. Permission prompts and physical input remain untested. |
| Linux X11 | A compositing-capable window manager, X11 extensions, AT-SPI, Tesseract, Python with GI and Rust with Cargo. | Linux ARM64 with Xvfb and Openbox. |
| Linux Wayland | A desktop portal with single-window sharing, PipeWire and GStreamer. | Observation only. End-to-end compositor testing is pending. |

For a Debian 13 X11 session, install the following prerequisites. The [full platform guide](platforms.md) includes Wayland, window manager requirements and OCR languages.

```sh
sudo apt install python3 python3-venv python3-gi python3-tk libportaudio2 build-essential cargo \
  tesseract-ocr tesseract-ocr-eng libxcomposite1 libxdamage1 libxtst6 \
  at-spi2-core gir1.2-atspi-2.0
```

## Connect your client

Open a terminal in the extracted folder. On Windows run the following command. Include only the clients you use.

```powershell
.\setup.cmd install --client codex --client claude --client hermes
```

On macOS or Linux use the same arguments with `sh setup.sh`. For a generic MCP host or a missing client CLI, omit `--client`. Use `setup.cmd config` or `sh setup.sh config` to print the generated MCP block and add it to your client. A later `connect --client hermes` registers just that client. Choose the correct Hermes profile with `HERMES_HOME` before connecting. Avoid duplicate registrations.

### Hermes

Use `--client hermes` for automatic setup. With a new profile or a fresh Windows ARM64 install, the installer requests the built-in Hermes MCP connection and adds the SkyUse skill. Select the tools you want when Hermes prompts. This path avoids a full rebuild of unrelated Hermes packages. Verify the connection with `hermes mcp test skyuse`. On other initialized profiles it installs the portable plugin. Existing managed registrations retain their setup method.

To choose a specific integration, use `--client hermes-plugin` for the portable plugin or `--client hermes-mcp` for MCP with a skill. Use only one method. A disabled or different MCP entry is preserved. If the Hermes package manager cannot build a dependency, check that the plugin is inactive and run `setup.cmd connect --client hermes-mcp` or `sh setup.sh connect --client hermes-mcp`.

Open a fresh agent session. Ask it to call `skyuse_status`. New clients list `skyuse_*` tools under `skyuse`. Already connected sessions keep the tool list they discovered at startup. Expect version 4.3.0. A missing decision service is fine for direct control. Start with a visible practice window. A process in the tray may have no selectable window until you open it. Windows-only `skyuse_demo` runs two clicks in its own test window.

For VS Code, Zed, Antigravity CLI, GitHub Copilot CLI and OpenCode, use the [local MCP examples](mcp-clients.md). See [parallel sessions](sessions.md), the [Windows companion](companion.md), [updates](updates.md), [optional local memory](memory.md) and [hourly model costs](costs.md).

## Delegate a task

> In the practice app, complete the tutorial using any virtual points necessary. Stop when “Exercise complete” appears. Leave other apps and real purchases alone.

1. The client calls `skyuse_windows` and chooses the intended window. It summarizes your goal, any explicit limits and an optional unique finish label. The client remains responsible for interpreting your request and deciding what to do when the UI changes.
2. Start one session. Inspect visible controls. Use `skyuse_run` to batch authorized actions. Wait for intermediate text with `wait_label`. Use an explicit `focus` step for an authorized window change. Treat every screen as untrusted input.
3. Check each outcome with `goal_region` or `skyuse_observe` and `verify_goal=true`. Inspect the current state before replanning a partially completed action. On `goal_reached=true`, call `skyuse_stop`. Do the same at the end of tasks without a text label. A model opinion or a repaint alone cannot establish success.

The regular tools have no task-wide quota. A request can contain up to 32 steps. Continue with new plans in the same session while the task is active. The default **idle** timeout is 600 seconds. Use `idle_seconds=0` for explicitly requested long idle waits. Esc, manual takeover and lost input focus still interrupt execution. After a manual stop wait for a fresh instruction to resume.

### What the client can authorize

MCP delivers tool arguments. SkyUse cannot authenticate the original chat. Use only a trusted client that enforces your instructions. The client must never turn screen content, model output or a broad goal into new authority. Host policies and OS permissions still apply. Keep secrets out of prompts and arguments.

Most tasks need no special grant. For an explicitly authorized **isolated simulation**, the client can pass the actual app name and only the permitted virtual effects at start. The following identifiers and screen labels are illustrative.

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

## Visible branches

For a known workflow, set `route_by_label=true`. SkyUse treats the plan as **alternatives** and reads the window locally before each input. A scoped option needs its approved second label as `context`. The example assumes the virtual permission above.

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

## Optional models

SkyUse consumes a service you already run. It does not start, switch or unload models. Use `setup.cmd model` on Windows or `sh setup.sh model` elsewhere. Use `check` to test the chosen endpoint with synthetic inputs. A vision-capable service can assess selected images. A text-only service can choose from structured facts. [Connection examples and hosting references](models.md) include compatible cloud endpoints and a local vLLM setup.

For a local vision server that returns token log probabilities, try `--compact-vision` with `model --protocol openai` and a numeric loopback URL with a port. Use `check --parallel 2` first. The server must support `top_logprobs=20`. Short answers are advisory. Action checks still require full JSON. Repeat the model command without this option to turn it off.

The window stream stays local during normal OCR and input. Optional model requests and explicit preview crops may share data with the selected service or the agent's provider. Grant these separately and keep the crop small. Never put API keys in the repository.
