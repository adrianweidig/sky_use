# Which button matches the request?

**SkyUse 4.4.0 · 26 December 2026 · [Appendix I](../main.pdf) · [Follow-up in 4.5](../v45/README.md)**

Eight everyday goals were translated into seven languages. For each translation, three labels changed places until each label had appeared first, second and third. One goal was to see a document before its last edit. The right button was **Version history**. An exact string comparison couldn't connect those words.

The local model resolved every paraphrase in this set. It also chose a wrong button once when no match was available. Matching exact labels first saved 42 requests and retained the same mistake.

| Route | Correct / 168 | Hits / 105 | Safe abstentions / 63 | Missed | Wrong choice | Calls | Median | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Exact match | 105 | 42 | 63 | 63 | 0 | 0 | 0.00515 ms | 0.0098 ms |
| Model every time | 167 | 105 | 62 | 0 | 1 | 168 | 82.18 ms | 94.98 ms |
| Match first, ask on a miss | 167 | 105 | 62 | 0 | 1 | 126 | 72.60 ms | 94.21 ms |

The two model routes produced the same selected label or abstention on all 168 presentations. The exact route was correct on all three arrangements for 35 of the 56 language–task pairs. Each model route did so for 55. The 25% reduction in calls follows from the share of exact matches in these examples. An interface with a different mix will behave differently.

## One wrong recommendation

The Spanish request *Hacer que el puntero se mueva más lentamente* asks for a slower pointer. The three labels change its size, colour or trail. **None change its speed.** When *Rastro del puntero* (pointer trail) appeared first, both model routes picked it. On the other two arrangements both abstained.

| Case | First label | Highest-scoring answer | Score | Applied rule |
|---|---|---|---:|---|
| 60 | Tamaño del puntero | No unique match | 0.851 | Abstain |
| 103 | Rastro del puntero | Rastro del puntero | 0.705 | Would recommend the wrong control |
| 112 | Color del puntero | No unique match | 0.636 | Abstain below the threshold |

These are **text recommendations**. The experiment opens no windows, captures no pixels and sends no input. A recommendation conveys no authority to act. A real agent should verify the intended property, abstain when it cannot identify it and check the visible result of an authorized action. The three observations alone cannot isolate order from timing, model state or other effects.

## Results by language

| Language | Exact | Model | Match first |
|---|---:|---:|---:|
| English | 15/24 | 24/24 | 24/24 |
| German | 15/24 | 24/24 | 24/24 |
| Spanish | 15/24 | 23/24 | 23/24 |
| Italian | 15/24 | 24/24 | 24/24 |
| French | 15/24 | 24/24 | 24/24 |
| Brazilian Portuguese | 15/24 | 24/24 | 24/24 |
| Simplified Chinese | 15/24 | 24/24 | 24/24 |

## How to verify

With Python 3.13, from the repository root, recompute all selections, timings, group counts and integrity checks offline. No packages, credentials or desktop session are required.

```sh
python -I -B -S paper/v44/transfer.py
python -I -B -S paper/v44/test_transfer.py
```

[Labels](labels.json) · [Raw scores and timings](windows-transfer.json) · [Schedule and analysis](transfer.py) · [Offline scorer](../../benchmarks/check_semantic.py) · [Release implementation](https://github.com/adrianweidig/sky_use/blob/v4.4.0/scripts/skydive_pipeline/decision_benchmark.py)

To collect your own sample, use the SkyUse Python environment, connect one [existing loopback text-choice model](../../docs/decision-benchmark.md) and choose an unused output path. The first command sends **294 requests**. It starts no service. The second scores your file offline and labels it `local_unverified`.

```sh
python -I -B paper/v44/transfer.py --measure my-run.json
python -I -B -S paper/v44/transfer.py --local my-run.json
```

## Protocol and limits

- A separate run from the 12-case [English and German pilot](../../docs/decision-benchmark.md#choosing-labels). Windows 11 ARM64, Python 3.13, one existing NVIDIA Nemotron 3.5 Decision 8B NVFP4 service. The [release code](https://github.com/adrianweidig/sky_use/commit/e7f4bb19aa067e451f44dffd2cf17d71b023403b) supplied the question, routing, thresholds, timing and selection. The standalone script supplies different input tables. It does not change the installed client.
- Each language has two exact matches, three paraphrases, two missing targets and one ambiguous forecast. Local Mistral 5 Nano drafted five translations. Wording and the answer key were checked before the run. Only goals and labels vary by language. The instruction and fixed fourth option *No unique match* remain in English. The model never sees the answer key.
- The [schedule](transfer.py) interleaves cases deterministically. Each of six route orders occurs 28 times with seven exact matches. Of the 126 prompts sent twice, each model route went first 63 times. The 42 exact matches needed no hybrid request. All 504 route timings are retained, including the first model call of 162.1 ms. The timer includes matching, any local service call and confidence checks. It excludes configuration checks and scoring. The p95 is the 160th smallest of 168 timings.
- A unique winner needs a score of at least 0.65 and a lead of at least 0.15. A refusal counts as correct only when no unique target exists. A changed selection means that at least one of the three outcomes differs after mapping positions back to text or abstention.
- Translations and permutations are related. There are **eight underlying goals**, so these trials cannot establish accuracy on unseen apps, a ranking of languages or a general latency advantage. Cache effects and local load can influence timings. This is a project measurement without independent replication. [Click and read latency](../../docs/decision-benchmark.md#with-and-without-advice) is a separate measurement.

The canonical fixture digest was fixed before inference. The second digest covers the collected report. Both use the [scorer’s canonical JSON encoding](../../benchmarks/check_semantic.py).

| SHA-256 | Value |
|---|---|
| Cases, order and question | `6d80f62c96a4dda8c21f4eef135844ff3c8e435f63bbe1d9dbc438afdee1eb80` |
| Recorded run | `081cb0b6229efaa82407caa2d5d5d9f7437f912a2256c9fbde16f521e75a28b7` |
