# Voice and Live integration

## Quick wake

[Training and controls](live.md#quick-wake) · [Replay results](../paper/v42/keyword-spotting.md) · [Standard recognizers](../paper/v42/README.md)

After explicit enrollment, both **Live → Voice only** and **Live → With screen** can use a short local sound match. In standby, a failed match keeps the same input open. A match closes it before the selected reply, clears standby data and opens a fresh turn for one command. With spoken feedback off, wait for the command prompt. A requested reply that fails stops the turn. No text decision service sees microphone audio. In **With screen**, the selected view and its permissions remain in effect.

[Optional AI voices](voices.md) render a short reply locally at 44.1 kHz. On Windows the configured system voice can render it at 22.05 kHz. SkyUse prepares the AI cue once per listening session. Quick wake also prepares a supported system cue. With Quick wake and spoken cues enabled, a matching shared WASAPI endpoint plays silence until a match closes the microphone. Preparing the output can add startup time and consume power. It is released after the reply or when the turn stops. Without a matching route, SkyUse opens the usual output only when needed. Manually picked inputs stay pinned. A permission failure stops the attempt. Other platforms use on-demand playback. A [silent Windows driver probe](../paper/v42/keyword-spotting.md#windows-output-timing) tests callback timing. Acoustic delay remains unmeasured.

Only a local digest of the phrase and five or ten sequences of sound features are stored in `wake-pattern.json`. The words you enter in voice settings are held separately in `live-voice.json`. The pattern is sensitive, unencrypted and replaceable. It can match recordings and other speakers. Use **Delete pattern** in the Quick wake dialog to remove it. In this mode, **Stop** and **Esc** interrupt standby. The spoken stop command requires activation first.

## Local and upstream support

In [SkyUse Live](live.md), **With screen** shares a window or region, plus monitor and desktop views on Windows. [Voice only](live.md#listening-mode) can wait for a wake phrase in the background without sharing a view. The optional Freefall runtime also supports native realtime event streams. This page separates what the code does from what an upstream request proposed.

## Local wake phrase and drafts

Open **Live → Voice only**. The microphone starts off. [Set up local recognition](live.md#voice-and-microphone), then use **Wake phrase**, **Spoken reply**, **Microphone** and **Spoken feedback** directly on the page. Both Live views use the same **Voice and language** dialog. **Save** appears after changes to the phrase, reply or feedback mode. Saving updates both views. **Switch on** lets you try changes without saving.

Review the microphone and access settings before confirming. They apply only to this session. The microphone pauses for spoken replies and actions. There is no screen capture or input while waiting.

**Last heard** shows the latest recognized phrase, including speech that did not activate SkyUse. An acoustic match shows a status instead of a transcript. The line clears on stop. **Voice only** keeps this text off its floating bar and out of the Studio log. **With screen** can show it in the floating bar. It starts hidden for monitor and desktop sharing because revealed text may appear in the shared image.

After stopping **Voice only**, choose **Review in Live** to move the latest draft to **With screen**. Review the view and permissions before starting. In a terminal, `skyuse listen --mic` emits each accepted draft on stdout. Treat this output as private. On Windows, explicitly granted full access permits direct commands. The wake phrase cannot grant permissions or identify a speaker.

The [Studio tests](../test/test_studio_listen.py) use simulated events and a fake runner. The isolated display test checks the visible bar, stop on bar loss and draft handoff. These tests do not measure microphone quality or recognition accuracy.

## Personal vocabulary

For [#146](https://github.com/walidboulanouar/freefall/issues/146), [Custom words](live.md#custom-words) saves a separate local list. Each new recognition session reads it once. In transcripts of up to 1,024 characters SkyUse restores the spelling of exact, standalone matches after transcription. Freefall's configured hints remain separate. The personal list is never passed as a prompt. A corrected word becomes part of the text, which a later request can share with a selected provider.

**Check spelling** compares visible draft text with the local list. It accepts a single insertion, deletion, substitution or adjacent transposition between words of 5–48 letters. It skips competing matches, quoted targets, many common commands and drafts with recognized addresses or paths. These heuristics cannot identify every name or language. Review is off the input path and requires a selection. The editor checks for a changed draft and rereads the list before applying an edit. [Storage tests](../test/test_voice_words.py) · [Review tests](../test/test_studio_words.py)

The tests use text and simulated recognizers. They do not measure word error rates on hardware. If you previously used the Italian stop command `Interrompi` as a wake phrase, Studio displays the default wake phrase on load and keeps your other voice settings. Choose a distinct phrase and save it.

## Microphone level check

Choose **Test microphone** under [Voice and language](live.md#voice-and-microphone). Studio displays the selected input and waits for **Start test**. The measurement takes up to five seconds once the first packet arrives. A busy session keeps its microphone. Changing the selected device’s identity invalidates the selection. **Stop**, **Esc** or closing the dialog ends the test. The status stays visible until the worker exits.

The [local meter](../scripts/skydive_pipeline/microphone_level.py) reads 16 kHz PCM in 10 ms windows. Its display spans −60 to 0 dBFS. A signal needs 90 ms above or at −45 dBFS RMS. Three consecutive samples at or above 32,760 in magnitude flag clipping. Sustained noise can also produce a signal. In level mode only the meter and final state reach Studio. This mode sends no audio to a recognizer and writes none to disk. [Wake phrase testing](#wake-phrase-test) is separate.

A Windows ARM64 check with a simulated 48 kHz input produced 52 updates over roughly five seconds. A separate stop trial measured 35 ms from requesting a stop to worker exit through the Studio control pipe. A busy session produced no levels. These are individual software checks. Device startup and driver latency can differ. The [meter tests](../test/test_microphone_level.py) and [dialog tests](../test/test_studio_meter.py) use synthetic input.

## Wake phrase test

The [optional wake test](live.md#test-a-wake-phrase) on Windows, macOS and Linux uses local recognition only. It buffers at most five seconds of 16 kHz mono PCM16 (160,000 bytes). The first complete utterance uses the same voice activity detector and 700 ms pause as standby. A second utterance or an incomplete ending within that window fails the test. The microphone closes before recognition. An installed model has 30 seconds to decode. A native call can outlive cancellation, so Studio also supervises the process.

The Studio test sends the expected name through its private input pipe. It returns levels and fixed status codes. Only if the user checks the spelling option can one additional name appear. Each name must contain 5–40 letters with exactly one insertion, deletion, substitution or adjacent transposition between them. The optional spelling requires explicit acceptance and saving. It cannot prefix a command. No speech recording or command history is created by the test. The saved spelling is a local voice setting. This does not verify the speaker's identity.

A Windows ARM64 check on 25 December 2026 used the installed Parakeet V3 recognizer and synthetic German speech from the Hedda desktop voice. The full five-second input and the actual standby segment produced different spellings. After aligning the segments, the synthetic name “Jarvis” was recognized as “Javis”. With that variant enabled in the test profile, the standalone name passed. A greeting and a full instruction failed the wake-only test as intended. A separate listening turn requested the configured acknowledgement, produced one greeting as a draft and ignored the next utterance with no wake phrase. The speaker callback and input source were simulated. No hardware microphone, room acoustics or feedback loop was measured. These three inputs cannot establish accuracy for other voices.

[Capture and segmentation tests](../test/test_wake_check.py) · [Worker protocol](../test/test_wake_probe_cli.py) · [Dialog tests](../test/test_studio_meter.py) · [Wake rules](../test/test_live_voice.py)

## Windows input trial

We tested a German request on Windows ARM64 with the 4.2 listening worker, a locally installed Parakeet V3 recognizer and a separate [input panel](../test/desktop_panel.py). The input was synthetic speech from a local voice, resampled and fed through the audio chunk interface. A test observer recorded the reply text instead of playing it aloud. The recognizer, voice activity detection, wake matching, foreground checks, input ownership and Windows typing path ran normally.

| Step | Observed result |
| --- | --- |
| Select a field | SkyUse clicked the panel’s input button once. The panel acknowledged the click. |
| Speak the configured wake phrase | The worker produced the configured acknowledgment. The first transcription took 2.62 seconds including cold model work. |
| Dictate “Hallo, Welt.” | The worker entered its working state 167 ms after transcription started. The guarded action completed 1,079 ms later. |
| Verify at the target | The Windows edit control reported one exact match including case and punctuation. SkyUse made one input call and closed its control session. |
| Speak the stop command | The worker exited with `voice_stop`. The test closed its own panel. |

This was one instrumented run. The audio source delivered chunks faster than real time. These intervals exclude the duration of a naturally spoken request and do not estimate microphone latency. A separate draft-only run ignored an unprompted request, accepted two wake-gated requests and stopped with zero inputs. Room noise, physical microphones, acoustic echo and other languages still need hardware trials.

To repeat the behavior manually, use an empty disposable editor on Windows. Set a wake phrase and reply, explicitly select **Full access** in **Live → Voice only**, confirm and put the caret in the empty field. Speak the wake phrase, wait for the reply, then say **Schreibe folgenden Text. Hallo, Welt.** Check the exact text once and use **Stop** on the bar. With Quick wake, activate first to say **Stopp**. Avoid personal documents. The [worker tests](../test/test_listen_worker.py) also cover a foreground change during recognition, a busy microphone and interruption during input.

## A local Realtime server

Use an already running server that accepts the OpenAI Realtime WebSocket protocol, including image conversation items and function calls. A server exposing only chat completions will not work. The example uses placeholder model names and ports. Replace them with your own local services in your trusted Freefall user configuration.

```toml
provider = "vllm:your-local-vision-planner"
decider = "local"
grounder = ""
stt = "off"
live_provider = "local-realtime:your-realtime-model"

[base_urls]
vllm = "http://127.0.0.1:8000/v1"
local-realtime = "http://127.0.0.1:8178/v1"
```

Choose Live in a connected client and grant the intended screen and microphone scope. The service must already be running. `stt = "off"` disables separate push-to-talk transcription. **Live sends microphone input directly to the chosen Realtime model** while the session is active. The adapter requests text output by default. Local operation requires that the services you control also keep the data local.

Only an explicit `http` or `https` endpoint on literal `127.0.0.1` or `[::1]`, an explicit port and the `/v1` path are accepted. The adapter binds the model and endpoint for the session, sends no credentials, disables proxies, refuses redirects and has no automatic fallback. The planner, backups, pointer, decider and optional grounder must remain local. An empty grounder uses accessibility data where the client supplies it. The model-free local decider cannot verify a visual claim by itself. Use a configured local image-capable verifier for `expected` checks.

For separate on-device speech recognition, set `stt` to an installed supported local model or a verified `whisper-local` service. Set `stt_language = "de"` and optionally `stt_custom_words = ["SkyUse", "Example Lab"]` **above** the `[base_urls]` section. The custom list accepts up to 64 entries, 64 printable characters per entry and 1,024 characters overall. On-device recognition restores the spelling of exact terms. Loopback Whisper also receives the list as a prompt. Hosted STT requests never include this list. It does not configure the separate Realtime server.

## Optional hosted voice

The Freefall brain accepts `--live-provider VENDOR:MODEL` separately from the task planner. This covers [#2910](https://github.com/walidboulanouar/freefall/issues/2910) and parts of [#2613](https://github.com/walidboulanouar/freefall/pull/2613), [#2964](https://github.com/walidboulanouar/freefall/pull/2964) and [#3004](https://github.com/walidboulanouar/freefall/pull/3004). Configure the key outside the repository. In the example above, keep the local helpers, set `grounder = ""` for accessibility only and replace `live_provider` with one exact value from this table.

| Live choice | Key | Data sent when an authorized client starts Live |
|---|---|---|
| `xai-realtime:grok-voice-3.0` or `xai-realtime:grok-voice-latest` | `XAI_API_KEY` | Microphone audio, text and tool results to xAI. Grok Voice gets **no screen images**. It must ask local tools to locate or verify controls. Results can include visible labels or task details. |
| `openrouter-realtime:openai/gpt-realtime-2.1` or `openrouter-realtime:openai/gpt-realtime-2.1-mini` | `OPENROUTER_API_KEY` | Microphone audio, screen images, text and tool results through OpenRouter to OpenAI. Caller transcription is an additional billable input. |

Use the trusted user config, `FREEFALL_LIVE_PROVIDER` or a one-process override such as `skyuse freefall brain --live-provider xai-realtime:grok-voice-3.0`. The option only selects a provider. A compatible client still needs a separate `live.start` action. These choices do not enable hosted services in `skyuse live`, the local SkyUse workflow. An API key, a text planner or a general provider grant cannot select either service. Local-only speech settings block hosted Live. The two adapters also require local planners, backups, pointers, deciders and an empty or local grounder. They refuse custom service origins, redirects, proxy routing and automatic fallback.

The [Grok WebSocket protocol](https://docs.grok.com/developers/model-capabilities/audio/speech-to-speech) uses server turn detection. Corrected [transcript updates](https://docs.grok.com/developers/rest-api-reference/inference/voice) replace earlier partial captions. The user must opt into reply playback even when the provider produces audio. The cost estimate uses the [published Grok server-VAD rate](https://docs.grok.com/developers/models/speech-to-speech) of $0.08 per connected minute and $0.004 per text message, excluding tool results.

For a voice preset, add `--live-voice eve` to the Grok example, or use `live_voice` in the trusted profile. Use the preset names of the selected service. The setting is sent only for clients asking for spoken replies. A preset cannot turn on audio or start a session. The isolated tests also check the preset field for local Realtime, OpenAI, OpenRouter, Gemini Live, Gemini Duplex and Qwen. Grok tool responses resume once after the whole group of results arrives.

The [OpenRouter Realtime alpha](https://openrouter.ai/docs/guides/overview/multimodal/realtime) uses the GA event format with [provider routing](https://openrouter.ai/docs/guides/routing/provider-selection) limited to OpenAI. The last cumulative provider estimate is reported when available. Missing or invalid totals remain unknown in the benchmark. Both estimates can differ from invoices.

[Isolated wire tests](../vendor/freefall/tests/test_skyuse_hosted_realtime.py) verify selection, disclosure, exact origins, turn handling, image behavior and cost reporting with simulated replies. No paid endpoint, recording or audible output was used. Account access, endpoint availability and actual speech latency require a separate online check.

## Local speech and visual guidance

For [#959](https://github.com/walidboulanouar/freefall/issues/959), [SkyUse Live direct preparation](live.md#prepare-a-direct-command-during-a-pause) is an opt-in CLI feature for Show and Click. A partial can perform one local lookup. Only an independently confirmed transcript and unchanged window crop may use the result. No action runs on partial speech. [Offline tests](../test/test_live_preparation.py) cover revisions, interrupted recognition, stopped sessions, changed pixels, ambiguous labels and lease loss. [The GTK fixture](../test/live_prepare_xvfb.sh) supplies scripted transcripts to an isolated Linux display. It checks zero early input, one anchored native click and the new visible label. This provides no hardware STT latency measurement.

The [local speech workflow](live.md#speak-to-a-local-vision-planner) addresses [#2389](https://github.com/walidboulanouar/freefall/issues/2389) through SkyUse Guide and Pilot. Local voice activity detection and transcription feed a text-and-image planner with the latest crop. It does not require the Realtime protocol. Alongside visual guidance, `skyuse live --mic` can use an installed voice for wake replies and short feedback with `--speak replies`. This path has no hosted Responses integration.

For [#2653](https://github.com/walidboulanouar/freefall/issues/2653), Studio can reopen the Live page by choice. Permissions, microphone capture, the window and the prompt always start fresh.

For [#2596](https://github.com/walidboulanouar/freefall/issues/2596), the isolated tests reproduce one reason a typing request can need confirmation. A space can press an unknown focused control. Planned typing now requires a verified editable field and a matching identity at dispatch. A realtime turn that finishes with no usable reply or tool call displays a notice. The [speech bridge tests](../test/test_live_speech_bridge.py) exercise Unicode typing, an absent field and a field change in an unchanged image. The [isolated GTK test](../test/live_focus_xvfb.sh) runs the full input path with a scripted transcript and planner. These tests do not establish the cause of the original macOS and Gemini incident.

## Native spoken replies

### Push-to-talk feedback

For [#2101](https://github.com/walidboulanouar/freefall/issues/2101), the Mac **Voice** pane includes the same push-to-talk recorder as **Shortcuts**. Edits use a shared setting. Restoring the default leaves the other bindings intact. If a key already belongs to Open, Stop or Guide, change it there before resetting the talk key.

For #264, a malformed push-to-talk packet now discards the entire recording through release. Record the full request again. A new complete utterance starts cleanly. [Packet tests](../vendor/freefall/tests/test_skyuse_push_to_talk.py) use inert markers and replace transcription with a test double.

For #2552 and #2889, an idle companion shows **Transcribing** while recognition runs. A pending confirmation keeps its current label. An expired confirmation and an explicit refusal both withhold the command. Expiration now has a specific stop reason.

With opt-in run logging, inspect a local recording of events using `skyuse freefall replay PATH`. Replay separates the wait after key release from the planner's time to first token. Measured zeroes stay visible, and unknown timings remain absent. Keep these logs private because other events may contain task details. The [feedback tests](../vendor/freefall/tests/test_skyuse_speech_feedback.py) use simulated providers. They establish the event sequence, without estimating a subscriber's service latency.

### Windows and Linux speech

On Windows and Linux, opt in for a single session. Replace `APP` with the intended application. Choose a trusted local planner in the Freefall configuration if screen data must stay local.

```sh
skyuse native --private APP --mode guide --tts system --text "Describe this window"
```

The equivalent `skyuse freefall --tts system …` route uses the same native client. The default is `--tts off`. Windows uses the local SAPI voice. Linux looks for `/usr/bin/espeak-ng` or `/usr/bin/espeak`. If local speech or the stop monitor is unavailable, the client displays the answer as text. The flag never opens the microphone. Only the assistant’s `say` replies are eligible for playback. They can still mention visible information, so consider who can hear them. Extracted `data.result` text is a separate terminal opt-in via `--show-data`.

Press Esc twice on Windows or X11. On Linux, `skyuse native stop` also stops the session. Stopping cancels queued speech and interrupts the client’s own output. The [speech worker tests](../vendor/freefall/clients/core/src/speech.rs) use a recording of control events in memory. The [Linux process test](../vendor/freefall/clients/linux/src/speech.rs) exercises cancellation with a silent stand-in and checks that an unrelated process keeps running. These tests cover [#161](https://github.com/walidboulanouar/freefall/issues/161) without measuring physical audio latency or voice quality.

### Other voice requests

| Request | Available behavior and limits |
| --- | --- |
| [#145 Hands-free](https://github.com/walidboulanouar/freefall/issues/145) | **With screen** accepts a wake phrase during a visible, time-limited session. [Voice only](live.md#listening-mode) can stay on until stopped. Use the bar or Esc in Studio. With Quick wake, voice stop requires activation first. There is no adaptive speaker identification or log of ignored speech. |
| [#146 Custom terms](https://github.com/walidboulanouar/freefall/issues/146) | Local dictation also reads `stt_language` and `stt_custom_words` from the trusted user configuration. `FREEFALL_STT_LANGUAGE` and comma-separated `FREEFALL_STT_CUSTOM_WORDS` override those values. Spelling restoration matches exact terms. |
| [#147 Dictation](https://github.com/walidboulanouar/freefall/issues/147) | `skyuse dictate --voice --stt whisper:small` produces a draft with an installed model. To type into the selected window use Live, grant input and say “SkyUse type …”. There is no system-wide dictation shortcut. |
| [#148 Voice approvals](https://github.com/walidboulanouar/freefall/issues/148) | A spoken “yes” cannot approve a pending action. Use the visible confirmation. |
| [#149 Interruptions](https://github.com/walidboulanouar/freefall/issues/149) | Native speech starts on a complete `say` event and can be cancelled. It does not listen for interruptions or stream fragments of an unfinished reply. A separate Realtime session can handle its provider’s interruption events when microphone access is granted. |

### Mac client checks

| Reports | Source and remaining validation |
| --- | --- |
| #321 | [AppState](../vendor/freefall/app/Sources/FreefallApp/AppState.swift) defaults to voice off. Quiet sessions suppress spoken replies even if the preference is on. |
| #1207, #2285 | [MicStreamer](../vendor/freefall/app/Sources/FreefallClient/Audio.swift) selects a compatible input format, stops the input engine before tap removal and drops callbacks from an earlier recording. [Tap format](../vendor/freefall/app/Tests/FreefallClientTests/MicTapFormatTests.swift) and [lifecycle](../vendor/freefall/app/Tests/FreefallClientTests/MicStreamerLifecycleTests.swift) fixtures still need a native macOS run. No physical microphone was used. |
| #2091 | [History](../vendor/freefall/app/Sources/FreefallApp/HistoryView.swift) can copy a summary when the task has no actions. [Task book checks](../vendor/freefall/app/Tests/FreefallAppTests/TaskBookTests.swift) cover omission of the task text. The original cause of the zero-action failure remains unknown. |
| #2288 | [Input-tap diagnostics](../vendor/freefall/app/Tests/FreefallClientTests/InputTapStartTests.swift) and [focus checks](../vendor/freefall/app/Tests/FreefallClientTests/AXSearchTests.swift) address different failures. Neither grants macOS permissions or verifies a live TextEdit session. |

## Issue coverage

The source inventory covers **75 distinct issues** in the upstream snapshot. Of these, 30 are linked by the relevant pull requests and 45 additional titles mention voice, audio, Live, captions, transcription or related speech engines. A row can identify a neighboring component without claiming a fix for it.

| Area | Upstream issues | Implementation or remaining work |
| --- | --- | --- |
| Audio input and endpoints | [#1017](https://github.com/walidboulanouar/freefall/issues/1017), [#1791](https://github.com/walidboulanouar/freefall/issues/1791), [#2333](https://github.com/walidboulanouar/freefall/issues/2333) | Validation now precedes WAV writes. A 10 ms onset gate prevents a short noise from borrowing entire packet lengths. An explicit Mandarin hint delays finalization to 600 ms and disables partial actions. |
| STT configuration and answers | [#80](https://github.com/walidboulanouar/freefall/issues/80), [#82](https://github.com/walidboulanouar/freefall/issues/82), [#146](https://github.com/walidboulanouar/freefall/issues/146), [#166](https://github.com/walidboulanouar/freefall/issues/166), [#2902](https://github.com/walidboulanouar/freefall/issues/2902) | Preserves language selection and keyless compatible servers. [Personal vocabulary](#personal-vocabulary), explicit malformed-response errors and the planner’s Gemini token budget. Partial, blocked and malformed answers never become tasks. |
| Session lifecycle | [#73](https://github.com/walidboulanouar/freefall/issues/73), [#85](https://github.com/walidboulanouar/freefall/issues/85), [#119](https://github.com/walidboulanouar/freefall/issues/119), [#1359](https://github.com/walidboulanouar/freefall/issues/1359), [#1374](https://github.com/walidboulanouar/freefall/issues/1374) | The tested paths include proxy selection, startup refusal, bounded shutdown, a single acting turn and late disconnects. Real microphone hardware and host-specific reconnection UI remain outside this test. |
| Live screen control | [#71](https://github.com/walidboulanouar/freefall/issues/71), [#1765](https://github.com/walidboulanouar/freefall/issues/1765), [#2823](https://github.com/walidboulanouar/freefall/issues/2823), [#3026](https://github.com/walidboulanouar/freefall/issues/3026), [#3027](https://github.com/walidboulanouar/freefall/issues/3027) | Current geometry, command-aware backslashes, fresh named references, single primary-click grounding, page scroll verification and platform-specific app opening. A stale or held frame cannot provide positive verification. |
| Provider events | [#1634](https://github.com/walidboulanouar/freefall/issues/1634), [#1734](https://github.com/walidboulanouar/freefall/issues/1734), [#1799](https://github.com/walidboulanouar/freefall/issues/1799), [#1807](https://github.com/walidboulanouar/freefall/issues/1807), [#2524](https://github.com/walidboulanouar/freefall/issues/2524) | Serialized response requests, same-family fallback normalization, explicit reconnect handling, complete captions and exclusion of older speech IDs. Wire tests use scripted event sequences. |
| Local Live and sharing | [#957](https://github.com/walidboulanouar/freefall/issues/957), [#1598](https://github.com/walidboulanouar/freefall/issues/1598), [#2045](https://github.com/walidboulanouar/freefall/issues/2045), [#2389](https://github.com/walidboulanouar/freefall/issues/2389), [#2910](https://github.com/walidboulanouar/freefall/issues/2910) | The loopback-only Realtime adapter is separate from [optional hosted voice](#optional-hosted-voice). [SkyUse Live](live.md) can combine on-device recognition and vision. |
| Installation and verified file reuse | [#1720](https://github.com/walidboulanouar/freefall/issues/1720), [#1935](https://github.com/walidboulanouar/freefall/issues/1935), [#1959](https://github.com/walidboulanouar/freefall/issues/1959), [#2059](https://github.com/walidboulanouar/freefall/issues/2059), [#2156](https://github.com/walidboulanouar/freefall/issues/2156), [#2470](https://github.com/walidboulanouar/freefall/issues/2470), [#2696](https://github.com/walidboulanouar/freefall/issues/2696) | Existing upstream revisions, hashes and fallbacks remain in place. Repairs reuse verified bytes and avoid opening an HTTP client when every required file is local. Offline fixtures exercise replacement and missing-revision behavior. The [December file check](../paper/v42/README.md#which-files-were-checked) verified 18 pinned files in clean installations of all four local recognizers on Windows ARM64. [Check one download](../paper/v42/fresh.py) |
| Speech streaming policy | [#2513](https://github.com/walidboulanouar/freefall/issues/2513) | For known server VAD settings, keep 200 ms of pre-roll and at least 500 ms of real quiet audio, extending the tail to the server threshold plus 120 ms where needed. Then stop forwarding idle audio. Gemini Live receives an end marker. Full-duplex and unknown protocols remain continuous. Compare received `audio_s` and forwarded `audio_sent_s` in the session summary. [Tests](../vendor/freefall/tests/test_skyuse_audio_gate.py) cover short stop requests, long speech and interrupted sends. |
| Client permissions, capture and settings | [#1156](https://github.com/walidboulanouar/freefall/issues/1156), [#1182](https://github.com/walidboulanouar/freefall/issues/1182), [#1237](https://github.com/walidboulanouar/freefall/issues/1237), [#1260](https://github.com/walidboulanouar/freefall/issues/1260), [#1642](https://github.com/walidboulanouar/freefall/issues/1642), [#1778](https://github.com/walidboulanouar/freefall/issues/1778), [#1834](https://github.com/walidboulanouar/freefall/issues/1834), [#1861](https://github.com/walidboulanouar/freefall/issues/1861), [#2131](https://github.com/walidboulanouar/freefall/issues/2131), [#2497](https://github.com/walidboulanouar/freefall/issues/2497), [#2551](https://github.com/walidboulanouar/freefall/issues/2551), [#2596](https://github.com/walidboulanouar/freefall/issues/2596), [#2653](https://github.com/walidboulanouar/freefall/issues/2653), [#2702](https://github.com/walidboulanouar/freefall/issues/2702), [#2862](https://github.com/walidboulanouar/freefall/issues/2862), [#2912](https://github.com/walidboulanouar/freefall/issues/2912) | Client or packaging work. The runtime can detect missing chunks and report a disconnect. Native hotkeys, consent screens and OS permissions require their own platform tests. |
| Host speech and output | [#1612](https://github.com/walidboulanouar/freefall/issues/1612), [#1731](https://github.com/walidboulanouar/freefall/issues/1731), [#1812](https://github.com/walidboulanouar/freefall/issues/1812), [#2047](https://github.com/walidboulanouar/freefall/issues/2047), [#2171](https://github.com/walidboulanouar/freefall/issues/2171), [#2321](https://github.com/walidboulanouar/freefall/issues/2321), [#2344](https://github.com/walidboulanouar/freefall/issues/2344), [#2578](https://github.com/walidboulanouar/freefall/issues/2578) | Client playback and fallback handling need host-level evidence. Runtime output modalities honor the explicit session setting. No sound was played during this validation. |
| Cross-script commands | [#1281](https://github.com/walidboulanouar/freefall/issues/1281) | [Twenty offline text cases](planner-issues.md#cross-script-command-cases) checked routing and confirmation across five writing styles. The test used synthetic text and did not measure speech recognition. |
| Requests needing separate designs | [#147](https://github.com/walidboulanouar/freefall/issues/147), [#148](https://github.com/walidboulanouar/freefall/issues/148), [#379](https://github.com/walidboulanouar/freefall/issues/379), [#932](https://github.com/walidboulanouar/freefall/issues/932), [#1526](https://github.com/walidboulanouar/freefall/issues/1526), [#1609](https://github.com/walidboulanouar/freefall/issues/1609), [#2125](https://github.com/walidboulanouar/freefall/issues/2125), [#2342](https://github.com/walidboulanouar/freefall/issues/2342), [#2701](https://github.com/walidboulanouar/freefall/issues/2701) | The [local wake phrase](#local-wake-phrase-and-drafts) requires an explicit microphone session. Gaze tracking, command-backed speech adapters, automatic confirmation by voice, external callbacks and new hosted recipients remain separate requests. |
| CLI lifecycle, static types and benchmarks | [#1611](https://github.com/walidboulanouar/freefall/issues/1611), [#1673](https://github.com/walidboulanouar/freefall/issues/1673), [#2000](https://github.com/walidboulanouar/freefall/issues/2000), [#2511](https://github.com/walidboulanouar/freefall/issues/2511) | See the [Python type gate](engineering-issues.md#import-and-release). Audio and Live tests cover runtime behavior separately. |

## Offline evidence

The [Linux ARM64 Live check](../benchmarks/linux_live/README.md) runs in an isolated X11 window. A named button moved before dispatch. The click landed at the new location. A replacement with the same label and position was refused. While the result was uncertain, only one click reached the window. After verification two independent requests ran in sequence. Each of the three clicks had its own acknowledgment. This checks the behavior behind [#71](https://github.com/walidboulanouar/freefall/issues/71) and [#85](https://github.com/walidboulanouar/freefall/issues/85) with fixture geometry and local color checks. It does not measure speech or vision model latency.

The [Mac client](../vendor/freefall/app/Sources/FreefallClient/ClientSession.swift) limits a confirmation to the shorter of the requested interval and the user's setting. The [countdown calculation](../vendor/freefall/app/Tests/FreefallClientTests/ClientTests.swift) passed on both [Intel and Apple Silicon](https://github.com/adrianweidig/sky_use/actions/runs/51787996584). A physical confirmation popover still needs a separate check.

The focused tests use isolated controls, model replies, existing upstream recordings where available, and a loopback-only WebSocket peer. They do not measure hosted model latency, recognition accuracy on a new microphone, or a successful production model download.

From the optional Freefall environment in the repository root, run

```sh
python -m pytest vendor/freefall/tests/test_skyuse_voice_cases.py \
  vendor/freefall/tests/test_skyuse_live_cases.py \
  vendor/freefall/tests/test_skyuse_local_realtime.py
```

Set `FREEFALL_TEST_VOICE` to a read-only copy of the upstream `tests/fixtures/voice` directory to include the optional recording checks. The core SkyUse package omits those recordings. The [scope tests](../vendor/freefall/tests/test_skyuse_live_scope.py) cover the server's consent checks separately.

<details>
<summary>Pull request inventory by primary topic</summary>

All 335 source snapshots changing files under `src/freefall/audio/` or `src/freefall/live/` are listed once. A topic groups overlapping implementations, fixes and proposals. It is not a tally of features installed. Six snapshots lacked a matching pull request metadata row, so their commit subjects were used. Resolve a number at [Freefall pull requests](https://github.com/walidboulanouar/freefall/pulls?q=is%3Apr).

| Topic | Count | Pull requests |
| --- | ---: | --- |
| Optional hosted, device and experimental adapters | 47 | #69 #78 #183 #202 #254 #279 #369 #380 #396 #474 #478 #545 #585 #649 #650 #766 #988 #1008 #1010 #1012 #1030 #1134 #1310 #1315 #1507 #1707 #1811 #1878 #2127 #2132 #2401 #2402 #2447 #2495 #2574 #2613 #2634 #2637 #2645 #2730 #2802 #2820 #2914 #2954 #2984 #2990 #3004 |
| Local Realtime bridge | 2 | #1241 #2964 |
| Cross-cutting voice bundles and build integration | 32 | #33 #172 #246 #360 #483 #798 #899 #1013 #1145 #1181 #1318 #1505 #1653 #1658 #1683 #1690 #1695 #1701 #1735 #1916 #1974 #2011 #2081 #2110 #2152 #2410 #2501 #2502 #2873 #2929 #2957 #2961 |
| Capture, resampling, WAV and VAD | 40 | #4 #53 #220 #225 #226 #238 #315 #338 #372 #419 #560 #590 #674 #699 #705 #714 #773 #784 #821 #894 #982 #1277 #1400 #1589 #1749 #1794 #2169 #2348 #2396 #2446 #2460 #2566 #2591 #2714 #2782 #2790 #2807 #2852 #2950 #3023 |
| Language, stop words, intent and speculation | 39 | #12 #180 #251 #277 #297 #345 #351 #363 #387 #445 #668 #702 #718 #794 #838 #870 #914 #966 #998 #1023 #1034 #1047 #1464 #1540 #1551 #1886 #1942 #1963 #2041 #2076 #2155 #2209 #2212 #2217 #2724 #2771 #2787 #2919 #2956 |
| Local recognition and model storage | 35 | #115 #252 #414 #418 #421 #487 #500 #535 #580 #601 #704 #994 #1005 #1392 #1724 #1742 #1750 #1964 #1972 #2107 #2134 #2147 #2258 #2281 #2358 #2430 #2533 #2697 #2721 #2762 #2776 #2796 #2838 #2883 #2915 |
| Speech-to-text wire and configuration | 24 | #20 #68 #83 #101 #116 #186 #196 #234 #326 #552 #566 #581 #628 #644 #687 #698 #711 #897 #898 #1223 #1328 #2905 #2970 #3006 |
| Target resolution and grounding | 22 | #109 #307 #378 #692 #710 #789 #834 #1056 #1125 #1366 #1506 #1633 #1784 #1961 #2245 #2308 #2750 #2818 #2824 #2854 #2946 #2978 |
| Realtime and Qwen transport | 13 | #293 #761 #1184 #1254 #1339 #1371 #1581 #1636 #1644 #1693 #2486 #2529 #2571 |
| Gemini Live and Interactions | 13 | #179 #783 #1180 #1430 #1664 #1721 #1792 #1800 #1815 #1818 #1872 #1880 #2255 |
| Live session, tools, screen and feedback | 68 | #87 #104 #110 #117 #204 #244 #285 #287 #302 #329 #346 #388 #403 #408 #453 #476 #556 #568 #571 #686 #706 #741 #924 #945 #947 #1018 #1020 #1118 #1224 #1231 #1298 #1312 #1369 #1432 #1436 #1445 #1553 #1556 #1560 #1722 #1747 #1786 #1802 #1837 #1922 #1924 #1937 #2148 #2176 #2235 #2262 #2341 #2421 #2438 #2515 #2523 #2536 #2667 #2685 #2725 #2839 #2861 #2870 #2923 #2966 #2980 #3029 #3030 |

</details>
