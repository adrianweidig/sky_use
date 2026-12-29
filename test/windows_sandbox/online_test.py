"""Run in the disposable Windows Sandbox after the native runtime download."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import zipfile


def run_installation():
    if os.environ.get("USERNAME") != "WDAGUtilityAccount" or os.environ.get("PIP_NO_CACHE_DIR") != "1":
        raise RuntimeError("Start this online test via the Windows Sandbox configuration.")
    stage = Path.cwd() / "stage"
    with zipfile.ZipFile("setup.pyz") as archive:
        module = {"__name__":"test"}
        exec(archive.read("__main__.py"),module)
        print("Verified installer",module["unpack"](archive,stage),sys.version.split()[0])
    sys.path[:0]=[str(stage),str(stage/"scripts")]
    import tkinter as tk
    import setup_studio
    import bootstrap
    root=tk.Tk()
    errors=[]
    root.report_callback_exception=lambda t,e,trace:errors.append(str(e))
    app=setup_studio.Setup(root,bootstrap)
    root.update()
    assert app.state=="choose" and not app.managed and not bootstrap.PYTHON.exists()
    assert not app.detected, "Expected a new sandbox without preconfigured agent CLIs"
    for key,widget in (("plugin",app.plugin_button),("studio",app.studio_button),("speech",app.speech_button)):
        if not app.choices[key].get():
            widget.invoke()
    app.action.invoke()
    assert app.state=="review" and app.reviewed.model=="parakeet:v3"
    print("Approved components: plugin (MCP), Studio, Voice")
    print("Package plan",app.reviewed.packages,app.reviewed.model,app.reviewed.redist)
    start=time.monotonic()
    app.action.invoke()
    previous=None
    while app.state=="busy" and not errors:
        if time.monotonic()-start > 1800:
            raise TimeoutError(f"Installation timed out in {app.stage}")
        root.update()
        step=(app.stage, None if app.percent is None else 10*(app.percent//10))
        if step!=previous:
            print(round(time.monotonic()-start),"seconds",*step)
            previous=step
        time.sleep(.1)
    root.destroy()
    assert app.state=="done" and not errors,(app.state,app.error,errors)
    home=bootstrap.ROOT
    assert not (home.parent/"pip/Cache").exists()
    print("Installation completed in",round(time.monotonic()-start,1),"seconds. No pip cache.")
    flags=["-I","-B","-X","utf8"]
    def run(exe,*args):
        return subprocess.check_output([exe,*flags,*args],cwd=home,timeout=140,encoding="utf-8").strip()
    def tool(*args):
        return json.loads(run(bootstrap.PYTHON,home/"scripts/skyuse_companion.py",*args))
    state=tool("companion","status")
    assert state["enabled"] and state["local_stt"] and not state["capture_started"]
    for extra in ([],["--voice"]):
        link=tool("shortcut","status",*extra)
        assert link["installed"]
        print("Start menu",link["name"])
    cfg=json.loads((home/"companion/current.json").read_bytes())
    voice=home/"companion"/cfg["venv"]/"Scripts/python.exe"
    for exe in (bootstrap.PYTHON,voice):
        print(run(exe,"-m","pip","check"))
    server=json.loads((home/"mcp.json").read_bytes())["mcpServers"]["skyuse"]
    assert Path(server["command"]).resolve()==bootstrap.PYTHON.resolve()
    messages=[
        dict(id=1,method="initialize",params=dict(protocolVersion="2025-03-26",capabilities={},
                                                 clientInfo=dict(name="sandbox",version="1"))),
        dict(method="notifications/initialized"),
        dict(id=2,method="tools/list",params={}),
        dict(id=3,method="tools/call",params=dict(name="skyuse_status",arguments={}))]
    raw=subprocess.check_output([server["command"],*server["args"]],cwd=home,timeout=60,encoding="utf-8",
        input="".join(json.dumps(dict(jsonrpc="2.0",**msg))+"\n" for msg in messages))
    replies={d["id"]:d["result"] for d in map(json.loads,raw.splitlines()) if "id" in d}
    status=json.loads(replies[3]["content"][0]["text"])
    assert status["name"]=="SkyUse" and status["version"]==state["skyuse_version"]
    tools={item["name"] for item in replies[2]["tools"]}
    assert {"skyuse_status","skyuse_start"} <= tools and status.get("state")=="native_ready",status.get("state")
    print("Plugin",status["version"],len(tools),"MCP tools",status["state"])
    print(run(bootstrap.PYTHON,"-c",CHECK_UI))
    print(run(voice,"-c",CHECK_VOICE))


CHECK_UI="""
import sys,tkinter as tk
sys.path.insert(0,"scripts")
import skyuse_studio
for listen in [False,True]:
    root=tk.Tk()
    s=skyuse_studio.Studio(root,open_listen=listen,auto_status=False)
    root.update()
    assert root.winfo_viewable() and s.page==("listen" if listen else "task")
    if listen:
        assert not s.live.mic.get()
    print("Visible page",s.page)
    root.destroy()
"""
CHECK_VOICE="""
import hashlib
from freefall.audio import local_speech as a
key='parakeet:v3'
files=a.MODELS[key].files
for name,(_,size,sha) in files.items():
    path=a.model_dir(key)/name
    assert path.stat().st_size==size
    with path.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==sha
model=a.Model(key)
print("Voice model loaded",len(files),"verified files",sum(f[1] for f in files.values()),"bytes")
"""

if __name__=="__main__":
    try:
        run_installation()
    except Exception:
        # The guest launches without a console. Its result file receives stdout.
        import traceback
        traceback.print_exc(file=sys.stdout)
        sys.exit(1)
