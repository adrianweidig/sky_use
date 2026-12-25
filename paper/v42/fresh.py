"""Opt-in clean download check. Uses a new directory for each speech model."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REGISTRY = json.loads((HERE / "registry.json").read_bytes())["models"]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def anonymous(request):
    url = request.url
    host = url.host.lower()
    allowed = any(host == end or host.endswith("." + end) for end in ("huggingface.co", "hf.co"))
    require(url.scheme == "https" and url.port in (None, 443) and allowed and not url.userinfo,
            "The speech file points outside the approved HTTPS sources.")
    for name in ("authorization", "proxy-authorization", "cookie"):
        request.headers.pop(name, None)


def check(name):
    import httpx

    sys.path.insert(0, str(HERE.parents[1] / "vendor/freefall/src"))
    from freefall.audio import local_speech as speech

    ref = REGISTRY[name]
    spec = speech.MODELS[name]
    expected = {r["file"]: (r["bytes"], r["sha256"]) for r in ref["files"]}
    require((spec.repo, spec.revision) == (ref["repo_id"], ref["revision"])
            and {path: (size, sha) for path, size, sha in spec.files.values()} == expected,
            "The model registry changed. Inspect the new revision first.")
    statuses = []
    hooks = {"request": [anonymous], "response": [lambda r: statuses.append(r.status_code)]}
    with tempfile.TemporaryDirectory(prefix="speech-check-") as work:
        root = Path(work).resolve()
        with patch.dict(os.environ, {"FREEFALL_MODELS_DIR": str(root)}):
            folder = speech.model_dir(name)
            require(folder.resolve().parent == root and not folder.exists(), "Expected an empty location.")
            require(all((folder / f).resolve().parent == folder for f in spec.files), "Bad file path.")
            with httpx.Client(follow_redirects=True, max_redirects=6, timeout=30,
                              trust_env=False, event_hooks=hooks) as client:
                start = perf_counter()
                speech.install(name, copies=(), http=client)
                require(speech.installed(name) and speech.problem(name) is None,
                        "The speech runtime did not accept the installation.")
                elapsed = round(perf_counter()-start, 1)
            require(statuses.count(200) == len(expected) and 404 not in statuses,
                    "Expected the current primary source to supply each file.")
            for f, (_, size, sha) in spec.files.items():
                with (folder/f).open("rb") as stream:
                    require(os.fstat(stream.fileno()).st_size == size and
                            hashlib.file_digest(stream, "sha256").hexdigest() == sha,
                            "The installed files failed independent verification.")
    return {"model": name, "method": "download", "verified": True, "count": len(expected),
            "bytes": sum(x[0] for x in expected.values()), "elapsed_s": elapsed,
            "http_200": statuses.count(200)}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--download", required=True, choices=tuple(REGISTRY))
    print(json.dumps(check(cli.parse_args().download)))
