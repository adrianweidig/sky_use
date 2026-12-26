"""Private CLI handoff for Studio's local full-screen Freefall runs."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from skydive_pipeline.studio_freefall import run
    try:
        raise SystemExit(run(sys.argv[1:]))
    except Exception:
        # A transport exception may include a URL, user prompt or model data.
        print("SkyUse · Freefall stopped. Check the local planner and capture settings.", file=sys.stderr)
        raise SystemExit(2)
