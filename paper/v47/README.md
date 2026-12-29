# Pixel-only control on Windows ARM64

Appendix K records local SkyUse 4.7.3 work on 28 December 2026. All trials used Cloudflare/clef-flash through the local Eclipse vLLM SystemOne connection. The build contained local changes. The version number alone cannot identify the measured source. Earlier experiments in the paper have independent protocols.

[Build fingerprints](build.json) record the installed modules, native capture library, fixture, runners and data files after the original ten-click series. The installed ARM64 stream library differed from the repository binary and remained in place. The installed digest identifies the library used here. The other listed installed modules matched the working tree. These fingerprints describe the final environment only. They cannot reconstruct the earlier Discord attempt. The [separate window build](window-build.json) records the subsequent working revisions.

## Follow-up on similar controls and size changes

Run `python -I -B -S paper/v47/check_window.py` for the [revised dense-selection observations](dense-choices.json) and [two application sequences](size-sequences.json). The first five choices use the previous labels and order. The new [selector benchmark](../../benchmarks/clef_dense_choices.py) performs protocol and JPEG preparation first. It also checks four lookalikes, one missing target and one duplicate. This follow-up uses the later selector. The earlier records remain unchanged.

| Measured interval | Earlier path | Revised path |
|---|---:|---:|
| Synthetic choice among 16 items, median of five | 283.05 ms | 232.36 ms |
| Discord, two clicks and two confirmations | 1326.21 ms | 1020.82 ms |
| Outlook Classic, two clicks and two confirmations | 1398.75 ms | 987.17 ms |
| Discord, capture transition alone | 736.89 ms | 430.98 ms |
| Outlook Classic, capture transition alone | 736.70 ms | 397.00 ms |

The earlier five choices yielded three usable results. All five were correct and timely in the revised run. The new selector also placed four similar labels correctly and withheld both negative controls. The revised benchmark separately measured 43.95 ms of preparation. The earlier series included cold setup, so its difference in timing cannot be attributed entirely to the question format. All measurements used one Windows ARM64 host.

Each real application received one `skyuse_run` with two explicit size states per measured revision. The original worker and the short-lived local controller were measured in order. Tool timing excludes session setup, the dry run and minimizing Outlook. The second capture, input and verification are inside the measured request. The controller checks the square between the dash and cross. Only the small title-bar area was eligible. The first implementation rejected a clean shutdown after one confirmed Discord resize. That partial attempt and the separate return to the original size are excluded from the two complete pairs. These single observations cannot estimate a general speedup. The dense test and the live title-bar tests measure different paths.

## Check the records offline

Run `python -I -B -S paper/v47/check.py` from the repository root. It reads the stored observations and compares the numbers with [Appendix K](../pixels.tex). No model, network or desktop session is required. Times are milliseconds. The median for ten observations averages positions five and six. Nearest-rank p95 is the maximum. Displayed values round half up.

| Input | Evidence retained | Scope of the check |
|---|---|---|
| [Painted window](painted.json) | Trial records and independent hit receipts | Recalculate all K1 intervals, check the hit sequence, route, time limit and later frame |
| [Applications](applications.json) | Selected fields transcribed from the live responses | Check K2, the state transitions and both withheld requests |
| [Input strategies](inputs.json) | Six aggregate rows from the frame comparison | Check K3 and count outcomes. Individual latency distributions cannot be recovered |
| [Window sequence](window-flow.json) | One real three-click request on one painted window | Check K4, independent hits, frame order, shared selections and duration |
| [Dense selection](window-dense.json) | Five choices on one generated 16-item layout | Check timeouts, conflicting answers and the three accepted choices |

## Whole-window search

The [runner](../../benchmarks/clef_window_lab.py) issues one timed plan in the installed application. The [fixture](../../test/clef_window_panel.py) draws its own controls and logs the actual release position as a hit. It uses no accessibility targets. The plan supplies three successive German labels and an expected final label. The fixture and target descriptions were used during development. This is a functional check on a known scene. Whole-window search was not tested on a private application.

Each intermediate match confirms the preceding effect and supplies the next selection. Count the initial search once and add the three post-click visual calls. Summing all selection and effect fields would count two decisions twice. The measured request excludes the preview, the session start and planning. The fixture's monitoring checks are independent of the model.

The [dense pilot](../../benchmarks/clef_window_dense.py) uses a separate synthetic image after adding the two-grid branch for 10 to 18 candidates. Its clock starts with the candidate list ready. It includes a cold first request. No desktop API is used. It checks choices only. One decision expired and the answer for another target conflicted across grids. The wider search for more than 18 candidates has a simulated mapping test only. The original two-grid branch used separate position questions for each image. The follow-up uses one shared position question.

## Painted window

The [runner](../../benchmarks/clef_pixel_lab.py) creates a [single painted surface](../../test/clef_pixel_panel.py). A separate observation counts UI Automation targets in the selection area. A dry run verifies that no input occurs. Ten authorized requests then use only [the pixel selector](../../scripts/skydive_pipeline/clef_pixels.py). The instruction and crop stay fixed. The target order is known to the fixture and offline checker. The selector receives neither the order nor the fixture state.

The final run followed development trials. An earlier trial stopped when the redraw could not be segmented. The final fixture uses double buffering. A small animation outside the sampled areas drives presentations. The target changes positions between clicks. Repeated clicks at a single position may need extra time to respect Windows double-click timing. The model was running and the preview took 244.08 ms. Neither setup nor preview is included in the ten observations.

`decision_ms` includes local encoding and model transport. The three `vision_*` intervals start at the age-adjusted source frame and end after selection, immediately before dispatch or after verification. They overlap. `request_ms` measures the local tool invocation through return. An already available frame can predate the call. The band must change after the recorded input frame. The fixture separately checks the actual hit. This measures software confirmation, with no external measurement of display latency.

## Two application windows

A human-readable goal, a small crop and a permitted area around the size control constrained each trial. The actual choice used the pixels. Windows supplied window ownership, dimensions and maximized state. The first Discord click used the earlier capture path. The two withheld attempts preceded a new inspection and a change to handle idle capture. No automatic replay occurred. Confirmation used the same window and process across a composition boundary. The original minimized state was restored separately. No message content, personal screenshots or real application window handles are in the records.

## Input strategies and memory

The [frame benchmark](../../benchmarks/clef_frames.py) ran the six strategies in a fixed order on generated two-choice scenes. The changed-area strategy used differences between generated frames. The live click path takes an explicitly scoped crop. Rolling history was prefilled and retained at most 115830 bytes of encoded data URLs. Each pair of overlapping calls sent two independent requests. The timing includes preparation and any queueing through the response. A late answer counts as expired regardless of its choice. Python allocation peaks exclude native buffers, model weights and the separate 3 GiB server cache. These figures cannot estimate total system memory.

## Optional new measurements

The [control guide](../../docs/control.md) explains the required grants. A fresh live run requires an idle Windows desktop, explicit foreground and mouse permission and Clef already published by Eclipse. Use the installed pipeline interpreter with `-I -B benchmarks/clef_pixel_lab.py --apply --out NEW.json` only after that permission. The output must be a new path. Stop on manual takeover. The app pilot is intentionally separate and has no unattended replay.
