"""Source checkout launcher. Setup binds the installed interpreter directly."""
from pathlib import Path
import os,subprocess,sys
if os.name=="nt":
    base=Path(os.environ["LOCALAPPDATA"])
elif sys.platform=="darwin":
    base=Path.home()/"Library"/"Application Support"
else:
    base=Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local"/"share").expanduser()
if not base.is_absolute():raise SystemExit("Absoluter Datenpfad erforderlich.")
root=base/"SkyUse"
runtime="Scripts/python.exe" if os.name=="nt" else "bin/python"
raise SystemExit(subprocess.call([root/"pipeline-venv"/runtime,
                                  "-I","-B","-X","utf8",root/"scripts"/"skytools.py"]))
