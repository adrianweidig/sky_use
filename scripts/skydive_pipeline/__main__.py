import argparse
import json
import sys

from .config import Settings
from .pipeline import Pipeline
from .safety import windows_confirmation
from .task import clean_text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config")
    parser.add_argument("--interactive-approval", action="store_true")
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw)>65536:
            raise ValueError("Anfrage zu groß.")
        req = json.loads(raw)
        if set(req)-{"window","goal","steps","apply"}:
            raise ValueError("Unbekannte Anfragedaten.")
        req["goal"]=clean_text(req.get("goal"),2000)
        if type(req.get("apply",False)) is not bool:
            raise ValueError("apply muss boolesch sein.")
        settings=Settings.load(args.config)
        result=Pipeline(settings, approve=windows_confirmation if args.interactive_approval else None).run(
            req["window"], req["goal"], req.get("steps"), req.get("apply",False))
    except Exception as exc:
        result={"status":"REPLAN","reason":str(exc)[:300],"steps":[]}
    print(json.dumps(result,ensure_ascii=True,allow_nan=False),flush=True)


if __name__ == "__main__":
    main()
