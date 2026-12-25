# SkyUse Studio

Use Studio for a task in a chosen window, a Freefall session or the local application index. The current interface is in German. The examples below use the installed command name `skyuse`. From the extracted ZIP, replace it with `.\setup.cmd` on Windows or `sh setup.sh` on macOS and Linux. See [setup](getting-started.md) for platform dependencies and agent connections.

![SkyUse Studio with a synthetic window selection](media/skyuse-studio.png)

## First launch

Run `skyuse studio` or open **SkyUse Studio** in the application menu. Install the optional launcher with `skyuse shortcut install` and remove it with `skyuse shortcut remove`. On macOS, look in the user's Applications folder. The launcher checks its own files and leaves unrelated shortcuts alone.

- **Aufgabe** selects an engine and a task. **Trockenlauf** plans without sending input. **Live** enables real input for the selected run. Activating a window can change focus in either mode.
- **Lernmodus** scans installed applications on request. Browse the list or type to search. **Spitznamen** manages nicknames for the selected app. [What stays on the device](learning.md).
- **Verbindung** selects the planner, decider and speech recognizer for this Studio session. Leave planning empty for a direct window instruction. `local` uses Freefall's offline heuristics. `skyuse` uses your configured local decision endpoint. Never paste an API key in a model name.
- **Status prüfen** or `skyuse companion status --decision` reads local metadata only. `ready` means the model manager reports a current service. `configured` identifies an untested manual binding. `missing` means SkyUse has no binding. The status check never contacts a service or changes your selection.
- **Erfolgszeile** is an optional single line you expect inside the selected crop. For example, enter `Page 2 of 4` if that line appears on the next page. A unique current match ends the session before further input.
- **Stopp** ends the current Studio job. Esc works while Studio has focus and during a SkyUse window session. See the [native stop controls](freefall-coverage.md#platform-matrix) when another client has focus.

Opening Studio does not activate a microphone, connect to a model or capture a window. A dry run may still read the selected pixels, change focus if requested and contact configured providers. A full-screen Freefall session has a different scope from a SkyUse crop. Read the disclosure for the selected mode.

## Dictate a task without sharing the screen

Select **Fensterausschnitt** (one window) or **Nativer Client**, then **Mikrofon** or **WAV** and **Als Entwurf**. Review the prompt before allowing microphone access. One utterance ends after a pause or times out after 20 seconds. A WAV file can contain up to 30 seconds of mono or stereo 16-bit PCM, 8–96 kHz, up to 12 MiB. Stop words cancel the draft.

The speech extension and a downloaded [local speech model](freefall-coverage.md#models-and-speech) are required. Install them under **Verbindung** first. Studio appends the recognized text to the draft, keeps the window selection and resets the run to dry mode. Dictation never invokes a planner or dispatches an action. You can edit the text and separately start the task. Select the **Freefall** engine explicitly for the original full-screen voice flow.

The same local transcription is available as JSON on standard output. The text may remain in your terminal history or logs. Keep it private.

```sh
skyuse dictate --voice-file request.wav --stt parakeet:v3
skyuse dictate --voice --stt parakeet:v3
```

With **Fensterausschnitt** and no window selected, an opening request such as `Open my editor` or `Öffne „Mein Editor“` goes to [learning mode](learning.md) when you press **Starten**. It fills in a local search. Choose the app before launching.

## Exact local instructions

The basic installation can perform explicit commands without starting a model or installing the optional companion. Choose a window crop and leave the planner field empty. Type one quoted command per line or separate them with periods. These are the supported forms.

| English | German | Meaning |
|---|---|---|
| `Click "Continue".` | `Klicke auf „Weiter“.` | Click the one exact visible label in the selected OCR area. |
| `Wait for "Name".` | `Warte auf „Name“.` | Require one clear, current label before proceeding. |
| `Type "Ada".` | `Tippe „Ada“.` | Send a single line to the focused control of the selected window. |
| `Press "Ctrl+A".` | `Drücke „Strg+A“.` | Send a supported key combination. |

Between two inputs include a visible intermediate condition. A dry run reports the plan and sends no input. Later screens can only be checked when reached. An ambiguous target, missing intermediate condition, manual takeover or permission check stops the sequence. A matching label inside a window cannot identify a focused field by itself. Use typing only when the intended field is known to have focus. Try the [neutral practice form](validation-v4.md#reproduce-the-form-task).

## One window, one crop

1. Open a neutral test document with a vertical scrollbar. Run `skyuse windows` and copy its window ID. Titles are opt-in.
2. Select **Fensterausschnitt** and **Fenster wählen**, then drag a rectangle inside the diagram. Leave space outside the crop. Both dimensions must be at least eight pixels and the crop must contain at most four million pixels.
3. Enter `scroll down`, choose whether SkyUse may activate that window, and try **Trockenlauf**. Check **Details**. To allow input, select **Live** and start a new run.

The same operation in a terminal looks like this. Replace the ID and coordinates with your selection.

```sh
skyuse pilot --window 123.456 --region 40 80 690 400 --text "scroll down" --activate
skyuse pilot --window 123.456 --region 40 80 690 400 --text "scroll down" --activate --live --success-label "Page 2 of 4"
```

If you use [learning mode](learning.md#address-a-visible-window-by-nickname), replace `--window 123.456` with `--app "my editor"` or `--app-id` and an exact ID. Pilot requires one matching visible window.

Pilot uses the Freefall task loop and SkyUse's input guards. It restricts the planner to the selected crop. It forwards distinct native frames over an in-process connection at up to eight periodic updates per second by default. Choose `--fps 1` through `--fps 30` to change this. New checks immediately before input are separate. A model may sample fewer frames per turn. Repeated reads of one native frame do not count as new evidence.

The planner can move, click, double-click, right-click, drag, scroll vertically, type a single line and press supported keys. Unavailable commands stop the window run. For full Freefall commands, Guide overlays, Live audio, app-specific Background or task lists, use the [compatible client](freefall-coverage.md). For an authorized multi-window workflow use the original `skydive_*` tools. The input lease prevents two engines acting at once.

## Models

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
