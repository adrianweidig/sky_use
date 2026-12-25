# Wake phrase detection with local speech recognition

[Four-page study](wake-words.pdf) · [36 measured trials](results.json) · [Model revisions and verification](registry.json) · [Windows replay](wake.ps1) · [Trial code](wake.py)

Four local speech-to-text (STT) engines recognized **7 of 12** isolated wake phrases. All 12 greetings were ignored. The classifier detected a wake phrase followed by text in 11 of 12 combined utterances. The experiment scored only the prefix in that last group. It provides no evidence about the accuracy of the remaining words.

This is the full-transcription baseline for [Quick wake](keyword-spotting.md). Each engine transcribed a complete utterance before SkyUse checked the wake phrase. The experiment used three German synthetic voices on one Windows ARM64 system with ONNX Runtime on the CPU.

## Results

Each row covers three voices and nine calls. First and warm times are medians in milliseconds with observed ranges in parentheses.

| Recognizer | Standalone wake | Greeting ignored | Inline task | First call, n = 3 | Warm calls, n = 6 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `parakeet:v3` | 1/3 | 3/3 | 3/3 | 1,975 (1,751–2,633) | 110.5 (85–166) |
| `canary:180m-flash` | 3/3 | 3/3 | 2/3 | 1,009 (1,001–1,487) | 98 (72–149) |
| `whisper:small` | 2/3 | 3/3 | 3/3 | 2,360 (2,244–3,631) | 767.5 (667–1,169) |
| `whisper:turbo` | 1/3 | 3/3 | 3/3 | 4,861 (4,761–7,040) | 2,899 (2,785–4,413) |

All four engines detected the single word from Microsoft Stefan. Canary and Whisper Small detected it from Microsoft Hedda Desktop. Only Canary detected it from Microsoft Katja, whose combined utterance Canary then ignored. These cases show how results can change with the voice and the surrounding words.

**Timing.** Each voice and engine pair ran in its own Python process, for 12 processes in total. The first call included model loading. The two warm calls used the same loaded model. The recorded interval covered in-memory audio processing, voice activity detection (VAD), transcription, classification and result parsing. Packets arrived without real-time pacing. The times exclude synthesis, playback, device startup, the real-time wait for speech and silence, and Python startup. The first call always used a different phrase from the warm calls, so the difference cannot isolate model loading cost.

## What counted as a match

The [replay](wake.py) replaces the microphone with synthesized samples. It passes a German language preference, disables personal vocabulary and uses no alternate spelling in the baseline. Each run contains these three clips in order.

| Position | Synthetic phrase | Decision recorded in `intent` |
| --- | --- | --- |
| 1 | Jarvis. | `wake` for the isolated phrase |
| 2 | Guten Morgen. | `ignore` for the negative control |
| 3 | Jarvis, öffne das Fenster. | `task` for a leading wake phrase with trailing text |

The [Studio check](../../scripts/skydive_pipeline/microphone_level.py) reports `result = matched` only for an isolated wake phrase. A correctly ignored greeting and a recognized inline task both return `missed`. Use the [classifier decision](../../scripts/skydive_pipeline/live_voice.py) to distinguish them. No task ran. The name is a synthetic stimulus, separate from the user's settings.

The [acoustic comparison](keyword-spotting.md#three-names-in-three-voices) replays the same nine voice and phrase combinations. Quick wake requires an additional command after the reply. No warm isolated wake trial was recorded. Three synthetic voices, one wake word and one negative phrase cannot estimate false activations per hour, recognition in noise or performance with human speakers. The experiment measured neither continuous listening cost nor end-to-end response time.

### Separate follow-up checks

With the alternate spelling “Javis” explicitly enabled, Parakeet recognized Hedda’s isolated wake phrase on a separate replay. The baseline preserved the original miss. A suggestion by itself never counted as a match.

Two further listening checks used Parakeet with that alternate and Canary without one. In each, the input closed before a simulated acknowledgement. The next utterance became a draft matching “Guten Morgen” after case and punctuation normalization. The following speech was ignored. The harness dispatched no commands. These checks are recorded under `follow_up` and excluded from all 36 baseline trials.

## After the greeting

[Exact prompts](commands.json) · [Timing and transcripts](command-results.json) · [Offline scoring](score_commands.py) · [Synthetic input](commands.ps1) · [Local replay](commands.py)

**How long until the command is ready?** We isolated the next spoken turn after a successful wake. Each of three German system voices read the same 12 commands and a stop request. SkyUse's ordinary command path waits for 850 ms of quiet. This lets a speaker pause within a longer sentence. The wake detector has a shorter pause because it listens for a short phrase.

| Step | Trials | Median from end of speech | Range |
| --- | ---: | ---: | ---: |
| First command, loading after speech | 3 | 2,502 ms | 2,468 to 2,558 ms |
| First command, loading during speech as in Quick wake | 3 | 976 ms | 970 to 1,012 ms |
| Following commands with a ready model | 33 | 1,060 ms | 982 to 1,146 ms |
| Spoken stop after the commands | 3 | 918 ms | 841 to 934 ms |

The two first-command conditions both used “Öffne bitte den Kalender.” in a new Python process for each voice. In the first condition the recognizer loaded on demand, then remained active for the other prompts. A second process per voice replayed only the first command and started the same background load that Quick wake requests after playing its reply. Operating-system file caches could remain warm. This is a small comparison on one machine.

**Recognition and accuracy.** The baseline classified 36/36 commands as tasks. **23/36 commands (63.89%)** matched every reference word. The **word error rate was 17 edits per 468 reference words (3.63%)**. Three commands differed only in the spelling of a number (“10” for “zehn”). All three separate stop trials were classified as stops. The three extra first-command timing trials reproduced the expected words and are excluded from these scores. The longest command reached its final voiced block after 8.15 seconds of input. The test ends at interpretation and makes no claim about task completion.

**Recalculate offline.** Run `python -I -B paper/v42/score_commands.py` from the repository root with Python 3.10 or later. It reads only the two JSON files above and needs no speech software. For each voice, the script pairs the `baseline` rows with the prompts in order. The empty reference term marks a stop trial, scored only by its intent. This keeps the denominators independent of the recognizer’s decision. New replays write `null` for `same_words`, `spelling_before` and `spelling_after` on stop trials. The script ignores the archived values of these fields.

For each command, the script case-folds the prompt and the `interpreted` text and extracts Unicode word tokens with Python’s `\w+`. Exact matches require identical token sequences. Word error rate divides the sum of the minimum word insertions, deletions and substitutions **within each command** by the total number of reference words across the three voices.

**Why check the draft?** All three voices yielded “leer” or “Leer” for the name “Lea”. One rendered “SQLite” as “Esculight”. The intended spelling of each of the five technical terms occurred in 14 of 15 relevant transcripts both before and after the spelling pass. The five spelling preferences in the replay cover product names and technical terms. SkyUse applies them only to matching transcript words. They cannot reconstruct a different spoken name.

We sent synthesized German 16 kHz PCM at the speed of a microphone in 30 ms packets. Each phrase had 360 ms of leading silence. The reference end is the end of the last 10 ms block louder than -45 dBFS RMS. The measured interval ends after local Parakeet V3 transcription, spelling restoration and intent parsing. A comparison callback also cleaned the same transcript without the five preferred spellings. There was no playback, real microphone, wake decision, planning, desktop input or screen observation in this experiment.

**Reproduce on Windows.** Use the speech environment with Parakeet V3 installed. Run `./paper/v42/commands.ps1 -Python python -Voice "Microsoft Stefan"` and repeat for “Microsoft Hedda Desktop” and “Microsoft Katja”. Add `-PreloadFirst` to each invocation to run only the first command with overlapping model loading. The scripts use the fixed [synthetic phrases](commands.json). No audio files are written.

## Replay the baseline on Windows

Use a SkyUse Python environment with [local speech support](../../docs/getting-started.md), the four verified models already installed and the named Microsoft System.Speech voices available. Run this from the repository root in PowerShell. Each invocation starts a new Python process and prints one JSON object. If a voice or model is missing, that invocation fails.

```powershell
$voices = 'Microsoft Hedda Desktop', 'Microsoft Katja', 'Microsoft Stefan'
$models = 'parakeet:v3', 'canary:180m-flash', 'whisper:small', 'whisper:turbo'
foreach ($model in $models) {
    foreach ($voice in $voices) {
        .\paper\v42\wake.ps1 -Python python -Recognizer $model -Voice $voice
    }
}
```

[PowerShell](wake.ps1) directs synthesized speech to memory at volume 84, using 16 kHz, signed 16-bit mono PCM. Python adds 375 ms of leading silence and pads each clip to five seconds. The source closes before recognition. The replay uses no microphone or speaker and writes no audio files. Voice and runtime versions may affect a new run.

Compare each output with the corresponding `runs` entry in [results.json](results.json) by voice, model and response position. For the original Hedda and Parakeet run, the standalone spelling suggestion was observed separately. A `null` suggestion field means the original log omitted the observation.

## Which files were checked

The [bundled registry](../../vendor/freefall/src/freefall/audio/local_speech.py) identifies exact revisions and SHA-256 digests. The links below point to the source revisions used for this experiment on 25 December 2026.

| Source revision | Files | Bytes verified | Method |
| --- | ---: | ---: | --- |
| [Parakeet V3](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx/tree/676e7dfc730a954fba4463b3c03611ab513fa273) | 4 | 670,480,073 | Downloaded and verified, also checked installed files |
| [Canary 180M Flash](https://huggingface.co/istupakov/canary-180m-flash-onnx/tree/a5a8427ca53ed2a2f3e7ef61b7bb5fe9c77b50cb) | 4 | 582,469,825 | Downloaded and verified |
| [Whisper Small](https://huggingface.co/onnx-community/whisper-small/tree/36050c46d777d46dc4b5f43f6d90574fc38f8732) | 5 | 250,150,420 | Downloaded and verified |
| [Whisper Large V3 Turbo](https://huggingface.co/onnx-community/whisper-large-v3-turbo/tree/360ebcde2559d60bb474678be3c1de9ef347d01a) | 5 | 1,085,831,449 | Downloaded and verified |

An initial metadata check found all 18 expected file sizes and eight matching Git LFS digests. The primary file requests returned redirects. A separate byte check verified the sizes and SHA-256 digests of all 18 files, totaling **2,588,931,767 bytes**. Clean installations on Windows ARM64 fetched all 18 files. The earlier check of the four installed Parakeet files overlaps this total. We used the installed copy for the speech replay. A separate installation into an empty location received four HTTP 200 responses for Parakeet and finished in 23.7 seconds including file verification. That single duration depends on the network.

To repeat one clean installation, run `python -I -B paper/v42/fresh.py --download parakeet:v3` in the SkyUse speech environment. Replace the model ID to check a different row. The [opt-in check](fresh.py) downloads the selected weights from Hugging Face without credentials, follows only HTTPS redirects within the provider, disables reuse of other installed copies, checks the resulting files and discards its temporary directory. Allow space for the model. Running the installer check alone does not open a microphone or load the weights for inference.

The [registry snapshot](registry.json) separates these checks from older revisions discussed in [Freefall #2059](https://github.com/walidboulanouar/freefall/issues/2059) and [#2696](https://github.com/walidboulanouar/freefall/issues/2696). Both retired revision metadata requests returned HTTP 404. Neither Parakeet fallback individually matched all four pinned sizes. Those observations cannot establish the cause of an individual installation failure.
