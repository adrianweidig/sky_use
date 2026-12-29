# Local Windows media path

See the [build identity](skydive-interop.md) and [motion evidence](skydive-motion.md).
An additional REA 7.2.0 read of 101 bytes at file offset 12290485 identified
the three video codecs and the optional constrained baseline profile.
The report ID was `ev_9f42bf4ba6af94cdae063474db51f9710b6a11f83ff9d694369f68a8647c6b70`.
A second read at offset 12288308 over 276 bytes identified NAL unit framing,
audio reordering, microphone and system levels, Opus packet duration and sample rate.
Its ID was `ev_2e66e4b47aefd036ef18075135c209e4a13887bf636c4db8c8d034b324559c39`.

These observations guided an independent implementation with Windows and
standard media interfaces. The source never loads the vendor's RTC library,
reads another session or establishes an external connection.

## Continuous change detection

The existing Windows continuous encoder automatically uses
[the change grid shader](../scripts/motion_grid.hlsl) when its native library
exports `sky_motion_grid`. The 320 × 192 comparison frame stays on the device.
A work group calculates the largest channel difference per pixel and computes
the 8 × 8 mean with the same two rounding steps as the existing Pillow path.
Overlapping 5 × 5 maxima produce 60 values on a 10 × 6 grid.
A generation change or loss of the previous serial resets the grid to zero.
The public change threshold and cell geometry stay the same.

This consumer reads back 240 bytes of scores instead of 245,760 bytes of RGBX.
The in-process packet also contains 16 bytes of metadata. Other consumers can
still request a full frame. An older library without the new export keeps
the Pillow path. A failure during an active read stops the consumer.

For the 12 synthetic frames, the ARM64 GPU and Windows WARP each matched the
Pillow reference for all 720 cells. The mean over 64 repeated comparisons,
including synchronous grid readback, was 0.0797 ms on the GPU and 0.1297 ms
on WARP. These timings omit capture and downscaling. The stream report also
indicates the actual `motion_method` and `readback_bytes`.

## Encoded window crops

The Windows host exposes `Session.encoded_stream`. The in-process pipeline
also provides `Native.video_stream` for packed NV12 and `Native.encoded_stream`
for compressed packets. Each uses an existing capture generation. None of
these methods opens a window, microphone or network endpoint.

```python
from skydive_pipeline.encoded_video import VideoOptions

# owner is an already authorized SkyUse Session with an active window.
settings = VideoOptions(codec="h264", fps=30, bitrate=4_000_000,
                        key_interval=60, path="d3d")
with owner.encoded_stream((24, 48, 1280, 720), (960, 540), settings) as stream:
    packet = stream.next()
    if packet is not None:
        consume_locally(packet)
    stream.request_keyframe()
    stream.set_bitrate(2_000_000)
```

The owner thread pulls the latest frame. A timeout returns `None`. A changed
window, interrupted capture or invalid sequence closes the stream. The native
channel checks bounds before reading and rechecks authorization before it
copies a packet to the caller. A second channel cannot take over an active
channel. The Python wrapper clears its reusable scratch buffer. The caller
owns the lifetime of returned immutable data. No recorded history is enabled.

| Setting | Meaning |
| --- | --- |
| `h264` | H.264 with Main requested. Output is Annex B. |
| `h264_baseline` | H.264 constrained baseline checked against the stream parameters. |
| `hevc` | HEVC Main when an installed transform accepts it. |
| `jpeg` | Independent, in-memory JPEGs of the selected crop. |
| `d3d` | D3D11 video processing and an isolated NV12 texture supplied to the hardware encoder. |
| `hardwareUpload` | CPU-side NV12 bytes uploaded to a hardware encoder device. |
| `software` | Software transform fed with NV12 samples. |

The default path is D3D for an existing hardware capture. The codec is never
silently changed. A missing hardware feature or a rejected transform may select
software. A denied capture and a removed device stop processing. Packets expose
the path, requested rate accepted by the transform, optional fallback HRESULT,
frame number, generation, age and presentation time in 100 ns units.
Rate changes are best effort. A requested rate is not a measurement of output bitrate.
The first frame and requested refreshes must contain a usable random access point.
Parameter sets are restored when the transform supplies them separately.

The implementation uses Microsoft's
[DXGI surface wrapper](https://learn.microsoft.com/en-us/windows/win32/api/mfapi/nf-mfapi-mfcreatedxgisurfacebuffer),
[asynchronous transforms](https://learn.microsoft.com/en-us/windows/win32/medfound/asynchronous-mfts),
[H.264](https://learn.microsoft.com/en-us/windows/win32/medfound/h-264-video-encoder)
and [HEVC](https://learn.microsoft.com/en-us/windows/win32/medfound/h-265---hevc-video-encoder)
interfaces. The encoder receives event callbacks instead of polling a millisecond
timer. Media Foundation is delay-loaded for the optional video channel.

## Audio and packet boundaries

[The mixer](../scripts/skydive_pipeline/media_audio.py) accepts explicitly supplied
mono PCM16 sources on the same timeline. It aligns 20 ms frames, applies source
levels and limits overflow. The default reordering window is 60 ms. Missing
samples contribute silence. No device is opened. `Reply.opus(ffmpeg=exe)`
uses a trusted local FFmpeg executable explicitly selected by the owner.
It accepts one utterance of up to 30 seconds. Audio travels through process pipes.
A complete clip retains the Opus pre-skip and final granule for local playback.

[Packetizer](../scripts/skydive_pipeline/media_packets.py) supplies in-memory
H.264 and HEVC NAL fragmentation, Opus payloads, timestamp and sequence rollover,
and a narrow picture loss feedback handler for the current video track.
It follows [RFC 6184](https://www.rfc-editor.org/rfc/rfc6184.html),
[RFC 7798](https://www.rfc-editor.org/rfc/rfc7798.html)
and [RFC 7587](https://www.rfc-editor.org/rfc/rfc7587.html) for the selected modes.
A discontinuous batch is discarded. The feedback handler accepts one already
validated PLI for the expected source. An owner that needs a peer connection
must supply its own authorized media stack, negotiation and transport security.
There is no network listener, peer, signing service or direct vendor protocol route.

## Optional packet delivery and rolling clips

The [delivery adapter](../scripts/skydive_pipeline/media_delivery.py) connects
the packetizer to the same guarded stream. Use one reader. A host may supply
authenticated receiver statistics through `delivery.report(LinkSample(...))`.
SkyUse uses its own thresholds. It reduces bitrate and cadence after two
consecutive unhealthy reports and increases them gradually after five healthy
ones. The maximum remains the owner's original rate. The estimator distinguishes
requested and accepted bits per second from measured packet throughput and
never changes the selected crop. Loss reports and PLI messages do not start a
connection. The host owns transport and consent.

[RollingRecording](../scripts/skydive_pipeline/local_recording.py) retains
only explicitly requested media in process memory. `seconds` bounds the
trailing time and `max_bytes` bounds the current packet buffer. A requested
rotation also retains one completed part until it is taken or replaced.
The host can hold its returned immutable clips beyond this time. The owner
is responsible for releasing those references. Closing the stream drops
the recorder's references. There is no automatic save or background reader.

```python
# Use the existing authorized, cropped stream. This is one reader.
with packets.record(seconds=8, rotate=4, max_bytes=16 << 20) as recording:
    delivery = packets.delivery(96)
    while local_owner_needs_a_frame():
        batch = delivery.next()
        if batch is None:
            wait_for_next_sample()
            continue
        use_locally(batch)
        finished = recording.take_part()
        if finished is not None:
            review_clip_in_memory(finished.matroska())
```

For JPEG, call `packets.next()` directly. `recording.tail()` returns the
available trailing clip starting on a keyframe. The optional mono PCM16
track requires an explicit `audio_rate` and `recording.add_audio(block)` calls.
Sample positions must share the video's time origin. Boundary blocks are
trimmed to avoid duplicating sound between parts. Files use
[Matroska](https://www.rfc-editor.org/rfc/rfc9559.html) with the appropriate
[codec mappings](https://www.matroska.org/technical/codec_specs.html).
The muxer targets this encoder's own low-delay profiles. It does not import
untrusted external movies.

The optional [activity meter](../scripts/skydive_pipeline/audio_meter.py)
is exposed through `Mixer(..., meter=True)` and `Reply.levels()`. It computes
six spectral bands over a 20 ms window, smooths onset and decay and adapts
the displayed level to the noise floor. No audio samples are changed and
the meter cannot approve input. The [meter tests](../test/test_audio_meter.py)
used fixed tones, silence, clipping and four source rates.

## Offline verification on the ASUS

The synthetic 640 × 360 tests generated five color bars and a moving neutral strip.
Three input paths and three codec profiles produced nine streams of 18 frames
each. FFprobe identified keyframes at indices 0 and 9 in every stream.
445 RTP packets, with an intentionally small 512 byte budget, reconstructed all
43,062 bytes exactly. FFmpeg decoded all 162 frames and a second independent
decoder started at index 9 for each stream, decoding 81 additional frames.
The maximum deviation at the selected luminance probes was one code value.
These probes cover the chosen fixtures only.

A separate run at 1920 × 1080 measured the encoder call after the first packet.
Each value below is a mean in milliseconds over 17 calls. Capture, input
preparation, a remote network and display presentation were excluded.

| Profile | GPU texture | Upload | Software |
| --- | ---: | ---: | ---: |
| H.264 | 3.622 | 2.870 | 4.144 |
| HEVC | 4.315 | 4.053 | 5.153 |

All three Windows builds exposed the 13 motion and media entry points and
the [three additional monitor exports](skydive-coverage.md), followed by
[three cursor exports](skydive-motion.md) and [six graphics and layout
exports](graphics.md). A new
test process for ARM64, x64 and x86 rejected reads without a bound feed.
The native channel harness exercised all three paths on each architecture
with synthetic surfaces, including cancellation after encoding. The x64 and
x86 checks ran on Windows on ARM. They do not measure other physical adapters.
The Opus test encoded one second of synthetic PCM at 22,050 Hz and recovered
48,000 samples at 48 kHz. Nothing was played or recorded.

## Reproduction on a changed build

Use an isolated build directory outside the checkout. The C++ tests need the
existing Windows SDK and MSVC. Independent decode checks need FFmpeg and FFprobe.
The ordinary SkyUse pipeline has no new mandatory Python dependency.

```powershell
& ./scripts/build.ps1 -BuildDirectory $scratch -VideoTestOnly
& ./scripts/build.ps1 -BuildDirectory $scratch -CodecTestOnly
& ./scripts/build.ps1 -BuildDirectory $scratch -ChannelTestOnly
& ./scripts/build.ps1 -BuildDirectory $scratch -MotionTestOnly |
    Set-Content -Encoding utf8 -LiteralPath "$scratch/grid.txt"
python -I -B test/verify_motion_grid.py "$scratch/grid.txt"
python -I -B test/verify_video_packets.py "$scratch/video_encoder.exe"
python -I -B test/verify_recordings.py "$scratch/video_encoder.exe"
& "$scratch/video_encoder.exe" --full-hd
& ./scripts/build.ps1 -BuildDirectory $scratch -StreamOnly -StageOnly
```

The [ABI test](../test/stream_abi.cpp) takes the full path of a staged
SkyUse DLL. The [video test](../test/video_channel.cpp) substitutes the frame
source while compiling the production channel. No capture is created.

The [independent recording check](../test/verify_recordings.py) decoded
ten clips with FFmpeg using nine native encoder combinations and one JPEG
sequence. All 180 variable frame timestamps matched. All 34,560 PCM samples
per clip matched exactly. The source bars and pulse blocks were generated
for this test.
