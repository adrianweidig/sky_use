"""Exercise the native stream on Skydive's own animated test window."""
import json
from pathlib import Path
import subprocess
import sys
import time

root=Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(root))
import engine
import sky

child=subprocess.Popen([sys._base_executable,"-I","-B",str(root/"demo.py"),"--quick"],
                       stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
session=sky.Session()
try:
    window=child.stdout.readline().strip()
    assert window.endswith("."+str(child.pid)),window
    session.open(window,False,continuous=True,idle=30,goal="Bildänderungen im Testfenster erkennen")
    ready=engine.observe(5000)
    assert ready["event"] is not None,ready
    changed=engine.observe(4000,.02)
    assert changed["event"] is not None,changed
    time.sleep(1.5)
    report=engine.live.report()
    assert report["backend"]=="native-motion" and report["processed"]>10,report
    assert report["state"]=="live",report
    print(json.dumps({k:report[k] for k in ("backend","processed","frames_per_second",
          "compute_ms","warmup_ms","change")},ensure_ascii=False),flush=True)
finally:
    session.close()
    child.stdin.close()
    child.wait(timeout=5)
