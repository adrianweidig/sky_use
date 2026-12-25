# SkyUse 4.0 validation notes

These are engineering observations from December 24–25, 2026. Individual timings illustrate the tested setup. They cannot establish a typical speed across devices, a win against another product or a planning quality score. The earlier [paired study](../paper/README.md) measured a different SkyUse release and task.

## What was observed

| Exercise | Result | Scope |
|---|---|---|
| Codex and Hermes, Windows ARM64 | Both exposed 20 tools. Five steps took 217.9 ms. Both windows returned the expected Unicode text. | One prepared batch including a focus switch. Hermes observed the next stream generation and stopped the shared session. Model thinking and initial setup were excluded. |
| Vision and a local decision endpoint | 5,995.6 ms for one click with a verified success label. A second start found that label and sent zero inputs. | One Windows trial with Mistral 5 Nano and a local NVIDIA decision service. The fixture and a separate OCR read agreed. |
| One local vision model, two actions | 19,190.1 ms, 28 distinct native frame IDs delivered to the local planner loop. | Mistral 5 Nano with the offline rule-based decider. The model chose the button and typed the requested code. The fixture received one click and the entire code. The model can sample fewer images than the loop receives. |
| Explicit local commands on the same form | 949.1 ms from Pilot start to verified result. The practice window measured 63.0 ms from click to completed text. | One run with a fully specified sequence and a visible intermediate check. A separate clean Windows install with the optional companion disabled took 1,099.6 ms. These timings exclude command-line startup. |
| Local application lookup | All 200 sampled names were present among the top three results. Median 0.247 ms, p95 0.768 ms. | One Windows index. Lookups in a warm process. An exact-name test does not measure recall for nicknames or spelling mistakes. |
| Studio search while typing | Median 86.0 ms from editing the field to the updated table, including a 70 ms delay to group keystrokes. | Eleven updates over 46 synthetic entries in a Linux ARM64 Xvfb session. Includes the Tk event loop and excludes display scanout. |
| Windows shortcut to visible window | 105.6 ms in one run including registration checks. | A real temporary Start menu shortcut to the neutral test app, an alias and a process identity check. A removed registration blocked another launch. |
| Combined launch and window lookup | 127.3 ms for one call with `wait_window_ms` and a matching visible window. The independent executable check finished at 127.4 ms. | One Windows ARM64 run with a test shortcut. This removes a separate agent round trip. It does not establish a faster OS launch. |
| Requested second app during a live session | 183.2 ms from launch request to confirmed window identity in the initial check. A later run with the full executable path check took 142.5 ms. | A second controller without the session could not launch. The active session switched to the intended window. The second test also resolved a nickname in Pilot. These are separate runs with no model or cloud service. |
| Linux application identity | Two requested test applications launched exactly once each. A changed or removed launcher rejected the old ID. | Real XDG entries and GIO in an isolated Linux ARM64 container with networking disabled. |
| Native Freefall command compatibility | The Windows and Linux launchers returned `ok=true` on a simulated one-shot task. The [Linux two-terminal test](https://github.com/adrianweidig/sky_use/blob/v4.0.0/test/companion_demo_linux.py) also connected a separate client to a local test server and verified shutdown. | Real Rust binaries on ARM64, synthetic screens, a scripted model and no posted input. The Linux run installed the release installer offline from cached wheels and Cargo dependencies. |
| Windows observation without the encoder | A bounded OCR read confirmed the local program heading. The receipt reported zero inputs and zero model calls. | The native capture stream can supply the next frame and goal checks. It does not generate a motion score without the encoder. |
| Windows Rust Background | The Win32 fixture received the typed text and button invocation. The private test checked masking and target identity. | Scripted provider, real UI Automation, one test process. No full-screen capture test. |
| Windows Rust capture | All four selected integration tests passed on ARM64. Each of the ARM64, x64 and x86 builds also passed 17 frame tests. | The fixture now uses per-monitor DPI handling to match the capture client. The window growth, latest frame and worker restart checks ran on ARM64. The x64 and x86 test executables ran on the same host. |
| Local speech recognition | Two English requests and a French stop command were transcribed correctly. | [Parakeet v3 ONNX](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) on Windows ARM64 with the [local runtime](getting-started.md). Existing source recordings only. No microphone or Live call. These [optional recordings](../LICENSES.md) are excluded from this release. |

A changed screen during a planned form interaction exposed a stale keyboard command. The controller refused it. It can now return a negative acknowledgement for an unsent command so the planner can decide again from the new image. Another run exposed the need to recognize a blank, outlined control. Tests cover gaps, occlusions and movement. When an input may already have reached an application, a missing acknowledgement still stops the flow.

The Windows ARM64 **dictation** test used the installed Parakeet v3 model. The English fixture became an exact draft in 2.14 seconds including command startup. A French stop word cancelled the draft. Silence returned no text. Each result reported zero applied actions. Isolated Studio tests checked scope preservation, declined prompts and discarded transcripts on cancellation. The live microphone path was tested with a simulated source only.

## Portable installations

The [first complete four-runner check](https://github.com/adrianweidig/sky_use/actions/runs/51691564484) used revision `1f3b691` and Python 3.13. It built the single-file installer from Git, verified its payload, installed both components into a fresh user profile and checked the installed MCP configuration. Each job registered a synthetic app, saved and retrieved a nickname, checked a launch preview without opening the app, and cleared the index.

| Hosted runner | SkyUse tools | Optional Freefall tools | Native build |
|---|---:|---:|---|
| [Windows x64](https://github.com/adrianweidig/sky_use/actions/runs/51691564484/job/159790983414) | 11 | 9 | Used the bundled Windows libraries |
| [Linux x64](https://github.com/adrianweidig/sky_use/actions/runs/51691564484/job/159790983803) | 9 | 9 | Local vision library, X11 schema without a display |
| [macOS 15 ARM64](https://github.com/adrianweidig/sky_use/actions/runs/51691564484/job/159790983763) | 9 | 9 | Local vision library, Swift app, fixture and client |
| [macOS 26 Intel](https://github.com/adrianweidig/sky_use/actions/runs/51691564484/job/159790983885) | 9 | 9 | Local vision library, Swift app, fixture and client |

Both macOS builds were signed locally for testing. The runner did not launch the menu bar app. Follow the [compatibility workflow](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml) for checks on later revisions.

## Reproduce the form task

Open the [practice window](../benchmarks/pilot_fixture.py) on an unlocked test desktop using `python benchmarks/pilot_fixture.py`. It only reports counts, completion and time since launch. It exits after three minutes or shortly after success. Use a fresh practice window for each route.

1. Run `skyuse windows "SkyUse practice"`. Choose the ID associated with the PID printed by the fixture.
2. In [Studio](studio.md), choose the matching window. On the tested Windows setup the crop was `28 61 722 385` in window pixels. Adjust it for your title bar and scaling. It must include the heading, button and field. Use `CONFIRMED` as the success line.
3. With the planning field empty, enter `Klicke auf „Begin“. Warte auf „Reference“. Tippe „ALOE“.`. Try a dry run. For an input test, select Live, allow activation of this practice window and start.
4. For model planning, set an image-capable provider and the `local` decider. Use the goal `Click the Begin button once. When the Reference field appears it has focus. Type ALOE into it. Stop when CONFIRMED appears.` The model trial used low reasoning effort and a limit of four turns.
5. Check both the Pilot receipt and the fixture. The receipt must say `verified: true`, the test window must show the exact success line, and the fixture must report one click and `finished: true`. Investigate any extra input. Do not retry blindly.

For a separate Windows shortcut test, use the source checkout. Build the test program with `cargo build --locked --manifest-path vendor/freefall/clients/Cargo.toml -p freefall-windows --bin freefall-fixture`. Run [the test](https://github.com/adrianweidig/sky_use/blob/v4.0.0/test/learning_windows.py) with the installed SkyUse Python on a free desktop. It redirects the test index and Start menu shortcut to a temporary directory. Use `--session` for the two-window focus switch. The Linux tests [for XDG](https://github.com/adrianweidig/sky_use/blob/v4.0.0/test/learning_xdg.sh), [Pilot](https://github.com/adrianweidig/sky_use/blob/v4.0.0/test/pilot_xvfb.sh) and [the native client](https://github.com/adrianweidig/sky_use/blob/v4.0.0/test/native_xvfb.sh) describe their container requirements in the scripts.

The two-window check passed when started from an active test panel. On a background request Windows refused to transfer focus and SkyUse withheld input. Run the same script with `--resize` to check a separate interruption. Resizing the fixture ended capture, the initiating host reported `capture_ended` and a subsequent stop acknowledged the ended worker.

## Measure your installation

Run `skyuse measure index` after an explicit scan. The result contains aggregate timings and counts. Indexing and app launch are separate.

Run `skyuse measure choices --questions 8 --compare` with the companion enabled and an externally managed local choice service. The test sends a synthetic label table to the current endpoint. It never uses the app index or captures a screen. Without `--compare`, it omits the individual requests. Choose 2 through 16 questions. The service and the configured parallel limit determine concurrency. The `systemone` protocol groups the questions into one request. The `decide` adapter uses concurrent requests.

| Synthetic exact-match exercise | Individual or one-at-a-time | Grouped | Correct |
|---|---:|---:|---|
| 4 questions through `measure choices` | 495.6 ms | 297.8 ms | 4/4 in both |
| 8 questions with the adapter set to 1 then 8 concurrent calls | 1,554.3 ms | 746.6 ms | 8/8 in both |
| 16 questions with up to 16 concurrent calls | Not measured | 2,357.1 ms | 16/16 |

One local NVIDIA endpoint, one sample per cell. The 8-question comparison used a warm-up and a semaphore limit of one for its serial run. The 16-question task also had more possible answers per question. Cache reuse, warm-up, scheduling and prompt length can all affect these values. The test measures completion of the group. It does not show lower latency for an individual decision. Independent questions can overlap. Applied actions remain ordered.

## Native service startup

The [compatibility workflow](https://github.com/adrianweidig/sky_use/actions/workflows/compatibility.yml) runs the Swift tests in sequence with the newly installed companion. This includes the tests that require a Python environment. The job output reports any opt-in tests that need a physical Mac or permission to access another app.

The first hosted run with that environment exposed an incorrect busy-port message when a Unix control socket path exceeded the operating system limit. A Linux ARM64 reproduction with a 130-byte path now binds through a 63-byte path under an owner-only directory. The control client communicated with the running service. Closing the parent pipe stopped it. The [regression tests](../test/test_control_path.py) also reject a symlink, an insecure alternative directory and an insecure profile.

## Remaining checks

Hosted builds use an ad-hoc signature. A physical Mac is needed to exercise permission prompts, the live microphone and background control. A physical Wayland session is needed for compositor and portal behavior. Windows x86 and x64 and Linux x64 build checks are distinct from the interactive ARM64 tests. No paid hosted provider, public sharing of desktop data or real microphone session was required for these checks. See [the feature matrix](freefall-coverage.md) for mode and platform boundaries.
