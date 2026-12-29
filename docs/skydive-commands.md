# Owner-bound local command profile

This extension to the [read-only inventory](skydive-interop.md) interprets all
33 command names identified in this Windows build. The meanings below are a
local interoperability contract. Private wire semantics, remote ordering,
service behavior and exact user interface parity remain unverified.

## Evidence

REA 7.2.0 read the following byte ranges of the same installed ARM64 executable.
The local operation was `inspect-file-strings` with UTF-8, minimum length 2,
complete detail and no retained cache. The existing Swift field reader linked
the names to types. No running process was inspected.

| Label | Offset | Length | Finding |
| --- | ---: | ---: | --- |
| CommandUpdates | 12332832 | 725 | Begin, delta, ready, cancellation, command and drawing keys |
| DrawingPrimitives | 12323979 | 354 | Nine vector kinds, stroke, fill and text style |
| InkPacing | 12323064 | 539 | Ink tools, phases, timed paths, selection and backing |
| ActionGuards | 12327068 | 148 | Fresh picture, uninterrupted input and conflict release |
| PointerReview | 12327968 | 215 | Review phases, binding and cancellation |
| TaskActions | 12321487 | 117 | Activation, queue, stop and local task identifiers |
| TextPacing | 12325304 | 200 | Packet schedule, caret lag, hidden periods and progress |
| CaretProgress | 12325705 | 31 | Caret, foreground thread and hidden state |
| TextPhases | 12322302 | 118 | Preflight, recipient, admission, insertion and timing |
| TaskSnapshot | 12271584 | 177 | Dirty notes, generation, scope and virtual edits |
| ComposerHistory | 12279448 | 119 | Undo, redo, selection and grouped edit types |

The update evidence ID was
`ev_b0fbd1afcf209a2fc9a458a271d847be4dc8ac378c4fa58e97c10ff0d3dfeb43`.
The drawing evidence ID was
`ev_fc29c3402d48655f07ca9458b91bb5688f2c2dd9bcd264b9176a362d78bea350`.
The source inventory contains the full set of event variants.
The text scheduling evidence ID is
`ev_8779cbfd70312cf3ac44d8bb48fa072456ea66f504334402379a8490e2559e99`.

## Integration

Windows `Session.local_control` and portable `Desktop.local_control` bind
to an already open owner object. These methods are in-process only.
No new session, socket, MCP method or public input route is created.
The host supplies a fixed crop and an independent safety decision function.
For input, it also supplies an approval function and a trusted local description
of the intended pointer target. A read-only session cannot be upgraded.

```python
from skydive_pipeline.local_interop import Calibration

# The application owns this existing session and these callbacks.
with owner.local_control((24, 18, 360, 230), safety=local_policy,
                         label=visible_target, approve=local_review,
                         calibration=Calibration(up=120, right=50)) as bridge:
    picture = bridge.capture()
    receipt = bridge.update(dict(
        op="ready", command_id="example_1",
        input_video_capture_ntp_ms=picture.stamp_ms,
        command=dict(type="move", x=44, y=32, speed="deliberate")))
    # An owner may inspect the request and discard it without sending input.
    bridge.update(dict(op="cancelled", command_id=receipt["command_id"],
                       input_video_capture_ntp_ms=picture.stamp_ms))
```

The example units are synthetic. The host chooses the actual calibration.
The timestamp identifies a local delivery using NTP epoch milliseconds.
It is assigned locally. It cannot authenticate an outside capture or session.
Only one host-selected preview is current. The adapter holds no JPEG history.
It checks the owner, foreground, window identity, generation, bounds, original
anchor and deadline. Preview coordinates refer to the unrotated JPEG of this
exact crop. A relative command needs an independently supplied origin from
the same preview. No global pointer position is queried by the adapter.

[Updates](../scripts/skydive_pipeline/command_updates.py) accepts one ready
record or one sequence of begin, zero or more deltas and ready. Deltas may
append text or points to a typed partial command. Mixed identifiers,
conflicting snapshots, reordered records, oversized values and replays fail
closed. No partial data can drive the operating system. The limit is 64
records per command and 4,096 unique commands per bridge.

## Behavior by command

| Command names | Local behavior |
| --- | --- |
| move, click, drag, scroll | Preview-relative guarded input. Windows supports left, right, middle, double, vertical and horizontal ticks. Each scroll record addresses one axis. A drag can include ordered waypoints. |
| press, hold, hotkey, text | Existing SkyUse key allowlists, recipient checks, finite hold limits and single-line Unicode rules apply. |
| sleep, wait, inspect | Interruptible delay, a newer picture or a fresh view of the same host crop. |
| stop, hangup, release | Stop this bridge, close it or cancel its pending input. The surrounding host retains ownership of its session. Ordinary SkyUse steps always release their own held inputs. |
| confirm, cancelConfirmation | Report that owner approval is required or discard the proposal. A command record cannot approve itself. |
| box, fill, rect, line, platter, circle, arc, polyline, label | Original local shapes on a transparent layer. The host can replace or remove a mark by its drawing ID. |
| canvas, canvasList, clearAnnotations | Open, select, list, close or clear bounded, memory-only canvases. No external documents are read or saved. |
| ink, angle | Seven pen presets, arc-length playback, eraser, backing, text, selection, private ink clipboard and a directional marker. The marker is visual only. |
| activate, dismiss, finish | Update a task already registered by the owner on the local in-memory queue. Task activation never changes OS focus. |

A staged input requires the local owner to invoke `commit(command_id)` and
the host approval callback to accept the exact reviewed intent. The command
record cannot call this method. The ordinary SkyUse plan validation, risk
checks and access rules still apply. The adapter spends the picture once even
if the result is uncertain. A dispatch receipt covers delivery only. The
requester must check the visible effect on a fresh picture before continuing.
A read-only portal without foreground and anchor evidence cannot use this
control adapter. Direct SkyUse portal observation remains unchanged.

### Keeping approved input on its target

The [owner's stop signal](../scripts/skydive_pipeline/input_review.py)
applies to one local bridge. An expired deadline, changed task or stop
prevents the next step. A glide that would outlast the reviewed picture is
refused before movement. A held drag or key still passes through the host's
release path. The picture deadline limits admission and Python sample
delivery. A previously admitted native text operation has its own per-scalar
checks. A stop cannot undo input already handed to the OS.

The Windows [engine](../scripts/engine.py) uses the user's
[double-click interval](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getdoubleclicktime)
and target extent to separate consecutive reviewed clicks on the same button
and target. It rechecks the anchor and visual target before the next press.
One explicit double remains one atomic request. No global setting changes.

For keyboard commands the owner requires a newer sample from the same
crop after approval. All preview tiles must still match. Any change,
including an unrelated animation within that crop, can cancel the request.
The Windows binding privately checks generation, window, focus control,
process and thread again before posting. The comparison never enters a
command, approval or log outside the local host and DLL. A control that
implements multiple fields within the same native window may share a
handle. Pixel and accessibility checks remain necessary.

[Native text input](../scripts/stream.cpp) keeps Unicode scalar pairs
together and adapts delays to movement of the focused control's
[caret](https://learn.microsoft.com/en-us/windows/win32/api/winuser/ns-winuser-guithreadinfo)
as observed through
[GetGUIThreadInfo](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getguithreadinfo).
The selected local delays are tested in [the input fixture](../test/input_policy.cpp).
An unnamed, call-local stop event can wake the
[native wait](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitforsingleobject)
between characters. No keystroke logging, hook, field content or global
keyboard listener is involved. A moving caret does not prove that the
requested text was accepted. Check the effect separately.

[Canvas rendering](../scripts/skydive_pipeline/annotations.py) is independent
of captured pixels. `bridge.layer()` supplies a transparent crop-relative
layer to the existing companion overlay via its `shape` argument. The host
chooses whether to display it. Named canvases can be rendered separately
with `bridge.canvases.get(name).render()`. No remote desktop drawing,
system clipboard history or vendor artwork is involved.

## Local workspace and event history

The owner may use [bridge.tasks](../scripts/skydive_pipeline/task_workspace.py)
to register and label a task, select or pause it, and query a page of work.
A revision change during input review invalidates the pending intent.
When the workspace contains tasks, keyboard and pointer operations require
an active task. A paused or finished list cannot fall back to standalone input.
Back-to-back calls from a nested review callback stop this bridge. They cannot
replace a preview while its approval is pending.

```python
work = bridge.tasks
work.add("review", "Review the example")
revision = work.write("review", "notes/start.md", "Compare two examples",
                      revision=work.revision)
work.patch("review", [("append", "notes/start.md", "\nCheck the layout")],
           revision=revision)
matches = work.search("review", "layout")
remaining = work.remaining()
```

Names are virtual paths within one task. `None` selects a separate shared
shelf in the same workspace. No path reaches the operating system. Edits
are atomic. The current bounds are 128 tasks, 32 notes per shelf, 256 notes
overall, 2,048 words per note and 32,768 words in total. The text-byte budget
is 512 KiB. This is independent of persistent SkyUse memory and other sessions.

Only the local owner can explicitly add text, JPEG or mono PCM16 WAV to
the history. It holds up to 256 entries and 16 attachments within 4 MB.
Reads, roles and attachment retrieval are scoped to a task. Ordered data
parts are checked for transfer identity, index, count and total length.
These checks do not authenticate a peer. Closing the bridge clears the
workspace. The component never fetches old messages or reads a microphone.

An owner may explicitly keep an in-memory `saved = work.checkpoint()`.
This contains task labels, task states, note paths and note text. A virtual
`touch` preserves an existing note's text or creates an empty one.
Use `new_work.restore(saved, revision=new_work.revision)` on an empty
workspace. The receiver validates all records and budgets before changing
anything. A previously active task returns paused. History, attachments,
access, approvals, previews, commands and input state are excluded.
The owner's snapshot remains in memory until its references are dropped.
The API never loads another session, reads files or resumes an action.

The [Studio composer](../scripts/skydive_pipeline/studio_composer.py)
shares one unsent draft between the main Live field and compact bar.
Undo and redo preserve insertion and selection. Contiguous edits are grouped
by edit type for up to 750 ms between keystrokes. The limit is 64 changes
of at most 1,024 characters. Submitting, resetting or externally replacing
the draft clears its history. Shortcuts belong only to those two fields.
No keyboard hook or global shortcut is installed.

[bridge.events](../scripts/skydive_pipeline/local_events.py) reports the 17
observed event categories using SkyUse's local semantics. Its bounded event
receipts contain a sequence number, kind, optional frame and outcome only.
They do not contain typed content, command payloads, images or approvals.
Use `read(after=sequence)` for newer events or `summary()` for totals and
the number of omitted events. A receipt cannot operate a session.

## Offline evidence and boundaries

[The owner tests](../test/test_local_interop.py) exercise all 33 names with
synthetic pictures and a memory-only recipient. The tests cover the Windows
and portable bindings, cancellation, changed identity, stale anchors, lost
approval, duplicate delivery, interrupted output and malformed updates.
[The canvas tests](../test/test_annotations.py) check each shape, partial
ink, a moving end point, clipboard isolation and drawing replacement.
[The motion tests](../test/test_cursor_motion.py) check timing, takeover,
typed samples and preview neighborhoods. No live OS input was delivered.
The [dispatch test](../test/test_control_dispatch.py) runs the Windows
session methods, actual Python engine, preview anchors and risk checks
against a synthetic source and input sink. It checks a single guarded
click, horizontal scrolling, a two-corner drag, release and refusal after
a changed target. The [workspace](../test/test_task_workspace.py) and
[event](../test/test_local_events.py) tests cover task revisions, memory
limits, isolation, partial transfers and cleanup.

These results do not establish drop-in compatibility with a proprietary
peer. Remote accounts, authentication, service-side policy, synchronization,
cloud task execution, another session's state and private files are outside
the adapter. The [media path](skydive-media.md) can supply packets to a local
owner. It opens no connection of its own.
