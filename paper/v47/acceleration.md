# Wake decisions and visual search on Windows ARM64

Appendix L of the [paper](../main.pdf) reports a local 4.7.3 development build on one NVIDIA N1X on 29 December 2026. The trials used generated stimuli. The source of a measurement can predate the final release.

Run `python -I -B -S paper/v47/check_acceleration.py` from the repository root. The [checker](check_acceleration.py) recomputes the three tables and the paired differences from [numerical records](acceleration.json). It needs only the Python standard library. The exported fields exclude audio, images, SDK files, device plans, local paths and user settings.

## What the rows mean

The [combined comparison](../../test/benchmark_wake_hybrid.py) ran the same 48 generated examples through three paths. One reference result and three elapsed times in milliseconds follow each synthetic signal number. Class 1 means a match in the combined test. The [single-detector test](../../test/benchmark_wake_dla.py) ran 64 examples three times per load condition. Here classes 0, 1 and 2 correspond to scores below 0.50, from 0.50 up to 0.90, and from 0.90 upward. The harness rejected any changed class during the timed comparison. Extra agreement checks are recorded as counts. The unguarded pilot retains the reference and FP16 class of each near-threshold case separately.

The original CPU path repeated work on overlapping windows. The revised path shares features across windows and changes the order of the two detectors. The last path adds [conditional DLA preselection](../../scripts/skydive_pipeline/wake_dla.py). A compatible TensorRT 11.5 runtime, trusted local plans and a matching qualification record are separate prerequisites. A CPU check must confirm a possible match. Missing hardware, a busy helper or failed qualification leaves the CPU available. See [offline verification](../../docs/offline-verification.md) for scope and setup.

The medians of the two revised routes differ by 2.12 ms with both detectors. The median of differences computed on corresponding trials is 0.06 ms. The two statistics answer different questions. Half the pairs favored each route. For one detector, the guarded route had a lower median and a higher 95th percentile in both conditions. Times are rounded to four decimal places in the wake records. Percentiles use linear interpolation at index 0.95 × (n − 1). The trials cannot estimate recognition accuracy or latency for a user's voice.

## Visual search

The [resident search harness](../../test/benchmark_dla_resident.py) compared CPU, Direct3D 11 and two DLA interfaces on generated surfaces. Four blocks per route retain 16 measurements each, in block order. The first warm-up per block is excluded. Each row gives the elapsed times, number of verified searches and count of exact masks. Both DLA paths used FP16 computation with GPU fallback disabled. CUDA supported data preparation and transfer. None of the four conditions justified enabling DLA search. Graphics routing remains [measurement based](../../docs/graphics.md).
