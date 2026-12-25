"""Studio's one-shot local arithmetic card probe. No screen or session imports."""
import asyncio
import json
from pathlib import Path
import sys


def main():
    if len(sys.argv) != 1 or sys.platform != "win32":
        return 2
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from skydive_pipeline.protected_planner import probe
    result = asyncio.run(probe())
    print(json.dumps(result, separators=(",", ":")))
    return 0 if result["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
