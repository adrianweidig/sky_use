# Sharing a desktop with SkyUse

**One client controls input. Other clients can observe at the same time.** On a shared desktop, start with the window and the exact goal. Use a separate session for each client. Neither client needs the other's token.

## Choose a mode

| `skyuse_start.access` | What happens |
| --- | --- |
| `observe` | Follow the chosen window without activation, mouse or keyboard control. The worker refuses action plans, including dry runs, focus changes, launch commands and permission grants. |
| `control` | Reserve input for this session. A second controller receives a busy result. This is the default. |
| `auto` | Reserve control if available. If another session already owns input, open a reader only when no activation or grants were requested. Read the returned `access` field before planning further work. |

A reader stays a reader after the controller exits. To take over, finish your own read session, check that control is free, and start a new authorized control session. The Wayland portal path remains read-only. Availability and capture of background windows depend on the [platform](platforms.md).

## Example with two clients

Codex has permission to edit an untitled practice window. Hermes has permission to verify a saved label. They both call `skyuse_windows` and use the identifier of that practice window. Each independently calls `skyuse_start`. These sample identifiers are placeholders.

**Codex**

```json
{"window":"101.234","access":"control","activate":true,"goal":"Save the example form","success_label":"Saved"}
```

**Hermes**

```json
{"window":"101.234","access":"observe","goal":"Verify that the example form was saved","success_label":"Saved"}
```

1. Confirm that Hermes receives `access=observe` and `input=false`. A busy response is a reason to wait or observe. Do not stop a different session.
2. Codex batches the authorized edits with `skyuse_run`. Only the controller can change the target using an explicit focus step. The user's goal sets context. [Task permissions](getting-started.md#delegate-a-task) determine which effects are authorized.
3. Hermes uses `skyuse_observe` with its own session token and `verify_goal=true` to check the label when the chosen window supports it. A moving activity indicator shows a running session. Check the actual result separately.
4. Each client ends its own session with `skyuse_stop`. Pressing **Esc** is the shared emergency stop. Respect a manual takeover and obtain a new instruction before resuming.

A late `skyuse_stop` can return `already_ended=true` after a safety stop. This confirms cleanup only. It never gives permission to resume or proves that the last action succeeded. The Linux and macOS transport remembers the last 32 closed session IDs as digests in process memory. A late stop cannot affect a new controller. Unknown IDs still fail.

On Windows, stopping a session also interrupts a blocked connection, read or write. If a client leaves a reply unread, SkyUse closes that session after five seconds. The timer starts once the reply is ready. It places no time limit on model inference or the task itself. An interrupted reply can mean the action already happened. Check the visible result before retrying.

### Check a visible result

Suppose the controller above set `success_label` to `Saved` and the last applied step returned `input_frame=42`. Call `skyuse_observe` with that controller’s session and frame number. Replace both sample values. A reader uses its own stream and can omit `after_frame` for a first check.

```json
{"session":"0123456789abcdef01234567","verify_goal":true,"after_frame":42,"timeout_ms":1500}
```

| `verification.status` | What you can report |
|---|---|
| `verified` | One exact label matched. This confirms the visible text. Check the saved content separately if needed. |
| `not_observed` | The check found no match in the selected area. The app may still be updating. |
| `uncertain` | Check `verification.reason`. For `ambiguous`, narrow `region` to the intended status line. A partial scan or a stale frame also leaves the result open. |

If `timed_out=true`, no newer frame was confirmed. Check the window again without repeating the input. A previous `stream.task.goal_reached` can remain true after the label disappears.

An authorized `skyuse_run` with `goal_region` can return the same `verification` fields after input. For example, a single weak OCR match can have `matches=1`, `matched=false` and `status=uncertain`. If the check is uncertain, times out or is unavailable, keep the receipt for the applied step and use `skyuse_observe` to check again. Do not send the step again.

### Ask for local advice without taking focus

An observer can pass a short text observation to a [local decision model](models.md) while its window stays in the background. Call `skyuse_observe` with the reader's own session and both fields below.

```json
{
  "facts": "The last observation showed page 2 of 4.",
  "assess": "Wait for the next page before checking the heading."
}
```

SkyUse checks that the session and capture target remain valid. The model receives the supplied text and task context without a frame. Its answer is advisory. It cannot confirm what is on screen or authorize an action. Image analysis, previews and input keep their existing focus requirements. A controller still needs focus for this request.

To reproduce the two-client test on Windows, run `python -I -B test/plugins.py --readers --decision` with the Python environment of the installed Hermes client, Codex App Server and a local model that supports text and choice. Each client reads the neutral panel's counter and requests one text assessment. The test checks both responses and closes only its own sessions.

### Privacy

For a narrow Windows read, supply both `match` and a window-relative `region`. In 4.6.1 and later, if UI Automation exceeds its time limit during an `access=observe` inspection, SkyUse can read that same crop once with local OCR. It returns only exact normalized lines, marked `source="ocr"` and `fallback="uia_timeout"`. These lines carry no click targets. An empty recovery ends the search. Use `ocr=false` for controls only or `ocr=true` to skip the controls lookup.

This timeout path requires a proper subregion and a short label. It does not apply to a controller, a cancelled read, a changed window, a locked desktop or an ordinary provider error. A completed search with zero control matches can still use the existing OCR substring search when `match` is set and `ocr` is omitted. [Try both cases](codex-preview.md#check-zero-two-and-one-visible-match).

Observation still exposes window information to the calling client. Use `skyuse_inspect` for named controls, or request a small image explicitly with `skyuse_observe`, `preview=true` and a window-relative `region` of `[x,y,width,height]`. The Windows preview requires an allowed foreground region. Keep personal information out of previews. Do not share session tokens in logs or chat. External model access has its own scope.

## Names and migration

The registered plugin and MCP server are `skyuse`. Current clients advertise `skyuse_*`. A fresh chat should show SkyUse in the activity label. A host that cached an old tool list can retain its original activity label until that connection is reopened. Existing transcripts keep their historical labels. The managed Windows installer migrates owned registrations, preserving edits and in-use files. Use the same setup method for later [updates](updates.md).

## What was observed

In a Windows ARM64 run, a fresh Codex MCP server and a Hermes plugin opened separate read sessions on the same neutral background window while a separate session retained desktop control. Both readers received increasing frame counts and visible [indicators](companion.md). Closing the Codex reader left the Hermes reader live. The test made no clicks or focus changes. This demonstrates concurrent observation. Two clients cannot independently move one physical pointer.

The fixture also exposed a timing issue. The presentation timestamp of a frame from Windows Graphics Capture could be ahead of the receipt clock by about 13.7 ms on the test machine. That caused fresh frames to be discarded. The [clock guard](../scripts/input_logic.h) bounds accepted clock lead to 50 ms, rejects non-increasing source timestamps and checks the adjusted time against the input boundary. The observation does not identify a cause in the Windows driver.

[Windows transport results](../paper/v41/README.md#windows-session-latency) · [Live client fixture](../test/plugins.py) · [Session tests](../test/test_session_access.py) · [Timing checks](../test/input_policy.cpp) · [Windows capture reference](https://learn.microsoft.com/en-us/windows/uwp/audio-video-camera/screen-capture)
