# SkyUse implementation and verification matrix

This work targets the packaged Windows ARM64 build identified in the
[REA inventory](skydive-interop.md). The implementation uses independent
SkyUse code and documented platform APIs. There is no dependency on the
other program, its DLLs, account, log files or live session.

The [offline verification guide](offline-verification.md) covers the newer
NPU tests, windowless form, keyboard layout checks, post-input receipts,
retained clip review, canvas archive and synthetic speech trials.

## What a caller can use

| Area | Entry point or behavior | Offline evidence | Remaining limits |
| --- | --- | --- | --- |
| Pointer motion | Window moves and guarded clicks use timed samples. Drag routes accept waypoints. The session preset can be overridden on a step. | [Clock, timing, DPI and target checks](skydive-motion.md), [sprite tests](../test/test_cursor_render.py) | Physical event timing, hover effects and display latency need a live test. Game-relative input retains its own guard. |
| Window analysis | The continuous Windows encoder can return a GPU-computed grid. | [GPU and WARP against a Pillow reference](skydive-media.md) | These measurements exclude real window acquisition. |
| Graphics selection | `skyuse benchmark --graphics` compares host image processing. Scaled Windows views can combine downscaling with edge detection on their own adapter. | [Device policy, offline tests and fallback](graphics.md) | Windows hardware ran D3D11, D3D12, CUDA and Vulkan. Metal is simulated. Linux and Mac object builds have no end-device timings. |
| Monitor view | A separately selected, explicitly shared monitor can use DXGI. A read-only overview renders the permitted source and its thumbnail strip. | [Surface test](../test/display_surface.cpp), [binding tests](../test/test_display_binding.py), [layout tests](../test/test_display_overview.py) | No physical output was duplicated in testing. Unknown hardware support and actual display rotation remain unverified. |
| Compressed media | `Session.encoded_stream` for one current crop, optional local packets, recording and receiver feedback. | [Native codec, packet and recording checks](skydive-media.md) | No remote peer or signaling. Codec availability varies by device. |
| Audio | `Mixer`, `AudioMeter`, `Reply.levels`, `Reply.opus` and `unpack_opus` on supplied audio. | [Packet tests](../test/test_media_packets.py) and [synthetic speech](../test/speech_context.py) | No speakers, microphones, natural speech or live system audio were used. |
| Actions | `owner.local_control` implements a local profile for all 33 observed names. Commands cannot grant permission. | [Command table](skydive-commands.md), [real Python dispatch with a memory sink](../test/test_control_dispatch.py) | Names and metadata cannot establish a wire contract. Unsupported buttons on portable platforms remain unavailable. |
| Graphics | Separate vector and raster layers, timed ink, selection, private clipboard and named canvases. | [Generated canvas tests](../test/test_annotations.py) | The host chooses whether to show the overlay. No native Skydive artwork or UI is bundled. |
| Tasks and history | Task selection, pause, queues, revision-checked text notes, history queries, explicit attachments and local event receipts. | [Workspace tests](../test/test_task_workspace.py), [local events](../test/test_local_events.py) | Volatile in-process data only. No account store, remote synchronization or automatic retrieval of past sessions. |
| Selection of accessible controls | Parse supplied XAML labels and match complete, scoped control observations. | [Catalog and review adapter](skydive-interop.md) | A match grants no input permission. Visibility and localization are runtime properties. |

## Single-display observation

Only an already consented `DesktopSource` may use this code. The monitor ID
includes the layout fingerprint. The host checks a visible indicator, active
desktop, emergency stop and layout before and after each read. A regular SkyUse
window session does not get this capability. Selecting the virtual desktop
keeps the existing multi-output GDI path.

[The monitor binding](../scripts/skydive_pipeline/desktop_source_windows.py)
passes its own observer stop event, HMONITOR and exact rectangle to
[the native path](../scripts/display_duplication.h). The selected adapter
must own the one matching, attached output. The GPU retains at most its most
recent source texture. On a timeout an unchanged image is usable only if the
same source has already delivered a frame and still passes the checks. The
first read cannot manufacture an image. An acquired frame is released on both
success and failure. Masked content, access loss, busy outputs, changes to
geometry or rotation, device failure and cancellation terminate the read.
Only an older library without the API or explicit startup non-support can
use the original GDI reader on the same monitor. The status field
`sampling` identifies the path after the first successful sample.

[The shader](../scripts/display_scale.hlsl) rotates and scales BGRA on the
display device. [Surface tests](../test/display_surface.cpp) supply generated
non-square input on D3D11 hardware and WARP. Each renderer checked 122,292
pixels across four orientations and 24,444 pixels of reduced output, including
padded row pitch and caller buffer boundaries. The test substitutes frame
acquisition and never calls DuplicateOutput. ARM64, emulated x64 and emulated
x86 each passed both renderers and the expanded 27-export library check. The stage
build and [ABI fixture](../test/stream_abi.cpp) never start a desktop session.

```powershell
& ./scripts/build.ps1 -Arch arm64 -BuildDirectory $scratch -DisplayTestOnly
& ./scripts/build.ps1 -Arch arm64 -BuildDirectory $scratch -StreamOnly -StageOnly
```

[Overview](../scripts/skydive_pipeline/display_overview.py) takes a single
sample within that selection. Calling `source.overview(active=0)` returns
an image, generation, frame, active tile and strip. Tile coordinates are
display-local. `choose(x, y)` supplies an index for another composition
without activating an OS window. A single-monitor grant never provides a
thumbnail or sample from another monitor. Explicit rotations apply only to
the viewer. The normal image is already upright.

Platform references include Microsoft's [desktop duplication overview](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/desktop-dup-api),
[DuplicateOutput](https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_2/nf-dxgi1_2-idxgioutput1-duplicateoutput)
and [AcquireNextFrame](https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_2/nf-dxgi1_2-idxgioutputduplication-acquirenextframe).

## Additional REA evidence

The [motion report](skydive-motion.md) covers the hardware cursor and optional
compositor. The [command profile](skydive-commands.md) includes additional
evidence on text pacing, task checkpoints and undo in the Studio draft.
Tests for [keyboard and pointer dispatch](../test/test_control_dispatch.py)
exercise early stop, a changed receiver, a second click and one-use review.
[Draft tests](../test/test_studio_composer.py) use two text fields in memory.

REA 7.2.0 read the following ranges from the already identified executable
using `inspect-file-strings` with UTF-8, minimum length 2, complete detail and
no retained cache. Reports are kept outside the project. Offsets are decimal.
They are version-specific. The exposed names helped identify responsibilities.
The local thresholds, data model and API signatures are SkyUse decisions.

| Local report | Offset | Bytes | Finding |
| --- | ---: | ---: | --- |
| LinkSignals | 12249906 | 52 | Round trip, packet loss, retransmissions, jitter and upload backlog |
| LayoutSources | 12286136 | 152 | View generation, composition and tiles |
| RecordingParts | 12286519 | 155 | Rotation, trailing interval and audio tracks |
| StreamCadence | 12288590 | 34 | Interval, early allowance, next time |
| PreviewStrip | 12290112 | 115 | Thumbnails, selection and overview |
| VoiceEnvelope | 12290652 | 184 | Frequency windows, attack, release, noise, thresholds and gain |
| TaskQueries | 12321604 | 259 | File operations, ordering, filters and history |
| TaskBudgets | 12322554 | 38 | Per-task and total note limits |
| MediaStatistics | 12330848 | 373 | Frame rate, traffic, delay and loss fields |
| AppEvents | 12332473 | 254 | 17 event names |
| AttachmentParts | 12334061 | 50 | Transfer, attachment, part index, count and data |

Selected evidence IDs are
`ev_77f657ac6a291a32ec33d1fe79e7d5615efa41b86fce76528b66ef2bbcc28d85`
for layout selection,
`ev_14b9470149846327802f82a8fb0b4e12be866745405ce33f514617ecf775357f`
for recording and
`ev_f39a5b96c61afde8faf1628d67c346fc2abe461df7d0925ba18cbda8e05b1654`
for the event family.

## Limits of this comparison

SkyUse Studio, its own launcher, hotkeys, voice pipeline, local model settings,
existing window lifecycle and session safeguards remain SkyUse implementations.
This comparison does not certify their behavior against the packaged app.
It cannot establish the complete private serialization, remote service logic,
authentication, negotiation, policy or hidden state of another implementation.
There is no claim of interchangeable clients. No vendor application was
launched or altered. Installed SkyUse and active services were left in place.
