# Windows and Linux native clients

The [optional Rust clients](../vendor/freefall/clients) are terminal clients. Running with no task checks a connection without sending a frame. A private server reads its own configuration. A separately launched server reports the planner it selected.

```sh
skyuse native --fake --text "show a dry run"
skyuse native --brain ws://127.0.0.1:8765/v1/session --expect-provider ollama:example:7b
skyuse native --private "Fixture" --marks --seconds 90 --text "Find the settings button"
```

Replace the example provider and application with the ones you use. `--expect-provider` checks the reported planner identifier exactly. It cannot authenticate an independently started server or verify where that server sends data. SkyUse's private launcher also checks a per-launch ownership token. A mismatched server receives the connection handshake, including display metadata and any requested target name. It receives no task text or frame.

## Optional grounding

`--marks` on a private launch or `marks = true` in the server configuration asks the client to number visible controls on the model's copy of each private image. With an existing server, enable marks on that server. The normal desktop is unchanged. The client suppresses markings on full-screen shares, protected fields, inaccessible regions and controls too small for a label. If no tag fits, the frame carries no marks claim. No second accessibility pass or JPEG recompression is required. The additional accessibility work takes place before transmitting a marked frame. Ordinary captures can transmit pixels immediately.

## Review evidence

The [pin](../tools/freefall/pin.json) and [patch](../tools/freefall/skyuse.patch) identify the source revision and local changes. These are client-side results. **Port** and **Adapted** refer to the relevant code, **Partial** identifies remaining limits, and **Wire only** means protocol compatibility without the corresponding terminal interface. A dash indicates a separate source of evidence. No upstream issue closure is implied.

| Issue | PR | State | Implementation and limits |
| --- | --- | --- | --- |
| [#2760](https://github.com/walidboulanouar/freefall/issues/2760) | [#2789](https://github.com/walidboulanouar/freefall/pull/2789), [#2853](https://github.com/walidboulanouar/freefall/pull/2853) | Adapted | An explicit `--brain` attaches directly. The Windows executable no longer starts a bundled replacement on a different port. `--expect-provider` checks the reported planner before consent, capture or task submission. See `runner` tests and `test/test_native_client.py`. |
| [#2353](https://github.com/walidboulanouar/freefall/issues/2353) | [#2354](https://github.com/walidboulanouar/freefall/pull/2354) | Adapted | The terminal shows the configured task limit, fixed progress labels, elapsed time and a `--seconds` hint. A zero budget refuses the task before the socket opens. The server still owns its own inference timeouts. |
| [#125](https://github.com/walidboulanouar/freefall/issues/125) | [#259](https://github.com/walidboulanouar/freefall/pull/259) | Adapted | Windows and Linux paint numbers directly in masked RGB or BGRA buffers before JPEG compression. `marks_table` names the very same AX snapshot. `core/src/marks.rs` and `linux/tests/marks.rs` test clipping, 150 labels, changed ownership, no eligible targets and the real Rust JPEG encoder. |
| [#2034](https://github.com/walidboulanouar/freefall/issues/2034) | [#2079](https://github.com/walidboulanouar/freefall/pull/2079) | Adapted | The same rule as the Swift fix. An otherwise identical table receives a new ID when truncation changes. `linux/tests/marks.rs` verifies both directions. |
| [#2418](https://github.com/walidboulanouar/freefall/issues/2418) | [#2439](https://github.com/walidboulanouar/freefall/pull/2439) | Partial | Linux Background reports an empty first table after ownership and bounds checks. No fallback clicks, wider capture, or inferred widget coordinates. See `runner::tests::linux_background_explains_the_first_filtered_empty_table_only`. |
| [#2178](https://github.com/walidboulanouar/freefall/issues/2178) | [#2192](https://github.com/walidboulanouar/freefall/pull/2192) | Adapted | A dry-run takeover explains which input category interrupted the preview. Commands stay cancelled, and the notice contains no key, coordinates or typed text. See `core/tests/session_fake.rs`. |
| [#2538](https://github.com/walidboulanouar/freefall/issues/2538) | [#2547](https://github.com/walidboulanouar/freefall/pull/2547), [#2930](https://github.com/walidboulanouar/freefall/pull/2930) | Partial | Windows capture failures identify the capture stage, target index, foreground status and HRESULT. The client still stops when a private window cannot be captured. Silently skipping a popup could send an incomplete view of the target. Tested in `windows/src/winlist.rs`. |
| — | [#2886](https://github.com/walidboulanouar/freefall/pull/2886) | Adapted | A cached UI Automation `LabeledBy` name from the same process takes precedence over help text. Protected fields and unresolved links are excluded. `windows/src/uia.rs` tests label priority and password suppression. |
| [#1778](https://github.com/walidboulanouar/freefall/issues/1778) | [#2211](https://github.com/walidboulanouar/freefall/pull/2211) | Port | Both Gemini aliases are disclosed as Google. See `core/src/disclosure.rs`. |
| [#2045](https://github.com/walidboulanouar/freefall/issues/2045) | [#3031](https://github.com/walidboulanouar/freefall/pull/3031) | Adapted | Ollama Cloud tags are disclosed even behind a local compatible endpoint. The brain’s warning about possible off-device screen processing takes precedence over presumed local defaults. See `core/src/disclosure.rs`. |
| [#132](https://github.com/walidboulanouar/freefall/issues/132) | [#1172](https://github.com/walidboulanouar/freefall/pull/1172) | Port | The protocol carries optional target confidence and threshold fields. The one-shot terminal leaves the threshold to the server. It cannot answer interactive clarification prompts. |
| [#128](https://github.com/walidboulanouar/freefall/issues/128) | [#456](https://github.com/walidboulanouar/freefall/pull/456) | Wire only | Optional selected text and pointer context decode in text and audio events. This terminal never reads selected text or the clipboard. |
| [#122](https://github.com/walidboulanouar/freefall/issues/122) | [#631](https://github.com/walidboulanouar/freefall/pull/631) | Wire only | Request crops and frame-linked drawing events round-trip in `protocol/tests/spec.rs`. The terminal has no crop editor. |
| [#141](https://github.com/walidboulanouar/freefall/issues/141) | [#548](https://github.com/walidboulanouar/freefall/pull/548) | Wire only | Watch controls and states have explicit payloads. The headless client does not register a watch UI. |
| [#160](https://github.com/walidboulanouar/freefall/issues/160) | [#554](https://github.com/walidboulanouar/freefall/pull/554) | Wire only | Tutorial controls and states have explicit payloads. The headless client does not register interactive navigation. |
| [#152](https://github.com/walidboulanouar/freefall/issues/152) | [#942](https://github.com/walidboulanouar/freefall/pull/942) | Adapted | Completed tasks report estimated spend when available. Unknown task prices stay unknown. See `runner::tests::progress_uses_known_labels_only_and_reports_unknown_pricing`. |
| [#2921](https://github.com/walidboulanouar/freefall/issues/2921) | [#2944](https://github.com/walidboulanouar/freefall/pull/2944) | Adapted | The client retains the last 1,024 frame geometries for pointer mapping. Ordinary key commands need no coordinates. [Session tests](../vendor/freefall/clients/core/tests/session_fake.rs) exercise a planning turn spanning 60 captures and both ends of the retained history. |
| [#2968](https://github.com/walidboulanouar/freefall/issues/2968) | [#2969](https://github.com/walidboulanouar/freefall/pull/2969) | Adapted | The [Rust planner parser](../vendor/freefall/clients/brain/lines/src/draw.rs) accepts `answer 42` and `answer 3 emails are unread`. A second number or quoted label still selects coordinate validation. [Rust](../vendor/freefall/clients/brain/lines/tests/wire.rs) and [Python](../vendor/freefall/tests/test_draw.py) cover both forms. The terminal input client still declines drawing commands. |

### Mapping checks for slow planners

The [mapping history](../vendor/freefall/clients/core/src/session.rs) stores dimensions and regions without retaining image pixels. In a dry run with 60 captures, the first frame still maps a click and a reference to frame 61 fails. After 1,025 captures the private-window fixture rejects frame 1 and accepts frames 2 and 1,025. Typing into a focused password field still requires a retained frame, even with confirmation.

Windows Background also checks the target before using an old pointer position. A moved or resized private region invalidates the position immediately. Once 16 newer frames have arrived, a reference that predates a change in the captured view also fails. The in-memory tests `moved_private_region_rejects_old_pointer_positions_but_not_unmapped_keys` and `a_slow_pointer_turn_cannot_reuse_a_changed_window` cover these safeguards.

## Reproduction

Run `python test/test_native_client.py NativeLauncherTests` at the SkyUse root. With the locked dependencies already cached, run the following in `vendor/freefall/clients`.

```sh
cargo test --locked --offline -p freefall-protocol --test spec
cargo test --locked --offline -p freefall-lines --test wire -- numeric_answers_preserve_text_and_coordinate_checks --exact
cargo test --locked --offline -p freefall-client-core --lib --test session_fake --test spec
cargo test --locked --offline -p freefall-linux --test marks
cargo test --locked --offline -p freefall-windows --lib -- uia::tests:: winlist::tests::capture_errors
```

These fixtures use memory, synthetic pixels, temporary files and loopback stubs. Real Windows Graphics Capture, UI Automation relationships in third-party apps, X11 compositing and Wayland permission dialogs need separate desktop checks.
