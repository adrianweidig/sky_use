# What does one hour of SkyUse cost?

**A local setup has no per-token API charge.** You still pay for your computer, electricity and any hosted GPU time. A local endpoint that forwards data to a paid provider will incur that provider's charges.

## One worked example

Assume six changed views per minute for an hour. Each change triggers one planner request, for 360 requests. Each request includes one 1024 × 640 crop. Assume 1,200 billed input tokens in total per request, including that image and the prompt, and 80 billed output tokens. Ten additional decisions per minute use a local model. Speech and remote tool calls are off.

The table holds token counts constant to compare list prices. Actual image tokenization, conversation history, retries, reasoning tokens and discounts vary. Check the usage counters from your provider before setting a budget. A continuous local capture does not imply a billed request for each frame.

| Planner | Input USD per million | Output USD per million | USD for one hour | Source and date checked |
| --- | ---: | ---: | ---: | --- |
| Self-hosted model on owned hardware | 0 | 0 | 0.0000 | [Local setup](models.md) · 2026-12-25 |
| Gemini 3.1 Flash-Lite | 0.25 | 1.50 | 0.1512 | [Google](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite) · 2026-12-25 |
| Gemini 3.5 Flash-Lite | 0.30 | 2.50 | 0.2016 | [Google](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.5-flash-lite) · 2026-12-25 |
| GPT-6 Luna | 0.10 | 0.50 | 0.0576 | [OpenAI](https://developers.openai.com/api/docs/models/gpt-6-luna) · 2026-12-25 |

That works out to 432,000 input and 28,800 output tokens per hour. Multiply each by its rate per million and add the two results. Doubling the number of planner calls doubles this estimate when the payload per call stays fixed. Running calls concurrently changes their timing and can increase the bill if you issue extra speculative requests.

## Reproduce the table

From the [source tree](../README.md), run `python -I -B benchmarks/costs.py --check` to compare this page with the [dated rate file](../vendor/freefall/src/freefall/prices.json). After checking the official rates and recording the date, run `python -I -B benchmarks/costs.py --write` to regenerate the page. The calculation runs offline. Prices exclude taxes, audio, add-ons and subscriptions.
