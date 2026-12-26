"""Replay synthetic post-wake questions, without a desktop, input or sound devices.

With the local Studio speech environment and a trusted matching checkout:
    python -I -B -X utf8 benchmarks/spoken_questions.py --replay
    python -I -B -X utf8 benchmarks/spoken_questions.py --replay --reader
    python -I -B -X utf8 benchmarks/spoken_questions.py --replay --reader --rephrased
To score the published results using only Python:
    python -I -B -X utf8 benchmarks/spoken_questions.py --published
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import sys
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src"), str(ROOT / "paper/v42")]
from skydive_pipeline import __version__, live_questions

# Spoken forms of the two examples per language in docs/live.md.
QUESTIONS = (
    ("de", "Wo ist Speichern?", "Speichern"), ("de", "Ist Gespeichert sichtbar?", "Gespeichert"),
    ("en", "Where is Save note?", "Save note"), ("en", "Is Saved visible?", "Saved"),
    ("es", "¿Dónde está Guardar?", "Guardar"), ("es", "¿Está visible Guardado?", "Guardado"),
    ("fr", "Où est Enregistrer ?", "Enregistrer"), ("fr", "Enregistré est-il visible ?", "Enregistré"),
    ("it", "Dov’è Salva?", "Salva"), ("it", "È visibile Salvato?", "Salvato"),
    ("pt", "Onde está Salvar?", "Salvar"), ("pt", "Salvo está visível?", "Salvo"),
)
REPHRASED = tuple(("fr", q, "Enregistrer") for q in (
    "Montre-moi Enregistrer.", "Où se trouve Enregistrer ?",
    "Où est le bouton pour enregistrer ?", "Où est la commande pour enregistrer ?",
))
SLOTS = ("M5", "F5")


def classify(text, expected):
    label = live_questions.lookup(text)
    if label is None or not live_questions.is_question(text):
        return "unrecognized"
    if not label:
        return "incomplete"
    return "exact" if label.casefold() == expected.casefold() else "different_label"


async def replay(reader, questions):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    import commands as baseline
    from freefall.audio import local_speech
    from freefall.audio.sources import resample
    from skydive_pipeline import live_voice, neural_catalog, neural_pack, neural_speech

    if not neural_pack.installed() or local_speech.problem(baseline.MODEL):
        raise SystemExit("Install the optional Supertonic 3 voices and Parakeet v3 first.")
    # The reused v4.2 harness sets a German hint. Parakeet ignores hints.
    # Abort if a later recognizer would force one language for all prompts.
    if local_speech.MODELS[baseline.MODEL].languages:
        raise RuntimeError("The question test requires automatic language detection.")
    transcribe = baseline.dictate.transcribe

    async def route(stt):
        return await transcribe(stt, reader_question=reader)

    # Load the selected local recognizer once, outside the measured interval.
    local_speech.preload(baseline.MODEL)
    results = []
    for slot in SLOTS:
        audio = []
        for lang, prompt, _ in questions:
            voice = live_voice.Voice(name="Supertonic 3 " + slot, language=lang)
            reply = neural_speech.render(prompt, voice, lang, threading.Event())
            if reply is None:
                raise RuntimeError("The installed pack could not render a test sentence.")
            audio.append(resample(reply.pcm, reply.rate, 16000))
        # Reuse the published 30 ms packet scheduler, speech endpoint, final
        # transcriber and armed command decoder. No custom spellings.
        prompts = [(text, label) for _, text, label in questions]
        with (patch.object(baseline, "PROMPTS", prompts), patch.object(baseline, "VOCAB", []),
              patch.object(baseline.dictate, "transcribe", route)):
            result = await baseline.run(neural_catalog.PRESETS[slot], audio, False)
        for (lang, text, label), pcm, row in zip(questions, audio, result["rows"], strict=True):
            results.append(dict(slot=slot, language=lang, prompt=text, expected=label,
                                pcm_sha256=hashlib.sha256(pcm).hexdigest(),
                                intent=row["intent"], text=row["interpreted"],
                                close_ms=row["close_ms"], stt_ms=row["stt_ms"], ready_ms=row["ready_ms"]))
    return dict(skyuse=__version__, mode="reader" if reader else "sequential",
                os=platform.system(), machine=platform.machine(),
                python=platform.python_version(), stt=baseline.MODEL, voice_revision=neural_catalog.REVISION,
                trials=results)


def score(report, questions):
    rows = report["trials"]
    plan = [(slot, *q) for slot in SLOTS for q in questions]
    if [(r["slot"], r["language"], r["prompt"], r["expected"]) for r in rows] != plan:
        raise ValueError("Incomplete, reordered or different question set.")
    for _, prompt, expected in questions:
        if classify(prompt, expected) != "exact":
            raise ValueError(f"Unrecognized reference question {prompt!r}.")
    correct = 0
    for slot in SLOTS:
        subset = [r for r in rows if r["slot"] == slot]
        misses = []
        for r in subset:
            verdict = classify(r["text"], r["expected"]) if r["intent"] == "task" else "no_task"
            if verdict != "exact":
                misses.append((r["language"], r["prompt"], r["text"], verdict))
        correct += len(subset) - len(misses)
        print(f"{slot}  {len(subset) - len(misses)}/{len(subset)} exact labels")
        for miss in misses:
            print("  ", *miss, sep=" | ")
    for key in ("close_ms", "stt_ms", "ready_ms"):
        title = "recognition remaining after close" if key == "stt_ms" else key
        print(f"{title}  median {median(row[key] for row in rows):.2f} ms")
    return correct


def published():
    archive = ROOT / "benchmarks/results"
    seq, reader, retry = [json.loads((archive / f"spoken-{key}-4.6.1.json").read_bytes())
                          for key in ("questions", "reader", "rephrased")]
    if (seq["mode"], reader["mode"], retry["mode"]) != ("sequential", "reader", "reader"):
        raise ValueError("Unexpected replay mode.")
    for key in ("skyuse", "os", "machine", "python", "voice_revision", "stt"):
        if not seq[key] == reader[key] == retry[key]:
            raise ValueError(f"Different {key} for these measurements.")
    pairs = list(zip(seq["trials"], reader["trials"], strict=True))
    if len({r["pcm_sha256"] for r in seq["trials"]}) != len(pairs):
        raise ValueError("Duplicate input in the comparison.")
    for a, b in pairs:
        if a["pcm_sha256"] != b["pcm_sha256"]:
            raise ValueError("Cannot compare different audio inputs.")
    print("Sequential recognition, scored with the current parser")
    standard_hits = score(seq, QUESTIONS)
    print("Overlapping recognition, scored with the current parser")
    reader_hits = score(reader, QUESTIONS)
    savings = [a["ready_ms"] - b["ready_ms"] for a, b in pairs]
    print(f"Earlier in {sum(s > 0 for s in savings)}/{len(pairs)}. Median saving {median(savings):.1f} ms")
    print("Exploratory rephrasing, separate from the comparison")
    followup_hits = score(retry, REPHRASED)
    if (standard_hits, reader_hits, followup_hits) != (22, 22, 5) or not all(s > 0 for s in savings):
        raise ValueError("Archived results changed. Review the parser or update the evidence.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--score", type=Path)
    mode.add_argument("--published", action="store_true", help="Score the published comparison offline.")
    cli.add_argument("--rephrased", action="store_true", help="Use the four separate French follow-ups.")
    cli.add_argument("--reader", action="store_true", help="Overlap recognition with silence in a reader.")
    opt = cli.parse_args()
    if opt.reader and not opt.replay:
        cli.error("--reader requires --replay")
    if opt.published and opt.rephrased:
        cli.error("--published includes the follow-ups")
    questions = REPHRASED if opt.rephrased else QUESTIONS
    if opt.replay:
        print(json.dumps(asyncio.run(replay(opt.reader, questions)), ensure_ascii=False, indent=2))
    elif opt.published:
        published()
    else:
        score(json.loads(opt.score.read_bytes()), questions)
