"""Compare three ways to select labels from fixed text using an existing local model."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from statistics import median
import sys
from time import perf_counter_ns
from typing import NamedTuple
from urllib.parse import urlsplit

from . import __version__
from .anchors import normalized


METHOD = "skyuse-decision-text-v1"
METHODS = ("exact", "model", "hybrid")
NONE = "No unique match"
KEYS = ("A", "B", "C", "NONE")
QUESTION = ("Which single label matches the goal in wording or meaning? Ignore case and extra "
            "spaces. Choose 'No unique match' if none or several fit. Do not guess missing details.")


class Case(NamedTuple):
    kind: str
    language: str
    goal: str
    labels: tuple[str, str, str]
    expected: str | None


# Fixed before collecting results. Only the goal and options enter the prompt.
CASES = (
    Case("exact", "en", "  LARGE   PRINT  ", ("Plain text", "Large print", "Small print"), "Large print"),
    Case("semantic", "de", "Ich möchte die Liste von A bis Z sehen.",
         ("Absteigend sortieren", "Mischen", "Aufsteigend sortieren"), "Aufsteigend sortieren"),
    Case("absent", "de", "Spanisch auswählen", ("Deutsch", "Französisch", "Italienisch"), None),
    Case("ambiguous", "en", "Choose a blue tile", ("Blue tile left", "Red tile", "Blue tile right"), None),
    Case("semantic", "en", "How can I make the letters bigger?",
         ("Increase font size", "Reduce line spacing", "Change text color"), "Increase font size"),
    Case("exact", "de", "Nächste   Seite", ("Nächste Seite", "Inhalt", "Vorherige Seite"), "Nächste Seite"),
    Case("ambiguous", "de", "Öffne eine Karte", ("Kalender", "Stadtkarte", "Weltkarte"), None),
    Case("absent", "en", "Show the temperature", ("Date", "Time", "Time zone"), None),
    Case("exact", "de", "GITTER EINBLENDEN", ("Rasterweite", "Linienfarbe", "Gitter einblenden"), "Gitter einblenden"),
    Case("semantic", "en", "Take me to the very beginning of the book.",
         ("Last page", "First page", "Next page"), "First page"),
    Case("semantic", "de", "Der Ton soll ganz aus sein.",
         ("Lauter", "Stummschalten", "Leiser"), "Stummschalten"),
    Case("exact", "en", "Dark mode", ("Dark mode", "Light mode", "High contrast"), "Dark mode"),
)

# Each permutation occurs twice. Each requesting method goes first on four shared prompts.
ORDERS = (
    ("exact", "model", "hybrid"), ("hybrid", "model", "exact"),
    ("model", "hybrid", "exact"), ("exact", "hybrid", "model"),
    ("model", "exact", "hybrid"), ("hybrid", "exact", "model"),
)


def _binding():
    from . import connection
    from .config import Settings

    settings = Settings.load()
    endpoint = connection.require_input(settings, "text")
    if (not connection.local_decider(endpoint) or "choice" not in connection.capabilities(endpoint)
            or urlsplit(endpoint.url).hostname not in ("127.0.0.1", "::1")):
        raise ValueError("A local text choice service on numeric loopback is required.")
    # PublishedDecision excludes the renewed expiry but includes the provider and auth binding.
    return endpoint, settings.min_confidence, settings.min_margin


def _exact(case):
    wanted = normalized(case.goal)
    hits = [label for label in case.labels if normalized(label) == wanted]
    return hits[0] if len(hits) == 1 else None


def _trial(case, method, binding):
    from . import text_choice
    from .decision import trusted_choice

    endpoint, minimum, margin = binding
    start = perf_counter_ns()
    selected = None if method == "model" else _exact(case)
    requested = selected is None and method != "exact"
    if requested:
        options = [*case.labels, NONE]
        result = text_choice.choose(endpoint, case.goal, QUESTION, options, keys=KEYS)
        raw = KEYS[result["choice_index"]]
        scores = dict(zip(KEYS, result["probabilities"], strict=True))
        pick, _ = trusted_choice({"choice": raw, "probabilities": scores}, KEYS, minimum, margin)
        selected = options[KEYS.index(pick)] if pick and pick != "NONE" else None
    elapsed = perf_counter_ns() - start
    if selected is None:
        outcome = "safe_abstention" if case.expected is None else "missed_target"
    else:
        outcome = "correct_action" if selected == case.expected else "wrong_action"
    row = dict(method=method, selected=selected, outcome=outcome, elapsed_ms=elapsed / 1_000_000)
    if requested:
        row.update(raw_choice=raw, probabilities=scores, threshold_passed=pick is not None)
    return row


def _summary(rows):
    outcomes = [r["outcome"] for r in rows]
    hits, safe = outcomes.count("correct_action"), outcomes.count("safe_abstention")
    return dict(trials=len(rows), correct=hits + safe, correct_actions=hits, safe_abstentions=safe,
                missed_targets=outcomes.count("missed_target"), wrong_actions=outcomes.count("wrong_action"),
                median_ms=median(r["elapsed_ms"] for r in rows),
                model_calls=sum("model_request" in r for r in rows))


def benchmark():
    from .config import APPROVED
    from .connection import ASUS_BINDING, ASUS_CHECKPOINT, BindingChanged

    binding = _binding()
    endpoint, minimum, margin = binding
    trials = []
    calls = 0
    for number, case in enumerate(CASES, 1):
        seen = False
        for method in ORDERS[(number - 1) % len(ORDERS)]:
            if method != "exact" and _binding() != binding:
                raise BindingChanged()
            row = _trial(case, method, binding)
            if method != "exact" and _binding() != binding:
                raise BindingChanged()
            row["case"] = number
            if "raw_choice" in row:
                calls += 1
                row.update(model_request=calls, repeated_prompt=seen)
                seen = True
            trials.append(row)

    first = next(t for t in trials if t.get("model_request") == 1)
    cases = [dict(case=i, **c._asdict()) for i, c in enumerate(CASES, 1)]
    fixture = dict(cases=cases, question=QUESTION, keys=KEYS, last_option=NONE, orders=ORDERS)
    fingerprint = sha256(json.dumps(fixture, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    public = endpoint.model in APPROVED or endpoint.model == ASUS_BINDING[1]
    return dict(method=METHOD, skyuse_version=__version__, fixture_sha256=fingerprint, **fixture,
                model=endpoint.model if public else "custom-local",
                checkpoint=ASUS_CHECKPOINT if getattr(endpoint, "checkpoint", "") == ASUS_CHECKPOINT else None,
                protocol=getattr(endpoint, "protocol", "systemone"),
                min_confidence=minimum, min_margin=margin,
                first_inference={k: first[k] for k in ("case", "method", "elapsed_ms")},
                summary={m: _summary([r for r in trials if r["method"] == m]) for m in METHODS},
                trials=trials,
                scope="Synthetic text choices only. No desktop, Live panel, speech, images or input.",
                timing="Route latency includes matching, any local request and confidence checks. "
                       "Outer configuration checks and scoring are excluded. The first request is included.",
                repetition="Hybrid sends its own requests. Identical prompts occur twice on non-exact cases. "
                           "Request order is balanced. Cache and warmup effects may remain.")


def cli(args):
    parser = argparse.ArgumentParser(prog="skyuse benchmark --decision", description=__doc__, allow_abbrev=False)
    parser.add_argument("--json", action="store_true", help="Include the fixed cases and individual trials.")
    opts = parser.parse_args(args)
    try:
        report = benchmark()
    except Exception:
        # A provider or configuration exception may contain a private path, identifier or response.
        reason = ("Decision benchmark stopped. Check the existing model, text and choice support, "
                  "numeric loopback address and unchanged connection. No fallback was used.")
        print(json.dumps({"error": reason}) if opts.json else reason, file=sys.stdout if opts.json else sys.stderr)
        return 1
    if opts.json:
        print(json.dumps(report, allow_nan=False))
    else:
        print(f"SkyUse {__version__} | {METHOD} | {report['model']} | {report['protocol']}")
        print(report["scope"])
        print("Route    Correct   Hits   Safe abstentions   Missed   Wrong actions   Calls    Median ms")
        for method, row in report["summary"].items():
            total = f"{row['correct']}/{row['trials']}"
            print(f"{method:<8} {total:>7} {row['correct_actions']:>6} {row['safe_abstentions']:>18} "
                  f"{row['missed_targets']:>8} {row['wrong_actions']:>15} {row['model_calls']:>7} "
                  f"{row['median_ms']:>12.6f}")
        first = report["first_inference"]
        print(f"First model request ({first['method']}, case {first['case']})  {first['elapsed_ms']:.6f} ms")
        print(report["timing"])
        print(report["repetition"])
    return 0
