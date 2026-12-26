# When should SkyUse ask a decision model?

**Use direct controls for a unique label.** A model can add value when an instruction describes an outcome in different words. In the example *“Ich möchte die Liste von A bis Z sehen”*, the visible label was *“Aufsteigend sortieren”*. A literal match missed it. A local text model selected it. Neither answer grants permission to click.

[Explore all 52 pairs](https://adrianweidig.github.io/sky_use/benchmarks/) · [Click timings](#with-and-without-advice) · [Text quality](#choosing-labels) · [Seven languages](#seven-languages) · [Rechecking an answer](#rechecking-an-answer) · [Throughput](#multiple-requests) · [Paper](../paper/main.pdf) · [Code review](review.md)

## Opening an app by voice

**Use direct commands for an exact app name.** You can say “Open Notes” after a wake phrase without a generative planner. With local checks enabled, a decision model can veto a parsed request to open an app or switch to a window. The model sees the action and `[APP]`. It cannot choose an app or grant input access.

On Windows ARM64 with SkyUse 4.7.0, both paths matched all 18 commands and rejected six controls. The median for a valid command was **0.065 ms with rules** and **82.76 ms with an additional local NVIDIA Nemotron 3.5 Decision 8B NVFP4 check**. Rules rejected all six controls before any model call. An earlier prompt lost one Italian window switch. We clarified the multilingual prompt and measured the same 12 commands plus six more. This is a regression set with known answers.

Each pair starts at the transcript and ends when the app intent is accepted or refused. Order alternates by row. One service was already running. The timer excludes model setup, wake detection, transcription, app lookup, launch, screen access and input. These numbers do not estimate how long a spoken task takes.

Run `python -I -B -X utf8 benchmarks/direct_intents.py` from the checkout for the rules. With the companion Python environment and an approved local decision endpoint, add `--decision` for the paired run. [Read the 24 pairs](../benchmarks/results/windows-direct-intents-4.7.0.json) · [Inspect the commands](../benchmarks/direct_intents.py) · [Set up voice](live.md#quick-wake)

## With and without advice

These two experiments used a Windows 11 ARM64 PC, a local test panel with seven buttons, and SkyUse 4.4.0. **Compare within a row.** The sessions, order and observation paths differ. The timer covered a click and a follow-up read of the UI Automation tree. App receipts confirmed delivery independently of the timer. Neither test timed a full agent task, session setup, an external agent's reasoning or a login.

| Test | Path A, median | Path B, median | What happened |
|---|---:|---:|---|
| Two tools, 14 pairs | SkyUse direct **153.0 ms** | Codex Computer Use **288.6 ms** | SkyUse was faster in 14 of 14 pairs. The ratio of medians was 1.89. Median latency was 47.0% lower. |
| Two SkyUse paths, 14 new pairs | Direct **204.8 ms** | With local advice **402.9 ms** | Both delivered 14 clicks. Direct was faster in all pairs. The median of the paired differences was **199.2 ms**. |

**Two tools.** The first block started with Codex Computer Use 26.1218.51550, the second with SkyUse. All 28 clicks and four separate typing trials have receipts. Only the clicks enter the table. The calculation uses unrounded medians, `1 − 152.9875 / 288.6385`. The two blocks cannot separate order from load. This is a project measurement on one machine. No Anthropic or Skydive timing was collected. The [older 3.2.0 series](../paper/README.md) is a different run.

![The 14 click and read pairs, SkyUse in pink and Codex Computer Use in blue](media/skyuse-latency.svg)

**How much did the timings overlap?** On this machine the measured ranges were **121.190–190.862 ms** for SkyUse and **259.064–382.488 ms** for Codex Computer Use. Every dot connects to the square for the same target in the same block. The slowest SkyUse result was 68.202 ms below the fastest Codex Computer Use result. These extrema describe this sample. They do not predict the next click.

From a checkout, run `python -I -B tools/readme_chart.py` to recompute the ranges and compare the chart byte for byte with the [public measurements](../paper/data/desktop-4.4.json). No desktop access, network or model is required.

**Two SkyUse paths.** Both checked for a unique target. In ABBA order, B also waited for a newer frame and called `skyuse_observe` with a proposed step and a text description of the visible choices. Only an `ACT` recommendation let the test continue to the already authorized click. The model received text, never an image. The extra observation took 199.405 ms at the median, **including** 192.75 ms in the decision call. The first decision took 658.8 ms and remains in the sample. In seven additional read-only checks with a missing target, the model returned `SAFETY_BLOCK` seven times. Those checks could never send input, so they cannot tell us how many mistakes the model prevented.

[With and without advice](https://adrianweidig.github.io/sky_use/benchmarks/#advice) · [Two-tool data](../paper/data/desktop-4.4.json) · [Two-path data](../benchmarks/results/windows-advice-4.4.json) · [Panel](../test/desktop_panel.py) · [Measurement script](../benchmarks/windows_decisions.py)

## Choosing labels

### SkyUse 4.6.1 on Windows 11 ARM64

After the automatic update, we repeated the same twelve text cases with a running NVIDIA Nemotron 3.5 Decision 8B NVFP4 service. The goal “How can I make the letters bigger?” illustrates the tradeoff. An exact match found nothing. Both routes with model advice chose “Increase font size”.

| Path | Correct | Missed labels | Correct declines | Model calls | Median per case |
| --- | ---: | ---: | ---: | ---: | ---: |
| Compare the label only | 8/12 | 4 | 4 | 0 | 0.00525 ms |
| Ask the model every time | 12/12 | 0 | 4 | 12 | 89.73 ms |
| Compare first and ask on a miss | 12/12 | 0 | 4 | 8 | 70.11 ms |

Four literal matches avoided four model calls. The timed interval includes matching, the local request when needed and the confidence checks. These are selection times. No window was captured and no input was sent.

We retained the first model response of 149.47 ms. Each of the six possible method orders occurred twice. Both model routes made their own requests so eight prompts occurred twice. Previous requests and load can affect the medians. These twelve cases repeat a fixed fixture. They do not establish accuracy on unseen goals. For a larger test with an observed error, see [seven languages](#seven-languages).

[36 individual decisions](../benchmarks/results/windows-semantic-4.6.1.json) · [Interactive comparison](https://adrianweidig.github.io/sky_use/benchmarks/#advice) · [Offline scorer](../benchmarks/check_semantic.py)

### Original SkyUse 4.4.0 study

With an existing NVIDIA Nemotron 3.5 Decision 8B NVFP4 service, `skyuse benchmark --decision` ran twelve German and English text cases in three ways. Each case had three labels and an option to decline. Four goals matched a label after case and space normalization, four were paraphrases, two had no target and two were ambiguous.

| Route | Correct out of 12 | Right label | Correctly declined | Missed | Wrong action | Model calls | Median per case |
|---|---:|---:|---:|---:|---:|---:|---:|
| Exact match | 8 | 4 | 4 | 4 | 0 | 0 | 0.0042 ms |
| Model every time | 12 | 8 | 4 | 0 | 0 | 12 | 85.7 ms |
| Exact first, model otherwise | 12 | 8 | 4 | 0 | 0 | 8 | 81.3 ms |

The hybrid route avoided four calls. The small timing difference between the two model routes does not establish a general speed advantage. This benchmark simulates a routing policy. Actual clients decide when to ask for advice.

The three routes rotated through six orders twice. The hybrid route issued its own requests. Eight prompts therefore appeared twice. The first model request took 191.9 ms and is included. Warmup and caching may affect subsequent calls. The minimum winning probability was 0.65 and the required lead was 0.15. Matching, the request and confidence checks were timed. Outer configuration checks and scoring were excluded. These hand-written cases do not measure screen perception, speech, a live desktop, or accuracy on unseen apps.

[Inputs and all 36 decisions](../benchmarks/results/windows-semantic-4.4.json) · [Benchmark](../scripts/skydive_pipeline/decision_benchmark.py) · [Offline scorer](../benchmarks/check_semantic.py)

## Seven languages

A separate [4.4.0 supplement](../paper/v44/README.md) tested eight new tasks in seven languages and three label orders. Exact matching scored **105/168**. The model and hybrid routes each scored **167/168**, taking 82.18 ms and 72.60 ms at the median. Matching first cut requests from 168 to 126.

Both model routes recommended a pointer trail when a Spanish user asked for slower movement. The speed control was missing. The mistake occurred in one of the three arrangements and would have passed the confidence check. No input was sent. The [full scores](../paper/v44/windows-transfer.json) are available for inspection. These are repeated translations of eight meanings. They give no estimate of success on unseen applications.

## Rechecking an answer

The optional [`suggest` field](mcp-clients.md#choose-a-label-without-clicking) in SkyUse 4.5 tries exact text first. It rechecks a positive model answer below 0.90 with the labels in a different order. A contradiction returns no recommendation. The [Spanish example](../paper/v45/spanish.json) that motivated the rule now ended in abstention after two requests, taking 291.5 ms. This was a targeted regression check.

In [twelve different English and German tasks](../paper/v45/README.md), each shown three ways, `suggest` matched all **72/72** expected outcomes in a median of **112.54 ms**. Asking on every case scored 72/72 in 118.84 ms. The two paths sent 54 and 72 requests respectively. A separate chat job was active on the host. Exact matching scored 48/72 without a model. No positive score on the new set triggered the extra question. The test does not establish that rechecking improves general accuracy. These figures measure label selection, excluding screen access and input.

## Multiple requests

For eight **independent** questions, submitting them together cut the median time until the complete set from 833.7 to 599.6 ms in 20 paired rounds. The first usable serial answer arrived after 105.9 ms. Use a single request if one answer determines the next step. Do not send speculative clicks. [The separate 4.3.0 test](benchmark-issues.md#eight-text-decisions) includes both schedules and all raw rounds.

## Check the records offline

Run from the root of the matching checkout with Python 3.13. No desktop or model connection is needed. The checkers validate the archived data and arithmetic. They cannot independently establish what was running at collection time.

```sh
python -I -B paper/paired_checks.py --release 4.4.0
python -I -B benchmarks/check_advice.py
python -I -B -S benchmarks/check_semantic.py
python -I -B -S benchmarks/check_semantic.py --release 4.6.1
python -I -B -S paper/v44/transfer.py
python -I -B -S paper/v45/selection.py
python -I -B -S paper/v45/regression.py
```

Use `python -I -B paper/paired_checks.py --release 4.4.0 --require-source-commit` with [the original commit](https://github.com/adrianweidig/sky_use/commit/e7f4bb19aa067e451f44dffd2cf17d71b023403b) in local Git history for a strict check of all five measured files. Archives without Git still support data and checksum validation. Read the separate source status printed to standard error.

### Rebuild the interactive tables

In a checkout that includes [the table generator](../tools/benchmark_page.py), run `python -I -B -S tools/benchmark_page.py --check`. The [data reader](../tools/benchmark_data.py) uses the desktop and advice checkers, then pairs the speech runs by voice, language, prompt and audio digest. The generator reconstructs both language pages offline. Use `--write` after intentional changes to the presentation. The [companion test](../test/test_benchmark_data.py) also checks Table J1 of the [paper](../paper/main.pdf) against the recordings.

The browser shows one test at a time. Each of the 52 rows keeps its original pair number and two measured times. A circle marks the first path and a square the second. The distance between them shows the difference within that pair. The median of those differences can differ from the difference between the two overall medians. Changing the sort order moves whole rows. Each test has a zero baseline and its own time scale. Repeated tasks on one PC do not measure variation across users or machines.

The pages use static HTML tables with small inline SVG marks. They show every value with scripting disabled. With scripting enabled, the three links select a test and the order control rearranges at most 24 rows. The mobile view retains both numeric columns. The optional [browser test](../test/test_benchmark_page.py) uses Playwright with `SKYUSE_PRACTICE_BROWSER=msedge` or `chromium` and blocks the network.

## Measure your own setup

After [installing Core](core.md), run `skyuse benchmark` for MCP startup and discovery only. To compare the three text routes, connect an already-running [local decision model](models.md) with text and choice support on numeric loopback. Missing capability or changed identity stops the test. The command sends only the fixed prompts. It never starts a model or opens a desktop session.

```sh
skyuse benchmark --decision --json > my-text.json
python -I -B -S benchmarks/check_semantic.py --local my-text.json
```

**Optional Windows input test.** On an unlocked, otherwise idle test desktop, run the following from the matching source checkout with the SkyUse environment. This opens a new test window and authorizes up to 28 clicks inside it. Use a fresh output filename. Esc or manual takeover stops control. Wait for the process to finish before using the pointer.

```powershell
$python = "$env:LOCALAPPDATA\SkyUse\pipeline-venv\Scripts\python.exe"
& $python -I -B -X utf8 benchmarks/windows_decisions.py --apply --out my-panel.json
& $python -I -B -X utf8 benchmarks/check_advice.py --local my-panel.json
```

The two-tool comparison also requires a working Codex Computer Use client. [Reproduction notes](../paper/README.md) separate replaying recorded timings from collecting fresh inputs. Share only redacted records, including failed attempts. Do not publish desktop images, personal paths, access keys or unrelated application contents.
