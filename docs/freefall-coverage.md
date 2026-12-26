# Freefall inside SkyUse

SkyUse includes the [Freefall 0.3.2 source tree at 23c2f77](https://github.com/walidboulanouar/freefall/tree/23c2f77a6c980ef8a0a006e224c8325723bce5bb) under the [Freefall contributors' MIT license](../vendor/freefall/LICENSE). Its Python planner, native clients and protocol remain available alongside SkyUse's original window controls. Run `skyuse companion install` to enable it after installing SkyUse. For on-device speech on Python 3.12 or 3.13, use `skyuse companion install --local-stt`. Model weights and hosted accounts are separate.

The [0.3.2 maintenance release](https://github.com/walidboulanouar/freefall/releases/tag/v0.3.2) adds confirmation checks for payment and permission dialogs, keyboard focus changes and clicks when the target is unknown. We combined these changes with the [existing client fixes](https://github.com/walidboulanouar/freefall/tree/3e3ff81aa4eb66c88b6e5cfe7e66a194e7bd8209). The historical pull request ledger below keeps its original base and dates. Use the [pin](../tools/freefall/pin.json) for the current upstream baseline and the [integration notes](../vendor/freefall/SKYUSE.md) for SkyUse changes.

## Choose a way to work

| You want to… | Start here | What happens |
|---|---|---|
| Work without a chat client | [SkyUse Studio](studio.md) | Choose a task, a crop, an optional confirmation line or the local application index. |
| Connect the Freefall planner to SkyUse's input path | `skyuse pilot --help` | Read a limited window region and check the target before each input. A direct command works without a planner. |
| Keep using an existing Freefall command | `skyuse freefall run --help` | The installed `freefall` launcher also accepts the original commands. `skyuse run`, `serve`, `doctor`, `models`, `notes`, `replay`, `bench`, `speech-model` and `update` are direct aliases. |
| Try a fixture on Windows or Linux | `skyuse native --fake --text "demo"` | Uses a synthetic window, simulated input and a scripted local planner. Leave `--brain` unset for this test. |
| Use the Mac menu bar, voice or visual guidance | `skyuse app build`, then `skyuse app open` | Builds the Swift app for this Mac and starts onboarding. Pick Demo for a first look. |
| Connect an MCP host to Freefall | `skyuse freefall mcp` | Exposes the nine `freefall_*` tools. The connected app determines which actions are available. |
| Let an agent control a window toward a goal | [SkyUse desktop controls](getting-started.md#delegate-a-task) | Use the `skyuse_*` tools for scoped actions, OCR, image regions and feedback. Keep a single active controller on each target. |

**Dry-run controls input. It can still capture the screen and contact the configured models.** For a screen-free first check, use a help command, the fixture above or the first-look demo on the Mac. The native clients disclose recipients before their first real frame. A terminal session without `--text` on Windows or Linux only checks the connection.

## Platform matrix

The table describes the implemented interfaces in this revision. It distinguishes the upstream previews from the SkyUse drivers. Availability on a particular machine also depends on OS permissions, local packages and the selected model.

| Interface | Capture and controls | Voice and guidance | Stop and limits |
|---|---|---|---|
| [Mac menu bar](../vendor/freefall/app/Sources/FreefallApp) | ScreenCaptureKit, multiple displays, private app capture, Accessibility, background input and opt-in Drive | Push to talk, Live conversation, written or spoken replies, Guide with an animated pointer and drawings | Press Esc twice within one second. In Drive, physical input takes over. Background lets you work elsewhere. |
| [Mac headless client](../vendor/freefall/app/Sources/freefall-client) | `skyuse app client doctor` or `connect`. Also offers accessibility inspection, event plans, fixture tools and an optional overlay. | Live can see frames in a headless connection. Use the menu bar app for Live microphone audio. | Local `act` refuses Drive. Connected input requires the relevant consent and permissions. |
| [Windows Rust preview](../vendor/freefall/clients/windows/README.md) | Windows Graphics Capture, private application composite, UI Automation and targeted background messages | Text tasks, dry-run, Guide protocol and private Background. No Swift overlay or microphone in this client. | Double Esc. Elevated windows can interfere with hooks. Background requires `--private APP` and has limited keyboard shortcuts. |
| [Linux X11 Rust preview](../vendor/freefall/clients/README.md) | X11, RandR, Composite and Damage, AT-SPI for a bound process | Same headless task modes. Background uses accessibility actions and text, with no arbitrary coordinate input. | Double Esc, Ctrl+C or `skyuse native stop`. Check the stop methods printed at startup. |
| [Linux Wayland Rust preview](../vendor/freefall/clients/linux/src) | ScreenCast portal and PipeWire. Private capture uses the selected window. AT-SPI supports background actions where available. | The portal and compositor decide which sources and shortcuts are available. | The printed portal shortcut or `skyuse native stop`. A portal window choice carries no independent process proof. Password-manager window masking is unavailable here. |
| [Python CLI](../vendor/freefall/src/freefall/cli.py) | Local desktop loop on macOS and Windows. Dry-run by default, `run --live` requests real input. Use the Rust client for Linux desktop operations. | Typed input, optional microphone or WAV. `run --live` is distinct from conversational **Live**. | Double Esc or Ctrl+C. The run loop has its own `--max-turns` setting. A success exit code can include a question or a turn limit. Check the reported outcome. |
| [SkyUse desktop tools](platforms.md) | SkyUse window streams, keyboard, mouse and goal checks on supported systems. Its Wayland driver is observation-only. | Agent-directed operation with optional local decision support. | Esc, manual takeover and window checks. A SkyUse grant stays within its session. |

The upstream [headless Rust runner](../vendor/freefall/clients/core/src/runner.rs) rejects Drive and requires a private target for Background. It denies confirmation prompts. Its `open` command is limited to planning in dry-run. Use a supported SkyUse desktop session for cross-window foreground work. Switching controllers requires checking the current result first. A pending action can already have reached the application.

### Build and connection details

- **macOS 14+** needs Swift 6, Apple Command Line Tools and a compatible Python environment. Upstream targets Apple silicon. SkyUse's [hosted builds on Apple silicon and Intel](https://github.com/adrianweidig/sky_use/actions/runs/51691564484) both produced an ad-hoc signed app, fixture and Swift client. Native dependencies still vary by platform. Run `skyuse app status` for the expected bundle location. The [builder](../scripts/skyuse_mac_app.py) stages the sources privately, binds the companion interpreter and signs locally with an ad-hoc identity. `build` reuses a matching verified bundle. `build --rebuild` forces a fresh signature and may require granting Screen Recording, Accessibility, Input Monitoring or Microphone access again. The standalone app's signing keychain and `brain.json` remain unchanged.
- **Windows and Linux** use `skyuse native build` or build on first run. The companion needs 64-bit Python on Windows. Cargo needs its dependencies available. `--offline` works with a populated cache. For Wayland, build with `--pipewire` and install the PipeWire development headers and Clang. A Linux client can request smaller frames with `--max-width 1280`. Use a visible, non-sensitive practice app for a first private session.
- **Connecting a client** uses the [v1 protocol](../vendor/freefall/protocol). A launcher-owned local service verifies the paired client before use. To manage the service yourself, use `skyuse freefall serve --only-named-hosted` and an explicit `--brain ws://127.0.0.1:8765/v1/session` on the native client. Check the displayed recipient. A service you launched separately has a different trust relationship and needs its own credentials.
- **Updating** the managed Mac bundle follows the SkyUse release and `skyuse app build`. The Mac app can check upstream releases. It directs you to update SkyUse when a newer standalone DMG is available. The [upstream updater](../vendor/freefall/src/freefall/update.py) and standalone packaging scripts remain in the source snapshot.

### Freefall launcher commands on Windows and Linux

Use the [installed launchers](getting-started.md) from their own directory. Each line also works with `skyuse freefall` in place of `freefall`. Python commands such as `run`, `serve`, `models`, `--help` and `--version` keep their original meaning. Use `freefall client --help` for native flags. Building the native client initially requires Cargo.

| Invocation | Behavior |
|---|---|
| `freefall` | Native connection check without a task. |
| `freefall --fake --mode dry-run --text hi` | Simulated desktop and local scripted model in a single process group. |
| `freefall --text "Describe the toolbar"` | Native client with a private local coordinator by default. Check the recipient disclosure before sharing frames. |
| `freefall brain --provider fake:demo --decider local` | Starts a separate server on 127.0.0.1. Leave this terminal open for the next command. |
| `freefall client --fake --mode dry-run --text hi` | In a second terminal, connects to the selected local server on port 8765. Check for `ok=true`. Press Ctrl+C in the first terminal when done. |
| `freefall stop` | Linux stop request. On Windows, press Esc twice. |

These are compatible with the [upstream Linux entry points](https://github.com/walidboulanouar/freefall/blob/23c2f77a6c980ef8a0a006e224c8325723bce5bb/clients/linux/packaging/AppRun) with one deliberate difference. A normal one-shot run creates a private connection even if another service is listening on port 8765. Use `client` or an explicit `--brain ws://127.0.0.1:8765/v1/session` to attach to a server you control. The aliases leave the native client's consent and mode restrictions in place. On macOS use `skyuse app client` for the Swift client.

## Capability map

| Area | How it works | Owning source |
|---|---|---|
| Planning and feedback | A ring keeps recent timestamped frames. Change detection and a heartbeat reduce duplicate frames. After dispatch, the planner gets recent results, current state and held inputs. A capture stream can feed selected images to ordinary models. Live uses a separate realtime session. | [Capture](../vendor/freefall/src/freefall/capture) · [Planner](../vendor/freefall/src/freefall/brain/loop.py) |
| Streaming actions | Each complete line enters ordered checks while more text arrives. The parser accepts mouse and keyboard actions, inspect, wait, open, copy, element references, point, notes, tasks, speech, drawing and completion. The receiving client enforces its supported subset. | [Grammar](../vendor/freefall/src/freefall/commands.py) · [Dispatcher](../vendor/freefall/src/freefall/server/dispatch.py) |
| Short commands | The session recognizes simple scrolling, tabs, zoom, key combinations, clicks, text, opening and repeat requests locally. Execution still follows the command checks and mode. | [Instant commands](../vendor/freefall/src/freefall/instant.py) · [Link handling](../vendor/freefall/src/freefall/open_links.py) |
| Element targeting | Recheck a numbered element before acting. Live resolves descriptions against accessibility information first, then a configured visual model. The optional Dexter server handles a single pointer request for one app. | [Elements](../vendor/freefall/src/freefall/elements.py) · [Live target resolver](../vendor/freefall/src/freefall/live/resolve.py) · [Dexter](../vendor/freefall/src/freefall/point) |
| Conversation | The voice path segments audio and evaluates partial transcripts. Live can interrupt speech and ongoing actions and delegate a longer task. The tools are `act`, `find`, `check`, `say`, `draw` and `task`. | [Audio](../vendor/freefall/src/freefall/audio) · [Live tools](../vendor/freefall/src/freefall/live/agent.py) |
| Mac interaction | Onboarding, shortcuts, speed, selected microphone, spoken replies, assistive pointer tolerance, countdowns, history, answer copying and insertion, private sharing, diagnostics and optional login launch. Guide supports markers, strokes, shapes, labels and answer cards. | [Settings](../vendor/freefall/app/Sources/FreefallApp/SettingsView.swift) · [Overlay](../vendor/freefall/app/Sources/FreefallClient/UI) |
| Tasks and context | Session task IDs, queues, notes, earlier tasks, named routines supplied by capable clients, replay and optional memory. A question can end a task with `needs_input`. Per-app notes are available through `skyuse freefall notes`. | [Sessions](../vendor/freefall/src/freefall/server/session.py) · [Routines](../vendor/freefall/src/freefall/server/routines.py) · [App notes](../vendor/freefall/src/freefall/app_notes.py) |
| Checks and measurements | `doctor` reports setup. `replay` reads local timing logs. `bench` measures capture and optional model latency. `skyuse app bench` runs the Mac comparison with the built client and fixture. This starts real windows and may contact providers. | [Timing](../vendor/freefall/src/freefall/clock.py) · [Mac benchmark](../vendor/freefall/src/freefall/bench_live.py) · [Upstream results](../vendor/freefall/BENCHMARKS.md) |

### Models and speech

| Role | Choices | Boundary |
|---|---|---|
| [Planner](../vendor/freefall/src/freefall/providers) | OpenAI Responses or Realtime, Anthropic, Gemini including Live and Computer Use, OpenRouter, Vercel, DeepSeek, Ollama, LM Studio, vLLM and compatible endpoints. A local signed-in Codex CLI can provide the ChatGPT route. | `--provider vendor:model` selects an adapter. Model access, image support and tools vary. `models --provider openrouter` and `models --provider vercel` list catalogs. |
| [Decision](../vendor/freefall/src/freefall/decide) | Local heuristic, OpenAI or Gemini Decisions, structured provider output, TypeSafe Jev, text-only Nemotron and the [SkyUse adapter](../scripts/skyuse_decision_bridge.py). | Select `--decider skyuse` for an already configured local endpoint. A readiness loss or identity change retires that binding. Only an image-capable endpoint can answer a frame-only question. |
| [Speech recognition](../vendor/freefall/src/freefall/audio/stt.py) | OpenAI, Groq, DeepSeek, Gemini, compatible services, loopback Whisper or local ONNX models. `--stt-language de` provides a German language hint. | The CLI microphone requires the voice dependencies. `--voice-file` accepts a 16-bit WAV. Local speech recognition keeps audio local while the selected planner can still receive text and images. |
| [On-device speech](../vendor/freefall/src/freefall/audio/local_speech.py) | `parakeet:v3`, `canary:180m-flash`, `whisper:small`, `whisper:turbo`. Use `skyuse freefall speech-model status`, `install` or `remove` with a model ID. | Requires the optional local speech runtime on Python 3.12 or 3.13 and compatible wheels. Downloads are explicit and checksum-checked. Local-only speech mode disables Live streaming. |
| [Live](../vendor/freefall/src/freefall/live) | Gemini Live, Gemini Duplex, OpenAI Realtime, experimental Qwen Omni and a fake backend. Spoken replies in the Mac app can use the system voice or OpenAI. | Opt in separately. The Live provider can receive continuous audio and selected screen frames. Qwen Omni is experimental and absent from the app's model picker. |

SkyUse Studio also offers [on-device dictation](studio.md#dictate-a-task-without-sharing-the-screen) before a window or native task. It uses Freefall's local recognition, speech detection and stop words. Dictation produces an editable draft without a screen session.

### MCP and privacy

Installing the companion also exposes the Freefall tools through SkyUse in a new agent session. Avoid registering both routes twice. `skyuse companion disable` disables the additional integration for future sessions and preserves its data.

The [Freefall MCP server](../vendor/freefall/src/freefall/mcp/__init__.py) supports stdio and local HTTP with a bearer token. A connection to an active service can use that client's current mode. With no connected app, the local session is dry-run only. `freefall_observe` returns a screen image to the MCP caller. Use the original SkyUse inspection tools for a bounded region when sharing the full view is inappropriate.

| Task | MCP tools |
|---|---|
| Read and assess | `freefall_observe`, `freefall_decide` |
| Start and follow work | `freefall_run_task`, `freefall_task_status`, `freefall_tasks` |
| Send checked commands or delegate one pointer step | `freefall_act`, `freefall_point` |
| Interrupt or change idle mode | `freefall_stop`, `freefall_set_mode` |

The [safety gate](../vendor/freefall/src/freefall/safety) checks actions, destinations and confirmations. Screen text and prior notes do not grant permission. The Mac app uses a dedicated Keychain service for saved provider keys. Freefall-compatible config, memory, notes and cached speech models can still be shared with a standalone installation. Review the configured planner, decider, speech and pointer endpoints independently. Private capture reduces exposure. Browser password-manager popups and sensitive content inside an allowed window can remain visible.

## Scope of the source comparison

The pinned tree has 812 tracked paths. This snapshot carries 768 of them, including all upstream files in `src/` (113), `app/` (218), `clients/` (120), `protocol/` (2), `scripts/` (16) and `benchmarks/` (15). It retains 255 of the 271 files in `tests/`. Sixteen optional voice recordings are [excluded from redistribution](../LICENSES.md). The remaining omissions are promotional assets, site deployment metadata and repository administration. Website text and build definitions used as test fixtures are included. The [provenance check](../benchmarks/freefall_manifest.py) compares the snapshot with the pinned checkout. The release packaging targets in the [upstream changelog](../vendor/freefall/docs/release-notes/v0.3.2.md) are distinct from SkyUse's own installers.

The [Mac integration tests](../test/test_mac_app.py) exercise source staging, interpreter binding, app selection, fixture paths and failure handling with mocked native tools. The [hosted compatibility workflow](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml) exercises Swift compilation and ad-hoc signing. Permission prompts, live microphone sessions and background input still need a physical Mac.

The Rust client ran on Windows ARM64. Its private Background test used the real Win32 fixture and UI Automation with a scripted planner. The fixture received the typed text and button invocation. SkyUse Pilot separately controlled a real neutral test window using a local vision planner and a text decider. The window recorded one accepted click, and a separate OCR read confirmed the target state. Linux ARM64 checks included a PipeWire build and an X11 exercise with GTK, Xvfb and AT-SPI. The Windows x86 and x64 and Linux x64 Rust checks covered compilation. They do not establish end-to-end control on those machines. A physical Wayland session still needs testing. Upstream timing tables are reference measurements. Comparing speeds requires the same hardware, input and success criterion.
