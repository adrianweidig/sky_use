"""Share Freefall's process-wide input lease with classic SkyUse sessions."""
from __future__ import annotations

import importlib.util
from pathlib import Path


def reserve(home=None):
    if home is None:
        home = Path(__file__).resolve().parents[2]
    # The lock module uses only stdlib. Discovery and the normal desktop path
    # never import an optional provider, the MCP SDK or the voice libraries.
    path = home / "vendor/freefall/src/freefall/safety/acting.py"
    if not path.is_file():
        if (home / "companion/current.json").exists():
            raise RuntimeError("Missing Freefall input guard. Repair the SkyUse installation.")
        return None
    if not path.resolve().is_relative_to(home.resolve()):
        raise RuntimeError("Unexpected Freefall input guard path.")
    spec = importlib.util.spec_from_file_location("_skyuse_actor", path)
    actor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(actor)
    guard = actor.acting()
    guard.__enter__()
    return guard


def release(owner):
    guard = getattr(owner, "_input_owner", None)
    if guard is not None:
        owner._input_owner = None
        guard.__exit__(None, None, None)
