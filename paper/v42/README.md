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
