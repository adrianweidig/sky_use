# SkyUse Live

Use **Live** to find a button, dictate a request or work across apps. You choose what SkyUse can see and which actions it may take. A small badge shows the current activity. Press **Esc** to stop.

[Deutsch](live.de.md) · [Listening mode](#listening-mode) · [Watch a 32-second session](media/skyuse-live.mp4) · [Recording and measurements](live-evidence.md)

## Try the guide

1. Open a practice window with a visible **Save** button. In [Studio](studio.md), choose **Live → Choose view**.
2. Select the app, draw a rectangle around the button in the diagram and choose **Use region**. The diagram shows dimensions only.
3. Enter `Show "Save"`. Copy the exact label from your window. Leave **Mouse and keyboard** and **Listen** off.
4. Choose **Start Live**, review the selected area and permissions, then confirm. Bring the practice window to the front if needed. A pink marker points to the label. You decide whether to click.
5. Use **Send** for a follow-up. **Stop** or **Esc** ends the session and clears its permissions. Studio sessions last up to ten minutes.

The guide uses local text recognition. It needs one complete, unambiguous label. If the marker disappears, check that the whole label is visible and appears only once in the selection. No model is needed.

**Open Studio on the Live page** saves the page name in `SkyUse/studio-startup.json`. It never starts capture or listening. Clear the checkbox to start on the Task page again.

## What SkyUse can see

| Choose view | What is shared |
|---|---|
| **Use region** | SkyUse captures the window locally and analyzes only your rectangle. This is the smallest choice. |
| **Entire window** | The whole selected app window, including any private fields it displays. |
| **Entire monitor** on Windows | Everything visible on that display, including other apps and notifications. |
| **Entire desktop** on Windows | The combined view of all monitors. Close private content first. |

Selecting a view gives no input permission. For a window, **Bring to front** allows activation at startup and on new text requests. **Mouse and keyboard** allows guarded input in the selected window throughout the session. A rectangle limits visual targeting. Typing goes to the focused field, which may extend outside it. Check the cursor before asking SkyUse to type.

A shared screen starts in guidance mode. Controlling an app from a screen requires [full access](#full-access-for-one-session). If you select a local vision service, it can receive images of the entire area you share, even for guidance.

## Voice and microphone

Set up local recognition in **Connection → Speech and voice**. Choose **Set up local speech** if needed, select a recognizer and choose **Get speech model** if the model is missing. Both downloads need confirmation. Direct commands need no AI planner.

Open **Live → Voice and microphone** or **Listening mode → Voice and language**. Under **Microphone for this session**, choose an input. **Test microphone** shows a notice. Only **Start test** opens the selected input for five seconds. Speak normally and watch the local level meter. Choose **Stop** or press **Esc** to end early.

Studio flags silence, clipping or a busy device. It saves and sends no audio and runs no commands. A signal confirms that sound reaches the input. The test does not check transcription. [Example with a simulated signal](media/skyuse-input-test.png) · [Test details](voice-issues.md#microphone-level-check)

Set **Wake phrase** and **Reply to the wake phrase**. Under **What SkyUse reads aloud**, choose **Reply only**, **Reply and results** or **Off**. Pick a voice, adjust speed, volume and the wait after the reply, then choose **Preview** to hear the reply without opening the microphone. Choose **Save**.

**Language of your requests** and **Reply language** are independent. Canary accepts an English, German, French or Spanish hint. Parakeet and Whisper detect the language. On macOS, use the system volume control.

To use speech in Live, choose a view, enable **Listen**, select **Start Live** and confirm. Say the wake phrase and request together or pause for the reply. By default, you have 12 seconds to start your request after the reply. Use the wake phrase again for each new request. The microphone pauses during final recognition, spoken replies and actions. Say **“Stop”** while listening or press **Esc**.

## Listening mode

[Setup video · 32 s](media/skyuse-listening.mp4) · [View the Listening page in Studio](media/skyuse-listening.png) · [Practice in Studio](studio.md#listening-in-the-background)

Open **Listening mode** with **Ctrl+3**, **Command+3** on a Mac or `skyuse studio --listen`. It starts off. If **Set up speech** appears, [set up local recognition](#voice-and-microphone) first. While waiting for the wake phrase, SkyUse processes audio locally without capturing the screen or sending input. No AI planner is involved.

### Set up activation

| Field | What to choose |
|---|---|
| **Wake phrase** | Enter one to five words. “Stop” is reserved for ending the session. |
| **Spoken reply** | Enter up to 100 characters on one line. Leave it empty for the default reply in your chosen language. |
| **Microphone** | Keep **Default microphone** or pick an input for this session. Use **Refresh** after reconnecting a device. |
| **Spoken feedback** | Choose **Reply and results**, **Reply only** or **Off**. Off disables the reply field and keeps status messages on screen. |

**Save** appears when you change the wake phrase, reply or feedback mode. Saving updates local preferences for both Listening mode and Live in `SkyUse/live-voice.json`. To try changes temporarily, choose **Switch on** without saving. **Voice and language** opens the detailed settings and **Preview**.

### Start and stop

1. Choose **10 minutes**, **1 hour** or **Until stopped**. Keep **Access → Draft only** for the first try. Choose **Switch on**, check the microphone, duration and permissions, then confirm.
2. Keep Studio open. The movable bar shows the listening state and **Stop** while you use other apps. It hides your request. Losing the bar stops listening.
3. Say your wake phrase, then your request. If replies are enabled, you can wait for the spoken reply between them. Studio shows only the latest draft. Nothing runs.
4. Choose **Stop** on the bar or press **Esc** in Studio. Windows also checks Esc while another app has focus. You can say **“Stop”** while listening or close Studio. The microphone choice and all permissions expire when the session ends.

**Review a draft.** After stopping, choose **Review in Live** before leaving the page. Studio asks before replacing existing Live text. It never submits the draft for you. **Discard** clears it. Drafts work on Windows, macOS and Linux, including Wayland. Live review needs Windows, macOS or X11.

**Direct commands on Windows.** Choose **Access → Full access** before switching on and confirm the grant. Anyone within microphone range can then use the wake phrase to issue supported commands without another prompt. SkyUse can open apps and folders, switch windows, inspect the active window and send mouse or keyboard input. Keep the target in front while speaking. Check uncertain results before trying again.

The [folder and Outlook limits](#full-access-for-one-session) apply. Speech and screen text cannot grant full access. Stop and start a new session to change permissions. For AI planning, use Live.

If you see no speech signal, check the selected input and its mute switch. A quiet microphone can stay active. SkyUse checks the selected device when it opens. If the device changes or disappears, select it again.

### Listen from a terminal

This example turns on the microphone for up to ten minutes with an installed speech model. The terminal defaults to the wake phrase `SkyUse`. Use `--wake-word` and `--acknowledgement` to change the phrase and reply for one run. **Each draft appears in the terminal output** and may remain in scrollback or logs. The floating stop bar belongs to Studio.

```sh
skyuse listen --mic --seconds 600 --stt canary:180m-flash --speech-language en --speak ack
```

Press **Ctrl+C** to stop. The default `--seconds 0` runs until stopped. The default `--speak replies` includes brief feedback. For a particular input, use the [device pair](#terminal-examples). On Windows only, adding all three flags `--full-access --activate --apply` authorizes direct commands for this run.

## Full access for one session

From **Task**, choose **Open in Live** or start your request with “You have full access, open Outlook”. Selecting a monitor or desktop in **Task** also opens this review. A change of page runs nothing. Check the target, view and access settings, then choose **Start Live**. A spoken request cannot expand a running session’s permissions.

Choose **Entire window** or a Windows display, then **Full access this session**. If you started with a rectangle, Studio asks before expanding it. Turn off **Check step** first. Full access enables activation and input. **Listen** remains separate.

You can also begin the first typed request with `Full access for this session. Switch to Notes`. Review the expanded scope before confirming **Start Live**. During a running session, a follow-up, speech or visible text cannot add permission. Stop and start again to change it.

| Example request | What to expect |
|---|---|
| `Switch to Notes` | SkyUse checks for a unique visible window and verifies focus before following it. |
| `Open Notes` | Opening an app by name needs a unique, launchable entry in the [local app index](learning.md). |
| `Open folder Documents/Samples` | The folder must already exist and be accessible to your account. Use a named home folder or an absolute local path. Network shares and paths containing `..` are excluded. Check which folder opened before continuing. |
| `Type the following text "Open Notes."` | Types the quoted text once in the focused field. This only needs input permission in a selected window. |

With a shared display, the image source stays read-only. For input, SkyUse locates one foreground window inside the shared display and reserves control of that window for the request. If another client controls the desktop, wait. If the result is unclear, check the window before repeating anything.

### Prepare an Outlook draft on Windows

Try `Open Outlook and draft an email to test@example.org with subject "Planning" and body "Hello team!"` only if you want a real draft. The direct command creates an unsent message with one recipient, a subject and plain text. The mailbox may sync the draft. It never sends the email.

Classic Outlook can save, display and verify the new draft when its registration and the active compose window match. New Outlook can receive a compose request, but SkyUse cannot read back its fields through that route. If both versions are installed, select the intended Outlook window first. Check the recipient, subject and body yourself before another request. A message that the request was made does not establish that the draft was saved.

## Terminal examples

Run `skyuse windows` and replace the example ID and window-relative coordinates. These examples use shell quoting. Bring the selected window to the front yourself or add `--activate` to allow that focus change.

```sh
skyuse live --window 123.456 --region 20 24 650 280 --share-window --text 'Show "Next"'
```

List installed voices and input devices without recording. The second command plays the example. The last starts Live with a previously installed speech model. CLI options apply to that invocation.

```sh
skyuse voice --list
skyuse voice --preview --voice-language en
skyuse live --window 123.456 --whole-window --share-window --mic --stt canary:180m-flash --speech-language en --speak ack
```

For a Windows display, run `skyuse windows --screens`. Replace the sample ID with the returned `monitor-…` or `desktop-…` ID. The example only shows a marker.

```sh
skyuse live --screen monitor-abcdef0123456789 --share-screen --text 'Show "Save"'
```

| What you grant | What happens |
|---|---|
| `--window ID --share-window` | Choose either `--region X Y WIDTH HEIGHT` for part of the window up to four million pixels or `--whole-window`. |
| `--screen ID --share-screen` | Select one Windows monitor or the desktop. Screen and window options are mutually exclusive. |
| `--full-access --activate --apply` | Enable cross-app requests for the session. Requires a whole window or screen. Incompatible with `--success-label`, `--watch`, `--ground` and `--prepare-direct`. |
| `--activate` | Allow focus at startup and when you send a new text request from Studio or the input pipe. Focus loss alone never triggers reactivation. |
| `--apply` | Allow guarded mouse and keyboard actions for this session. Pointer targets come from the crop. Keystrokes go to the focused control of the selected window, which can extend beyond the crop. Existing action and focus checks remain active. |
| `--mic --stt NAME` | Choose `parakeet:v3`, `canary:180m-flash`, `whisper:small` or `whisper:turbo`. |
| `--mic-device INDEX --mic-device-key KEY` | To use a particular microphone for this session, add both flags with `--mic`. Copy `index` and `key` from the same entry under `inputs` in `skyuse voice --list`. |
| `--speak MODE` | Live defaults to `off`. Use `ack` for the wake reply or `replies` to include short status messages. Both require the microphone option. |
| `--wake-word`, `--acknowledgement`, `--command-seconds` | Set a phrase of up to five words, a reply of up to 100 characters and a wait of 3–30 seconds. The default wake phrase is SkyUse. |
| `--speech-language`, `--voice-language`, `--voice-name` | Set the recognition hint, spoken language and exact installed voice name. |
| `--voice-rate`, `--voice-volume` | Use −6 to 6 for speed and 1 to 100 for volume where supported. |
| `--prepare-direct` | Opt into a provisional, local OCR lookup while listening. Requires `--mic --stt NAME` with the built-in direct planner. |
| `--seconds 600 --fps 8` | Default duration and periodic sampling rate. Use 1–3,600 seconds and 1–30 samples per second. Actual rates depend on capture, OCR and the model. |
| `--lang de` | Use German for the badge. The default is English. |

Use `Click "Next"`, `Type "Example"` or `Press "Tab"` for explicit local commands. The equivalent German verbs include `Klicke auf`, `Schreibe` and `Drücke`. With input off, SkyUse previews these commands. With input on, one command executes once. A sequence can wait for an intermediate label, for example `Click "Next". Wait for "Name". Type "Ada".`

For a fixed window, add `--success-label "Ready"` to stop on one exact current match. After an input it must be a newer frame. A model saying “done” or an acknowledged keypress alone cannot verify the result. If the effect of an input is unknown, examine the window before issuing another command.

## Optional local models

The [Companion installation](freefall-coverage.md) enables the planner and local speech. Choose an already running local service for the planner. SkyUse never starts or switches the service. Only use a trusted installation configured to process requests locally. An independently operated server controls its own logs and upstream connections.

| Option | Role |
|---|---|
| `--provider vllm:MODEL` | Ask a natural-language question about the selected view. Also accepts `ollama:MODEL`, `lmstudio:MODEL`, `omlx:MODEL` and `openai-compatible:MODEL`. The configured Freefall endpoint must use loopback. Ollama cloud tags are rejected. |
| `--decider local` | Default offline Freefall task checks. Use `--decider skyuse` for a configured local decision service. |
| `--watch "Is the form ready for the next step?"` | Continuously assess a proposed step using a local [SkyUse decision service](models.md) with image capability. Uses the configured parallelism. Advice cannot trigger input or complete the session. |
| `--ground "the round settings icon"` | Track one visual description with the configured local `grounding` service. Use instead of `--text` at startup. Live discards a reply if the crop changed and never clicks the predicted location. Sending a new request ends this tracker. |

For natural-language guidance, keep `--apply` off. Live uses Freefall Guide with in-memory context for up to six recent Guide turns. It can show a short model reply and one current point, highlight, arrow or circle. The overlay displays a plain text excerpt for up to 15 seconds. It clears on a crop change or when you leave the window. Model replies are suggestions. For the full Freefall drawing vocabulary and other clients, see [Freefall coverage](freefall-coverage.md).

### Prepare a direct command during a pause

```sh
skyuse live --window 11.22 --region 20 30 900 600 --share-window --mic --stt whisper:small --prepare-direct
```

Use the default wake phrase for this option. Try “SkyUse, show Next”. After about 250 ms of quiet, one provisional local recognition can start while the microphone remains open. For a single Show or Click request, SkyUse looks up the label inside the crop. It can reuse a guide pin only after a separate recognition of the complete utterance matches exactly. Click still requires `--apply` for real input, all normal consent checks and another OCR match against the original target.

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

Events on stdout report `event` set to `live`, the status, mode, microphone state, counts and elapsed time. During a session, `full_access` shows the selected scope. With speech enabled, check `mic_stage`, `awaiting_command` and `voice_notice`. The final event adds `outcome`, `reason`, `effect_unknown` and `check_effect_before_retry`. Requests, transcripts, model replies, OCR text, images and session tokens are omitted. For sensitive requests prefer the pipe over a command line visible in process listings.

## Platform checks

- **Windows** supports window, monitor and desktop views. A display change or a closed indicator can stop screen capture. Windows can deny a focus transfer. Bring the target forward manually if necessary.
- **Linux X11** needs XComposite, XDamage and SHAPE 1.1. Install Tesseract for OCR and XTest plus working AT-SPI bindings for input. A missing or unreadable keyboard target stops typing. On Debian, check `python3-gi` and `gir1.2-atspi-2.0`.
- **macOS** uses non-activating AppKit panels. Grant Screen Recording and the input permissions described in [setup](getting-started.md). Physical Mac validation is pending.
- **Wayland** supports [voice drafts](#listening-mode) and view-only desktop access. Live requires a controllable window and an independent stop signal.

Moving or resizing the selected window can end the session. A background window pauses guidance and microphone access. Focus loss during an active task stops that task. To switch apps, use a verified request with full access or start a fresh session.

The [isolated Linux test](../test/live_xvfb.sh) uses Xvfb, Openbox, a synthetic GTK window, Tesseract and AT-SPI inside a disposable container. The [core tests](../test/test_companion_live.py) simulate input and speech. The [Guide tests](../test/test_live_guide.py) use synthetic JPEGs, a scripted planner and a simulated local grounding response.
