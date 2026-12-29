# Windows motion and media compatibility

These findings concern the ARM64 build in [the package inventory](skydive-interop.md).
REA 7.2.0 was still the latest release when analysis resumed. The evidence came
from the installed package, never a live desktop, account, capture or recording.

## How to verify the findings

Use REA's local `inspect-file-strings` on Skydive.exe with the indicated decimal
file offset and length, `--min-length 3 --encodings utf-8 --detail complete --json --no-retain`.
Keep the resulting reports outside the repository. The offsets are specific to
the hash in the inventory. Rerun the inventory on a changed build before
interpreting the same ranges. Swift field descriptors corroborate these groups.

| Report | Offset | Bytes | Subject |
| --- | ---: | ---: | --- |
| CursorFields | 12248600 | 560 | Segment, velocity, spring and gesture metadata |
| TimedMove | 12325172 | 125 | Origin, destination, duration and pixel alignment |
| DesktopPointer | 12320496 | 98 | Timed move start and destination |
| PointerSamples | 12327835 | 130 | Sample buffering and reset state |
| MoveUnits | 10786704 | 816 | Local versus explicit speed, drag waypoints |
| CaptureFrame | 12287008 | 634 | Generation, capture time, frame store and rotation |
| DuplicateDevice | 10527712 | 310 | DXGI display duplication |
| EncoderFallback | 10513008 | 336 | Codec availability and initial keyframe checks |
| VideoEncoder | 12284625 | 1210 | Texture, upload, software paths and bitrate fields |
| SurfaceLayout | 12301028 | 60 | Row stride and transposition |
| NV12Path | 10517920 | 624 | Surface conversion, readback and output views |
| HardwareVideo | 10523616 | 953 | DXGI manager, frame time, bitrate and NV12 submission |

Selected REA IDs include `ev_142c04ea1cedefc4a934aa4fe79bbb692879db93886d35d1bc611e43f8302e2b`
for motion units and `ev_9e0add31a62223ab7e9e28d382dcb229df15bdc9b52fbd719576aa8954e0cdcb`
for hardware video. REA's PE import report identifies hypot, log1p, exp,
ContinuousClock.now and Instant.advanced(by:). Bounded ARM64 static inspection
with the local LLVM tools supplied the arithmetic. No target function was called.

## Motion model

Distances below use desktop points. SkyUse converts physical Windows pixels with
the bound monitor's DPI. For ordinary local moves the observed timing arithmetic
at RVA `0x6da788`–`0x6da7f4` yields, in seconds,

```text
time = 600 * log1p(distance / 100) / (log(7) * rate)
```

The two rates are 2600 (deliberate) and 5200 (balanced). Fast skips ordinary
intermediate samples. An explicit numeric rate uses distance divided by rate.
The immediate branch applies above 5200 for unheld movements. A drag remains
timed. The implementation preserves SkyUse's 2500 ms held-input limit and its
explicit duration option. The optional `waypoints` list supplies up to 32
corners in the same coordinate system as `to`. Each segment receives a
proportional share of the duration. Both endpoints and each intermediate
position have to lie in the same window. In preview coordinates, the tile
neighborhood of every waypoint is checked against the original crop.

The progress calculation at RVA `0x6dab0c`–`0x6dab58` contains both
`t²(3−2t)` and `[1−(1+7t)exp(−7t)]/[1−8exp(−7)]`. The latter also occurs
at `0x756a44`. A continuous-clock advance of 8 ms appears in the movement
loop at `0x6daddc`–`0x6dadfc`. SkyUse preserves the previous 7 ms schedule
for explicitly timed Windows drags, confirming the held origin after button
down. An independent native watchdog releases a stuck drag after 2500 ms
plus an 80 ms scheduling allowance. Actual display
refresh and event delivery rates require runtime measurement.

The visual segment evaluator near `0x3cb78` includes a decaying tracking term
with initial velocity and a cutoff at 16 time constants. The packaged types
distinguish pointer delivery, sample buffering and the overlay. SkyUse applies
a short spring decay to confirmed trail points and cubic interpolation to
drags and explicit numeric speeds. Its local preset approaches to known
targets use a different curve, described below. The true hotspot stays on
the last accepted input.

## Reaching a known target

For `balanced` and `deliberate`, SkyUse ramps velocity smoothly over each
outer quarter of the trip, with zero acceleration at the joins. The middle
half has constant speed, capped at 4/3 times the mean speed before pixel
rounding. The scheduler aims for a position every 1/240 s. It uses actual
elapsed time and drops stale samples after delays. This is a scheduling
target. The desktop compositor and display have their own presentation rates.
An explicit numeric speed keeps an 8 ms schedule. Setting the process option
`SKYUSE_REDUCED_MOTION=1` skips intermediate approach positions, trails and
click pulses. Held gestures keep their timing and required waypoints.

The window, bounded crop and visual choice routes share this movement.
The ordinary visual approach is capped at 133.33 ms and the deliberate one
at 240 ms. A smaller time budget shortens the approach, reserving 20 ms for
review where available. Each route keeps the original hard 450 ms freshness
limit and rechecks the target before pressing. If the origin lies outside
the approved window the crop route sends just the guarded destination.

## SkyUse integration

- [Cursor timing](../scripts/skydive_pipeline/cursor_motion.py) is shared by
  Windows, the portable input guard and the guarded Clef click path. Late
  callbacks skip old ticks. No key or button event is repeated to catch up.
- The new typed `sky_move_sample` checks the same window generation and
  calls the same guarded native movement function as ordinary SkyUse steps.
  The indicator receives only acknowledged physical coordinates. An older
  library can use the existing JSON route. A failed movement is never retried.
- The Windows engine requests a private origin only while armed and within the
  selected window. It retains foreground, stop, pointer takeover and target
  checks. Tracking, restricted permits, relative game input and pinned cursors
  keep their own rules. A failed comparison prevents the click.
- A portable timed approach rechecks its resolved target before the first
  button event. A one-use permit or protected route retains the original
  immediate path and existing checks.
- [Pointer feedback](../scripts/skydive_pipeline/pointer.py) retains at most
  five recent relative offsets. A mismatch or loss of focus clears them. The
  ribbon narrows with age, shortens on release and follows bends in the last
  accepted samples. The arrow remains on the confirmed hotspot. The indicator
  prepares its pressed and resting sprites at a scale change and uses a radial
  palette for subpixel click pulses. The optional reduced-motion setting
  suppresses the ribbon and pulses.
- [Video surfaces](../scripts/video_surface.h) process only a selected crop.
  Windows Graphics Capture remains the source for window operations. The
  separate [DXGI monitor path](skydive-coverage.md#single-display-observation)
  requires explicit screen sharing and an existing visible monitor indicator.
  Window capture never switches to display duplication.
- [VideoStream](../scripts/skydive_pipeline/frames.py) binds a region to a
  generation, drops old frames, exposes the processing path and clears its
  borrowed buffer on close. A denied capture or lost device is not retried.
  A device lacking video support can use the existing shader and CPU conversion.

The session-start property `cursor_speed` or the Windows start option
`--cursor-speed` selects `"deliberate"`,
`"balanced"` (default) or `"fast"`. This choice lasts only for this session.
The step property `speed` overrides it with `"deliberate"`, `"balanced"`, `"fast"`
or a finite positive rate of at least one desktop point per second. It cannot
be combined with `duration_ms`, tracking, color lookup or Clef-specific steps.
The original native command contract remains usable with older libraries.
Windows also supports `middle` and `hwheel` through the same bounded input
route. A positive horizontal tick scrolls right. The portable action list
does not advertise these additional Windows events.

An example for a reviewed drag, with the original preview anchor supplied
by the local caller, is shown below.

```python
drag = dict(action="drag", via="preview", anchor=anchor, target="Tile",
            point=[48, 65], waypoints=[[112, 90], [184, 146]],
            to=[255, 170], duration_ms=420)
```

## Offline evidence

The [scheduler benchmark](../test/benchmark_pointer_motion.py) sent only
to a memory sink. All 48 paths reached the exact final pixel. The 1,739
accepted positions included no repeated pixel on a straight path. The
following times are milliseconds, measured over 12 paths per setup.

| Speed | DPI | Destination | Planned | Median | Median interval | 95th percentile interval |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| balanced | 96 | 480, 360 | 115.39 | 115.68 | 4.14 | 4.88 |
| deliberate | 192 | 960, 720 | 230.77 | 231.23 | 4.16 | 4.74 |
| balanced | 144 | 2290, 940 | 169.73 | 170.12 | 4.16 | 5.00 |
| 2500 points/s | 96 | 400, 300 | 200.00 | 200.39 | 8.00 | 8.49 |

This benchmark excludes desktop input calls, OS pointer acceleration, display
refresh, compositor presentation and user takeover on a physical device.
See the [media path](skydive-media.md) for codec and change-grid measurements
and the [local control profile](skydive-commands.md) for interaction rules.

The initial ARM64 hardware test used generated color fields with a distinct
border outside the crop. Each test included 32 timed iterations after setup.
The BT.709 limited-range values inside all six flat color areas matched the
CPU reference exactly. These results include synchronous GPU readback.

| Input | Output | Mean milliseconds per frame |
| --- | --- | ---: |
| 768 × 432 | 384 × 216 | 0.843 |
| 1920 × 1080 | 1280 × 720 | 0.872 |
| 1920 × 1080 | 1920 × 1080 | 1.088 |

The [motion review](../test/render_motion_review.py) is a silent, synthetic
visual check. It uses the actual movement callbacks with a controlled clock.
The first scene uses the [synthetic window fixture](../test/benchmark_window_flow.py)
to select a green tile, move to it and confirm the orange successor at
one tenth speed. A color selector answers the JPEG questions locally.
The speed comparison runs twice at original timing, then eight times slower.
It also demonstrates a drag with exact corners and a removable annotation.
No monitor, application window or input device is referenced.

```powershell
python -I -B test/render_motion_review.py "$scratch/Pointer.mp4"
```

The script requires an existing FFmpeg with libx264 and refuses an existing
destination. At 500% scale a one-off sprite test took 67.0 ms to initialize
the new sprites and palette. The first button-down render then took 0.39 ms.
An earlier cold button render took 36.65 ms. The two measurements have
different preparation costs. They do not measure display latency.

## Windows cursor renderer

The REA imports include D3D11CreateDevice, DCompositionCreateDevice,
UpdateLayeredWindow and CreateDIBSection. The GraphicsWindows field record at
file offset 12471908 includes a composition object. OverlaySurfaceWindows at
12469052 includes a device context, pixels and bitmap. Those facts do not
identify which renderer was selected on a particular user system.

[The indicator](../scripts/indicator.py) keeps the click-through, non-activating
SkyUse window. Its [optional D3D11 renderer](../scripts/cursor_effects.h)
loads the two original SkyUse arrow states once per DPI and uses
[a pixel shader](../scripts/cursor_effects.hlsl) for the trail, press, one or
two ripples and fade. A 112-byte parameter buffer contains visual parameters
and up to five relative segments. It receives no capture texture or absolute
screen coordinates. The physical hotspot is still the last accepted input.
An observation-only session creates no extra cursor.

Windows defaults to D3D11 with a readback into the existing layered-window
path. Missing GPU support, older libraries and renderer failures use the
same software frame. The process option `SKYUSE_CURSOR_RENDERER=pillow`
selects software. The optional value `directcomposition` uses a separate
[DirectComposition surface](https://learn.microsoft.com/en-us/windows/win32/api/dcomp/nf-dcomp-idcompositionsurface-begindraw)
and [owned window target](https://learn.microsoft.com/en-us/windows/win32/api/dcomp/nf-dcomp-idcompositiondevice-createtargetforhwnd)
without CPU readback. The latter was tested only with a visual without a
window target and with a simulated window binding. Actual presentation and
click-through on hardware remain unverified. `overlay.cursor_renderer` reports
the current choice. The existing switch `SKYUSE_CURSOR=0` takes precedence.

The [synthetic pass](../test/cursor_effects.cpp) tested D3D11 and WARP at
four scales on all three Windows architectures, including both arrow textures,
20 animation phases, alpha, invalid sizes and offscreen composition commits.
The [independent Python check](../test/verify_cursor_gpu.py) used the real
SkyUse artwork, Python interface and ARM64 library for 1,040 generated frames.
Timing includes layout, typed dispatch, drawing and readback. It excludes
window presentation. Difference values are absolute channel differences on
premultiplied BGRA, averaged over pixels and channels on a 0 to 255 scale.

| Scale | Mean difference | Worst frame mean | Median ms | 95th percentile ms |
| --- | ---: | ---: | ---: | ---: |
| 100% | 0.1100 | 0.4130 | 0.1003 | 0.3283 |
| 150% | 0.1250 | 0.4518 | 0.1426 | 0.5176 |
| 200% | 0.1167 | 0.4240 | 0.1372 | 0.5016 |
| 500% | 0.1165 | 0.4273 | 0.1834 | 0.6368 |

Use `scripts/build.ps1 -CursorTestOnly -BuildDirectory <scratch>` for this
offscreen test. The status and failure checks in
[test_cursor_gpu.py](../test/test_cursor_gpu.py) use simulated windows.

Use `scripts/build.ps1 -VideoTestOnly -BuildDirectory <scratch>` on Windows
with the existing SDK and MSVC, or `-StreamOnly -StageOnly` to build the DLL
in isolation. Run `test/test_cursor_motion.py` with the pipeline interpreter.
The tests substitute clocks, input and frame data. No live mouse, displayed
window, application launch, remote call or microphone is part of the test.

Reference for the native conversion API is Microsoft's
[VideoProcessorBlt documentation](https://learn.microsoft.com/en-us/windows/win32/api/d3d11/nf-d3d11-id3d11videocontext-videoprocessorblt).
