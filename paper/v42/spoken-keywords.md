# Which voice is the detector listening for?

[Four-page study](wake-words.pdf) · [Quick wake in Studio](../../docs/live.md#quick-wake) · [Timing study](keyword-spotting.md) · [Measurements](spoken-results.json)

**Teach the phrase with your own voice.** A pattern trained with ten examples of a computer voice did not work as a general “Jarvis” recognizer. Matching a recording to examples, spotting a word across speakers and verifying who is speaking are different tasks. SkyUse's personal mode does the first. It offers no identity check.

## Recorded keywords

We used the 384 isolated “Jarvis” recordings in the [Picovoice wake word benchmark](https://github.com/Picovoice/wake-word-benchmark/tree/84919190fb1891bf0936dcb577d9268e467f876f). The [authors](https://github.com/Picovoice/wake-word-benchmark/blob/84919190fb1891bf0936dcb577d9268e467f876f/README.md) describe crowdsourced recordings from more than 50 people across six words. The filenames do not group repetitions by speaker. Measuring recall after ten examples from one speaker would require that grouping.

| Detector and target | Matches on 384 spoken “Jarvis” clips | Activations on 1,580 other clips | Median packet offset on hits |
| --- | ---: | ---: | ---: |
| SkyUse personal “Jarvis”, synthetic examples | 0 for each of three profiles | 0 for each profile | No hits |
| English openWakeWord graphs for “Hey Jarvis” | 199 (51.8%) | 0 | 150 ms |
| GigaSpeech Zipformer for “Jarvis” | 318 (82.8%) | 0 | 350 ms |

For the personal check we used Microsoft Hedda Desktop, Stefan and Katja. All 384 clips reached the feature comparison. The input differed from the training voices and pronunciation. The separate [same-speaker experiment](keyword-spotting.md#six-human-speakers) used human recordings of digits. In that case the personal detector accepted 218 of 260 test utterances for successfully enrolled profiles. Neither result predicts the recall of a personal name in a room.

The negative clips were 411 instances of “computer”, 369 of “smart mirror”, 401 of “snowboy” and 399 of “view glass”. We used every single-keyword mono 16 kHz WAV file. We excluded the 329 FLAC files for “Alexa” and the multi-keyword recording. Each clip started a new detector stream and contributed at most one hit per profile. The target label is the bare name, with no labeled “Hey” prefix. The test deliberately probes the shorter variant of openWakeWord's target. Each detector has a different training objective, so the results apply only to this particular phrase and setup.

A separate check with the same three German system voices as the [paired test](keyword-spotting.md#does-a-pretrained-hey-jarvis-detector-also-recognize-jarvis) helps explain why the English transducer is not enabled by default. It recognized “Jarvis” alone in 0 of 9 trials, “Hey Jarvis” in 8 of 9, and none of the 90 other prompts. The English test voice gave 0 of 3, 3 of 3 and 0 of 30 respectively. Do not extrapolate from computer speech to how a person sounds.

With the extra trailing blank disabled, GigaSpeech still matched 318 of 384 “Jarvis” recordings and none of the 1,580 other clips. Its median packet offset went from 350 to 340 ms. The 95th percentile went from about 482 to 440 ms. This was an exploratory change on the same recordings. There is no independent validation of that setting.

## Continuous German speech

We passed all 862 recordings of the [German FLEURS test split](https://huggingface.co/datasets/google/fleurs/tree/70bb2e84b976b7e960aa89f1c648e09c59f894dd/data/de_de) through the detectors in archive order. They contain **11,349.3 seconds** (3 h 9 min 9.3 s) of read speech. Neither the original nor the normalized transcripts contain “Jarvis”. No device or input permission was used. We converted the 16 kHz mono float samples to PCM16 without changing gain, carried partial packets between recordings and appended silence at the end to close any last candidate.

| Check | Observation |
| --- | --- |
| Three German synthetic voices × two targets, “Jarvis” and “Hey Jarvis” | All six personal profiles stayed silent. The same 3.15 h were reused for every profile. |
| Personal detector before matching | 5,374 nonempty candidate segments yielded 2,838 sets of usable sound features. |
| Positive control after each 50 clips and at the end | 108 matches in 108 checks. Each of six profiles used three synthetic pronunciations six times. |
| GigaSpeech “Jarvis” | 0 triggers on the same recordings in both the default and earlier variants |

At each of the 18 checkpoints we copied the segmenter's state. We supplied a 600 ms pause, a known utterance at one of three speech rates and a final pause to that copy. The original state saw only the negative stream. The controls demonstrate that the detector could still respond. They are repeated measurements of 18 distinct prompts. The English openWakeWord experiment here used only the isolated clips.

These recordings do not represent a household, music, a speakerphone, nearby conversation or German names that sound similar. No confidence interval for daily use is justified. Even a low false activation rate would be unsuitable as an authorization mechanism. Try a similar name before allowing desktop actions.

## Reproduce the comparison

Use the SkyUse speech environment with NumPy. Supply the datasets locally. No script downloads or installs a model. Each reader verifies the archive hash before processing. An upstream repack may change a hash even at the same revision.

- [Google FLEURS](https://huggingface.co/datasets/google/fleurs) by [Conneau et al.](https://arxiv.org/abs/2205.12446), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Use `data/de_de/test.tsv` and `data/de_de/audio/test.tar.gz` at revision `70bb2e84b976b7e960aa89f1c648e09c59f894dd`. [German replay](german.py)
- [Picovoice, Apache 2.0](https://github.com/Picovoice/wake-word-benchmark/blob/84919190fb1891bf0936dcb577d9268e467f876f/LICENSE). Use the repository ZIP at `84919190fb1891bf0936dcb577d9268e467f876f`. [Keyword replay](cross_voice.py)
- [openWakeWord graphs](https://github.com/dscripka/openWakeWord/releases/tag/v0.5.1) with [model terms](https://github.com/dscripka/openWakeWord#license). Use the three files listed in the [paired experiment](keyword-spotting.md#similar-names-and-repeatable-voices). The separate ONNX adapter uses 80 ms packets, the 0.5 threshold and the final voiced 10 ms block as its offset reference.
- [sherpa-onnx](https://k2-fsa.github.io/sherpa/onnx/kws/index.html) 2.0.4 with SentencePiece 0.2.3. Use the English GigaSpeech 3.3M [model archive](https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models) dated 2024-01-01. The [maintainer identifies the model as Apache 2.0](https://github.com/k2-fsa/sherpa-onnx/issues/3802#issuecomment-6415898531). The [comparison](spotter.py) uses the three INT8 networks, a single CPU thread, uppercase BPE tokens for JARVIS, score 1.0, threshold 0.25, one trailing blank and 30 ms packets.

The one-parameter comparison uses `--early` with the transducer commands to set `num_trailing_blanks` to 0. Only this parameter changes. It still waits for a blank. See the [decoder condition](https://github.com/k2-fsa/sherpa-onnx/blob/v2.0.4/sherpa-onnx/csrc/transducer-keyword-decoder.cc).

Both neural checks prepend 3 s of silence and append 2 s to each isolated clip. The personal detector uses 600 ms on either side. An offset is the end of the triggering input packet relative to the reference speech end. A negative value means the detector fired before the reference end. These offsets exclude inference, a microphone, reply generation and playback. The transducer and pretrained graphs are research comparisons only. No pretrained weights, source recordings or participant profiles ship with SkyUse.

```powershell
.\paper\v42\names.ps1 -Python python -GermanTable .\test.tsv -GermanAudio .\test.tar.gz
.\paper\v42\names.ps1 -Python python -KeywordArchive .\keywords.zip
.\paper\v42\names.ps1 -Python python -EnglishSpotter .\model
python -I -B paper/v42/cross_voice.py keywords.zip --graphs graphs
python -I -B paper/v42/spotter.py model --archive keywords.zip
python -I -B paper/v42/spotter.py model --table test.tsv --audio test.tar.gz
```
