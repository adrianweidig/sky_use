# Automatic graphics selection in SkyUse

SkyUse decides separately for a picture in application memory and a frame
already on a graphics device. An adapter name alone never selects a kernel.
A correct CPU result is always available without a GPU toolkit. These are
independent SkyUse features. The static [Skydive inventory](skydive-interop.md)
did not establish that the examined application uses CUDA, Vulkan, Metal or
Direct3D 12 for these operations.

## Try it locally

Use the same command in Core or Studio. The [4.7.3 visual search comparison](../paper/v47/acceleration.md#visual-search) explains why the tested DLA filter remains outside automatic routing.

```sh
skyuse benchmark --graphics
skyuse benchmark --graphics --json
skyuse benchmark --graphics --backend cpu
```

From a checkout, with the project Python and Pillow available, run
`python -I -B scripts/skyuse_companion.py benchmark --graphics`.
The command uses artificial RGB images. It does not initialize MCP, take
screenshots, access a mouse, use a model or call a web service. It prints a
table or a JSON document and creates no permanent benchmark profile. Driver
startup is listed separately in JSON. The OS or driver may maintain its own
shader cache. The test deliberately opens compatible compute contexts, so it
can briefly use processor time and graphics memory.

The rows show elapsed milliseconds from a Pillow RGB image to a grayscale
mask. Conversion, dispatch, synchronization, input and output transfers,
temporary GPU buffer clearing and result construction count towards the
total. The comparison with the expected mask runs outside that timer.
`median_ms` is the middle sample. `p95_ms` is sample 30 in ascending order
for the 31 measured samples per size. The CLI reports driver availability,
rejected implementations and the recommended routes for this run. A separate
application process measures its own work. Do not interpret these numbers as
screen FPS, live mouse latency or model speed.

See also the [separate NPU check and optional local workload](offline-verification.md).
The graphics benchmark never reports an unverified NPU result as a GPU speedup.

## Policy for every device

| Source | Eligible work | Rules |
| --- | --- | --- |
| Host RGB | Exact per-channel edge mask | Compare native CPU, Pillow and supported compute devices. The first call uses the CPU. |
| Scaled Windows window view | D3D11 downscale with optional edge mask in the fourth byte | Reuse the capture device and one readback. The ordinary BGRA stream is unchanged. |
| Monitor view | DXGI display duplication | Only on the selected monitor's adapter and within an existing display grant. |
| Motion grid and video | D3D11, DXGI, Media Foundation | Reuse the frame texture where supported. The [video policy](skydive-media.md) keeps codec and authorization checks. |
| Pointer | D3D11 or software, optional DirectComposition | Uses the visual's own geometry and [independent renderer selection](skydive-motion.md). |

[Host routing](../scripts/skydive_pipeline/image_compute.py) uses a native
[Windows filter](../scripts/edge_compute.h) or the existing [portable Rust
library](../native/src/edges.rs) when available. They process 16 pixels at
a time on NEON and four on SSE2. Scalar handling covers row tails and targets
without a supported vector implementation. The portable fallback is the
original Pillow calculation. No fixed machine model, adapter index or shared
GPU preference is required.

The input is tightly packed RGBX or BGRX. Each output pixel is 255 when any
color channel differs from the left or top neighbor by at least 24. The first
row and first column are zero. Alpha is ignored. The bound is 1,152,000
pixels. The filters are also available on an already delivered local
`picture.outline()`. Use `picture.layout()` for untrusted candidate boxes in
preview coordinates. Neither method grants input or requests another frame.

Automatic host tuning starts after six requests of at least 131,072 pixels
within eight seconds. The check is deferred when Windows or Linux reports
battery use through the supported power sources. Short runs keep the CPU.
A private worker tests two representative sizes with nine samples each. Every
candidate must pass exact pixel checks, including colored boundaries, tiny
images, odd widths and partial vector and thread groups. Ranking uses the
median plus 10% of p95. A GPU must save more than 15% plus a 0.06 ms handoff
allowance in the median and improve p95 by more than that allowance. The
automatic choice can differ below and above 720,000 pixels. At most one
winning context is held. When different GPUs win, the larger workload gets
priority and the other size stays on CPU.

Only one image may be in flight. A busy worker leaves the caller on CPU.
If a driver stalls for 20 ms while processing an image, the caller uses its
own bytes on the CPU and retires the route. An in-flight GPU job may still
need time to drain. The GPU worker retires after 30 seconds idle. There is
no cross-process image or timing cache. In Windows session status,
`image_compute` describes host processing. The search receipt's
`layout_compute` identifies the separate same-device layout path when used.

Set the process environment variable `SKYUSE_COMPUTE` to `auto`, `cpu`,
`d3d12`, `vulkan`, `cuda` or `metal` before starting the process. A named API
requests a trial, even for small work. It does not bypass validation.
Missing or broken optional backends fall back to CPU. An unknown value uses
CPU. The CLI `--backend` only affects the requested test. CPU mode skips the
optional edge accelerators and the combined layout path. It leaves capture,
pointer rendering, video, model runtimes and OS graphics settings unchanged.

## Device matching and optional interfaces

* **Windows** enumerates eligible hardware using DXGI. Remote and software
  adapters are excluded from optional host acceleration. Vulkan and CUDA
  must match exactly one adapter by its current local device identifier
  and vendor. A same-name board or an NPU cannot take a GPU slot just by
  having a similar label. The explicit [D3D12 device](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/nf-d3d12-d3d12createdevice)
  uses a compute queue, a root signature, an upload buffer and a fence. The
  driver library is resolved from the system directory on demand.
* **CUDA** uses the [Driver API](https://docs.nvidia.com/cuda/cuda-driver-api/group__CUDA__DEVICE.html)
  and an independent [PTX kernel](../scripts/skydive_pipeline/gpu_cuda.py)
  on eligible 64-bit Windows and Linux devices. A dedicated worker creates
  its own context. A current CUDA context on that thread prevents activation.
  There is no model load, primary-context reset or toolkit dependency.
* **Vulkan** uses the same [integer shader](../scripts/edge_mask.hlsl) as
  Direct3D 12, compiled to SPIR-V. The [Vulkan backend](../scripts/skydive_pipeline/gpu_vulkan.py)
  requires 64-bit little-endian Windows or Linux, Vulkan 1.1, a compute queue
  and coherent host-visible storage. It uses no presentation surface. It
  checks [device identity](https://docs.vulkan.org/refpages/latest/refpages/source/VkPhysicalDeviceIDProperties.html)
  again when opening the device. Identifiers remain private to the process.
* **macOS** tries [Metal devices](https://developer.apple.com/documentation/metal/mtlcopyalldevices%28%29)
  with the existing Objective-C bridge. The optional [Metal path](../scripts/skydive_pipeline/gpu_metal.py)
  requires a usable system bridge, shared buffers and successful compilation
  of the local [compute program](https://developer.apple.com/documentation/metal/performing-calculations-on-a-gpu).
  If a method or signature is missing, the native CPU library remains usable.
  PyObjC's [Metal notes](https://pyobjc.readthedocs.io/en/latest/apinotes/Metal.html)
  describe the optional framework wrapper.

On Linux the diagnostic lists eligible API devices separately because
there is no Windows LUID binding. One physical board may appear twice.
The selector compares each candidate by measured cost. Only model names
appear in local diagnostic output. No stable device IDs are exported.

## GPU-resident images

A Windows layout request uses the [existing frame guard](../scripts/stream.cpp).
For a scaled image on hardware, [the downscale shader](../scripts/downscale.hlsl)
can also compute the mask in a shared 9 by 9 tile. A workgroup has eight
rows and eight columns plus one top and left border. It samples only within
the approved rectangle. Pixels and edges share one frame number and one
readback. Only the private BGRX layout pass uses X for edges.

[The per-feed selector](../scripts/layout_route.h) tests the first combined
mask against the CPU. A mismatch disables combining for that feed. It uses
eight ordinary requested frames, excludes the first pair and compares the
medians of the next three pairs. A combined pass must save more than 5%
plus 0.01 ms. Small views and WARP use separate CPU edges. Changing input
or output dimensions restarts the comparison. No extra capture is requested.
Stale frames, changed generations and access loss stop the operation.

## From a mask to a confirmed click

The optional [native box scanner](../scripts/layout_boxes.h) groups occupied
rows and columns in a single pass per subdivision. It processes an existing
mask in memory, with no display access. The [portable implementation](../scripts/skydive_pipeline/clef_layout.py)
keeps the same ordering, gap sizes, border rules, nesting limit and 81-item
limit. Missing support selects the portable path. Invalid results stop the
operation. Only an exactly unchanged crop can reuse its thumbnail between
frames. A new picture and a new target decision are still required.

For 19 to 81 visible candidates, the selector first considers a 3 × 3
overview. If any sector would contain more than 18 candidates, it tries
the rectangle enclosing the controls, then a grouped overview of unmarked
thumbnails for a narrow toolbar or dense cluster. These are geometric
choices made before asking the selector. A final group of up to nine
uses one sheet, and 10 to 18 use two sheets in the same request. At most
two requests are allowed. The local host owns the mapping back to the
window. Empty cells, duplicates, uncertain decisions and an intervening
stop still veto input. The [uneven layout tests](../test/test_uneven_layout.py)
exercise 312 positions over six generated layouts. Their local color
selector tests geometry and does not predict model recognition accuracy.

Each visual review still reads the stream again. The
[window search](../scripts/skydive_pipeline/clef_window.py) temporarily
keeps one owned copy of the selected packed frame (at most 4,608,000 bytes).
For the combined shader, only the non-color byte is normalized to the
ordinary capture value of 255. A complete byte match skips the second RGB
conversion and difference images. Any mismatch takes the existing detailed
path, which checks the target crop, layout and possible duplicates. Frame
age, binding, foreground, geometry, generation and stop checks apply on
both paths. A completed input still requires a subsequent effect observation.
See [parallel measurements and their scope](offline-verification.md#end-to-end-processing-under-concurrent-gpu-work).

The [offline benchmark](../test/benchmark_window_flow.py) starts with
generated 1280 × 900 color buffers and corresponding masks. A local color
selector reads the actual JPEG choices. A memory sink checks the requested
point and changes the screen to the expected state. Each run includes five
frame reads, two pre-click reviews and a confirmed result. It excludes
screen capture, model inference, simulated motion time and OS input delivery.

| Controls | Median processing time (ms) | P95 (ms) | Largest scheduled move (px) |
| ---: | ---: | ---: | ---: |
| 4 | 10.64 | 13.73 | 73.24 |
| 12 | 11.59 | 13.24 | 84.31 |
| 36 | 17.77 | 19.71 | 90.44 |
| 81 | 19.58 | 22.44 | 92.66 |

These are measurements from one Windows ARM64 reference device. All 21 runs
per layout confirmed the correct target. The 81-item median previously
measured 37.81 ms. The balanced visual move took 133.33 ms of simulated
time over 32 positions, up from 33.33 ms over five positions. Its largest
step dropped from 653.91 pixels. Choose `fast` for direct placement.

Run `python -I -B test/benchmark_window_flow.py` from the source checkout.
The [layout tests](../test/test_layout_boxes.py) compare the portable and
native paths. The [interaction tests](../test/test_window_response.py)
cover a changed destination, changed DPI, lost focus, a takeover, a fresh
duplicate, a stalled clock, reduced motion and a missing target.

## Verification and maintenance

- [Selection tests](../test/test_image_compute.py) include reversed adapter
  order, absent drivers, battery deferral, timeouts and malformed results.
- [Windows shader tests](../test/layout_scale.cpp) exercise D3D11 hardware
  and WARP with generated images, including changes outside the selected
  crop. Use `scripts/build.ps1 -LayoutTestOnly -BuildDirectory <scratch>`.
- [Frame binding tests](../test/test_layout_read.py) check same-frame pairing
  and failure without a second read. Both read paths reject a non-increasing
  positive frame number or invalid age. A timeout is a separate no-frame
  response. Read errors clear the reusable pixel buffer.
- [The native comparison](../test/edge_cost.cpp) measures the scalar and
  vector loops without conversion. [CUDA stage timing](../test/edge_cuda_cost.py)
  uses [CUDA events](https://docs.nvidia.com/cuda/cuda-driver-api/group__CUDA__EVENT.html)
  for batches with resident data. The event interval includes launch gaps.
  Phase medians with independent synchronization cannot be added to reproduce
  the time of a single end-to-end operation.
- [Rust masks](../native/src/edges.rs) are covered by Cargo tests. Apple and
  Linux object compilation does not prove execution on those platforms.
  [Metal binding tests](../test/test_metal_binding.py) simulate the API only.
- After changing the HLSL, regenerate the optional SPIR-V constant with
  `python tools/build_edge_shader.py --shaderc <trusted-library>` using a local
  [shaderc](https://github.com/google/shaderc) build that supports HLSL.
  The source digest test prevents silently shipping a stale shader. No
  runtime shader compiler is needed for the Vulkan path.
