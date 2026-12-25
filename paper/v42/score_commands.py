"""Score the archived command replay offline using only the Python standard library."""

import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent


def tokens(text):
    return re.findall(r"\w+", text.casefold())


def command_fields(prompt, term, plain, heard, task):
    """An empty reference term marks a stop trial, regardless of the predicted intent."""
    return dict(same_words=tokens(prompt) == tokens(task) if term else None,
                spelling_before=term in plain if term else None,
                spelling_after=term in heard if term else None)


def word_edits(reference, hypothesis):
    """Minimum insertions, deletions and substitutions within one utterance."""
    previous = list(range(len(hypothesis) + 1))
    for i, expected in enumerate(reference, 1):
        current = [i]
        for j, actual in enumerate(hypothesis, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (expected != actual)))
        previous = current
    return previous[-1]


def summarize(prompts, baseline):
    commands = tasks = exact = words = edits = stops = stopped = 0
    for run in baseline:
        for (prompt, term), row in zip(prompts, run["rows"], strict=True):
            if not term:
                stops += 1
                stopped += row["intent"] == "stop"
                continue
            reference = tokens(prompt)
            hypothesis = tokens(row["interpreted"])
            commands += 1
            tasks += row["intent"] == "task"
            exact += reference == hypothesis
            words += len(reference)
            edits += word_edits(reference, hypothesis)
    return (f"{tasks}/{commands} commands classified as tasks\n"
            f"{exact}/{commands} exact command matches ({exact / commands:.2%})\n"
            f"{edits} edits across {words} reference words ({edits / words:.2%} word error rate)\n"
            f"{stopped}/{stops} stop requests classified as stops")


if __name__ == "__main__":
    prompts = json.loads((HERE / "commands.json").read_bytes())
    results = json.loads((HERE / "command-results.json").read_bytes())
    print(summarize(prompts, results["baseline"]))
