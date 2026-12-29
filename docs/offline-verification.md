# Offline verification of local controls and acceleration

These tests use generated input. They do not require a live SkyUse session,
the vendor application, a desktop capture or installed account data. All
control tests end at a memory sink. No test establishes physical input
latency, visibility of a real application's controls, microphone pickup,
live audio quality, foreground safety on another desktop or end-to-end
remote service compatibility.

## Choosing an accelerator

The [4.7.3 measurements](../paper/v47/acceleration.md) compare changes to the CPU code with the additional contribution from NVIDIA DLA. Run `python -I -B -S paper/v47/check_acceleration.py` from the source checkout to check the published results on any platform. The installer ships no NVIDIA runtime, device plans, qualification record or model weights. On an unprepared machine the wake probe can report an unavailable profile. The CPU path remains usable.

Run the following commands in an existing SkyUse environment.

```text
skyuse benchmark --npu
skyuse benchmark --npu --verify --json
skyuse benchmark --npu --wake --json
skyuse benchmark --graphics --json
```

In a checkout the equivalent entry point is
`python -I -B scripts/skyuse_companion.py benchmark --npu --verify --json`.
The [hardware probe](../scripts/npu_probe.h) enumerates hardware with the
DXCore neural processor attribute. It attempts Direct3D 12 creation on that
specific adapter and checks its LUID before requesting DirectML. A failed
binding is reported as such. It never substitutes the default graphics
adapter. Without the matching native library, DXCore support, or Windows,
the report describes what is unavailable.

The optional [workload](../scripts/skydive_pipeline/npu_filter.py) accepts
only execution providers already exposed by a local ONNX Runtime. It needs
NumPy, Pillow and a runtime with device selection and graph assignment
reporting. No runtime, EP or weights are installed or fetched. The test
generates a fixed two-convolution graph with a ReLU in memory, using the
public [ONNX schema](https://github.com/onnx/onnx/blob/main/onnx/onnx.proto).
It computes both signs of the RGB difference with the pixel to the left
and above. Subtracting 23, clamping negatives and summing the remaining
integer terms reproduces the threshold at 24. The first row and column are
cleared in the output as in the direct host algorithm.

For each of three static sizes, 14 distinct pictures include colored edges,
near-threshold values, text-like shapes and deterministic noise. Another
31 interleaved results per device and size provide median and p95. Timed
work starts with an RGB picture and ends with a complete mask on the host.
A byte comparison outside the timer rejects any wrong output. Startup is
separate. NPU trials require all of the following.

1. An explicitly enumerated NPU and its corresponding provider.
2. Python fallback disabled and CPU node fallback disabled in the session.
3. The same input device and the three expected named nodes assigned to the
   requested provider before and after the benchmark. Missing evidence or
   an unrecognized fusion is conservatively rejected.
4. Every output checked at every size. A host comparison includes conversion,
   transfers, synchronization and validation of numerical results.

`inference_executed` can describe a CPU reference. Only
`npu_inference_verified` reports a verified NPU trial. Provider attribution
is the evidence, not an independent hardware utilization trace. The test
does not change routing, even if a candidate is faster. Availability of a
GPU, an NPU driver or a single compatible operator does not predict the
behavior of a speech model. The [normal graphics policy](graphics.md)
continues to measure exact host filters independently.

The optional [developer test](../test/benchmark_dla.py) supports three modes.
The default compares a sparse CPU formulation, native CPU and available CUDA.
`--memory` accepts an absolute path to a trusted installed cuDLA library on
64-bit Windows. It opens a private hybrid context, registers its own aligned
buffers, verifies CUDA transfers, unregisters each buffer and closes the
device. **No DLA computation takes place in the memory test.** The expected
output is a separate prepared buffer. The FP16 transport fixture uses
three dense RGB planes. It does not construct the padded `kCHW16` required
for FP16 input on this device. `--tensor` requires an existing
TensorRT compiler, Python bindings, a CUDA driver and a supported DLA device.
Only the generated graph is built and evaluated. The DLA trial forbids GPU
fallback and checks all 141 outputs per size. The graph must be built and
validated on the deployment hardware before drawing any speed conclusion.

On Windows ARM64 the [NVIDIA support matrix](https://docs.nvidia.com/deeplearning/tensorrt/latest/getting-started/support-matrix.html)
lists compute capability 12.1 as DLA-only for TensorRT. Compare the direct
CUDA PTX filter on that platform. The DLA trial records requested layer
placement, the core count and the actual runtime core when available. It
keeps batch size 1, fixed addresses and linear FP32 I/O. Windows ARM DLA
computes the convolutions in FP16. The nonblocking stream waits for the
pageable host copy to finish before enqueue. All scores must be finite and
every output mask must match the independent reference, including the 127
timed repetitions. The [11.5.0 release notes](https://docs.nvidia.com/deeplearning/tensorrt/latest/getting-started/release-notes-11/11.5.0.html)
describe intermittent accuracy loss. A missing compiler is reported as
`dla_compiler_unavailable` and skips subsequent DLA builds. Installed
bindings, device discovery and cuDLA memory registration alone cannot
establish that a network will compile or run.

For Windows on ARM, [Table 17 of NVIDIA's DLA documentation](https://docs.nvidia.com/deeplearning/tensorrt/latest/inference-library/dla-windows-on-arm.html)
lists FP32 `kLINEAR` and FP16 `kCHW16` for both input and output.
The benchmark requests FP32 `kLINEAR` at both boundaries. Before binding
either address, it checks the [engine's I/O metadata](https://docs.nvidia.com/deeplearning/tensorrt/latest/_static/python-api/infer/Core/Engine.html)
and the [context's shapes, strides and output bound](https://docs.nvidia.com/deeplearning/tensorrt/latest/_static/python-api/infer/Core/ExecutionContext.html).
Only two static, dense device tensors are accepted. Input is 1 × 3 × H × W
and output is 1 × 1 × H × W. The fixed fixture requires the reported output
bound to match the exact byte count. Larger bounds and noncanonical strides
are rejected conservatively. Both addresses must be 256-byte aligned and
match the values read back after binding. Each upload checks its host array.
The [mock tests](../test/test_npu_filter.py) exercise the checks without
claiming a working compiler, device execution or a particular speedup.

## Checking a local Windows ARM64 wake accelerator

`skyuse benchmark --npu --wake --json` explicitly tests the optional
openWakeWord encoder in an installed voice environment. It uses generated
spectra and silence, checks both sizes against FP32 and measures the encoding
step including pipe traffic. No microphone, speaker, listener, desktop,
saved utterance, network or command is involved. A successful test does
not enable wake detection. A missing pack or a failed check returns a
nonzero exit code and leaves the existing CPU path available. The separate
`--verify` command tests an image graph through ONNX Runtime. Its provider
status is independent of TensorRT.

The [wake decision](../scripts/skydive_pipeline/wake_decision.py) retains
the wake-only and short-name rules. It checks openWakeWord before a second
keyword engine. It skips work only when the answer is already determined
or the extra weak vote cannot affect the outcome. A DLA rejection still
allows the other engine's strict check. Diagnostics that need a numerical
openWakeWord score continue to use the original model.

The [optional preselector](../scripts/skydive_pipeline/wake_dla.py) requires
an existing hybrid wake binding, a qualified code revision, the exact
classifier and the matching local pack. It uses a private child process.
Only fixed-size log-mel features and embeddings cross the data pipes.
The [worker](../scripts/skydive_pipeline/wake_dla_worker.py) validates local
file hashes, a single compute-capability 12.1 adapter, a single DLA core,
the tensor layouts and both plans. It rejects unapproved plans and does
not allow host code. The CPU handles startup, failed checks, busy requests,
timeouts and missing components. The process releases its resources after
three minutes without a request. No service is installed.

Both plans use fixed inputs with 32 frequency bins. The 48- and 72-window
plans consume 452 and 644 rows. A 76-row window advances by eight rows.
Zero padding completes the last input, and only complete windows are scored.
The CPU compares a contiguous FP32 evaluation with the stock model before
acceleration. Warm trials must beat the contiguous CPU encoder by at least
10% at both sizes. File verification runs concurrently with warmed inference
and must finish successfully before any result is returned.

The DLA produces FP16 approximations. Only clear negatives can finish
without a CPU embedding check. A high candidate must pass a separate FP32
check covering its 16 consecutive outputs. Other possible hits receive a
full [FP32 check](../scripts/skydive_pipeline/wake_windows.py). Within
0.01 of 0.50 or 0.90 the original batched model decides. Two thresholds
on the same engine count as a single vote. Equivalence on synthetic tests
cannot guarantee recall on previously unseen speech.

### Reproducing the hardware checks

The full NVIDIA [Windows ARM64 ZIP](https://developer.nvidia.com/tensorrt/download/11x)
for 11.5.0.63 includes `bin/nvdla_compiler.dll`. Python bindings alone did
not supply that compiler in this test. Use trusted, licensed local inputs.
See the [Windows ARM64 DLA limits](https://docs.nvidia.com/deeplearning/tensorrt/latest/inference-library/dla-windows-on-arm.html).
The following tools use isolated ARM64 companion Python 3.13, the original
public embedding file, and a fresh scratch path outside the checkout.
The CUDA directory must contain the matching `cudla.dll` and
`cudart64_13.dll`. The two speech benchmarks use the Hedda and Zira desktop
voices in memory. The second benchmark also uses the existing Sherpa files.

```text
python -I -B tools/prepare_wake_dla.py <sdk.zip> <cuda-dir> <embedding_model.onnx> <scratch>
python -I -B test/benchmark_wake_dla.py <scratch>/wake-dla-1 <layout_load.dll>
python -I -B test/benchmark_wake_hybrid.py <scratch>/wake-dla-1
python -I -B test/test_wake_dla.py
```

The [builder](../tools/prepare_wake_dla.py) checks the ZIP and input graph,
builds the plans, inspects the final engine layers and accepts only known
plan hashes. It emits a compiler folder and a separate lean pack. No
binary, SDK or plan is distributed in the repository. Neither the builder
nor the [comparison](../test/benchmark_wake_dla.py) activates a new
installation. Qualification is local and can expire when code changes.
The qualification file under `accelerators/wake-dla-1` is separate from
managed code. Removing `qualified.json` disables the optional route.
Do not copy a qualification from another machine. A new combination of
hardware, runtime, graph or classifier needs separate evidence.

The [two-engine comparison](../test/benchmark_wake_hybrid.py) includes
both keyword engines, with no personal reference or prior transcript.
The original order, an optimized CPU version and the guarded DLA version
receive the same synthetic signals. Report the incremental DLA benefit
against the optimized CPU separately from the larger change in scheduling.
No timings here include microphone capture or an entire speech session.

## End-to-end processing under concurrent GPU work

The [parallel search test](../test/benchmark_parallel.py) requires a Windows
development environment with Pillow, NumPy, the project's Python dependencies
and one CUDA-capable DXGI adapter. Build the [offscreen test library](../test/layout_load.cpp)
in a scratch directory with the matching MSVC developer environment and
the shader headers from a staged stream build. Pass absolute paths. For
example, from the project root in a Windows ARM64 developer shell, with
`$scratch` pointing to an empty local directory, run the following.

```powershell
& ./scripts/build.ps1 -Arch arm64 -BuildDirectory $scratch -StreamOnly -StageOnly
$fixture = Join-Path $scratch 'layout_load.dll'
& cl.exe /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /LD /W4 /guard:cf "/I$scratch" "/Fo$scratch\layout_load.obj" ./test/layout_load.cpp /link "/OUT:$fixture" "/IMPLIB:$scratch\layout_load.lib" /DYNAMICBASE /NXCOMPAT
python -I -B test/benchmark_parallel.py $fixture
```

Only after verifying the standalone graph with `benchmark_dla.py --tensor`
can a separate `benchmark_parallel.py <fixture> --dla` run supply the
corresponding DLA measurements. The test never selects a runtime route.
Each block times 61 confirmed synthetic searches. The fixtures use 12
and 36 controls, five reads per search, a JPEG color selector and a memory
sink. Two fresh masks per search include RGB conversion, transfers and
synchronization. Frame copying by the OS, model inference, real movement
and response from a target application are outside the timed interval.
The checked throughput includes both byte comparisons after the timer.

Parallel work uses one hardware Direct3D 11 scale and readback thread and
one direct CUDA filter thread. Both target 120 operations per second.
The JSON records actual completions and the busiest Windows GPU engine
of each type for the test process in each block. A missing counter is null.
These percentages cannot be added to infer full-chip utilization.

### Starting with Direct3D textures

The [resident search](../test/benchmark_resident.py) starts from two immutable
BGRA textures on the local Direct3D 11 hardware adapter. Use the same
developer shell, shader headers, scratch directory and `layout_load.dll`
as above. Build the [scene fixture](../test/layout_scene.cpp) there too.

```powershell
& cl.exe /nologo /std:c++20 /utf-8 /permissive- /bigobj /O2 /EHsc /MT /LD /W4 /guard:cf "/I$scratch" "/Fo$scratch\layout_scene.obj" ./test/layout_scene.cpp /link "/OUT:$scratch\layout_scene.dll" "/IMPLIB:$scratch\layout_scene.lib" /DYNAMICBASE /NXCOMPAT
python -I -B test/benchmark_resident.py $scratch
```

Each source pixel of the generated preview is replicated as a 2 by 2 block
in the input texture. The fixture checks both full previews, the ordinary
alpha value and the packed mask channel before timing. Each search scales
and reads five frames into a reusable buffer. The two layout reads use
either the fused shader, a CPU mask on readback or a separate CUDA or
Direct3D 12 pass on the returned color data. The latter two include the
extra upload. All four use the same search, review and confirmation code.
No live capture, new OS frame scheduling or driver startup is timed.
Every row records checked throughput and the two masks per timed search.
The benchmark forces the four paths only within the fixture. The stream
continues to choose between its own fused and separate paths per geometry.

References include [DXCore attributes](https://learn.microsoft.com/en-us/windows/win32/dxcore/dxcore-adapter-attribute-guids),
[ONNX Runtime node assignment](https://onnxruntime.ai/docs/api/python/api_summary.html),
[session options](https://github.com/microsoft/onnxruntime/blob/main/include/onnxruntime/core/session/onnxruntime_session_options_config_keys.h),
[cuDLA buffer registration](https://docs.nvidia.com/cuda/cudla-api/cudla_api/group__CUDLA__API.html)
and [Windows on ARM DLA support](https://docs.nvidia.com/deeplearning/tensorrt/latest/inference-library/dla-windows-on-arm.html).

### Direct path through a DLA engine

The [resident search comparison](../test/benchmark_dla_resident.py) takes
a directory with the two current test builds `layout_load.dll` and
`layout_scene.dll`. Use a separate process with the verified full SDK,
its matching Python bindings, and the CUDA runtime. The fixture shares the
same adapter's generated Direct3D 11 buffer with CUDA. The
[packing kernels](../test/dla_resident.ptx) prepare FP32 linear or
zero-padded FP16 kCHW16 tensors and convert scores to masks. Both convolutions
and the activation run on DLA. A standalone cuDLA buffer registration
cannot establish this result.

The comparison rotates native CPU, fused Direct3D 11 and both DLA formats.
It checks raw scores and padded lanes before timing. Each combination of
size, load and route receives 64 timed searches and 128 checked masks.
Only a completed search with the expected visual change counts. Capturing
a live display and sending input are outside this fixture.

## Review and input timing

The [local owner](../scripts/skydive_pipeline/local_interop.py) retains
at most its latest delivery summary. The interval before dispatch includes
the owner's review. The next interval includes the call to the input worker.
The final interval measures the wait for a separately requested later image.
None of these is a display refresh rate or proof of application success.
A review frame is spent once, even if the worker fails. After uncertain
delivery the next read first establishes a conservative frame boundary.
A pressed key sequence is bound to the reviewed recipient and keyboard
layout. Partial delivery only releases the keys left down.

After a reviewed action, the first independent read must pass the final
input frame, including frames that arrived while typing or dragging.
On Windows the final direct, timed or tracked move also records a boundary.
The native worker checks generation, foreground and pointer position before
rejecting older presentations. Intermediate samples keep their normal image
cadence. An older library can supply only its current frame number.
An owner can use the following with a matching explicitly retained clip.

```python
receipt = control.commit(approved_id)
picture = control.capture(after=receipt["frame"])
timing = control.last_delivery
still = clip.review().after(timing.generation, timing.input_frame, ffmpeg=trusted_decoder)
```

The [review index](../scripts/skydive_pipeline/clip_review.py) accepts
only the owner's local clip. The owner must use the same stream and crop.
An integer generation does not establish provenance by itself.
`clip.review().at(elapsed_ms)` uses presentation timestamps, including
irregular frame intervals. JPEG needs only Pillow. H.264 and HEVC use the
absolute path of a trusted installed FFmpeg executable supplied by the
owner. A decoder receives the video group through a pipe, starting with
the closest retained keyframe. The audio track, unrelated frames, file
paths and the desktop are outside this interface. The returned picture can
be checked for a visible effect. It never grants permission to repeat input.

On an already authorized control preview the host can supply two matching
observations through `control.control_point(goal, picture=picture,
accessible=peers, ocr=lines)`. Each observation must contain the same
integer `frame` and a complete list of `targets`. Peer rectangles are
window-relative physical pixels. OCR rectangles use the delivered preview's
pixel coordinates. Use one unique, complete accessible name and one visible
text line fully inside the control. A checkbox or radio marker attached by
OCR needs a corresponding control type and a separate shape in the pixels.
An incomplete scan, overlap, missing label or stale frame rejects the
suggestion. The method neither queries the OS nor issues an input. All
normal review, anchor and freshness checks still apply.

## Reproducing the fixtures

Use an existing toolchain in a new scratch directory outside the source
tree. Build the Windows OCR helper with the project's `-OcrTestOnly` mode.
Compile [the WPF fixture](../test/wpf_form.cs) with a .NET Framework 4.8
C# compiler and the WindowsBase, System.Xaml, PresentationCore,
PresentationFramework and UIAutomationTypes and UIAutomationProvider
references. Compile [the speech fixture](../test/speech_stream.cpp) and
[the RichEdit fixture](../test/text_services.cpp) as C++20 with UTF-8 input,
the Windows SDK and C++/WinRT headers. Use the existing companion Python
for speech tests. The optional open-vocabulary trials require installed,
already verified speech models. No ordinary package smoke test runs them.

```text
python -I -B test/everyday_desktop.py <ocr_panels.exe>
python -I -B test/verify_wpf_form.py <wpf_form.exe> <ocr_panels.exe>
python -I -B test/verify_clip_review.py <video_encoder.exe>
python -I -B test/verify_speech_stream.py <speech_stream.exe>
python -I -B test/speech_context.py <speech_stream.exe>
```

The first workflow covers search, editing, a menu, selection, scrolling,
dragging, a file dialog and cancellation. The WPF fixture creates a
detached visual tree and checks its own automation peers and hit results
at four scale factors. No WPF window, physical pointer, keyboard focus or
external UI Automation session is needed. The output labels are verified
on new OCR images and checked against the clip again. Windows RichEdit
uses windowless text services and private Unicode strings.

The audio test uses generated speech and local Opus packets with explicit
pre-skip and final duration. The closed vocabulary is a codec test only.
It can force unrelated speech to match a command. The broader trial checks
the installed recognizers and structured parsing separately, including
negation, silence, background noise and cancellation. It does not evaluate
a wake enrollment or run an instruction. No second-pass transcript may
silently replace the original command. A spoken stop can still be missed.
Keep an independent manual stop available in live use.

The [draft handoff](../test/verify_draft_workflow.py) exercises two simulated
Studio fields, undo and redo, split UTF-8 notes, a JPEG in multiple parts
and restoration into a paused workspace. The fixture explicitly joins
these operations. Notes accept newlines. A single-line control request
still rejects them. The test never opens a window or sends a message.

The [visual overview](skydive-coverage.md) handles color, masked and
monochrome pointer shapes in the monitor viewer only. Vision pixels stay
independent of that composition. Named canvases support the in-memory
[SkyUse archive](../scripts/skydive_pipeline/canvas_archive.py) with
`canvases.archive(name)` and `canvases.restore(data, as_name=...)`.
It is a SkyUse format with bounded decoded content. Automatic storage,
a vendor archive reader and account or recording imports are outside its scope.
