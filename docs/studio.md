# SkyUse Studio

Use **SkyUse Studio** for a task in a window, ongoing Live guidance, a Freefall session or a local app search. [Deutsche Kurzanleitung](studio.de.md).

Run `skyuse studio` or open **SkyUse Studio** from your application menu. In the extracted ZIP, replace `skyuse` with `.\setup.cmd` on Windows or `sh setup.sh` on macOS and Linux. See [setup](getting-started.md) for platform dependencies and agent connections.

![SkyUse Studio with a synthetic window selection](media/skyuse-studio.png)

[Watch all six exercises in 48 seconds](media/skyuse-studio.mp4) · English captions · Silent MP4

The screenshot and video show Studio 4.1 on an isolated Debian ARM64 display (Xvfb) with fictional Sky Notes data. Automated mouse and keyboard events drove the actual tutorial. The video adds captions, pointer highlights and pauses for reading. No personal desktop, microphone or model was used.

## First launch

Press **F1** or choose **Tutorial** to practice without capturing a real window. Find the sample app, choose a region in the actual window picker, write a quoted command, preview its plan, identify the success line and stop a practice session with **Esc**. The exercises use synthetic data, start no services and leave your task draft in place. At the end, **Go to task** returns to a dry run. Choose a real target separately.

The installer language applies to setup only. You can change it without losing your choices. Studio starts in the system language when supported and otherwise uses English. Choose **English**, **Deutsch**, **Español**, **Français**, **Italiano**, **Português** or **简体中文** at the bottom of the sidebar. The menu is available when no task is running. Studio saves only the language code in `SkyUse/studio-language.json` under LocalAppData on Windows, Application Support on macOS or the XDG state directory on Linux. Speech recognition and the optional native Mac app have separate language settings.

Changing languages leaves your typed instructions and app names intact. Operating-system dialogs and unmodified tool output may use their own language.

Use **Ctrl+1** through **Ctrl+7** for these shortcuts. **Live** has two views on the same page. Stop a running session before switching. On macOS use **Command** in place of Ctrl.

| Page | What you can do |
|---|---|
| **1 · Task** | Select **Window region**, **Freefall** or **Native client** where available. A **Dry run** plans without sending input. **Live** on this page enables input for one task. |
| **2 · Live → With screen** | [Choose a view](live.md), ask about a window and decide whether SkyUse may listen or control apps. |
| **3 · Live → Voice only** | [Wait for a wake phrase](live.md#listening-mode) in the background. The screen stays private while you wait. |
| **4 · Learning** | Index installed apps on request, search locally and manage **Nicknames**. [What stays on the device](learning.md). |
| **5 · Memory** | Choose whether to keep local notes. Review saved entries and remove them when needed. |
| **6 · Connection** | Use [direct commands or local AI](#models), select speech recognition and choose a voice. |
| **7 · Tutorial** | Practice all six steps as often as you like with sample data. |

**Ctrl+Enter** opens the current task's review, submits a request in **With screen** or opens the confirmation in **Voice only**. **Stop** ends Studio's own job. **Esc** works while Studio has focus and during a SkyUse window session. See the [native stop controls](freefall-coverage.md#platform-matrix) when another client has focus.

**Success line** is a single line you expect in the selected region. For example, enter `Page 2 of 4` if that line appears on the next page. A unique current match ends the session before further input.

Under **Connection → Checks**, choose **Check status** to read the current decision service from local metadata. The CLI equivalent is `skyuse companion status --decision`. A model manager can report a ready service. A manually configured service still needs testing. If no service is listed, select one in your model manager and check again. The planner search is separate.

If a selected service changes or expires during a Live request, use **Connection** in the status bar. Check the last action before restarting. SkyUse neither switches models nor replays the request. You can choose **Built-in rules** to evaluate the next request locally without a decision model.

Opening Studio does not activate a microphone, connect to a model or capture a window. A dry run may still read the selected pixels, change focus if requested and contact configured providers. A full-screen Freefall session has a different scope from a SkyUse crop. Read the disclosure for the selected mode.

## Listening in the background

The [setup video](media/skyuse-listening.mp4) shows the settings and skips ahead to the extra exercise. A separate [Windows trial](voice-issues.md#windows-input-trial) tested voice input with prerecorded audio.

Open **Live → Voice only** with **Ctrl+3** or `skyuse studio --listen`. The microphone starts off. To practice silently, finish the six tutorial steps and choose **Practice voice control**. The exercise shows your wake phrase and reply or a text-only notice. It opens no microphone or other app.

![Voice only in Live. Last heard displays Open Notes. The selected Draft only mode leaves the app closed.](media/skyuse-live-voice-en.png)

*Studio 4.7 with a simulated transcript in a disposable desktop. No microphone or app was used for this illustration. The [earlier layout](media/skyuse-listening.png) matches the setup video.*

1. If you see **Set up speech**, follow it to [local speech setup](live.md#voice-and-microphone). Under **Activation**, edit **Wake phrase** and **Spoken reply**, then choose **Microphone** and **Spoken feedback**. **Voice and language** opens the detailed settings and preview.
2. **Save** appears when you change the phrase, reply or feedback mode. Save to use them in both Live views. You can also try changes for this run without saving.
3. Choose **10 minutes**, **1 hour** or **Until stopped**. Keep **Access → Draft only** for the first try. Select **Switch on**, review the permissions and confirm.

Say your wake phrase, wait for the reply or visual cue, then give one request. For [Quick wake](live.md#quick-wake), choose **Teach phrase**. Say the phrase five times with short pauses. If the samples vary, SkyUse asks for five more.

The movable bar stays visible. Check **Last heard** in Studio. Select **Stop** on the bar or press **Esc** in Studio, then choose **Review in Live** to move the latest draft to **With screen** without running it. On Windows, [direct commands](live.md#listening-mode) require **Access → Full access** in **Voice only**. Microphone selection and permissions last for one session.

## Live guidance

1. Choose **Live → With screen → Choose view**. Select a region or an entire window. Windows also offers a single monitor or the entire desktop, including visible notifications.
2. Try `Show "Save"` in a practice window. With **Mouse and keyboard** off, you control the app. **Bring to front** allows SkyUse to activate that window at startup and on new text requests.
3. Choose **Start Live**, check what SkyUse can see and do, then confirm. Use **Send** for follow-ups. **Stop** or **Esc** ends the session and clears its permissions. A session lasts up to ten minutes.

Use **Voice and language** in either Live view to [set a wake phrase and preview a reply](live.md#voice-and-microphone). To speak, set up local speech in **Connection**, then enable **Listen** before starting. With Quick wake, spoken “Stop” works after activation. **Esc** also works while you wait.

**Last heard** shows the latest recognized phrase, even without the wake phrase. You can select the text, hide it or clear it without changing access. It starts hidden when sharing a monitor or the entire desktop. Revealing it can put the text in the shared image.

**Full access this session** allows [app switching, local folders and Outlook drafts](live.md#full-access-for-one-session). It requires a whole window or display and enables activation and input. **Check step** is for a fixed view with neither full access nor a bound planner. It shares images of the view with the selected local vision service. Its advice cannot authorize input or verify success.

### Check Live from a phone

When Live is running, **Phone…** opens [private phone pairing](phone-link.md). Enter the computer’s private IP and select a matching certificate already trusted on your phone. Only **Start pairing** opens the temporary HTTPS listener. The QR code is valid for one phone and 90 seconds. Status is the default. In guidance mode with a planner you may allow two fixed suggestions for desktop review. Only you can load and send the draft from Studio. **Disconnect** ends the link. Esc also stops Live.

### Keep a floating bar in view

Select **Floating bar** above the request field before starting Live or while a session is running. Studio shrinks to a movable, always-on-top window. Its title identifies the selected app. The bar shows guidance or control, the latest session status and whether the microphone is off, paused or active.

Enter a follow-up and press **Enter** or **Send**. Typing can take focus away from the target. Select **Bring to front** at the original review if you want Live to reactivate that window on a new request. Otherwise Live pauses when focus moves. A rejected request is never replayed automatically.

**Studio** restores the full view and preserves the draft. **Esc**, **Stop** and the window close button end the current session. The bar uses the same permissions and process as the Live page. It has no global keyboard listener or separate microphone control.

## Application shortcut

Install the optional launcher with `skyuse shortcut install` and remove it with `skyuse shortcut remove`. On macOS, look in your Applications folder. On Windows, running the install command again upgrades an unmodified old Start menu shortcut to match Studio's [Windows taskbar identity](https://learn.microsoft.com/en-us/windows/win32/shell/appids). If an older Python shortcut is pinned, unpin that shortcut and pin the new **SkyUse Studio** entry instead. The launcher leaves unrelated shortcuts alone.

## Dictate a task without sharing the screen

Select **Window region** or **Native client**, then **Microphone** or **WAV** and **Draft only**. Review the prompt before allowing microphone access. One utterance ends after a pause or times out after 20 seconds. A WAV file can contain up to 30 seconds of mono or stereo 16-bit PCM, 8–96 kHz, up to 12 MiB. Stop words cancel the draft.

The speech extension and a downloaded [local speech model](freefall-coverage.md#models-and-speech) are required. Install them under **Connection** first. Studio appends the recognized text to the draft, keeps the window selection and resets the run to dry mode. Dictation never invokes a planner or dispatches an action. You can edit the text and separately start the task. Select the **Freefall** engine explicitly for the original full-screen voice flow.

The same local transcription is available as JSON on standard output. The text may remain in your terminal history or logs. Keep it private.

```sh
skyuse dictate --voice-file request.wav --stt parakeet:v3
skyuse dictate --voice --stt parakeet:v3
```

With **Window region** and no window selected, an opening request such as `Open my editor` or `Öffne „Mein Editor“` goes to [learning mode](learning.md) when you press **Start**. It fills in a local search. Choose the app before launching.

## Exact local instructions

The basic installation can perform explicit commands without starting a model or installing the optional companion. Select **Connection → Direct commands** and choose a window region. Type one quoted command per line or separate them with periods. The table shows four commands with English and German examples.

| English | German | Meaning |
|---|---|---|
| `Click "Continue".` | `Klicke auf „Weiter“.` | Click the one exact visible label in the selected OCR area. |
| `Wait for "Name".` | `Warte auf „Name“.` | Require one clear, current label before proceeding. |
| `Type "Ada".` | `Tippe „Ada“.` | Send a single line to the focused control of the selected window. |
| `Press "Ctrl+A".` | `Drücke „Strg+A“.` | Send a supported key combination. |

Copy the label exactly as it appears in the target window, even if Studio uses a different language. If the application's name is `Notes` and the button says `Next`, try these [tested phrases](../test/test_local_languages.py). Start an app search with no window selected. In Live, use a guide request to point out the button without clicking it.

| Studio | App search | Live guidance | Click in a task |
| --- | --- | --- | --- |
| English | `Open Notes` | `Show "Next"` | `Click "Next"` |
| Deutsch | `Öffne Notes` | `Zeig mir „Next“` | `Klicke auf „Next“` |
| Español | `Abre Notes` | `Muestra «Next»` | `Haz clic en «Next»` |
| Français | `Ouvre Notes` | `Montre «Next»` | `Clique sur «Next»` |
| Italiano | `Apri Notes` | `Mostra «Next»` | `Clicca su «Next»` |
| Português | `Abra Notes` | `Mostre “Next”` | `Clique em “Next”` |
| 简体中文 | `打开Notes` | `显示「Next」` | `点击「Next」` |

Between two inputs include a visible intermediate condition. A dry run reports the plan and sends no input. Later screens can only be checked when reached. An ambiguous target, missing intermediate condition, manual takeover or permission check stops the sequence. A matching label inside a window cannot identify a focused field by itself. Use typing only when the intended field is known to have focus. Try the [neutral practice form](validation-v4.md#reproduce-the-form-task).

## One window, one crop

1. Open a neutral test document with a vertical scrollbar. Run `skyuse windows` and copy its window ID. Titles are opt-in.
2. Select **Window region** and **Choose window**, then drag a rectangle inside the diagram. Leave space outside the crop. Both dimensions must be at least eight pixels and the crop must contain at most four million pixels.
3. Enter `scroll down`, choose whether SkyUse may activate that window, and try **Dry run**. Check **Details**. To allow input, select **Live** and start a new run.

The same operation in a terminal looks like this. Replace the ID and coordinates with your selection.

```sh
skyuse pilot --window 123.456 --region 40 80 690 400 --text "scroll down" --activate
skyuse pilot --window 123.456 --region 40 80 690 400 --text "scroll down" --activate --live --success-label "Page 2 of 4"
```

If you use [learning mode](learning.md#address-a-visible-window-by-nickname), replace `--window 123.456` with `--app "my editor"` or `--app-id` and an exact ID. Pilot requires one matching visible window.

Pilot uses the Freefall task loop and SkyUse's input guards. It restricts the planner to the selected crop. It forwards distinct native frames over an in-process connection at up to eight periodic updates per second by default. Choose `--fps 1` through `--fps 30` to change this. New checks immediately before input are separate. A model may sample fewer frames per turn. Repeated reads of one native frame do not count as new evidence.

The planner can move, click, double-click, right-click, drag, scroll vertically, type a single line and press supported keys. Unavailable commands stop the window run. For full Freefall commands, Guide overlays, Live audio, app-specific Background or task lists, use the [compatible client](freefall-coverage.md). For an authorized multi-window workflow use [Live with full access](live.md#full-access-for-one-session) or the `skyuse_*` tools. One client at a time can control input.

## Models

**A protected local service on Windows.** Studio can recognize an already running `mistral-5-nano` chat server managed by ASUS-Qwen4 at the fixed WSL loopback address `http://127.0.0.1:8000/v1`. Discovery reads local metadata only for this sign-in. Choose **Test digits** to authorize a text and image test. After both checks pass, save the planner or use it once. The worker checks the selected model and the Windows relay process at each request. It rejects redirects, ignores proxy settings and never saves the key in Studio. If the relay or model changes, check again. Use this only with a WSL environment you trust. A verified relay alone cannot authenticate software inside the guest.

The planner and the optional decision service have separate roles. Direct commands and **Voice only** need no chat server. SkyUse neither starts nor stops these services.

Choose **Connection → Direct commands** to pause a saved planner. **Use planner** resumes it. For free-form guidance, choose **Set up Freefall** if needed, then follow these steps.

1. Choose **Automatic setup** or, if shown, **Choose AI**. **Find locally** on the Task and Live pages opens the same list. When you visit Connection, Studio checks local model lists, installed speech packs and, on Windows, running WSL distributions. Discovery sends no screen content and leaves your current choice intact.
2. Select a planner from a service you trust. If you have just started the service, choose **Scan again**. Choose **Check planner** and, if prompted, **Test digits**. The server receives random digits as text and as a generated image. A server may load the model for this test.
3. After both checks pass, choose **Save planner**. Studio remembers the service and model for window tasks, Freefall and **Live → With screen**. Freefall uses that connection in an isolated process. Review the view and permissions on every start. If the planner is unavailable, check it again or choose **Direct commands**.

Under **Checks**, **Built-in rules** can flag proposed steps such as sending or deleting. A bound planner uses these rules. With **Direct commands**, you can choose **Local decision model** to check whether a Live request means opening an app or switching windows. SkyUse removes the target name first. The check can block a request. It cannot change the target or grant access.

For a task without any model, choose **Direct commands** and **Built-in rules**, then type a supported command. **Speech and voice** lets you choose a recognizer by name. Choosing it starts no download. Use **Set up local speech** and **Get speech model** as needed. [Voice settings and a first spoken request](live.md#voice-and-microphone)

Use **Advanced** for model identifiers from an existing Freefall configuration. Keep API keys out of these fields.

### Test a local server

For manual setup with Freefall enabled, choose **Connection → Check server**. Select Ollama, vLLM, LM Studio, oMLX or OpenAI-compatible. Enter your loopback API base, for example `http://127.0.0.1:8809/v1`. The dialog accepts a local prefix ending in `/v1`, handles IPv6 loopback and converts `localhost` to `127.0.0.1` before connecting. It does not import environment keys, proxy settings or existing model URLs.

1. Choose **List models** to request IDs. Select an entry or type a public model ID. Loading the list does not start a test.
2. Choose **Test digits**. The server receives a short text prompt and a generated four-digit image. No screen content is sent. A server may load the requested model or forward requests according to its own policy. Use only a trusted local service that needs no API key.
3. Choose **Save planner** to reuse the connection, or **Open Live once** or **Open Task once** for one launch. Review the model, address, selected view and permissions before starting. A guide or dry run can still send the task and selected view to the planner.

The one-time choice keeps the existing connection intact. **Reset**, leaving the page or ending the job restores it, even after an error. Follow-ups within the same Live session use the same local planner. Checks use local rules. Studio disables the second image watcher and does not inherit API keys, proxies or fallback providers for this job. The digit test checks responses at the selected address. It cannot verify the server's identity or what it does with requests.

**Export TOML** writes a separate `.toml` file. It never replaces an existing file or changes the Studio connection. Editing the server, URL or model invalidates the test.

To try the profile separately, use `skyuse freefall run --config "skyuse-vllm.toml" --text "Describe the selected window"` in the folder containing the saved file. Substitute its actual filename. Review any existing `FREEFALL_*_BASE_URL` overrides in that shell before starting. The profile defaults to dry-run. A real request can still share screen data with its planner. Checking four digits establishes basic text and image support only.

**Freefall instant commands** such as `scroll down`, `press tab` and `type Hello` need the companion and use the English [instant command grammar](../vendor/freefall/src/freefall/instant.py). A free-form task requires an image-capable provider. A single local vision planner with the `local` decider works without a second model. For the tested Mistral 5 Nano endpoint, `FREEFALL_REASONING_EFFORT=low` was supported.

**One local vision model** can plan and answer structured questions. Give a suitable OpenAI-compatible server its own loopback base URL and model identifier. For the example below, set `FREEFALL_OPENAI_COMPATIBLE_BASE_URL` to your local server's base URL including `/v1`. Set `OPENAI_COMPATIBLE_API_KEY` in the launching environment only if the server requires it.

```sh
skyuse pilot --window 123.456 --region 40 80 690 400 --provider openai-compatible:my-model --decider structured:openai-compatible:my-model --text "Select the blue tab"
```

**A separate local decider** is optional. Choose `--decider skyuse` to use the service already selected by [SkyUse's model setup](getting-started.md#optional-models). The companion bridge accepts a local endpoint only. A text-only service receives structured facts. For a completion check it needs visible app text. Pilot reads OCR from the current crop and discards stale evidence. A task description or the planner's claim alone cannot substitute for that evidence.

**External providers** require `--allow-hosted` for Pilot. This authorizes the chosen model connection for the request. Direct Freefall commands use their own provider settings. Check the recipients before sharing any content. Studio does not manage model servers. It can install the optional speech libraries and request an explicit model download through Freefall.

## Interpret the result

| Field | Meaning |
|---|---|
| `frames` | Distinct capture updates handed to the task session. This is separate from model calls. |
| `actions`, `applied` | Accepted actions and reported real inputs. Dry runs keep `applied` at zero. |
| `route`, `conditions`, `frames` | `local` uses explicit SkyUse commands, `instant` uses Freefall shortcuts and `planner` selects a configured provider. Conditions count confirmed intermediate labels. Frames count crops passed to the planner loop. A local OCR sequence needs no planner frames. |
| `plan`, `plan_truncated` | In a dry run, **Details** shows the first 64 accepted actions with crop coordinates, wheel ticks or character counts. The receipt omits typed values, key names, pixels and goals. |
| `verified` | True only for a unique match to the explicit success line. With input, it requires a later frame of the same target. |
| `stale_replans` | Counts commands rejected **before** dispatch because the image changed. A connected planner can examine the newer frame and make a new decision. |
| `outcome` | Completion of the requested run, a question, a stop or an unverified outcome. Without a success line, completion alone does not establish a visual result. |
| `effect_unknown`, `check_effect_before_retry` | Check what happened before considering any new action. An interrupted or unacknowledged request is never replayed automatically. |

A partial crop cannot see the rest of the application. Text input goes to the currently focused control in that window. Select the correct field first. If the task requires an unavailable confirmation, Pilot stops. The ordinary SkyUse and Freefall tools retain their own consent flows.
