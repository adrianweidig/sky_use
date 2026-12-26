# SkyUse Live in 32 seconds

[![Studio finds the saved note in the selected window](media/skyuse-live.png)](media/skyuse-live.mp4)

[Play the silent recording](media/skyuse-live.mp4) · 1920 × 1080 · 30 fps · H.264 · 2.03 MB

The clip shows one continuous [Live](live.md) session at normal speed. The recording includes time for reading the confirmation and entering follow-ups. The clock, English captions and Esc key display belong to the recording. The pink marker, Live badge, permission controls and counters come from SkyUse.

An automated operator used Studio on an isolated Debian ARM64 X11 desktop. The 540 × 332 region of a GTK test window was preselected. The operator approved focus and input, entered four requests and pressed Esc. SkyUse alone entered the note title and clicked the save button. The fixture recorded one save in memory. An independent OCR request found the new **Saved** label.

| Action | Observed result | Elapsed |
|---|---|---:|
| `Show "Save note"` | First match, timed from the Live worker's own start | 513 ms |
| `Type "Launch day"` | The field received the complete title | 360 ms |
| `Click "Save note"` | The test app recorded the save | 274 ms |
| `Show "Saved"` | Studio reported a match and the marker was visible | 317 ms |
| Esc | Both overlay windows disappeared | 143 ms |
| Esc | Studio returned to idle and cleared permissions | 251 ms |

These are single observations. Follow-up times run from pressing **Send** to the indicated event, including the 64 ms button hold. Esc timings start at key-down. GUI polling adds some delay. The session reported four requests, two applied inputs and 63 frame samples over 19.96 s. It ended with `manual_stop`. No automatic completion label was configured.

The test ran without external networking, model calls, audio or access to the host desktop. It measures the local direct-command and OCR path in a virtual display. Results on physical desktops and with a planner can differ.

## Reading a label with zero, two or one match

The [Codex preview exercise](codex-preview.md#check-zero-two-and-one-visible-match) compares the released ZIP with a rebuild and checks a new window without making an input request. Windows 11 and an isolated Linux X11 desktop returned `not_observed`, `uncertain` and `verified` in that order. The [test driver](../test/preview_evidence.py) confirms that only the unique result sets the verification flag.

## A reader beside a controller

The [4.6 window test](../test/reader_x11.py) starts an independent Live reader while another client holds control of a synthetic GTK note. The reader locates “Save note” with local OCR when asked in German. Its next instruction requests text input. It returns `question_only` and applies zero actions. After that reader stops, the controller verifies “Draft” on a newer frame. The note reports zero typed characters and no save.

The test ran on Linux ARM64 using a private Xvfb display at 1600 × 900. A Windows test covers the in-process session policy with simulated OS handles. Neither test establishes performance or reliability across all desktops.

To reproduce from the repository root with Docker on Linux, first build the test image. This step downloads the toolchain and dependencies. The [runner](../test/reader_x11.sh) uses a separate display and bus. Run it from a clean checkout without mounting the host display, microphone, home directory or sockets.

```sh
docker build -t skyuse-x11-test - < test/linux.Dockerfile
docker run --rm --init --network none --read-only --cap-drop=ALL \
  --tmpfs /tmp:rw,exec,nosuid,nodev,size=460m \
  -v "$PWD/scripts:/src/scripts:ro" -v "$PWD/native:/src/native:ro" \
  -v "$PWD/test:/src/test:ro" skyuse-x11-test bash /src/test/reader_x11.sh
```

Look for `"question": "found"`, `"follow_up": "question_only"`, `"reader": "user_stop"` and `"controller": "verified"`. The isolated display closes on exit. This check uses no model.

## Spoken questions after the wake cue

**A local reader can start recognizing speech while it waits for the sentence to end.** After a wake reply, ask “Where is Save note?” in a Live session that started with a question about a window. With Parakeet v3, recognition can start 500 ms into a quiet pause. Live still waits for the usual end-of-speech signal. A correction, even a soft ending above the quiet floor, invalidates the first attempt. Only a complete label question can use a finished transcript. Control sessions, other recognizers and wake detection retain their existing paths.

### What changed on one Windows 11 ARM64 PC

[Compare the 24 timing pairs](https://adrianweidig.github.io/sky_use/benchmarks/#speech) and sort by the time saved per question.

We replayed 24 synthetic utterances in each mode. The same 24 PCM hashes appeared in the same order. Each pair used the same voice, words and language. The reader returned a decoded task earlier in 24 of 24 pairs. The median of the individual savings was **119.7 ms**.

| Median from the replay | Sequential | Reader |
|---|---:|---:|
| Last audible block to recording close | 882.6 ms | 882.3 ms |
| Work left after the transcription notice | 118.1 ms | 0.1 ms |
| Last audible block to decoded task | 995.7 ms | 882.7 ms |
| Correct label with the current parser | 22/24 | 22/24 |

The 0.1 ms value is the time left after speech capture closes. Recognition already ran during the pause. The difference between the two overall medians is about 113 ms. That statistic and the median of the paired differences answer different questions.

**What failed.** Both voices rendered the French question `Où est Enregistrer ?` in a way that led to a different word, `enregistré` (“saved”). The parser keeps the actual recognized word. An earlier [parser revision](https://github.com/adrianweidig/sky_use/blob/8d378981a8dbe658fd1849f13dd7ad603130b880/scripts/skydive_pipeline/live_questions.py) also missed two Italian transcripts with a dropped verb, scoring 20/24 on the first run. Accepting `Dove salva?` as a search for the full label `salva` fixed those two cases. Both audio runs were rescored with the same parser above.

**Separate follow-up.** Four alternative French prompts per voice produced five exact matches out of eight. Both voices preserved the infinitive in `Où est le bouton pour enregistrer ?` and `Où est la commande pour enregistrer ?`. Those four successes remain outside the original 24. If the spelling matters, type the label in quotes and check the marker.

### Reproduce the comparison

Run the [scorer](../benchmarks/spoken_questions.py) from a trusted checkout. It needs only Python to check the archived [sequential](../benchmarks/results/spoken-questions-4.6.1.json), [reader](../benchmarks/results/spoken-reader-4.6.1.json) and [follow-up](../benchmarks/results/spoken-rephrased-4.6.1.json) results.

```sh
python -I -B -X utf8 benchmarks/spoken_questions.py --published
```

For a new replay, use the Python interpreter in a Studio environment with local Parakeet v3 and the optional [Supertonic 3 voices](voices.md) installed. No voice files are bundled with the experiment. These commands print JSON. The first run uses sequential recognition, the second enables the reader path and the last uses the separate French prompts.

```sh
python -I -B -X utf8 benchmarks/spoken_questions.py --replay
python -I -B -X utf8 benchmarks/spoken_questions.py --replay --reader
python -I -B -X utf8 benchmarks/spoken_questions.py --replay --reader --rephrased
```

The [packet scheduler](../paper/v42/commands.py) delivered mono 16 kHz audio in paced 30 ms packets. The clock starts at the end of the last 10 ms block above −45 dBFS and stops after the armed command decoder. Label scoring happens separately. The recognizer was preloaded. Parakeet detects the language automatically and ignores the harness's language hint. The trials used no custom spellings. Noah (M5) and Mira (F5) each spoke one location and one visibility question in German, English, Spanish, French, Italian and Portuguese. There is no Chinese audio result here.

The sequential block ran first, so system load and order can affect this small comparison. These are generated voices in a quiet digital stream. The timing excludes synthesis, microphone hardware, wake detection, voice playback, screen recognition and rendering. The [interruption tests](../test/test_reader_speech.py) use synthetic audio and a stub recognizer. The [window test](#a-reader-beside-a-controller) exercises the actual screen separately.

## Comparing Noah and Mira

[27-second Studio walkthrough in German](media/skyuse-voices-de.mp4) · 1920 × 1080 · 24 fps · H.264 and AAC · 2.35 MB

The walkthrough combines five views of a test profile in [voice settings](voices.md) with audio from the **Preview** command. The dialog ran on a virtual Linux display. Its list of installed voices came from a fixture. The command arguments from each selection were replayed on Windows ARM64 using Supertonic 3. The video uses the generated speech in place of speaker playback, with the opening cue repeated at the end. No microphone or personal recording was used. The highlights and waveform were added for the walkthrough. The timing follows the captions. See [wake phrase measurements](../paper/v42/README.md) for response timing.

## Windows monitor trial

The [screen source](../scripts/skydive_pipeline/desktop_source.py) was also exercised on a Windows ARM64 desktop with three displays. A non-activating test surface covered one 3840 × 2160 monitor to the left of the primary display. The test stopped if the foreground window, input timestamp, coverage or display geometry changed. It sent no input and saved no images.

Ten 1024 × 576 samples and one JPEG preview passed five marker checks each. A rectangle moved after sample five. Median time from the start of the backend read through the following scope check was 62.21 ms for the ten samples. The slowest took 91.16 ms. These timings exclude JPEG encoding, inference and input.

A second trial compared the [Windows scaling modes](../scripts/skydive_pipeline/desktop_source_windows.py) for the 144 × 90 change detector. With a fixed background, the test placed one bright square at seven positions for each side length. It alternated the filter order randomly at each position. Each sample was compared byte for byte with that filter’s blank baseline.

| Scaling method | 4 px | 10 px | 20 px | 36 px | 72 px | Median read |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| HALFTONE, shipped | 7/7 | 7/7 | 7/7 | 7/7 | 7/7 | 75.844 ms |
| COLORONCOLOR, experimental | 0/7 | 3/7 | 4/7 | 7/7 | 7/7 | 57.555 ms |

The quicker filter missed 14 of 35 changes. The [70 individual timings](../benchmarks/results/windows-screen-filter.csv) show lower read times for COLORONCOLOR in 33 of the 35 pairs. The median paired saving was 20.91 ms. The CSV contains timings and test settings only. Detection counts are available in aggregate above. SkyUse keeps HALFTONE. The second trial times the backend read alone. Its figures describe one display, one session and high-contrast shapes. They cannot establish a frame rate for other machines or a recognition rate for text.

## Reproduce the recording

Use Docker with Linux containers from the repository root. Building the two images downloads dependencies. The [recorder](../test/live_evidence/run.sh) then runs offline as an unprivileged user, using its own X server, D-Bus and temporary home. It verifies the note, the final session record and the video stream before returning. Choose a new output directory for each run.

```sh
docker build -t skyuse-x11-test -f test/linux.Dockerfile test
docker build -t skyuse-live-test test/live_evidence
docker run --name skyuse-live-check --network none --mount "type=bind,src=$PWD,dst=/src,readonly" skyuse-live-test
docker cp skyuse-live-check:/evidence ./live-evidence
docker rm skyuse-live-check
```

The output includes the silent MP4, a PNG poster and `events.json` with relative times. Timings and frame counts vary between runs. The [Studio driver](../test/live_evidence/film.py) enters instructions and presses Esc. The separate [note fixture](../test/live_evidence/note.py) records input and save events.
