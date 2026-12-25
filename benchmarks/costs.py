"""Recompute the illustrative hourly planner costs from the companion price file."""
from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "vendor/freefall/src/freefall/prices.json"
PAGE = ROOT / "docs/costs.md"
MODELS = {
    "gemini-3.1-flash-lite": ("Google", "Gemini 3.1 Flash-Lite"),
    "gemini-3.5-flash-lite": ("Google", "Gemini 3.5 Flash-Lite"),
    "gpt-6-luna": ("OpenAI", "GPT-6 Luna"),
}
CALLS, INPUT, OUTPUT = 360, 1200, 80


def estimate(calls: int, inputs: int, outputs: int, price: dict) -> Decimal:
    """USD, standard uncached traffic. Count only billed tokens."""
    if any(type(x) is not int or x < 0 for x in (calls, inputs, outputs)):
        raise ValueError("Counts must be nonnegative integers")
    incoming, outgoing = (Decimal(str(price[k])) for k in ("in", "out"))
    if any(not x.is_finite() or x < 0 for x in (incoming, outgoing)):
        raise ValueError("Prices must be finite and nonnegative")
    return calls * (inputs * incoming + outputs * outgoing) / 1_000_000


def render() -> str:
    data = json.loads(PRICES.read_text(encoding="utf-8"), parse_float=Decimal)["models"]
    rows = [
        "# What does one hour of SkyUse cost?",
        "",
        "**A local setup has no per-token API charge.** You still pay for your computer, "
        "electricity and any hosted GPU time. A local endpoint that forwards data to a "
        "paid provider will incur that provider's charges.",
        "",
        "## One worked example",
        "",
        f"Assume six changed views per minute for an hour. Each change triggers one planner "
        f"request, for {CALLS} requests. Each request includes one 1024 × 640 crop. Assume "
        f"{INPUT:,} billed input tokens in total per request, including that image and the "
        f"prompt, and {OUTPUT} billed output tokens. Ten additional decisions per minute "
        "use a local model. Speech and remote tool calls are off.",
        "",
        "The table holds token counts constant to compare list prices. Actual image tokenization, "
        "conversation history, retries, reasoning tokens and discounts vary. Check the usage "
        "counters from your provider before setting a budget. A continuous local capture "
        "does not imply a billed request for each frame.",
        "",
        "| Planner | Input USD per million | Output USD per million | USD for one hour | Source and date checked |",
        "| --- | ---: | ---: | ---: | --- |",
        "| Self-hosted model on owned hardware | 0 | 0 | 0.0000 | [Local setup](models.md) · 2026-12-25 |",
    ]
    for key, (provider, title) in MODELS.items():
        p = data[key]
        day = date.fromisoformat(p["date"])
        usd = estimate(CALLS, INPUT, OUTPUT, p)
        rows.append(f"| {title} | {p['in']:.2f} | {p['out']:.2f} | {usd:.4f} | "
                    f"[{provider}]({p['source']}) · {day} |")
    rows += [
        "",
        f"That works out to {INPUT * CALLS:,} input and {OUTPUT * CALLS:,} output tokens per hour. "
        "Multiply each by its rate per million and add the two results. Doubling the number "
        "of planner calls doubles this estimate when the payload per call stays fixed. "
        "Running calls concurrently changes their timing and can increase the bill if "
        "you issue extra speculative requests.",
        "",
        "## Reproduce the table",
        "",
        "From the [source tree](../README.md), run "
        "`python -I -B benchmarks/costs.py --check` to compare this page with the "
        "[dated rate file](../vendor/freefall/src/freefall/prices.json). "
        "After checking the official rates and recording the date, run "
        "`python -I -B benchmarks/costs.py --write` to regenerate the page. "
        "The calculation runs offline. Prices exclude taxes, audio, add-ons and subscriptions.",
        "",
    ]
    return "\n".join(rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = cli.parse_args()
    page = render()
    if args.write:
        PAGE.write_text(page, encoding="utf-8", newline="\n")
    elif not PAGE.is_file() or PAGE.read_text(encoding="utf-8") != page:
        raise SystemExit("Regenerate docs/costs.md with --write")
    print("Hourly example and rates agree for all three hosted models.")
