# SkyUse Live

Live keeps a single selected window open for follow-up requests. A small badge shows the current mode, activity and microphone state. A pink pointer can follow a label while you operate the app yourself. Press **Esc** to end the whole session.

[Watch a 32-second session](media/skyuse-live.mp4) · [Test conditions and measured response times](live-evidence.md)

## Try the guide

In [Studio](studio.md), open **Live**, choose a visible window, select a crop and enter `Show "Next"` or `Zeige „Weiter“`. Start with input and microphone off. If the target is behind Studio, allow activation or bring it to the front yourself. Follow-up requests keep the original permissions and window.

Select **Open Studio on the Live page** if you want to return there after a restart. Only the page name is stored in `SkyUse/studio-startup.json`. Restarting Studio clears the window, request, microphone and input permissions. Uncheck the option to return to the Task page on startup.

From a terminal, run `skyuse windows` and substitute a real ID and window-relative crop here.

```sh
skyuse live --window 123.456 --region 20 24 650 280 --share-window --text 'Show "Next"'
```

The guide looks for a unique, complete line of visible text. It withdraws the marker when the crop changes and checks again. Partial, duplicate, clipped or low-confidence results get no pin. The default uses local OCR. No model or subscription is required.

| What you grant | What happens |
|---|---|
| `--share-window` | Required. SkyUse captures the named window locally. Live samples the selected crop. Only that crop can reach a planner or vision service. Select a proper subregion of at most four million pixels. |
| `--activate` | Allow focus at startup and when you send a new text request from Studio or the input pipe. Focus loss alone never triggers reactivation. |
| `--apply` | Allow guarded mouse and keyboard actions for this session. Pointer targets come from the crop. Keystrokes go to the focused control of the selected window, which can extend beyond the crop. Existing action and focus checks remain active. |
| `--mic --stt NAME` | Enable the local microphone for individual utterances while the target is in front. The microphone closes before final recognition and during tasks. |
| `--prepare-direct` | Opt into a provisional, local OCR lookup while listening. Requires `--mic --stt NAME` with the built-in direct planner. |
| `--seconds 600 --fps 8` | Default duration and periodic sampling rate. Use 1–3,600 seconds and 1–30 samples per second. Actual rates depend on capture, OCR and the model. |
| `--lang de` | Use German for the badge. The default is English. |

Use `Click "Next"`, `Type "Example"` or `Press "Tab"` for explicit local commands. The equivalent German verbs include `Klicke auf`, `Schreibe` and `Drücke`. With input off, SkyUse previews these commands. With input on, one command executes once. A sequence can wait for an intermediate label, for example `Click "Next". Wait for "Name". Type "Ada".`

For a session-wide stopping condition add `--success-label "Ready"`. Only one exact match in a current check can verify the goal. After an input it must be a newer frame. A model saying “done” or an acknowledged keypress alone cannot verify the result. If the effect of an input is unknown, examine the window before issuing another command.

## Optional local models

The [Companion installation](freefall-coverage.md) enables the planner and local speech. Choose an already running local service for the planner. SkyUse never starts or switches the service. Only use a trusted installation configured to process requests locally. An independently operated server controls its own logs and upstream connections.

| Option | Role |
|---|---|
| `--provider vllm:MODEL` | Ask a natural-language question about the crop. Also accepts `ollama:MODEL`, `lmstudio:MODEL` and `openai-compatible:MODEL`. The configured Freefall endpoint must use loopback. Ollama cloud tags are rejected. |
| `--decider local` | Default offline Freefall task checks. Use `--decider skyuse` for a configured local decision service. |
| `--watch "Is the form ready for the next step?"` | Continuously assess a proposed step using a local [SkyUse decision service](models.md) with image capability. Uses the configured parallelism. Advice cannot trigger input or complete the session. |
| `--ground "the round settings icon"` | Track one visual description with the configured local `grounding` service. Use instead of `--text` at startup. Live discards a reply if the crop changed and never clicks the predicted location. Sending a new request ends this tracker. |

For natural-language guidance, keep `--apply` off. Live uses Freefall Guide with in-memory context for up to six recent Guide turns. It can show a short model reply and one current point, highlight, arrow or circle. The overlay displays a plain text excerpt for up to 15 seconds. It clears on a crop change or when you leave the window. Model replies are suggestions. For the full Freefall drawing vocabulary and other clients, see [Freefall coverage](freefall-coverage.md).

For speech, install a supported local model first. Use `--mic --stt parakeet:v3`, `canary:180m-flash`, `whisper:small` or `whisper:turbo`. Begin each spoken request with **SkyUse**, for example “SkyUse, show Next”. During listening, “Stop” or “Stopp” ends the session without the wake phrase. Esc also works during a task. Live provides visual feedback and does not synthesize speech. Missing models cause an error before capture.

### Prepare a direct command during a pause

```sh
skyuse live --window 11.22 --region 20 30 900 600 --share-window --mic --stt whisper:small --prepare-direct
```

Try “SkyUse, show Next”. After about 250 ms of quiet, one provisional local recognition can start while the microphone remains open. For a single Show or Click request, SkyUse looks up the label inside the crop. It can reuse a guide pin only after a separate recognition of the complete utterance matches exactly. Click still requires `--apply` for real input, all normal consent checks and another OCR match against the original target.

Renewed speech, a correction, a changed crop or a draft older than 1.5 seconds invalidates a prepared request. Repeat it if the badge asks for input. A typed request takes priority. Losing focus suspends listening and Esc stops the session. Without a usable partial transcript, the normal final-only path remains available.

This mode uses no other planner, watcher or decision service. It can reduce the wait to display a guide on a stable screen. It also adds a local transcription pass, so a busy recognizer can take longer. Leave it off on rapidly changing screens.

### Speak to a local vision planner

The planner only needs text and image input. With a trusted local server and a downloaded speech model, try the following in a neutral test window. Replace the ID, crop and model name first.

```sh
skyuse live --window 11.22 --region 20 30 900 600 --share-window --mic --stt whisper:small --provider ollama:MODEL
```

Ask “SkyUse, where is the save button?” SkyUse detects a complete utterance, closes the microphone, transcribes locally and sends the request and current crop to the selected planner. Raw microphone audio stays out of the planner. Live disables any backup planners from the Freefall profile. It listens again after handling each request.

For typing, focus a plain text field inside the crop and explicitly add `--apply`. Say “SkyUse, type Launch day, then stop.” Without a planner, a single literal can also use `tippe` or `gõ`. Lowercase and uppercase follow the transcript. A closing “then stop”, “dann stopp” or “rồi dừng” outside a quoted literal ends the session after this typing request. Use a planner for instructions that specify a destination or a condition.

Before a planned typing action, Pilot checks for an editable field wholly inside the crop and compares the field identity again just before input. Only its role reaches the safety check. A protected, missing or changed field requires attention. This check supports native Windows Edit and RichEdit controls, writable macOS accessibility text fields and editable Linux AT-SPI entries. A browser container alone does not identify a field. Check the visible result before retrying.

## Local input pipe

Add `--stdio` to send UTF-8 JSON, one object per line. Keep stdin open while the session runs. Closing the pipe cancels remaining work. Only one request runs at a time. Busy requests are dropped.

```jsonl
{"op":"ask","text":"Show \"Next\""}
{"op":"status"}
{"op":"stop"}
```

Each event on stdout contains `event` set to `live`, a status, origin, mode, microphone flag, sampled frame count, request and action counts, acknowledged inputs, elapsed milliseconds and a verification flag. The final event adds `outcome`, `reason`, `effect_unknown` and `check_effect_before_retry`. Requests, transcripts, model replies, OCR text, images and session tokens are omitted. For sensitive requests prefer the pipe over a command line visible in process listings.

## Platform checks

- **Windows** uses the native capture stream and non-activating layered windows. Windows can deny a focus transfer. Bring the target forward manually if necessary.
- **Linux X11** needs XComposite, XDamage and SHAPE 1.1. Install Tesseract for OCR and XTest plus working AT-SPI bindings for input. A missing or unreadable keyboard target stops typing. On Debian, check `python3-gi` and `gir1.2-atspi-2.0`.
- **macOS** uses non-activating AppKit panels. Grant Screen Recording and the input permissions described in [setup](getting-started.md). Physical Mac validation is pending.
- **Wayland** remains view-only. Live requires a controllable window and an independent stop signal.

Changing the window, size, position or capture identity can end the session. A background target pauses guidance and microphone access. Focus loss during an active task stops that task. Start a fresh session to select another window.

The [isolated Linux test](../test/live_xvfb.sh) uses Xvfb, Openbox, a synthetic GTK window, Tesseract and AT-SPI inside a disposable container. The [core tests](../test/test_companion_live.py) simulate input and speech. The [Guide tests](../test/test_live_guide.py) use synthetic JPEGs, a scripted planner and a simulated local grounding response.
