# SkyUse security and privacy review

**29 December 2026   Selected changes through SkyUse 4.7.3**

The SkyUse maintainers checked specific changes in each version below. The original review on 25 December covered selected controls in the [4.2.0 source](https://github.com/adrianweidig/sky_use/commit/01db14392418c33828674f7a5ddefe92ac309d98) and the dependency checks below. The local all-PR integration branch is separate. This report does not certify third-party services, the operating system, the user's account or every possible desktop action.

## Review of the 4.7.3 changes

- **Windows setup.** The [launcher](../distribution/setup_windows.cs) embeds the full Studio archive. If a compatible interpreter is missing, the [runtime helper](../distribution/setup_runtime.cs) requests a separate download and checks the archive digest before extracting it into the user's profile. Review the additional [package and model downloads](../setup_downloads.py) separately. GitHub build provenance covers the launcher itself. This release has no Windows publisher signature. A clean online installation on a new Windows machine remains a separate test.
- **Visual selection.** The [pixel tests](../paper/v47/README.md) include withheld requests and one known layout. Check the [input scope](control.md) before sharing any crop with a model. A selected item supplies a candidate and the controller checks freshness and scope before dispatch. A changed picture alone cannot prove that a transaction succeeded.
- **Local interoperability.** The [matrix](skydive-coverage.md) separates read-only inventory, simulated messages and implemented local operations. Never import another application's credentials, recordings or active sessions. A corresponding command name provides no assurance about private transports.
- **Wake words.** The [optional accelerator](../scripts/skydive_pipeline/wake_dla.py) gates device-specific code on a matching local qualification and verifies possible matches on the CPU. Trusted plans, classifier weights and libraries remain separate. [Numerical checks](../paper/v47/acceleration.md) cover a known boundary failure and the revised behavior on synthetic examples. Voice matching does not authenticate a speaker.

## Review of the 4.7.2 changes

- **[Local speech helper](../scripts/skydive_pipeline/speech_compute.py).** During a personal wake session on Windows, Studio can use one child process for speech computation. It exchanges short synthesis requests, audio and recognized text over private pipes. It receives a restricted environment. The microphone stays in the parent. The worker accepts a fixed set of operations and bundled recognizers. A Windows job ties its lifetime to the session. This separation reduces contention for the microphone. Both processes run under the same user account.
- **[Cancellation tests](../test/test_speech_compute.py).** The tests cover malformed messages, overlapping requests, interrupted replies and child exit. [Turn tests](../test/test_personal_listen.py) stop the listener during warm-up and decoding and check that late text cannot reach Studio. [Configuration tests](../test/test_live_voice.py) keep custom Freefall model directories on the original recognition path.
- **[Voice pack verification](../scripts/skydive_pipeline/neural_pack.py).** Native Windows ARM64 uses the system [BCryptHash](https://learn.microsoft.com/en-us/windows/win32/api/bcrypt/nf-bcrypt-bcrypthash) function for SHA-256 on large speech assets. The [checks](../test/test_neural_voice.py) compare binary data including embedded zeros with the Python reference. If that system API is unavailable, the reference implementation hashes the same bytes. An unexpected digest stops loading. Both paths verify the actual input buffer against the same pinned digest before a graph can run.
- **[Diagnostic tips](../test/test_studio_diagnostic_view.py).** Studio interprets validated codes in the current display language. It stores timing bands for queued audio and personal wake replies. The reply interval ends at the first audio block submitted to the driver. Output devices can add latency.

## Review of the 4.7.1 changes

- **[Local diagnostics](live.md#when-live-goes-quiet-or-stops).** The [Studio reader](../scripts/skydive_pipeline/studio_process.py) processes the session's output on a separate thread. [The writer](../scripts/skydive_pipeline/live_diagnostics.py) accepts elapsed milliseconds and fixed codes only. The start time, version and recorded settings can still reveal usage patterns. Disable new records or clear old ones in Details. [Tests](../test/test_live_diagnostics.py) cover fragmented messages, a worker exiting before its final result, tampered reports, retention, storage errors, linked files and clearing during capture.
- **[Voice turns](../test/test_personal_listen.py).** The enrolled detector can start during neural voice preparation. Only a fresh match followed by a successful configured cue enables command capture. A missing synthesis can use a short tone. An interrupted cue discards the turn. Turning off spoken replies explicitly uses a visual cue. An acoustic match does not authenticate the speaker.
- **[Input isolation](../test/test_live_desktop.py).** A monitor request cannot displace an existing controller. The [local Windows planner](../scripts/skydive_pipeline/studio_bound_planner.py) receives the OS system directory for driver discovery and the shared program data location for Start menu lookup. The user's executable search path, API keys and proxy variables stay outside this environment.
- **[Freefall 0.3.2](../vendor/freefall/SKYUSE.md).** The reviewed integration keeps the earlier SkyUse checks. Unknown permission types cannot supply a grant. A missing charge label does not hide a second payment notice. A blank frontmost application report is insufficient to target a keyboard action where that report is required. These checks cover the tested paths and do not constitute an independent audit.

## Review of the 4.7.0 changes

- **Local voice data.** [The listening view](../scripts/skydive_pipeline/studio_listen.py) and [the floating screen control](../scripts/skydive_pipeline/studio_live_bar.py) can display a transcript from the local speech process. The word match itself does not create a transcript. [Visibility tests](../test/test_studio_heard.py) cover hiding and clearing text. Clear visible text before sharing your screen. A learned pattern stores local acoustic features. It cannot authenticate the speaker or block all replays.
- **Direct requests.** Rules parse a single command. For open or switch, the optional [local check](../scripts/skyuse_decision_bridge.py) can veto that action from a redacted prompt. The model never chooses the target. [A synthetic sequence](../test/test_voice_sequence.py) exercises focus, OCR click and literal typing up to the input boundary and blocks another write after focus changes. No real account or outgoing message is part of that test.
- **Remembered connections.** [Planner settings](../scripts/skydive_pipeline/studio_local_preference.py) store the checked local target or a protected binding. They contain no API key or persistent input permission. [Launch tests](../test/test_studio_freefall.py) cover the separate full-screen Freefall process and its prompt. [The export policy](../tools/check_export.py) excludes private planner files and temporary writes. Always check the operator of a local service before sharing a task or screen.

## Review of the 4.6.1 changes

The [4.6.1 checks](https://github.com/adrianweidig/sky_use/tree/v4.6.1/test) cover two boundaries.

- A confirmed Windows UI Automation timeout can trigger one local OCR search in a reader's existing subregion. No new capture permission, control reference or model request is created. The [tests](../test/test_reader_timeout.py) cover cancellation, locked desktops, partial results, stale frames and window changes. OCR can still misread a word. Review the [source selection rules](sessions.md).
- Parakeet can prepare a transcript during the closing pause of a reader's spoken follow-up. [Cancellation, a late decoder, resumed speech and a quiet ending](../test/test_reader_speech.py) exercise the boundary. The reader receives no action permission. The [voice bridge](../test/test_live_speech_bridge.py) also checks the configured planner before an ordinary quoted Show session. Similar-sounding words remain a [measured limitation](live-evidence.md#spoken-questions-after-the-wake-cue).

The [offline rehearsal](codex-preview.md#replay-the-codex-review-offline) adds an application-side event log. On Linux ARM64 the practice note saw no edits before the typing step and exactly one save event. The test also rejects extra output blocks on the preview connection and unexpected window metadata. No independent audit has been performed.

## Review of the 4.6.0 changes

This targeted check covers the [4.6.0 source](https://github.com/adrianweidig/sky_use/tree/v4.6.0) and new test fixtures. It does not certify third-party services, prove that visible text is true or establish an independent audit.

| Boundary | What to reproduce | Remaining limit |
|---|---|---|
| A question in Live | In a new selected-window session, ask “Where is Save?” while another client holds control. [The X11 exercise](live-evidence.md#a-reader-beside-a-controller) checks that the reader cannot type, can stop independently and leaves the note untouched. | Existing control sessions retain their own grants. The user must still select an appropriate window. |
| A visible result | [Check a complete fresh scan](../test/test_goal_evidence.py) and require a unique match. Duplicate labels, stale frames and low scores can make the result uncertain. | A matching status can predate an action. A visible result alone cannot prove a server committed the change. |
| The Codex preview | [Check the session rules](../test/codex-session.test.cjs) and [stdio output](../test/codex-stdio.test.cjs). References expire, input targets are single-use and a session idles out. | The host can receive selected labels and typed text. Keep credentials and unrelated data out of the selected area. |
| Browser practice | [Check the offline exercise](../test/test_practice.py). Three simulated tasks work without desktop control. The separate note accepts real input when selected by the user. | The hosting service sees the initial page request. Use the downloaded HTML file to practice offline. |

## Label suggestions in 4.5.0

A client may send `skyuse_observe` a [separate, explicit text request](mcp-clients.md#choose-a-label-without-clicking). The response contains an index or an abstention. The caller still needs to check that the label is visible and the action authorized. Even a high-scoring suggestion can be wrong.

| What to inspect | Project check | Boundary |
|---|---|---|
| [Policy](../scripts/skydive_pipeline/label_choice.py) | [Exact text, duplicates and ambiguous answers](../test/test_label_choice.py) | Matching is local. On a miss, the model must support text and choice on numeric loopback. A local provider is responsible for what it does with requests. |
| [Session tests](../test/test_suggestion_session.py) | Check before, between and after requests, including after server schema discovery. A simulated stop during discovery yielded zero text POSTs. Discard changed windows and respect manual stops. | A frame wait can expire. An in-flight supplier request has its own timeout. |
| [Client contract](../test/test_suggestion_client.py) | Reject mixed preview, assessment or action requests. Surface missing results from old workers. | Label text may be inaccurate or adversarial. Advice cannot verify an app state. |

## Selected changes in 4.4.0

The [source map](review.md) traces a command from a local client to the selected window. This section documents focused project checks on 26 December 2026. Independent review is welcome.

| Boundary | Check | Limitation |
|---|---|---|
| [Core](core.md) | [The profile](../scripts/skyuse_profiles.py) selects files explicitly. Installation and MCP discovery work in a temporary profile without optional audio libraries. | Core can still capture and control windows. Use the same permissions as for Studio. |
| [Client settings](mcp-clients.md) | [Tests](../test/test_mcp_profiles.py) check local paths, Cline CLI shell quoting, refusal to replace existing settings and exclusion of unrelated fields. A fresh Windows Cline profile with spaces discovered eleven tools after installation. | Review the generated entry. The client can expose tool results to an external provider. File names and paths in the profile are machine-specific. |
| [Live navigation](live.md#scroll-and-switch-tabs) | [Tests](../test/test_live_scroll.py) cover reuse, focus, region and expiry of the one-step continuation. | A short-lived focus change between samples may escape detection. Each application interprets wheel input itself. |
| [Decisions](decision-benchmark.md) | The text comparison uses fixed bilingual inputs, checks the local binding around model requests and excludes the desktop. Offline scorers validate [text choices](../benchmarks/check_semantic.py) and [input receipts](../benchmarks/check_advice.py). | A score is advisory. Local records alone cannot prove a particular service answered. |
| [Wayland](wayland.md) | A capability check never selects a window. An observation session still requires the system portal. | Availability of a remote input interface alone does not establish a safe per-window input path. |

## Optional speech output in 4.3.0

[AI voices](voices.md) require a separate installation and agreement to the model terms. Checking the voice list, launching Studio and speaking never fetch a model. Setup contacts Hugging Face, which can see the download request and client IP. The [installer](../scripts/skydive_pipeline/neural_pack.py) pins the archive revision, size and digest of each file, checks local paths and strips authentication and cookies at each HTTPS hop. It accepts only the configured Hugging Face domains. Keep unexpected files for inspection.

The [renderer](../scripts/skydive_pipeline/neural_speech.py) passes verified bytes to the local CPU runtime. The fixed voice pack is archived upstream. Checksums guard against changes to the chosen files. They cannot establish that the original model and its runtime are free of defects. Keep the system voice if this trade-off is unsuitable. Spoken feedback may be heard by people nearby.

[Offline tests](../test/test_neural_voice.py) exercise invalid files, missing dependencies, network boundaries, interrupted synthesis and a silent output double. [Studio tests](../test/test_studio_voice.py) cover consent and cancellation. These checks do not certify every driver or device.

## Personal voice controls in 4.2.1

The [optional wake check](live.md#quick-wake) is a convenience feature. Anyone nearby, a recording or a similar sound could trigger it. Full access still requires a separate grant. Use draft mode on shared devices. The spoken stop command works only after activation in Quick wake. The visible stop control and Esc work during standby.

Training is explicit, limited to 90 seconds and closes the microphone before replacing a profile. No waveform is saved. The [local file](../scripts/skydive_pipeline/wake_store.py) contains a phrase digest and quantized speech features. These features can reveal information about a voice and the digest is guessable. Protect the file as personal data. It is not encrypted. **Delete pattern** removes the file. The typed phrase, reply and selected voice have separate settings. Deleting a pattern does not erase those settings.

[Storage tests](../test/test_wake_store.py) cover invalid content, linked files and failed replacement. [Listener tests](../test/test_personal_listen.py) and [input tests](../test/test_personal_wake.py) cover the two-turn boundary, interruption and failures. [Output tests](../test/test_standby_output.py) check silent waiting, loss of a device and cancellation before and during a reply. The tests use artificial or recorded inputs. See [recognition errors and timing limits](../paper/v42/keyword-spotting.md). No account authentication or speaker identity verification was evaluated.

## Advisory status

The Python requirement files and Rust lock files are unchanged since 4.1.2. The table retains the 4.1 dependency review. It does not cover every installed environment. The [release inventory](distribution.md) lists the packages detected in the source archive.

| Check | Result | Limits |
| --- | --- | --- |
| Python | OSV-Scanner 2.8.1 matched one advisory in 62 pinned entries, Pillow 13.0.0. | The input combines the selected pipeline, companion, speech and platform pins. Resolution of the Windows-only wheel set was incomplete on a separate host. The reported count uses `--no-resolve` and excludes unlisted transitive packages. |
| Rust | OSV-Scanner matched no known advisory for the 140 packages in the [client lock file](../vendor/freefall/clients/Cargo.lock) after migrating the Linux D-Bus client to zbus 6. | A lock-file result describes the advisory database on the scan date. It does not cover OS libraries. |
| Settings | The [core requirements](../requirements-core.txt) require pydantic-settings 2.14.2 or newer. The [pipeline](../requirements-pipeline.txt) pins 2.16.4. | Existing environments should update their dependencies. [Advisory GHSA-4xgf-cpjx-pc3j](https://github.com/advisories/GHSA-4xgf-cpjx-pc3j) |
| Public reporting | GitHub private vulnerability reporting is enabled for SkyUse. | Use the [private reporting route](../SECURITY.md). |

**Open dependency risk.** [Pillow GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) concerns integer arithmetic in ImageMath. At the review date no patched release was available for that pin. The SkyUse scripts and bundled Freefall application source have no direct ImageMath calls. This reduces exposure to the reported operation. It does not establish safety for unrelated code using the same interpreter. Keep the advisory visible until an updated dependency is available, then recheck the resolved environment. The issue register leaves [Freefall #2860](https://github.com/walidboulanouar/freefall/issues/2860) partial.

The D-Bus migration also removes earlier informational notices for the zvariant family from this lock. See [RUSTSEC-2026-0370](https://rustsec.org/advisories/RUSTSEC-2026-0370.html), [0371](https://rustsec.org/advisories/RUSTSEC-2026-0371.html) and [0372](https://rustsec.org/advisories/RUSTSEC-2026-0372.html).

## What the regression checks protect

| Boundary | Enforced behavior | Evidence |
| --- | --- | --- |
| Listening mode | The wake phrase cannot grant desktop access. Studio shows a draft for review. CLI drafts can remain in terminal history. A foreground change during recognition cancels direct commands. Anyone in earshot can use an enabled microphone. SkyUse does not authenticate the speaker. | [Listener tests](../test/test_listen_worker.py) · [turns and replies](../test/test_live_voice.py) |
| Custom words | The unencrypted `voice-words.json` sits beside the local voice profile. A malformed or linked file is refused. Clear the list and save to remove it. Enter no secrets. A name in a later task follows that task's provider settings. A spelling suggestion cannot grant access or run a command. | [Storage](../test/test_voice_words.py) · [draft review](../test/test_studio_words.py) |
| Microphone test | Opening settings leaves the input closed. The level test returns only readings and status. The separate wake test closes the source before local recognition. Explicit preview permits one similar spelling. Saving it expands the set of standalone wake names. Closing or hiding the dialog requests a stop. | [Input binding](../test/test_microphone_level.py) · [wake test](../test/test_wake_check.py) · [dialog and cancellation](../test/test_studio_meter.py) |
| Monitor sharing | The Windows monitor source requires a separate grant. A screen lock or changed display layout invalidates the image. All visible windows in the chosen area can appear in the stream. | [Display tests](../test/test_desktop_source.py) · [Windows trial](live-evidence.md#windows-monitor-trial) |
| Direct commands | The session grant, target and control lease are checked before input. Classic Outlook support creates an unsent draft. Text in an app cannot grant permissions. | [Action tests](../test/test_desktop_actions.py) · [permission guide](live.md) |
| Protected local planner | Discovery of the protected endpoint reads no credential. The selected route requires an exact local binding. A changed binding or HTTP redirect ends the request. | [Binding](../test/test_protected_planner.py) · [transport](../test/test_protected_provider.py) |
| Shared desktop | One controller. Each additional reader has its own token. Losing focus or the selected target stops affected commands. Reader sessions cannot grant themselves input. | [Access](../test/test_session_access.py) · [focus and repeated input](../vendor/freefall/tests/test_skyuse_focus_replay.py) |
| Actions | A parser rejection remains a denial. Local policy still applies with an external decider. Remote predictions do not extend the user's grant. | [Gate](../vendor/freefall/src/freefall/safety/gate.py) · [Windows regression](../vendor/freefall/tests/test_safety_tasks_capture.py) |
| Observations | The client can explicitly request a bounded preview. Read-only sessions are still sensitive because they can see window content. Protect their tokens. | [Sessions](sessions.md) · [client privacy](client-privacy-issues.md) |
| Remote control | Pairing is optional and expires. A single paired device can suggest a limited draft. The local user decides whether to accept it. | [Phone scope](phone-link.md) · [transport checks](../test/test_phone_link.py) |
| Memory | SQLite and its journal files stay outside releases. Hindsight sync has a separate local bank. Memory contains preferences and evidence, never authority to approve actions. | [Memory controls](memory.md) · [storage checks](../test/test_memory.py) |
| Packaging | The export check rejects device databases, credentials by file name, private-key headers, private clipboard references and missing third-party notices. | [Export checks](../tools/check_export.py) · [long-line fixture](../test/test_export.py) |
| Updates | GitHub provenance must match the release repository, workflow, branch and source digest. The Windows updater checks ZIP paths, digest and version and waits for active readers and controllers. | [Updater tests](../test/test_managed_update.py) · [release gate](../tools/release_check.py) |

## Reproducing the review

From a checkout, use Python 3.13 for the portable checks. They use synthetic inputs. The GitHub workflow runs in isolated profiles. A direct scan of the current user's desktop is unnecessary.

```sh
python -I -B tools/check_export.py
python -I -B -m unittest discover -s test -p test_export.py
python -I -B -m unittest discover -s test -p test_managed_update.py
python -I -B -m unittest discover -s test -p test_release_check.py
gitleaks git . --log-opts=main --redact=100
osv-scanner scan source --no-resolve -L vendor/freefall/clients/Cargo.lock
```

Gitleaks 8.30.1 reported 15 generic-key candidates in the ten public commits through 4.0. Each was an exact SHA-256 match to the referenced vendor file in that same commit. The first 4.1 change (commit `599359fda`) added eight candidates. Six were verified SHA-256 digests and two were copies of the same upstream diagnostic-test canary, in a fixture and the replayable patch. Check new hits individually. No rule is suppressed for a whole directory. A pass cannot detect every secret. The release archives are also checked separately for machine-specific files and paths. The working directory and the complete pull-request history never enter the release archive.

Signed provenance establishes the builder and commit that produced an artifact. It does not measure code quality, completeness or safety. Review requested tool permissions, the active window and external model settings before granting a live session. [Local privacy and upstream license choices](../LICENSES.md) also apply to redistributed builds.
