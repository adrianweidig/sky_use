# How quickly can a short name wake SkyUse?

[Four-page study](wake-words.pdf) · [Try Quick wake](../../docs/live.md#quick-wake) · [Synthetic trials](keyword-results.json) · [Human speech trials](digit-results.json) · [Speech recognition baseline](README.md)

A local sound match can let SkyUse reply before it loads a speech recognizer. In a Windows ARM64 replay, the median estimate from the end of the spoken name to the first reply signal was **178 ms**. This figure combines audio sample counts and timed software steps. The test excluded the microphone, driver and speaker. We do not yet know how long a person in the room will wait.

**Will a ready-made voice profile work?** Three profiles taught with synthetic voices missed every “Jarvis” clip from other speakers. [Recorded words and German speech](spoken-keywords.md) compares them with two neural detectors.

## Choose a path

| Goal | Suggested starting point | Trade-off |
| --- | --- | --- |
| Say a name, hear a brief reply, then make a request | Teach a short phrase ten times. Try **Quick wake** with a local system voice. | Needs a pause and a separate command. A recording can trigger it. |
| Speak a whole sentence beginning with the name | Standard recognition with the local recognizer you have already installed | Waits for the complete utterance. No examples needed. |
| Choose a recognizer for a German command | Try Canary 180M Flash if first-use cost matters, or keep an installed Parakeet V3 and test it with your voice. | They had the two shortest median warm calls on this PC. The small test did not score command wording. |
| Decide which recognized action to execute | Use the direct command parser or an authorized planner after recognition. | The wake detector can answer only whether the sound matches. It never grants access or chooses an action. |

## Three names in three voices

[Windows generator](keywords.ps1) · [Replay and timing code](keywords.py) · [Per-trial results](keyword-results.json)

On 25 December 2026, we enrolled each of three German Microsoft system voices separately for each name. Each of the nine profiles received ten examples of its own name. Each then heard ten positive probes and 36 negative phrases spoken by the same synthetic voice. Test volume, speed, leading silence and white noise varied according to the scripts. The negative list includes similar names, the reply itself and longer sentences. It repeats across conditions, so the 324 probes are correlated.

| Condition | Correct activations | False activations | Median final packet processing | Estimated reply onset, median / p95 |
| --- | ---: | ---: | ---: | ---: |
| Jarvis | 30/30 | 0/108 | 1.15 ms | 177.8 / 189.0 ms |
| All three names, including Jarvis | 90/90 | 0/324 | 1.29 ms | 177.6 / 188.5 ms |

The other names were Aurora and Orion. These are repeatable synthesis tests. The same voice synthesizer produced enrollment and test audio, sometimes at the same rate. They make an easier task than everyday speech.

**What the clock means.** The input source delivers 30 ms packets faster than real time. We take the end of the last clean 10 ms input block above −45 dBFS RMS as the reference. For each match, `response_ms` adds three components.

1. `gap_ms` counts input audio up to the final packet boundary. Its median was 130 ms. The detector first tries after 120 ms of quiet. The reference and detector use different silence thresholds.
2. `match_ms + output_ms` uses elapsed time from delivery of that final packet through recognition, source closure and a software output callback. The callback consumes prepared samples without a sound device.
3. `pcm_lead_ms` counts time inside the reply up to the first sample with absolute amplitude above 32 in signed 16-bit PCM. The prepared German reply “Ja, Sir.” in Microsoft Hedda Desktop contributed 46.17 ms.

Percentiles use the nearest rank. The total is computed per trial before aggregation. It excludes process startup, pattern loading, reply synthesis at session start, time spent speaking the name and any actual device or room delay. A different voice or reply can have a different lead-in. [The full-transcription baseline](README.md) times a different interval. Dividing one measurement by the other would be misleading.

**When can the next command begin?** We found an additional delay after the spoken reply. At the default rate the prepared “Ja, Sir.” waveform lasted 2,079 ms, including about 655 ms of trailing zeros. The final implementation keeps 10 ms after the last nonzero sample. With the same voice and rate the waveform lasted 1,435 ms, so the software can move on 644 ms sooner. At rates −2 and +2 the durations went from 2,594 to 1,795 ms and from 1,676 to 1,157 ms, respectively. These are sample counts, not a change in response onset. The microphone stays closed during playback and for a further 120 ms to reduce echo. The [regression test](../../test/test_speech_cache.py) checks that a long pause inside a reply and even a last sample of amplitude one survive. The trial records above predate this change to trailing zeros.

**Reference prompts.** We also replayed the same three Jarvis stimuli from the baseline with each voice, using its own enrolled pattern. The detector accepted all three standalone names and ignored all three greetings. It also activated in all three combined sentences after a pause following the name. An activation only starts the cue. SkyUse closes the source and listens for a new utterance after the cue, so none of those inline commands were passed on. The extra Aurora and Orion checks use the same structure. All nine final enrollment checks kept all ten examples after the consistency safeguard was added.

**Pauses inside the reply.** The text you choose affects how soon you can start a command. We passed each string unchanged to `prepare_reply` with Microsoft Hedda Desktop, German, volume 85. We divided the resulting PCM byte count by 44.1 to get milliseconds and used the same amplitude threshold of 32 for onset.

| Text | SAPI rate | First signal | Prepared duration | Duration plus echo guard |
| --- | ---: | ---: | ---: | ---: |
| “Ja, Sir.” | 0 | 46 ms | 1,435 ms | 1,555 ms |
| “Ja Sir.” | 0 | 57 ms | 825 ms | 945 ms |
| “Ja Sir.” | +1 | 52 ms | 740 ms | 860 ms |
| “Ja.” | 0 | 50 ms | 469 ms | 589 ms |

Removing the comma shortened the reply by 610 ms while moving its onset 11 ms later. The numbers describe a single German voice and exclude driver and input restart time. SkyUse preserves punctuation so the person choosing the reply controls its pacing.

**Two command trials.** We exercised enrollment and the listening CLI with simulated 48 kHz mono input, a real in-memory system voice, dry output and local recognizers. After “Hallo”, “Janis” and “Jarvis”, each process closed standby input, passed a single reply to the output callback and only then started loading the command recognizer. The next utterance yielded one draft in each case, “Guten Morgen!” from Parakeet V3 and “Guten Morgen.” from Canary Flash. The harness stopped the listener after the draft. The last two records under `turns` show zero captured frames and zero actions. These accelerated replays do not test spoken stop or real acoustic echo.

### Paced replay

A [separate single turn](paced-turn.json) used the final silence trimming and a clocked input stream. We supplied ten synthetic examples, then “Janis”, “Jarvis” and a calendar request in Microsoft Stefan's voice. An input double exposed 48 kHz mono samples at the recorded pace. The output double waited for each block of prepared 22.05 kHz reply samples to elapse. Both doubles replaced PortAudio streams. No physical device opened. The detector ignored the first name and matched the second. Its reply signal started **177.1 ms** after the reference end of “Jarvis”. That one observation is outside the 90 trials above.

The first input closed at 3.309 s. The callback began playback at 3.311 s. Parakeet V3 started loading at 4.877 s, after playback, and command input opened at 4.885 s. The synthetic user began speaking at 5.435 s. The last voiced block ended at 6.835 s. The listener emitted the exact draft “Öffne bitte den Kalender.” at 7.801 s. It captured zero screen frames and sent no input. This exercise used the real local recognizer and a simulated audio clock. It does not establish how quickly a physical device can reopen or how well a microphone and speakers work in the same room.

## Windows output timing

[Silent probe](output.py) · [Twelve measurements](output-results.json) · [One timed command](shared-turn.json)

The first two callbacks can fill a buffer before the hardware settles. Starting playback at that point can leave an audible gap. With Quick wake and voice replies enabled, SkyUse opens a matching shared WASAPI output before listening for the name. It sends zeros while waiting. After four closely spaced callbacks the microphone can listen. A match closes the microphone before the same output receives the prepared reply. The stream is released after playback or when listening stops. There is a startup and power cost.

| When the output opens | Trials | Median to first reply block | Largest gap between reply blocks | Median to completion |
| --- | ---: | ---: | ---: | ---: |
| On activation | 6 | 16.5 ms | 392.1 ms | 1,462.2 ms |
| Before listening | 6 | 4.1 ms | 14.9 ms | 1,456.2 ms |

We alternated the order within six pairs on one Windows ARM64 PC. Only the first on-demand run showed the 392 ms gap. The other five stayed below 22 ms. The device was left in its normal power state between runs. This small series cannot estimate how often a device will start cold. It measures the timing of callbacks in the output path only.

The probe generated a 31,642-sample marker at 22,050 Hz inside a private buffer and wrote **only zero samples** to the real output. No microphone or system volume changes were involved. To run it with local audio dependencies and an unambiguous default Windows output, use `python -I -B paper/v42/output.py --silent-shared-output`.

The separate timed command used the synthetic input sequence above and real output scheduling. The initial delay of 188 ms between two silent callbacks occurred before listening. The detector rejected “Janis” and accepted “Jarvis”. The first reply block followed that decision by 5.4 ms. Adding the first signal's position within the audio gives **181 ms** from the end of the name to the scheduled reply signal. Parakeet V3 then transcribed the calendar request correctly in draft mode. The driver received silence throughout. This check excludes capture hardware, loudspeaker delay and room echo.

The probe initially failed to start some streams on a separate thread. SkyUse now initializes COM on the thread that owns each stream and balances its own successful calls on exit. This follows the [Windows COM contract](https://learn.microsoft.com/en-us/windows/win32/api/combaseapi/nf-combaseapi-coinitializeex) and supports [PortAudio's WASAPI interface transfer](https://github.com/PortAudio/portaudio/blob/master/src/hostapi/wasapi/pa_win_wasapi.c). All twelve recorded streams completed after that change.

## Does a pretrained “Hey Jarvis” detector also recognize “Jarvis”?

[Voice and phrase counts](name-results.json) · [Windows prompts](names.ps1) · [Offline scorer](names.py)

In this trial, “Jarvis” alone worked with the trained SkyUse profile across all four voices. The pretrained “Hey Jarvis” model recognized that shorter variant only for the English voice. Its actual target includes “Hey”. The different targets matter when choosing a detector.

| Detector and test voices | Activated on “Jarvis” | Activated on “Hey Jarvis” | Activated on ten other phrases |
| --- | ---: | ---: | ---: |
| SkyUse trained on “Jarvis”, three German voices | 9/9 | 0/9 | 0/90 |
| SkyUse trained on “Hey Jarvis”, three German voices | 0/9 | 9/9 | 0/90 |
| Pretrained “Hey Jarvis” graphs, three German voices | 0/9 | 9/9 | 0/90 |
| SkyUse trained on “Jarvis”, one English voice | 3/3 | 0/3 | 0/30 |
| SkyUse trained on “Hey Jarvis”, one English voice | 0/3 | 3/3 | 0/30 |
| Pretrained “Hey Jarvis” graphs, one English voice | 3/3 | 3/3 | 0/30 |

The test used Microsoft Hedda Desktop, Stefan, Katja and Zira Desktop at rates 0, −1 and +1. The SkyUse profiles had ten examples from each corresponding voice. The neural model had no speaker-specific examples. This favors the personalized detector on the exact voice and makes the trial unsuitable for ranking general accuracy. An independent ONNX adapter used the three [openWakeWord release graphs](https://github.com/dscripka/openWakeWord/releases/tag/v0.5.1) with a 0.5 decision threshold and 80 ms packets, following the [feature interface](https://github.com/dscripka/openWakeWord/blob/v0.6.0/openwakeword/utils.py) and [frame scoring interface](https://github.com/dscripka/openWakeWord/blob/v0.6.0/openwakeword/model.py). We tested the graphs without the upstream Python frontend, speaker verification or an additional speech detector.

For “Hey Jarvis” with the German voices, the first packet that passed the threshold ended a median 90 ms after the reference speech end with the neural graphs and 120 ms with the trained sound pattern. The packet boundary can fall before the last voiced sample. These offsets exclude inference and playback time. They do not measure audible response. SkyUse's other benefit is that a user can choose a phrase at enrollment without acquiring new model weights.

### Similar names and repeatable voices

The earlier detector had a minimum allowed distance cutoff of 0.14. A very repeatable voice could activate it with an acoustically close name. After observing three “Janis” errors for the English voice, we lowered that floor to 0.11. The maximum remains 0.24. Greater variation in the ten examples can raise the cutoff. The smallest learned cutoff across all 52 accepted human digit profiles was 0.14056, so none of those profiles changed. All 90 positive probes from the earlier timing experiment remained below the new cutoff. A lower cutoff can only remove matches, so the 324 rejections still apply.

For a separate stress check, we used seven speech rates from −4 to +4 and added low-level white noise. Each of the eight profiles received seven positives and 175 other utterances, including the other form of its name. We scored the same candidate segments at both settings.

| Enrolled phrase | Positive hits before and after | False activations with floor 0.14 | False activations with floor 0.11 |
| --- | ---: | ---: | ---: |
| Jarvis | 25/28 | 37/700 | 13/700 |
| Hey Jarvis | 24/28 | 6/700 | 0/700 |
| Combined | 49/56 | 43/1,400 | 13/1,400 |

The remaining false activations occurred on “Travis”, “Jarvik” and “Service”. If a nearby name or common word activates the listener in your room, try a more distinctive phrase and test again. The longer form improved rejection here at the cost of one additional missed activation. These engineering checks informed the change. They do not measure recognition of unseen speakers or background conversations.

Run the paired tests in the same Windows environment as above. The last invocation requires a directory you supply containing `melspectrogram.onnx`, `embedding_model.onnx` and `hey_jarvis_v0.1.onnx`. The scorer verifies the sizes and SHA-256 digests before inference. It neither downloads models nor modifies the SkyUse installation. The [upstream project](https://github.com/dscripka/openWakeWord#license) gives its pretrained models a [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) license. They are not included with SkyUse.

```powershell
.\paper\v42\names.ps1 -Python python
.\paper\v42\names.ps1 -Python python -Stress
.\paper\v42\names.ps1 -Python python -ModelFolder .\graphs
```

## Six human speakers

[Replay code](digits.py) · [Data by digit](digit-results.json) · [Original Free Spoken Digit Dataset](https://github.com/Jakobovski/free-spoken-digit-dataset/tree/26eb9aaf76e81b692f806f9140c2d2777410d7a1)

Short English digits provide a harder, reproducible check on real speech. The dataset has six speakers, ten digits per speaker and 50 utterances per digit. Each speaker and digit defines one potential wake profile. We use only recordings from the enrolled speaker for both positive and negative probes. This measures the ability to distinguish sounds within one voice. It says nothing about identifying a person or excluding an unfamiliar speaker.

| Stage | Enrolled | Correct activations | Misses | False activations | Correct rejections |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development, recordings 25–29 | 52/60 | 197/260 | 63 | 1/2,340 | 2,339 |
| Test, recordings 0–4 | 52/60 | 218/260 | 42 | 6/2,340 | 2,334 |
| Additional recordings 30–34 | 52/60 | 167/260 | 93 | 3/2,340 | 2,337 |

Eight profiles could not be used. One lacked ten usable samples and seven failed consistency checks. Each remaining profile received five target utterances and 45 other digits. The test hit rate was **83.8%** among enrolled profiles, with a **0.26%** false activation rate per negative probe. For “eight” the detector caught just 17 of 30 positives. Four of the six false activations occurred in profiles for “two”. It matters which word you teach.

We interpolated the original 8 kHz mono speech to 16 kHz, added 450 ms of leading and 600 ms of trailing silence and used the production segmenter. For enrollment we took the first ten clips with exactly one usable segment from recordings 5–24. The experiment allowed up to 20 attempts per profile. We used the development set for detector settings. A later two-group regression test exposed that five examples each of two sounds could pass the original neighbor check. We added the connected-group rule after the first test run and recomputed the affected profiles. This reduced eligible profiles from 54 to 52. The test set is therefore a regression check, with no claim of an untouched final evaluation.

The additional split checks sensitivity to a different group of clips from the same speakers, outside the dataset's designated test split. Its hit rate fell to **64.2%** despite identical thresholds. The original 83.8% should not be extrapolated to all recordings.

The clips are isolated words. They contain no long stretches of office noise, conversation or television. Counts per negative probe cannot predict false activations per hour. A deployment study should measure physical end-of-word to audible response with an independent recording, hold out additional people and rooms, and include hours of everyday background sound. Test a similar name before allowing any desktop control.

## The binary decision

[Audio segmentation](../../scripts/skydive_pipeline/wake_audio.py) · [Detector](../../scripts/skydive_pipeline/wake_pattern.py) · [Storage](../../scripts/skydive_pipeline/wake_store.py)

The detector represents a short sound as a sequence of 16 quantized cepstral features from overlapping 30 ms frames. It compares 32 time steps against the ten examples with a bounded dynamic time warp. At least eight examples must form a connected group. A candidate needs a plausible duration, three close neighbors and a low mean distance under a profile-specific cutoff. Long speech, silence and clipping can lead to rejection. The standby path produces a yes or no decision without text generation or a network call.

This approach uses the existing local audio runtime and NumPy. [Raven](https://github.com/rhasspy/rhasspy-wake-raven) is another example of template-based wake detection. [openWakeWord](https://github.com/dscripka/openWakeWord) provides pretrained classifiers, including “hey jarvis”, and documents [optional verifier models](https://github.com/dscripka/openWakeWord/blob/main/docs/custom_verifier_models.md). [sherpa-onnx](https://github.com/k2-fsa/sherpa/blob/master/docs/source/onnx/kws/index.rst) and [Porcupine](https://github.com/Picovoice/porcupine) offer other keyword spotting paths. The product uses its own acoustic matcher. Only the optional research script evaluates the three pretrained ONNX graphs.

## Reproduce the checks

**Rebuild the four-page PDF offline.** The [renderer](render.py) uses the aggregate JSON files here. It checks the recorded counts and recomputes the timing distribution before drawing the figure. Use Python 3.13 with ReportLab 5.1.3 and run `python -I -B paper/v42/render.py` from the repository root. No microphone, speech model or source audio is needed. The fixed links in the PDF point to the study data used in this edition.

Use the SkyUse Python environment with local speech support. For synthetic trials, use Windows with the specified German system voices and the in-memory SAPI output available. These commands produce JSON on standard output and never open audio devices. Use the actual Python executable for that environment.

```powershell
foreach ($voice in 'Microsoft Hedda Desktop', 'Microsoft Katja', 'Microsoft Stefan') {
    foreach ($word in 'Jarvis', 'Aurora', 'Orion') {
        .\paper\v42\keywords.ps1 -Python python -Voice $voice -Word $word
        .\paper\v42\keywords.ps1 -Python python -Voice $voice -Word $word -Reference
    }
}
```

For human speech, supply a local ZIP of the [pinned FSDD revision](https://github.com/Jakobovski/free-spoken-digit-dataset/tree/26eb9aaf76e81b692f806f9140c2d2777410d7a1). The tested archive had SHA-256 `beaca4fb849cad13103b2cffba913b3d7fdb5f15222da4ddd07187b3c38a757a`. GitHub may regenerate its ZIP. The script reads matching WAV entries in memory and never extracts the archive.

```sh
python -I -B paper/v42/digits.py path/to/fsdd.zip --development
python -I -B paper/v42/digits.py path/to/fsdd.zip --additional
python -I -B paper/v42/digits.py path/to/fsdd.zip
```

Credit to the [Free Spoken Digit Dataset contributors](https://github.com/Jakobovski/free-spoken-digit-dataset) for the [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) recordings. Only aggregate counts are distributed here. No recordings, learned patterns or voice files are bundled.
