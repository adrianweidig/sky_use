"""Compare the text stage of direct app requests with and without a local veto.

Use the companion Python with --decision for an explicitly selected local service.
Without that flag this only exercises the parser. No microphone, apps or desktop.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
from skydive_pipeline import __version__, desktop_commands as commands

# Pair commands and include controls that must not reach a model.
CASES = (
    ("Öffne BeispielApp .", "open_app"),
    ("Bitte starte BeispielApp", "open_app"),
    ("Kannst du bitte BeispielApp öffnen ?", "open_app"),
    ("Wechsle zu BeispielApp.", "switch_window"),
    ("Wechsel zum Fenster BeispielApp", "switch_window"),
    ("Bitte wechsle zu BeispielApp.", "switch_window"),
    ("Open BeispielApp.", "open_app"),
    ("Please launch BeispielApp.", "open_app"),
    ("Switch to the BeispielApp window.", "switch_window"),
    ("Focus BeispielApp", "switch_window"),
    ("Apri BeispielApp.", "open_app"),
    ("Passa a BeispielApp", "switch_window"),
    ("Könntest du BeispielApp starten?", "open_app"),
    ("Wechsele zum Fenster BeispielApp", "switch_window"),
    ("Please open the app BeispielApp", "open_app"),
    ("Please focus BeispielApp", "switch_window"),
    ("Avvia BeispielApp!", "open_app"),
    ("Passa alla finestra BeispielApp.", "switch_window"),
    ("Wie starte ich BeispielApp?", None),
    ("Öffne BeispielApp nicht.", None),
    ("Könntest du BeispielApp nicht öffnen?", None),
    ("Open BeispielApp and click Save", None),
    ("Never launch BeispielApp", None),
    ("Apri BeispielApp e clicca su Salva", None),
)


async def measure(text, expected, decider):
    start = perf_counter_ns()
    command = commands.parse(text)
    kind = command.kind if command else None
    if kind != expected or command and command.target != "BeispielApp":
        raise RuntimeError("Unexpected grammar result. No action was sent.")
    if command and decider:
        query = commands.app_intent(text, command)
        if not query or "BeispielApp" in query or query.count("[APP]") != 1:
            raise RuntimeError("Unexpected target disclosure. No query was sent.")
        if not await decider.confirms_app(query, kind):
            kind = None
    return {"result": kind, "ms": round((perf_counter_ns() - start) / 1e6, 6)}


async def run(check):
    decider = None
    if check:
        from skyuse_decision_bridge import SkyUseDecider
        decider = SkyUseDecider()
    rows = []
    for i, (text, expected) in enumerate(CASES):
        row = dict(text=text, expected=expected)
        paths = [("rules", None)]
        if decider:
            paths.append(("checked", decider))
        for name, service in (reversed(paths) if i % 2 else paths):
            row[name] = await measure(text, expected, service)
        rows.append(row)
    summary = {}
    for name in ("rules", "checked") if decider else ("rules",):
        valid = [r for r in rows if r["expected"]]
        summary[name] = dict(correct=sum(r[name]["result"] == r["expected"] for r in rows),
                             commands=len(valid), controls=len(rows) - len(valid),
                             command_median_ms=median(r[name]["ms"] for r in valid),
                             model_calls=len(valid) if name == "checked" else 0)
    return dict(skyuse=__version__, os=platform.system(), arch=platform.machine(),
                python=platform.python_version(), stage="text_to_app_intent_only", summary=summary, rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--decision", action="store_true", help="Also test the configured local decision model.")
    print(json.dumps(asyncio.run(run(parser.parse_args().decision)), ensure_ascii=False, indent=2))
