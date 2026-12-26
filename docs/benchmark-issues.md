# Benchmark methods and evidence

These are reproducible checks for [Freefall benchmark reports](https://github.com/walidboulanouar/freefall/issues) in SkyUse. The offline fixtures expose scoring errors. A separate [local model trial](#eight-text-decisions) measures response times for synthetic text. Neither measures hardware reaction time or compares products.

## Run offline

Use the source checkout and an interpreter with the companion dependencies. For test commands, include the development dependencies and pytest. Run the first command in the repository root, then the remaining commands inside `vendor/freefall` with its `src` on the Python path or installed in that environment.

```sh
python scripts/skyuse_measure.py choices --suite targets --offline --compare --questions 8 --rounds 2
cd vendor/freefall
python scripts/bench_click.py --plan
python scripts/bench_click.py --provider fake:scripted --runs 2
python scripts/bench_reaction.py
python scripts/bench_tasks.py
python -m pytest -q tests/test_bench_click.py tests/test_bench_reaction.py tests/test_bench_tasks.py
python -m pytest -q tests/bench/everyday_requests tests/test_bench_report.py
```

The commands above use no model service, personal desktop, recording or speaker. The everyday tests start isolated loopback connections to simulated clients. To add an intentionally bad pointing policy, append `--provider fake:fixed` to the second click run. Exit code 1 then means the control missed targets. The script's optional real-provider path requires both `--allow-models` and a sufficient `--max-requests`. That path may incur costs and send the synthetic images and instructions to the named provider. It was not used here.

## What is measured

| Reports and proposals | Method | Interpretation |
|---|---|---|
| #818, #830 | [First command](../vendor/freefall/scripts/bench_click.py) on [12 layouts](../vendor/freefall/tests/fixtures/bench/click-v1.json), eight positive and four missing or ambiguous. Each provider sees the same JPEG and task per trial. Input hashes, warmup count, order, misses and timeouts are retained. | Measure a usable first click, in pixels after a single conversion. The right and bottom edges are excluded. Late corrections, duplicate actions and failed streams do not become successes. Report the first-hit count within one and two seconds. Median and nearest-rank p95 require at least one matched position change. This excludes a lucky fixed coordinate. |
| #72, #167, #849 | [Reaction log reader](../vendor/freefall/scripts/bench_reaction.py) uses the fixture's monotonic clock for appearance and activation. A separate session clock splits planning and dispatch. | Report all hits and first-attempt hits separately. Record misses, stale clicks, recovery, cancellation and withheld actions when a control vanishes. Pair only complete, matching stimulus sequences. Device, mode, scale, cursor, permissions and window scope must agree. Missing context is reported and prevents a defensible product comparison. |
| #72, #850 | [Task-state checker](../vendor/freefall/scripts/bench_tasks.py) compares independent final state against the expected result and protected fields. | A command acknowledgement alone cannot pass. An incomplete observation is unverified. Changed unrelated fields, repeated attempts and false completion claims are tracked separately. |
| #72, #171, #1613, #2747 | [Companion versus headless](../vendor/freefall/src/freefall/bench_live.py) keeps failed runs and allows first input before speech ends. Audio replay deadlines follow the last sample of each packet. | Decision and acknowledgement use one session clock. If the estimated posting timestamp falls outside that interval, retain the original value and omit the two unreliable splits. [Clock and reporting tests](../vendor/freefall/tests/test_bench_live.py) inspect offsets and cancellation without a real device. |
| #1611, #2511 | The replay scheduler preserves the actual final packet length. Both clients check the verification deadline after each label read. | A match returned after the deadline is a failure, even when polling began in time. [Controlled clock tests](../vendor/freefall/tests/test_skyuse_bench_deadline.py) keep the failed run in the denominator and avoid a second poll after a late first read. |
| #856, #911, #927, #955, #956 | [Command and report](../vendor/freefall/scripts/bench_report.py) preserve fractional timing flags, zero jitter and a custom launch timeout. [Speed input validation](../vendor/freefall/scripts/bench_speed.py) rejects empty runs and impossible timing settings before writing files. | Missing counts stay unavailable. The values missing, 0 and 4 average to 2 recorded frames per run. [Report tests](../vendor/freefall/tests/test_bench_report.py) also compare the historical tables to the existing raw runs. |
| #2088, #2116, #2154 | [TextEdit decline](../vendor/freefall/tests/bench/everyday_requests/test_decline_command_spellings.py) parses the dispatched verbs, including aliases, tabs and case changes. | A refusal after opening another application or folder fails even if the simulator did not change its visible state. A wait alone does not count as a mutation. |
| #2315, #2330 | [Calculator and focus](../vendor/freefall/tests/bench/everyday_requests/test_everyday_scoring.py) compare the expression, pending input, displayed value and target app. | A visible 4 does not prove that 2 + 2 was evaluated. Split input and equivalent number spellings pass. An unfinished 2 + 4, a different sum, stale input and unrelated application changes fail. |

### Observed control results

On the isolated Linux ARM64 run, the paired first-click test repeated the 12 cases twice. The answer-key control passed 24/24. The fixed pointer passed 2/24, clicked on all eight negative presentations and failed both position checks. The [reaction fixture](../vendor/freefall/tests/test_bench_reaction.py) distinguished 24 clean hits, 48 recoveries and 24 withheld clicks across 96 **constructed** trials. The [task fixture](../vendor/freefall/tests/test_bench_tasks.py) detected all 16 deliberately lost changes among 48 traces. Its timestamps are scripted. None of those values measure real model accuracy or desktop latency.

For private fixture logs, `python scripts/bench_reaction.py --emit-demo 7` prints the JSONL format. Compare two logs with `python scripts/bench_reaction.py left.jsonl --compare right.jsonl`. Use `python scripts/bench_tasks.py --emit-demo` to inspect task inputs and `--replay traces.jsonl` for an independent task-state log. Keep identifying window names, credentials and personal data out of logs.

## Decision-model comparison

For #1287, [target selection](../scripts/skydive_pipeline/choice_benchmark.py) provides a pre/post evaluation method for a separately managed model. It neither tunes weights nor starts a service. The offline answer-key control suppresses all timings. The [tests](../test/test_choice_benchmark.py) include a fixed-choice model, ties, malformed probabilities and loss of the local service.

For an actual comparison, explicitly choose a compatible local decider as described in [decision setup](decision-issues.md). Run the following separately on both revisions of the model, with the same machine, quantization, confidence thresholds, seed and concurrency limits. It sends **only synthetic text** to that selected service.

```sh
skyuse measure choices --suite targets --questions 8 --rounds 20 --seed 41 --split holdout --compare
```

There are 160 questions per schedule. A grouped request may map to one native batch or several concurrent calls. Alternate the first schedule every round, compare the input hash and keep cold starts separate from warmed runs. Use `--split development` for iteration and reserve the disjoint holdout labels for evaluation. Both sets are public, so treat this as a regression probe. Keep a separate unseen, independently annotated set before making generalization claims.

Each round starts a clock before dispatch. The serial schedule records when each answer becomes available. A grouped reply releases all its answers together. Compare `group_median_ms` and `group_p95_ms` across complete rounds. The per-answer statistics describe readiness within the group. A p95 needs at least 20 samples of its own kind. Check accuracy, unsafe selections on negative examples and correct answers within `--budget-ms` before latency. A binding change invalidates the run.

## Eight text decisions

**One answer or all eight?** In all 20 paired rounds, the first answer was available sooner in the serial schedule. Running eight requests in parallel finished the full set sooner in every round. The median time for the set fell by 28.1%.

| What the caller could use | One at a time | Eight in parallel |
| --- | ---: | ---: |
| First answer, median | 105.9 ms | 599.6 ms |
| Complete set, median | 833.7 ms | 599.6 ms |
| Complete set, 95th percentile | 881.9 ms | 771.4 ms |
| Complete sets within 1 second | 19/20 | 19/20 |
| Correct answers within 1 second | 154/160 | 152/160 |
| Correct answers overall | 160/160 | 160/160 |

Each synthetic scene listed enabled and disabled buttons. Across 160 questions per schedule, 80 had one eligible match, 40 had none and 40 had multiple matches. Both schedules correctly declined to pick a button in all 80 ambiguous or absent cases. This is a public regression task. It does not establish how well a model will handle unseen screens.

**Reading the timestamps.** The client returned a parallel set together. The first serial answer was available separately. In the [recorded trials](../benchmarks/results/windows-decisions-8.json), use case 1 for the first answer and case 8 for completion. The field `median_ms` pools all 160 elapsed times from the start of their round. Only the first round exceeded the budget. The one-second cutoff was applied after collection. It did not cancel requests.

**Setup.** [SkyUse 4.3.0](https://github.com/adrianweidig/sky_use/tree/v4.3.0) on Windows ARM64 with an NVIDIA RTX Spark N1X. The existing model manager selected one local NVIDIA Nemotron 3.5 Decision 8B NVFP4 service. The `decide` adapter allowed eight requests in flight. The paired inputs and order came from the command above with seed 41. The minimum winning probability was 0.65 and the minimum lead was 0.15. The order alternated between rounds. Model startup, image processing, tool selection and desktop input are outside these times.

For a decision that gates the next action, request that decision first. Group independent questions when the full set matters. A later action that depends on an earlier result needs a fresh observation.

## Reproduction on a separate machine

* **#1449 and #1456** propose regression work. Preserve a minimal failing trace, a positive control and an independent state check. Record the revision, environment, seed, provider mode and failed trials. A fixture reproduces the tested condition only.
* **#2872** proposes an isolated macOS VM. Start with a clean guest, no personal accounts, shared folders, shared clipboard or production credentials. Keep a recoverable snapshot. Record OS, architecture, display scaling and the cursor mode. Test the synthetic commands first. Check capture permission, Accessibility and the stop shortcut inside the guest before authorizing a disposable fixture. For a decline test, use a simulated action with an inert receiver and check that no mutation occurred. Keep voice disabled until explicitly requested. Stop if focus leaves the fixture.
* No macOS VM, physical display, native appearance-event producer or live side-by-side comparison was run here. The JSONL reader accepts fixture evidence. It does not create native macOS appearance timestamps. A matched live comparison still needs such a producer, independent app-state observations, and the same setup for both clients.
