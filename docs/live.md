# SkyUse Live

Open **Live** in SkyUse Studio. Choose **Voice only** to dictate a draft or **With screen** to ask about a window and guide an action. Both views use the same voice settings. Choosing a view leaves the microphone and capture off. Review the permissions before starting. **Esc** stops the session.

[Deutsch](live.de.md) · [Voice only](#listening-mode) · [Watch a 32-second session](media/skyuse-live.mp4) · [Recording and measurements](live-evidence.md)

## Try the guide

1. Open a practice window with a visible **Save** button. In [Studio](studio.md), choose **Live → With screen → Choose view**.
2. Select the app, draw a rectangle around the button in the diagram and choose **Use region**. The diagram shows dimensions only.
3. Enter `Show "Save"`. Copy the exact label from your window. Leave **Mouse and keyboard** and **Listen** off.
4. Choose **Start Live**, review the selected area and permissions, then confirm. Bring the practice window to the front if needed. A pink marker points to the label. You decide whether to click.
5. Use **Send** for a follow-up. **Stop** or **Esc** ends the session and clears its permissions. Studio sessions last up to ten minutes.

The guide uses local text recognition. It needs one complete, unambiguous label. If the marker disappears, check that the whole label is visible and appears only once in the selection. Under **Connection → Direct commands**, keep **Built-in rules** to work without a planner or decision model.

Use **Ctrl+2** for **With screen** or **Ctrl+3** for **Voice only**. On a Mac use **Command** instead of **Ctrl**. Stop the current session before switching. **Open Studio on the Live page** saves the page name in `SkyUse/studio-startup.json`. It never starts capture or listening. Clear the checkbox to start on the Task page again.

## Ask about one label

In **With screen**, type a question or use your wake phrase if listening is enabled. Use the exact wording from the app. Live searches the shared area with local OCR and marks one clear match. Even with full access, a question sends no clicks or keystrokes and leaves focus alone.

Start a new Live session in Studio with a question and it opens a reader for that window. [Another client can keep control](live-evidence.md#a-reader-beside-a-controller). This reader can answer follow-up questions. To send input, stop it and start Live with the required permission. Asking a question during an existing control session leaves its permissions in place. The CLI uses this reader for an initial question without `--apply` or `--activate`.

| Language | Find a button | Check a status |
|---|---|---|
| English | `Where is "Save note"?` | `Is Saved visible?` |
| German | `Wo ist Speichern?` | `Ist „Gespeichert“ sichtbar?` |
| Spanish | `¿Dónde está Guardar?` | `¿Está visible «Guardado»?` |
| French | `Où est « Enregistrer » ?` | `«Enregistré» est-il visible ?` |
| Italian | `Dov’è Salva?` | `È visibile Salvato?` |
| Portuguese | `Onde está Salvar?` | `Salvo está visível?` |
| Chinese | `「保存」在哪里？` | `能看到已保存吗？` |

Ask about one complete label of up to 120 characters. Keep actions in a separate request. If the text appears twice, narrow the shared area. If the window is in the background, bring it forward yourself and ask again. A missing marker can mean OCR missed the text.

You can name a control before a quoted label, as in `Where is the button “Save note”?`. For speech, try `Where is the button to save?` when the visible label is “Save”. The marker identifies text. It cannot certify the control's role. For French, `Où est le bouton pour enregistrer ?` helped both test voices distinguish “save” from “saved”.

For [faster spoken follow-ups](live-evidence.md#spoken-questions-after-the-wake-cue), enable **Listen**, select local Parakeet v3 and start Live on a window with a typed question. Say your wake phrase, wait for the cue and ask the next question. The reader can process the sentence during the closing pause. A correction cancels the tentative transcript.

The question itself needs no planner. Your existing Live session keeps its permissions. A separately enabled `--watch` continues its own image assessments. The earlier `Show "Save"` command still honors **Bring to front**.

## Scroll and switch tabs

On a supported input desktop, choose a single app window. Use **Example** to insert a command, edit it and send it yourself. In a tabbed app try `Next tab` or `Previous tab`. For scrolling, try `Scroll down`, `Scroll up 3 steps` or `Scroll down a little`. Direct navigation uses local rules and accepts 1–12 wheel steps. The app determines how far each step moves.

After a confirmed scroll in Live, `A little more` requests one extra step within ten seconds. The direction expires after one use. It requires the same foreground window, input grant and region. An observed focus change or another request clears it. Say the direction again after a pause. A focus change and return entirely between samples can be missed. Never rely on the previous direction to control a different window.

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

Set up local recognition in **Connection → Speech and voice**. Choose **Set up local speech** if needed, select a recognizer and choose **Get speech model** if the model is missing. Both downloads need confirmation. Studio remembers a bundled recognizer you explicitly choose in `studio-recognizer.json`. If its files are missing, install them or choose another. [Compare recognizers](../paper/v42/README.md)

In either Live view, choose **Voice and language**. Under **Microphone for this session**, choose an input. **Test microphone** shows a notice. Only **Start test** opens the selected input for five seconds. Speak normally and watch the local level meter. Choose **Stop** or press **Esc** to end early.

Studio flags silence, clipping or a busy device. It saves and sends no audio and runs no commands. A signal confirms that sound reaches the input. The **Input level** check does not transcribe speech. [Example with a simulated signal](media/skyuse-input-test.png) · [Test details](voice-issues.md#microphone-level-check)

Set **Wake phrase** and **Reply to the wake phrase**. Under **What SkyUse reads aloud**, choose **Reply only**, **Reply and results** or **Off**.

SkyUse uses a system voice by default. For [ten optional AI voices](voices.md), select **AI voices…**, read **OpenRAIL-M** and, if you agree, tick the box and choose **Set up**. Under **Installed voice**, choose a preset. Adjust speed, volume and the wait after the reply. With spoken replies on, choose **Preview** to hear your reply without opening the microphone, then **Save**.

**Language of your requests** and **Reply language** are independent. Canary accepts an English, German, French or Spanish hint. Parakeet and Whisper detect the language. For system voices on macOS, use the system volume control.

To speak while sharing a window, select **With screen → Choose view**, enable **Listen**, select **Start Live** and confirm. With standard recognition, say the wake phrase and request together or pause for the reply. With [Quick wake](#quick-wake), wait for the cue. By default, you have 12 seconds to start your request after the reply. Use the wake phrase again for each new request. The microphone pauses during final recognition, spoken replies and actions. Press **Esc** to stop. In Quick wake, spoken **“Stop”** works only after activation.

### Check what SkyUse heard

During a microphone session, **Last heard** shows the latest recognized phrase, even if it did not activate SkyUse. Select the text or scroll sideways to check a long phrase. With Quick wake, a sound match appears as **Sound pattern matched**. The line is separate from the request field. It cannot submit a command.

**Hide** conceals the text until you choose **Show**. **Clear** removes the current text. Neither changes microphone access or deletes a draft. Stopping clears the line. When sharing a monitor or the entire desktop, the text starts hidden because anything you reveal can appear in the shared image.

### When Live goes quiet or stops

Open **Details → Live diagnostics**. The report stays available after an interruption. The newest session comes first. The first column counts milliseconds from launch. The number in parentheses is the gap since the preceding event. A long wait for a wake phrase can simply mean silence.

The tip above the timeline in Studio explains the most recent problem it recognizes. The `skyuse diagnostics` command prints the same events as codes. Read from the last `wake_match` onward. For example, `wake_match` → `output_failed` → `rearm_required` means SkyUse detected the wake phrase but could not play the cue. Check the speaker and start a fresh turn. Retraining the phrase is unlikely to help in this case.

| Last event | What to check |
|---|---|
| `mic_disabled` or `microphone_busy` | Enable **Listen** for this session or close your other recording. |
| `input_open_failed`, `input_overflow` or `input_disconnected` | Check the selected microphone and OS permission. Incomplete requests are discarded. |
| `input_device_changed` or `input_stalled` | Select the device again. SkyUse detected a device change or received no complete block for 2.5 seconds. |
| `input_short_block` or `input_too_old` | An audio block was incomplete or more than two seconds old. SkyUse discarded the request. |
| `input_buffer_120ms`, `input_buffer_300ms`, `input_buffer_600ms` | At least this much audio was waiting to be read. Use the highest band seen. A driver overflow is logged separately. |
| `wake_missed` | SkyUse detected a signal. Test the wake phrase on its own with the selected microphone. |
| `wake_steady_floor` | A quiet, steady sound exceeded the initial speech threshold. SkyUse adjusted the ambient level for this stream. |
| `wake_filtered` | The acoustic comparison attenuated steady background sound measured at both ends of this candidate. |
| `wake_no_features`, `wake_duration`, `wake_distance` | No usable pattern, a duration mismatch or a different acoustic pattern. Optional phrase checks can still follow. |
| `wake_primary_veto`, `wake_secondary_veto`, `wake_other_word` | A recognizer could not isolate a possible wake phrase, or both heard the same other word. |
| `acoustic_match` → `ack_within_250ms`, `ack_within_500ms`, `ack_within_1s` or `ack_over_1s` | For a personal wake phrase, this measures the time from the acoustic match to the first reply buffer. The band appears after successful playback. Speakers and Bluetooth may add latency. |
| `speech_worker_unavailable` or `speech_worker_lost` | The local speech process failed to start or was interrupted. If you see `rearm_required`, wait until ready and repeat the wake phrase. |
| `wake_match` → `output_ok` → `waiting_command` | Wait for the prompt to speak, then say your request. |
| `synthesis_failed` → `output_fallback` | A short tone replaces the spoken acknowledgment for the session. Preview the selected voice afterward. |
| `standby_failed` or `output_failed` → `rearm_required` | SkyUse discarded the turn. Check the speaker and repeat the wake phrase. |
| `transcribing` → `recognized` | Check **Last heard** before stopping. |
| Only `listening` while you speak | In **Voice and language**, select the session input. Use **Test microphone → Input level** to check for silence first. A level reading alone cannot confirm a wake match. |
| `app_not_found` or `ambiguous_target` | The words reached app selection. Check the installed name or choose one of the matching targets. |
| `full_access_required` or `input_unavailable` | Check this session's permissions and whether another client owns input. Saving a planner grants no input rights. |
| `missing_result` | The process exited without reporting a final result. Check the last steps and the target app before retrying. |

By default Studio keeps up to six local Live reports in the `diagnostics` folder under SkyUse's per-user state directory. Each contains the start time, SkyUse version, mode, permission levels, elapsed times and fixed status codes. Long sessions keep the start and the last 144 entries. The reports exclude recordings, transcripts, screenshots, window titles, paths and model output. Nothing is uploaded. Turn off recording or delete the reports in **Live diagnostics**. If you request help, share just the relevant steps and omit the date and time.

## Windows notification area

While Studio is running, its icon appears by the clock or under **∧**. Choose **Run in background** to hide the main window. Click the icon to restore it. Right-click for **Test microphone**, **Stop session**, **About SkyUse**, **Check for updates** or **Quit**. Closing the main window exits Studio. The icon never starts a microphone session. A running voice session keeps its stop bar visible.

**About SkyUse** shows the installed version, build and the automatic update setting for managed installations. The manual check reads the official stable release from GitHub without installing files.

## Quick wake

Use **Live → Voice only → Teach phrase** if you prefer to say a short name, hear a reply and then speak. Choose a distinctive phrase of two or three syllables. To say the name and request in a single sentence, use standard recognition.

1. Choose the microphone you intend to use. Enter a wake phrase and reply, then choose **Save** to keep them. A local speech recognizer is still needed for your command.
2. Select **Teach phrase → Start training**. Say the same phrase five times from your usual microphone distance, with about half a second between examples. If the samples vary, the counter asks for five more. Finish within 90 seconds. If training fails, try again with less background noise.
3. Choose **Test phrase**. Say the phrase once. Repeat the test with a similar name that should be ignored. Each test waits up to eight seconds and runs no command. [See the training dialog](media/skyuse-quick-wake.png)
4. Close the dialog, keep **Draft only** and choose **Switch on**. Say the name by itself. Wait until the spoken reply ends or the bar asks for a command. Dictate one request and check the draft. A new request needs a new wake phrase.

A check mark beside **Quick wake** means both Live views will use the sound pattern for that phrase. Clear **Use in this Studio session** to return to standard recognition. The matching pattern is available again when Studio reopens. **Delete pattern** removes it from this device. Saving a new phrase disables the previous pattern until you return to its original name or teach a new one. Training is separate from saving your voice settings.

Try **Voice and language → Preview** to hear how punctuation affects pauses. A [shorter reply](../paper/v42/keyword-spotting.md#three-names-in-three-voices) lets you begin the command sooner. SkyUse starts loading the recognizer while you speak. In a [German command replay](../paper/v42/README.md#after-the-greeting) a ready model returned text a median 1.06 seconds after speech ended. Check names and numbers in the draft.

On Windows, Quick wake can take a moment to start. When voice replies are on, SkyUse keeps a compatible shared output ready with silence while it waits. This can use more power. Wait for the listening indicator before speaking. Turn spoken replies off for a visual cue only.

During standby, **Stop** on the bar and **Esc** in Studio still work. The microphone listens for the trained sound only. Spoken “Stop” works after activation. In **With screen**, the selected view remains shared. Training grants no permissions. A recording or another voice can also trigger a match.

### Choosing a wake phrase

Choose up to five words in **Voice and language**. Try the phrase with regular local speech recognition first. Use **Voice only → Teach phrase** to enroll a sound pattern and run a negative test with a similar name.

Enable **Also verify this wake phrase locally** under **Voice only → Teach phrase**. This per-phrase option is off by default and works without training. **Test phrase** and **Negative test** never run a command. Local verification ignores brief impulses and waits for about half a second of silence before ending a phrase.

Even with an empty transcript, a strong acoustic keyword match can request a new turn. A single weak hint cannot. Names up to four characters require word verification or two independent strong acoustic matches. A close competing short name vetoes an acoustic match. Wait for the reply before speaking the command. Only an exact wake prefix from the primary recognizer can introduce an inline command.

An installed Canary recognizer can double-check German, English, French and Spanish. If a local decision service is connected, it may compare a close spelling with the chosen phrase using the recognition language. It must return a score above 0.80. No decision service or specialized keyword model is required. Optional models under `voice-trials` must match both the configured wake phrase and its language in `wake-models.json`. Changing the phrase never retrains or downloads a model.

For automatic generation of keyword tokens, use the optional local [Sherpa keyword spotter](https://k2-fsa.github.io/sherpa/onnx/kws/index.html). It uses the `sherpa_onnx` Python runtime and the matching `tokens.txt`, `encoder`, `decoder` and `joiner` files in `voice-trials/sherpa` with model suffix `-epoch-12-avg-2-chunk-16-left-64.int8.onnx`. All characters must be representable. Pronunciation depends on the model language. Other recognition paths remain available when the pack or tokens are missing.

Windows arrays that reject mono and stereo can now use three input channels. During headset enrollment the input stays open between examples. If the first five are inconsistent, the next one or two can replace outliers before three independent trials with the microphone reopened each time.

Open **Test microphone** from the tray. **Antwort anhören** plays the reply with the microphone off. **Nur testen** briefly shows local results without issuing commands. **Muster lernen** requires two matches out of three new attempts before it saves a pattern. If a primary profile already exists, the microphone-specific pattern is stored separately under `wake-devices`. Use **Muster entfernen** to delete that device pattern.

With Quick wake active in Voice only mode, choose **Speak** on the stop bar to request one command without a wake phrase. Wait for the reply. The original session permissions still apply. Draft only never opens applications.

The Windows microphone test offers **Freefall vergleichen** for a three-second comparison of MME and WASAPI on the same default microphone and **Modelle vergleichen** for keyword and speech recognition on the same input. Each comparison stays in memory and expires on screen after 45 seconds. Neither test sends a command or changes your selected recognizer. See the [German test results and model sources](live.de.md#mikrofontest-unter-windows).

SkyUse keeps the primary local feature file, `wake-pattern.json`, with no recording. The acoustic-only check uses no text or vision model. The microphone pauses through playback and briefly afterwards to reduce echoes. The first request can take longer while speech recognition loads. [Timing, false wakes and replay scripts](../paper/v42/keyword-spotting.md) · [Storage and limitations](voice-issues.md#quick-wake)

**From a terminal**, replace Aurora and the reply with your choices. Quotes keep spaces together. The words can appear in shell history.

```sh
skyuse voice --learn-wake --wake-word "Aurora"
skyuse voice --check-pattern --wake-word "Aurora"
skyuse listen --mic --personal-wake --wake-word "Aurora" --acknowledgement "I'm listening." --stt parakeet:v3 --speak ack
```

With a matching profile, `skyuse live --mic` also accepts `--personal-wake`. Omit alternate spellings and `--prepare-direct` in this mode. A missing or unreadable pattern stops the request.

## Test a wake phrase

This test checks the standard recognizer. Use **Quick wake → Test phrase** to check a trained pattern.

1. Choose **Test microphone → Wake phrase**. Check the word and microphone, then choose **Start test**. When the meter opens, say just your wake phrase once and wait in silence. The five-second test uses your installed local speech model. The microphone closes before recognition. No request can run.
2. If the word is missed, try a quieter room. For a single name of at least five letters you can also turn on **Show the spelling if a single letter differs** and repeat the test. The result can now include one similar name. Full sentences and recordings stay out of Studio.
3. Choose **Apply** only if you would also accept the displayed name as a wake phrase. Try it once more. Close the test and choose **Save** in voice settings. **Remove** revokes this additional spelling when saved. Changing the primary phrase also clears it.

The extra spelling works on its own. An inline command still needs the original phrase. Anyone within microphone range can use either enabled wake name. [See the test](media/skyuse-wake-check.png) · [Evidence and limits](voice-issues.md#wake-phrase-test)

## Custom words

Open **Live → Voice and language → Custom words**. Add one name or term per line and choose **Save**. The next local dictation session restores the capitalization of exact matches. For example, a saved `SkyUse` changes the standalone word `skyuse` to `SkyUse`. SkyUse stores this list on the device. It does not train a model.

To check a draft, choose **Check spelling** on the Task page or stop **Voice only** and use the button beside the last draft. Review each proposed change and select **Apply**. Nothing is selected initially. Similar spellings never trigger a direct command. On the Task page, use Undo to reverse an edit. Choose **Clear list → Save** to remove the dictionary.

You can save up to 64 terms with up to 64 characters each, for a combined limit of 1,024 characters. Review covers up to five unambiguous single-word corrections at a time. [Limits and local storage](voice-issues.md#personal-vocabulary)

## Listening mode

[Setup video · 32 s](media/skyuse-listening.mp4) · [Earlier Studio layout](media/skyuse-listening.png) · [Practice in Studio](studio.md#listening-in-the-background)

Open **Live → Voice only** with **Ctrl+3**, **Command+3** on a Mac or `skyuse studio --listen`. The microphone starts off. If **Set up speech** appears, [set up local recognition](#voice-and-microphone) first. While waiting for the wake phrase, SkyUse processes audio locally without capturing the screen or sending input. No AI planner is involved.

### Set up activation

| Field | What to choose |
|---|---|
| **Wake phrase** | Enter one to five words. “Stop” is reserved for ending the session. |
| **Spoken reply** | Enter up to 100 characters on one line. Leave it empty for the default reply in your chosen language. |
| **Microphone** | Keep **Default microphone** or pick an input for this session. Use **Refresh** after reconnecting a device. |
| **Spoken feedback** | Choose **Reply and results**, **Reply only** or **Off**. Off disables the reply field and keeps status messages on screen. |

**Save** appears when you change the wake phrase, reply or feedback mode. Saving updates both Live views in `SkyUse/live-voice.json`. To try changes temporarily, choose **Switch on** without saving. If you switch to **With screen** with unsaved edits, Studio asks whether to save them. Declining keeps you in **Voice only**. **Voice and language** opens the shared settings and **Preview**.

### Start and stop

1. Choose **10 minutes**, **1 hour** or **Until stopped**. Keep **Access → Draft only** for the first try. Choose **Switch on**, check the microphone, duration and permissions, then confirm.
2. Keep Studio open. The movable bar shows **Draft only** or **Full access**, the listening state and **Stop** while you use other apps. It hides your request. Losing the bar stops listening.
3. Say your wake phrase, wait for the reply or the on-screen cue, then say one request. For example, say `SkyUse`, wait for `I'm listening.`, then say `Open Outlook`. In **Draft only**, Studio keeps the request as text. It never launches the app.
4. Choose **Stop** on the bar or press **Esc** in Studio. Windows also checks Esc while another app has focus. You can close Studio or say **“Stop”** while dictating a command. The microphone choice and all permissions expire when the session ends.

**Review a draft.** After stopping, Studio displays the latest draft. Choose **Review in Live** before leaving **Voice only**. Studio transfers the draft to **With screen** and asks before replacing existing text. Choose a view and review its permissions before starting. **Discard** clears the draft. Drafts work on Windows, macOS and Linux, including Wayland. Reviewing a draft with a screen needs Windows, macOS or X11.

**Direct commands on Windows.** Choose **Access → Full access** before switching on and confirm the grant. Anyone within microphone range can then use the wake phrase to issue supported commands without another prompt. SkyUse can open apps and folders, switch windows, inspect the active window and send mouse or keyboard input. Keep the target in front while speaking. Check uncertain results before trying again.

The [folder and Outlook limits](#full-access-for-one-session) apply. Speech and screen text cannot grant full access. Stop and start a new session to change permissions. For AI planning, use **With screen**.

If you see no speech signal, check the selected input and its mute switch. A quiet microphone can stay active. SkyUse checks the selected device when it opens. If the device changes or disappears, select it again.

### Listen from a terminal

This example turns on the microphone for up to ten minutes with an installed speech model. The terminal defaults to the wake phrase `SkyUse`. Use `--wake-word` and `--acknowledgement` to change the phrase and reply for one run. **Each draft appears in the terminal output** and may remain in scrollback or logs. The floating stop bar belongs to Studio.

```sh
skyuse listen --mic --seconds 600 --stt canary:180m-flash --speech-language en --speak ack
```

Press **Ctrl+C** to stop. The default `--seconds 0` runs until stopped. The default `--speak replies` includes brief feedback. For a particular input, use the [device pair](#terminal-examples). On Windows only, adding all three flags `--full-access --activate --apply` authorizes direct commands for this run.

## Full access for one session

From **Task**, choose **Open in Live** or start your request with “You have full access, open Outlook”. Selecting a monitor or desktop in **Task** also opens **Live → With screen** for review. A change of page runs nothing. Check the target, view and access settings, then choose **Start Live**. A spoken request cannot expand a running session’s permissions.

Choose **Entire window** or a Windows display, then **Full access this session**. If you started with a rectangle, Studio asks before expanding it. Turn off **Check step** first. Full access enables activation and input. **Listen** remains separate.

You can also begin the first typed request with `Full access for this session. Switch to Notes`. Review the expanded scope before confirming **Start Live**. During a running session, a follow-up, speech or visible text cannot add permission. Stop and start again to change it.

Issue each request separately. Opening an app and switching to an existing window need full access. A click or a line of text in a selected window needs **Mouse and keyboard** only.

| Example request | What to expect |
|---|---|
| `Switch to Notes` | SkyUse checks for a unique visible window and verifies focus before following it. |
| `Open Outlook` | On Windows, SkyUse can bring the app forward or launch it through a unique entry in the [local app index](learning.md). It checks the foreground window without clicking a taskbar icon. If only the launch request is confirmed, check the window yourself. |
| `Open folder Documents/Samples` | The folder must already exist and be accessible to your account. Use a named home folder or an absolute local path. Network shares and paths containing `..` are excluded. Check which folder opened before continuing. |
| `Click "Next"` | Clicks the unique matching label in the selected area once. |
| `Type the following text "Open Outlook."` | Types the quoted sentence once in the focused field. Outlook does not open. |

**Optional check for opening and switching.** In **Connection**, select **Direct commands**. Under **Checks**, select **Local decision model**. For app launches and window switches in **With screen**, the model sees the wording with `[APP]` in place of the app or window name. It can block a request if the intent is unclear. It cannot select another target or add permission. If the check is unavailable, the request stops. Choose **Built-in rules** to work without this service.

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

## Choose providers by task

With Freefall installed on Windows, open **Connection → AI providers** or **Live → AI providers**. Select a use, provider and model ID available to your account. **Save selection** changes only that use. Select **Local · current setup** to use your existing local setup again.

- **Text questions** sends only the question you enter in the dialog. Replies cannot trigger actions.
- **Image questions** starts a read-only Live session when you begin with “What do you see?” or “Screen question: What is wrong here?”. You can also start with an empty request, microphone enabled and no input or focus permission. Each image question shares its text and one picture of the selected view until the session ends.
- **Window tasks** uses the chosen planner for AI tasks under **Task**. The request and several images of the selected region may be shared, including in dry-run mode.

**Codex · ChatGPT** uses the signed Windows executable from the npm installation and the CLI's existing sign-in. Model ID `default` uses the CLI's model choice. **Check access** verifies sign-in and tool restrictions without a model turn.

For **Google Gemini**, **OpenAI API**, **Anthropic Claude**, **OpenRouter**, **xAI Grok** or **DeepSeek**, use the masked field and **Save key** to store a key in Windows Credential Manager for the current user, or set the indicated environment variable. **Check access** checks key presence only. Model access depends on your account. Select a model with image input for image questions and window tasks.

Review the destination and scope before sharing. Prefer a small region without sensitive information. Wake detection and speech recognition stay local. There is no automatic failover to a different external provider.

## Optional local models

Direct commands and exact label questions need no planner. For visual reasoning, install the [Freefall companion](freefall-coverage.md) and open **Connection → Check server**. Select a running local model. After both checks pass, choose **Save planner**. Studio remembers the service and model for **Window**, **Freefall** and **Live → With screen**. Freefall receives the selection in a separate process. If the saved service is unavailable, check the connection or choose **Direct commands**.

Select **Direct commands** to pause the saved planner or **Use planner** to resume it. Neither restores permissions for a window, microphone or input. Only use a trusted installation configured to process requests locally. SkyUse never starts or switches the service. An independently operated server controls its own logs and upstream connections.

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
- **Wayland** supports [voice drafts](#listening-mode) and view-only desktop access. **With screen** requires a controllable window and an independent stop signal.

Moving or resizing the selected window can end the session. A background window pauses guidance and microphone access. Focus loss during an active task stops that task. To switch apps, use a verified request with full access or start a fresh session.

The [isolated Linux test](../test/live_xvfb.sh) uses Xvfb, Openbox, a synthetic GTK window, Tesseract and AT-SPI inside a disposable container. The [core tests](../test/test_companion_live.py) simulate input and speech. The [Guide tests](../test/test_live_guide.py) use synthetic JPEGs, a scripted planner and a simulated local grounding response.
