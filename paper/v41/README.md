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

## Windows session latency

On one Windows ARM64 machine, a persistent pipe thread reduced median waiting time by about 0.1 ms per exchange. The change also lets a manual stop interrupt an unread reply. These measurements isolate transport overhead. They exclude capture, model inference, application response, physical input and process startup.

| Reply payload | Transport | Measured calls | p50 | p95 | p99 |
| --- | --- | ---: | ---: | ---: | ---: |
| 192 ASCII characters | [Earlier](https://github.com/adrianweidig/sky_use/blob/641b27ab6b6e20490caed64df83b92b36415b6af/scripts/sky.py) | 1,760 | 151.1 µs | 330.7 µs | 571.7 µs |
| 192 ASCII characters | [Persistent](https://github.com/adrianweidig/sky_use/blob/190709ca1ab2146742c5c4dd69118a58386dca13/scripts/sky.py) | 1,760 | 44.7 µs | 117.9 µs | 251.5 µs |
| 8,192 ASCII characters | Earlier | 1,760 | 169.2 µs | 352.9 µs | 645.5 µs |
| 8,192 ASCII characters | Persistent | 1,760 | 69.9 µs | 188.6 µs | 400.0 µs |

The client and server used the real Windows named pipe in separate threads of one Python 3.13.17 process. A synthetic status handler returned a sequence number and a string of the indicated length. Both revisions used the same runtime dependencies. The clock covered the client call, including JSON serialization and decoding. Each pair contained 20 warm-ups and 220 measured calls per revision. Eight pairs per size alternated the revision order, with the size order reversed every two blocks.

The table reports nearest-rank percentiles across calls. For each size, all eight pairs favored the persistent implementation. The median of the eight earlier-to-persistent latency ratios was 3.46 for small replies and 2.41 for large replies. These are ratios of block medians under shared system load. Calls within a block share a session and are correlated. No confidence interval or speedup for completed desktop tasks is inferred.

Use `python -I -B paper/v41/transport.py` to check the design and summarize the [recorded timings](transport.json) offline. The [runner](transport.py) can collect a separate trial with `python -I -B paper/v41/transport.py --measure my-transport.json` in a trusted full Windows checkout with Git and the native runtime dependencies. It reads two fixed revisions from local Git history and verifies the module digests. It never requests a desktop session. [Shutdown tests](../../test/test_pipe_shutdown.py) cover blocked clients separately.

## Publication status

This is an engineering preprint and reproducibility supplement. The figures come from one client machine with shared load. Before submission, finalize authorship and disclosure, archive immutable data and sources, and broaden the matched experiment across devices, workloads and repeated runs. No arXiv submission, acceptance or peer review is claimed.
