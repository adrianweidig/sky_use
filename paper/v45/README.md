# When should SkyUse check a label twice?

**SkyUse 4.5.0 · 26 December 2026 UTC · Windows 11 ARM64 · Python 3.13 · Local NVIDIA Nemotron 3.5 Decision 8B NVFP4**

All three methods using the model scored **72/72** on the new examples. SkyUse never needed a second request, so this set shows no accuracy gain from rechecking. A separate replay of a known 4.4.0 error did trigger a recheck and ended in an abstention.

## A fresh set of 12 goals

Each [goal](holdout.json) appeared in English and German with three labels. Each label occupied each position once. Per language, three goals matched a label exactly, four used different wording, three had no match and two had multiple matches. For example, both a 3 km trail and a 4 km trail fit a request for a trail shorter than 5 km. Abstaining is correct in that case.

The [schedule](selection.py) interleaved 72 presentations and used each of the 24 possible method orders three times, giving **288 trials**. Each method made its own requests. The instruction and fourth option, *No unique match*, stayed in English. The model never received the answer key.

| Method | Correct / 72 | Matching labels / 42 | Correct abstentions / 30 | Model requests | Median ms |
|---|---:|---:|---:|---:|---:|
| Exact match only | 48 | 18 | 30 | 0 | 0.0063 |
| Ask the model every time | 72 | 42 | 30 | 72 | 118.84095 |
| Exact match, then one request on a miss | 72 | 42 | 30 | 54 | 116.7101 |
| SkyUse `Task.suggest` | 72 | 42 | 30 | 54 | 112.5374 |

Exact matching missed all 24 paraphrase presentations. No method recommended an incorrect label. Matching first avoided 18 requests because one quarter of these presentations had an exact match.

## How optional advice works

An agent can explicitly pass `suggest` with a goal and two to eight labels to [`skyuse_observe`](../../scripts/skytools.py) in a session. The [selection rule](../../scripts/skydive_pipeline/label_choice.py) uses only the supplied text. Its zero-based index is advice. The client must still check visibility and permission before acting.

1. Return a unique exact match after folding case and normalizing whitespace. If there is no such match and labels repeat, abstain.
2. Otherwise ask the configured local model. In this run the leading score had to reach **0.65** and exceed the runner-up by at least **0.15**. An uncertain answer or *No unique match* ends the request with `index: null`.
3. Accept a qualifying label at **0.90** or higher. For a lower qualifying score, rotate the labels one position and ask once more. Keep the abstention option last. Return a label only if both accepted choices identify the same text.

## Separate replay of the Spanish error

In [4.4.0 case 103](../v44/README.md#one-wrong-recommendation), the goal was to slow the pointer. The available controls changed its trail, size or color. Both model methods recommended *Rastro del puntero* (pointer trail).

In the [4.5.0 replay](spanish.json), the first request again favored pointer trail (0.7052). After rotation the model chose *No unique match* (0.8510). [`Task.suggest`](../../scripts/skydive_pipeline/task.py) returned `index: null` with reason `disagreement`. The decision took **291.4766 ms** including both requests. This known case is outside the table.

## Reproduce the analysis offline

From the repository root, use Python 3.13. These commands check the archived data and recompute the decisions without installing packages, running inference or accessing a desktop.

```sh
python -I -B -S paper/v45/selection.py
python -I -B -S paper/v45/regression.py
```

The [first script](selection.py) checks the workload and [recorded trials](windows-selection.json) and summarizes their timings. The [second](regression.py) retrieves the original case from the [4.4.0 archive](../v44/windows-transfer.json) and checks the replay against it.

## Limits

The study called `Task.suggest` directly without a live session, screen capture or input. Timings cover label selection, including the first model call (**146.7925 ms**). They exclude agent reasoning and desktop interaction. Repeated prompts, caching and host load can affect them. A separate local chat job was active at the start and end of this run. The decision queue was empty when checked before the run.

The [first development run](https://github.com/adrianweidig/sky_use/tree/b61d94a79b97bcede618d8f5ec9ae6342d42c616/paper/v45) used the same items before a change to the final pre-send check. Its median suggestion time was 78.25 ms. All 288 outcomes were identical across runs. Different load and code revisions preclude attributing the timing difference to that check.

The 72 presentations share 12 underlying goals. The rule was fixed before the new goals were disclosed. This project measurement had no formal preregistration or independent review.
