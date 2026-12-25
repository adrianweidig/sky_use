# Linux client coverage

This index maps [Freefall issues and proposals](https://github.com/walidboulanouar/freefall/issues) to the SkyUse implementation. The IDs identify related reports and PRs. A row documents only what the cited checks establish.

## A private client for MCP

For a local test, use an unused loopback port and an open, disposable application. Start these commands in separate processes under the same OS user. Replace `APP` with a process name or `pid:1234`. The third command is the stdio process your MCP host launches.

```sh
skyuse freefall brain --provider fake:demo --decider local --stt off --port 18765
skyuse native --brain ws://127.0.0.1:18765/v1/session --private APP --stay 120
FREEFALL_PORT=18765 FREEFALL_MCP_REQUIRE_CLIENT=1 skyuse freefall mcp
```

The scripted provider permits testing without an inference service. The second command defaults to a dry run. Add `--mode background` only to authorize supported accessibility actions. On Linux, add `--window-title 'Exact title'` to share controls from exactly one matching window. This mode sends a blank image and checks the process and window identity again before acting. A rename, closure or ambiguous match stops the operation. Control labels may still contain private text.

`--stay` requires an explicit loopback brain, a private target, a working stop monitor and a positive duration. It does not submit a task or enable Drive. The screen refreshes periodically and after actions. Stop with `skyuse native stop` on Linux, the shortcut printed by the client, or two Esc presses on X11 or Windows. Stop the separately started brain in its own terminal when finished.

With `FREEFALL_MCP_REQUIRE_CLIENT=1`, losing the client ends access instead of starting another local desktop session. If a new frame has not arrived within 350 ms of an observation following an acknowledged action, retry **observe**. Never repeat the action solely because its result is late.

## Implementation and evidence

SkyUse 4.1.1 reads video dimensions from both older GStreamer bindings and the scoped structure returned by GStreamer 1.26.2 with Python overrides. Its first-frame deadline begins after window selection. A stationary window can stay quiet after the first frame.

The [two-source check](../benchmarks/pipewire/README.md) runs Python and Rust against actual PipeWire streams in an isolated Linux guest. In the ARM64 runs, the selected blue stream ended while red continued. Neither client delivered a red image. A separate portal close cleared the Python feed while the source was active. Hardware, desktop consent prompts and modifier-only formats remain separate checks.

| Reports and proposals | Behavior in this tree | Relevant checks |
|---|---|---|
| #1884 | Linux and Windows share the Rust command parser with the planner. The wire path preserves literal text and maps key names for the actual client. Element commands still require the current client table. | [Wire parser](../vendor/freefall/clients/brain/lines/tests/wire.rs), [session](../vendor/freefall/clients/core/tests/session_fake.rs), [Python key parity](../vendor/freefall/tests/test_rust_key_aliases.py) |
| #2371 | A one-byte Niri size marker is accepted only for negotiated linear DMA-BUF frames with enough verified file space. Reversed rows, empty buffers and corrupt chunks cannot supply a cached image. | [PipeWire layout tests](../vendor/freefall/clients/linux/src/pw.rs) use a synthetic buffer and a temporary file descriptor. A physical Niri compositor remains untested. |
| #2608 | [Remembering a portal selection](linux-dbus.md#remember-a-portal-choice) requires an explicit per-run opt-in and a compatible portal. Declining a picker ends the request. | [Private D-Bus tests](../vendor/freefall/clients/linux/src/portal_dbus/isolated.rs), [scope and storage](../vendor/freefall/clients/linux/src/restore.rs) |
| #1510, #1685, #2850, #2868 | A bounded client supplies controls to MCP. The window option limits reads and actions to one AT-SPI window. | [Rust to GTK through MCP](../vendor/freefall/clients/linux/fixtures/stay_session.py), [freshness and disconnection](../vendor/freefall/tests/test_skyuse_mcp_desktop.py), [CLI](../test/test_freefall_aliases.py) |
| #325, #974 | With malformed numeric settings, `doctor`, `run` and `serve` identify the setting and return exit code 2. Shutdown cancels an outstanding local observation and closes the client connection. | [Configuration](../vendor/freefall/tests/test_config_errors.py), [shutdown during observe](../vendor/freefall/tests/test_shutdown_control.py) |
| #1084, #1594, #2269 | Browser-only shortcut phrases recognize Tor Browser and Mullvad Browser. The [local platform](../vendor/freefall/src/freefall/platforms.py) determines shortcut and confirmation rules when no client names its own platform. On Linux this includes Ctrl+W and Ctrl+Q. | [Browser names and launchers](../vendor/freefall/tests/test_instant_browser_only.py), [platform behavior](../vendor/freefall/tests/test_platform.py) |
| #166, #2000 | In the voice-file CLI a failed transcription exits with code 3 and silence with code 1. Early exits and normal completion each close telemetry and task storage once. | [Synthetic WAV and HTTP replies](../vendor/freefall/tests/test_voice_file_stt_errors.py), [resource cleanup](../vendor/freefall/tests/test_voice_exit_closes.py) |
| #1778, #2045 | The Rust client names Google for both Gemini Decision and Duplex. At session creation a local planner and checker can report `screen_local=true` with hosted speech. Selecting a hosted planner or checker sets it to false. | [Rust recipient test](../vendor/freefall/clients/core/src/disclosure.rs), [protocol assertions](../vendor/freefall/tests/test_screen_local_2045.py). The visible macOS indicator requires a separate check. |
| #2321 | With `--only-named-hosted` an unnamed hosted speech default becomes `off`. A ready local recognizer can serve as a fallback. Automatic primary selection remains open. To select a ready local model up front, pass its exact name to the brain, for example `--stt parakeet:v3`. | [Speech selection](../vendor/freefall/src/freefall/safety/egress.py), [fallback order](../vendor/freefall/tests/test_speech_fallback.py), [recognition status and errors](../vendor/freefall/tests/test_ptt_overlay_fits.py) |
| #1142, #1729 | AT-SPI tries the untranslated action name before consulting localized labels. Frame resizing respects the 16 million pixel ceiling even when the width option allows 7,680 pixels. | [Translated actions](../vendor/freefall/clients/linux/src/atspi.rs), [ultrawide and portrait cases](../vendor/freefall/clients/linux/src/pixels.rs) |
| #2113, #2867 | Linux Background requests control IDs. A refused pointer command can return element-only feedback. A missing control never authorizes switching to Drive. | [Recovery tests](../vendor/freefall/tests/test_background_recovery.py), [dispatch](../vendor/freefall/src/freefall/server/dispatch.py) |
| #2033 | After a scroll, a fully parsed answer and completion line or a single question can still reach the user when the verification result arrives. An unfinished stream, a mixed action or an interruption cannot release a stale reply. | [Held-turn tests](../vendor/freefall/tests/test_skyuse_held_reply.py) |
| #2112, #2287, #2364, #2408, #2597, #2606, #2708, #2801, #2943 | GTK 4 shadows and popovers, EWMH titles, AT-SPI actions and partial tables. A field without EditableText declares `can_type: false`. No blind insertion. | [GTK 3 and 4](../vendor/freefall/clients/linux/tests/xvfb_e2e.rs), [AT-SPI](../vendor/freefall/clients/linux/src/atspi.rs), [planner](../vendor/freefall/tests/test_elements.py) |
| #793, #1225, #1733, #2353, #2225, #2534, #2921, #2944, #3032 | Frame errors surface to the caller. Limit capture width with `--max-width`. Bounded geometry history supports slow planners. Cached frames retain their capture time. Dry runs omit typed content from status output. | [Session fixtures](../vendor/freefall/clients/core/tests/session_fake.rs), [CLI](../vendor/freefall/clients/core/src/runner.rs), [width parsing](../vendor/freefall/clients/linux/src/lib.rs) |
| #820, #2297, #2381, #2392, #2403, #2417, #2811, #2935, #2960, #2991 | Wayland checks build support first. The client reports the selected shortcut, handles stale restore tokens and stops on a lost stop channel. Keep the terminal stop command available when a desktop refuses shortcut registration. | [Private D-Bus tests](../vendor/freefall/clients/linux/src/portal_dbus/isolated.rs), [restore](../vendor/freefall/clients/linux/src/restore.rs), [stop channel](../vendor/freefall/clients/linux/src/stopfile.rs) |
| #848, #967, #1185, #1259, #1495, #1853, #1977, #2179, #2277 | PipeWire format negotiation and offset-aware buffer bounds have synthetic coverage. Terminal stream failure invalidates pending frames. | [PipeWire](../vendor/freefall/clients/linux/src/pw.rs), [build instructions](linux-dbus.md) |
| #2649 | The client answers keepalives while waiting for consent. No screen data is sent until the user accepts. | [Loopback tests](../vendor/freefall/clients/core/tests/consent_keepalive.rs) |
| #525, #587, #989, #1122, #1899, #1918, #2114, #2349, #2426, #2641, #2755, #2786 | AppImage scripts support pinned x86-64 and ARM64 inputs, paths with spaces, a selectable client GLIBC ceiling and direct stdio MCP. | [Architecture](../vendor/freefall/tests/test_linux_appimage_arch.py), [paths](../vendor/freefall/tests/test_linux_appimage_build_paths.py), [signals](../vendor/freefall/tests/test_linux_appimage_signals.py), [bytecode](../vendor/freefall/tests/test_linux_appimage_bytecode.py) |

## Replaying a saved routine

For #139, #142, #774 and #2082, [synthetic session tests](../vendor/freefall/tests/test_routine_capture.py) pair each subsequent control with a newer frame and its own accessibility table. They check capture time when the client reports it, including delayed metadata and unchanged images. An expired wait stops the routine and leaves the next queued request pending. [Resuming in the same session](../vendor/freefall/tests/test_routine_resume.py) rechecks the target and mode, then skips acknowledged steps. The saved checkpoint excludes connection-specific clocks. With legacy clients that supply no capture clock, only frame sequence and receipt order are available.

## Studio on Linux ARM64

For [#2892](https://github.com/walidboulanouar/freefall/issues/2892), we ran the SkyUse 4.2.0 installer on an isolated Debian ARM64 system with Python 3.13, Tk, Cargo and pre-fetched Python wheels. Setup ran as an unprivileged user without network access. The home and data directories included spaces. Setup built the Rust vision library and created a desktop shortcut. The installed launcher reported all ten core tools. Both Codex and Claude registrations matched the installed server, which returned the same ten tools over stdio. Under Xvfb, `skyuse studio --listen` opened a visible window and closed normally.

This covers the SkyUse core installer and the entry point to [Listening mode](live.md#listening-mode). First install still needs a Rust toolchain. This test did not cover CachyOS, the community desktop widget, Piper, physical audio input or a standalone AppImage.

## Test conditions

The CLI, browser shortcut, disclosure and speech checks above used offline Linux ARM64 fixtures with Python 3.13 or Rust. They exercise generated audio, simulated responses, local test sockets and in-memory events. They do not measure real speech recognition speed.

The desktop integration tests used Xvfb, a private D-Bus, two overlapping GTK applications and a scripted local model. One run also opened another window in the target process. The test read controls, typed into the target, observed the new state, pressed a button once and stopped the client. [Reproduction steps](linux-dbus.md) use no real desktop or external API.

These checks do not certify every compositor, Chromium build, local model's throughput or released AppImage. The optional GLIBC check only inspects the native client. Requests for portal-free Wayland Drive (#3025) and a standalone Rust GUI AppImage (#833, #1147, #2412, #2778, #2936) remain outside this client. Use `skyuse studio` for the separate SkyUse interface.
