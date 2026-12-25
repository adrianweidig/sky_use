# When parallel requests help

[Read the four-page research note](concurrency.pdf) · [Data summary](summary.json) · [Live recording](../../docs/live-evidence.md) · [Original study](../main.pdf)

On a single ARM64 host, eight simultaneous independent text choices delivered 16.42 answers/s. Sequential requests had the lowest median round trip, 144 ms. A width of 16 won six blocks but had the highest tail latency. These results describe the tested workload. They do not compare current products or measure a live model's end-to-end response.

## Check the numbers without any services

From the repository root, use Python 3.11 or newer. The first command checks source hashes, response correctness, balanced design, paired bootstrap ratios, event order and historical table values. The second prints the derived summary.

```sh
python -I -B paper/v41/reproduce.py --check
python -I -B paper/v41/reproduce.py
```

The [render script](render.py) uses the bundled Vera font from ReportLab. Install `reportlab==5.1.3` in a separate environment and run `python -I -B paper/v41/render.py` to rebuild the PDF. The numeric checks require only the standard library.

| Artifact | Unit and scope |
| --- | --- |
| [Cases](../../benchmarks/fixtures/text-actions.json) | Sixteen synthetic contexts, five choices each. The answer is a zero-based index. |
| [Raw trial](decision-trial.json) | Fifty rows. Each row records block, request width, elapsed microseconds and 16 calls in submission order. Start and end are relative to that row. |
| [Trial program](../../benchmarks/decision_concurrency.py) | Balanced width orders with seed 410, a synchronized burst and complete drain. Client times include local serialization and transport. |
| [Live trace](live-trial.json) | Event times in seconds from the [recorded run](../../docs/live-evidence.md), in the worker and test app. The separate worker clock is in milliseconds. This extract retains character counts and excludes the note and pixels. |
| [Earlier panel](../data/desktop.json) | Computer Use and SkyUse 3.2 action/read durations in milliseconds on Windows. The current release did not produce that comparison. |

The choice service reported `nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4`. The research harness used a local authenticated `/v1/decide` client, checked the returned model and checkpoint and rejected inconsistent indices and labels. A Mistral 5 Nano workload shared the host. We did not record internal queue lengths for individual trial calls. The analysis resamples ten complete blocks, with the five conditions in each block kept paired. The bootstrap check and the omission of each block in turn describe sensitivity to the observed sample.

## Run a separate local experiment

Use an already running trusted local choice service. Run the following in a SkyUse environment with the core dependencies installed. This issues **803 requests**, including three warm-ups. It will refuse a hosted endpoint, a disabled model or an existing output file.

```sh
python -I -B benchmarks/decision_concurrency.py --out my-trial.json
python -I -B benchmarks/decision_concurrency.py --read my-trial.json
```

For a different client transport, import `run` and supply a synchronous `choose(context, question, options)` returning an integer index. The selected service must accept concurrent requests. Keep the model identity and transport name in the output. The public runner never loads weights, changes device settings or sends input to a window.

## Publication status

This is an engineering preprint and reproducibility supplement. The figures come from one client machine with shared load. Before submission, finalize authorship and disclosure, archive immutable data and sources, and broaden the matched experiment across devices, workloads and repeated runs. No arXiv submission, acceptance or peer review is claimed.
