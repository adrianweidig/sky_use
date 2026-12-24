"""Isolated entry point used by both plugin adapters."""
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from skydive_pipeline.__main__ import main

if __name__=="__main__":
    main()
