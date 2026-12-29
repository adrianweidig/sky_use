"""Opt-in updates for the managed Windows installer, only at launch or a task boundary."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

HOME=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HOME/"scripts"))
from skydive_pipeline import __version__
from skyuse_update import UpdateError, check_update, REPOSITORY, RELEASES

WORKFLOW=REPOSITORY+"/.github/workflows/compatibility.yml"
MAXIMUM=128*1024*1024
INTERVAL=900
CREATE_NO_WINDOW=getattr(subprocess,"CREATE_NO_WINDOW",0)
POLICY="update-policy.json"
RESULT="update-result.json"


def managed(home=HOME):
    return (sys.platform=="win32" and home==Path(os.environ.get("LOCALAPPDATA",""))/"SkyUse"
            and not home.is_symlink() and not getattr(home,"is_junction",lambda:False)()
            and (home/"managed-install.json").is_file() and not (home/"install.json").exists())


def load(home,name):
    f=home/name
    try:
        if f.is_symlink() or f.stat().st_size>2048:return {}
        value=json.loads(f.read_bytes())
        return value if type(value) is dict else {}
    except (OSError,ValueError,RecursionError):
        return {}


def save(home,name,values):
    path=home/name
    with tempfile.NamedTemporaryFile(dir=home,delete=False) as out:
        tmp=Path(out.name)
        out.write(json.dumps(values,separators=(",",":")).encode("ascii"))
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def enabled(home=HOME):
    return load(home,POLICY)=={"schema":1,"auto":True}


def due(previous,now):
    stamp=previous.get("checked_at")
    if type(stamp) is not int or stamp>now or previous.get("current")!=__version__:
        return True
    minimum=30 if previous.get("status")=="deferred" else INTERVAL
    return now-stamp>=minimum


def choose(info):
    version=info.get("version","")
    name=f"SkyUse-{version}.zip"
    entries=[row for row in info.get("assets",[]) if row.get("name")==name]
    if (not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",version) or info.get("tag")!="v"+version
            or info.get("status")!="available" or info.get("update_available") is not True
            or len(entries)!=1):
        raise UpdateError("asset","No single stable managed package is available.")
    item=entries[0]
    if (not re.fullmatch(r"sha256:[0-9a-f]{64}",item.get("digest") or "")
            or item.get("url")!=f"{RELEASES}/download/v{version}/{name}"
            or type(item.get("size")) is not int or not 1<=item["size"]<=MAXIMUM):
        raise UpdateError("asset","The release package has no matching URL, size or digest.")
    return item


def trusted_tool(name):
    # Use only explicit, absolute executable search directories. Never
    # discover a program in the extracted ZIP or the current working folder.
    for folder in os.get_exec_path():
        directory=Path(folder.strip('"'))
        if not directory.is_absolute() or directory==Path.cwd():continue
        tool=directory/(name+".exe")
        if tool.is_file() and not tool.is_symlink():
            return str(tool)
    raise UpdateError("tool",f"Install {name} and make it available in PATH.")


def run(argv,folder,code,seconds):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(("GH_REPO","GH_HOST","GIT_CONFIG_","GITHUB_API_URL","GITHUB_SERVER_URL"))}
    env.update(GH_HOST="github.com",GH_PROMPT_DISABLED="1",GH_NO_UPDATE_NOTIFIER="1",
               GH_NO_EXTENSION_UPDATE_NOTIFIER="1",GIT_TERMINAL_PROMPT="0",PIP_NO_INPUT="1")
    try:
        proc=subprocess.run(argv,cwd=folder,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,timeout=seconds,creationflags=CREATE_NO_WINDOW)
    except (OSError,subprocess.TimeoutExpired):
        raise UpdateError(code,"Could not finish the managed update step.") from None
    if proc.returncode:
        raise UpdateError(code,"The managed update step did not complete successfully.")


def unpack(archive,folder,version):
    """Called only after source, workflow and digest verification."""
    seen=set()
    total=0
    if len(archive.infolist())>9000:raise ValueError("Too many files.")
    for member in archive.infolist():
        parts=member.filename.rstrip("/").split("/")
        if parts==["sky_use"] and member.is_dir():continue
        if (len(parts)<2 or parts[0]!="sky_use" or "\\" in member.filename
                or any(not item or item in (".","..") or item.endswith(("."," ")) or ":" in item
                       or (hasattr(os.path,"isreserved") and os.path.isreserved(item)) for item in parts)
                or stat.S_ISLNK(member.external_attr >> 16)):
            raise ValueError("Unexpected release path.")
        key="/".join(parts).casefold()
        if key in seen:raise ValueError("Duplicate release path.")
        seen.add(key)
        total+=member.file_size
        if total>MAXIMUM*3 or member.file_size>MAXIMUM:raise ValueError("Unexpected release size.")
        dest=folder.joinpath(*parts)
        if not dest.resolve().is_relative_to(folder.resolve()):raise ValueError("Unexpected release path.")
        if member.is_dir():
            dest.mkdir(parents=True,exist_ok=True)
            continue
        dest.parent.mkdir(parents=True,exist_ok=True)
        with archive.open(member) as inp,dest.open("xb") as out:
            shutil.copyfileobj(inp,out,length=262144)
    root=folder/"sky_use"
    if (not (root/"Install.ps1").is_file() or
            json.loads((root/"package.json").read_bytes()).get("version")!=version or
            json.loads((root/"catalog/plugins/skyuse/.codex-plugin/plugin.json").read_bytes()).get("version")!=version or
            not re.search(r'(?m)^__version__\s*=\s*"'+re.escape(version)+r'"\s*$',(root/"scripts/skydive_pipeline/__init__.py").read_text("utf8"))):
        raise ValueError("The package version does not match the stable release.")
    return root


def fetch_verified(info,folder):
    item=choose(info)
    gh=trusted_tool("gh")
    name=item["name"]
    run([gh,"release","download",info["tag"],"--repo",REPOSITORY,"--pattern",name,"--dir",str(folder)],
        folder,"download",180)
    asset=folder/name
    if asset.is_symlink() or asset.stat().st_size!=item["size"]:
        raise UpdateError("size","Release package size mismatch.")
    with asset.open("rb") as stream:
        digest=hashlib.file_digest(stream,"sha256").hexdigest()
    if "sha256:"+digest!=item["digest"]:
        raise UpdateError("digest","Release package digest mismatch.")
    with zipfile.ZipFile(asset) as archive:
        sha=archive.comment.decode("ascii")
        if not re.fullmatch("[0-9a-f]{40}",sha):
            raise UpdateError("source","The archive has no source revision.")
        run([gh,"attestation","verify",str(asset),"--repo",REPOSITORY,"--signer-workflow",WORKFLOW,
             "--source-ref","refs/heads/main","--source-digest",sha,"--deny-self-hosted-runners"],
            folder,"provenance",90)
        return unpack(archive,folder,info["version"])


@contextmanager
def lock(home):
    import msvcrt
    with (home/".update.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def desktop_busy():
    from skydive_pipeline import session_access as access
    return any(access.event_exists(name) for name in (access.CONTROL_EVENT,access.OBSERVERS_EVENT,access.VOICE_EVENT))


@contextmanager
def idle_desktop(home):
    # Advertise installation only at the commit point, never during a download.
    # A racing desktop opener checks this marker both before and after reserve.
    from skydive_pipeline import ownership, session_access
    import ctypes as c
    from ctypes import wintypes as w
    k=c.WinDLL("kernel32",use_last_error=True)
    k.CreateEventW.argtypes=[c.c_void_p,w.BOOL,w.BOOL,w.LPCWSTR]
    k.CreateEventW.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    event=k.CreateEventW(None,True,False,session_access.UPDATE_EVENT)
    if not event:
        raise UpdateError("guard","The update lock is unavailable.")
    lease=None
    try:
        try:
            lease=ownership.reserve(home)
        except session_access.ControlBusy:
            yield False
            return
        yield not desktop_busy()
    finally:
        if lease is not None:lease.__exit__(None,None,None)
        k.CloseHandle(event)


def apply(info,home,*,automatic):
    if not info["update_available"]:return info["status"]
    if desktop_busy():return "deferred"
    with tempfile.TemporaryDirectory(prefix="skyuse-update-") as directory:
        folder=Path(directory)
        release=fetch_verified(info,folder)
        with idle_desktop(home) as idle:
            if not idle:return "deferred"
            if automatic and not enabled(home):return "disabled"
            # An old MCP host may have remained open after a separate update.
            # Only a worker for the version still on disk may run the installer.
            actual=(home/"scripts/skydive_pipeline/__init__.py").read_text("utf8")
            if not re.search(r'(?m)^__version__\s*=\s*"'+re.escape(info["current"])+r'"\s*$',actual):
                return "restart"
            opts=["-Shortcut"] if (home/".studio-shortcut.json").is_file() else []
            run([trusted_tool("pwsh"),"-NoProfile","-NonInteractive","-File",str(release/"Install.ps1"),"-Managed",*opts],
                folder,"install",900)
            expected=release/"scripts/skydive_pipeline/__init__.py"
            if (home/"scripts/skydive_pipeline/__init__.py").read_bytes()!=expected.read_bytes():
                raise UpdateError("install","Could not confirm the installed SkyUse version.")
            return "installed"


def perform(home=HOME,*,automatic=False):
    if not managed(home):
        raise UpdateError("unmanaged","Use the SkyUse release installer for this installation.")
    with lock(home) as acquired:
        if not acquired:return {"ok":True,"status":"busy"}
        if automatic and (not enabled(home) or not due(load(home,RESULT),time.time())):
            return {"ok":True,"status":"skipped"}
        receipt={"checked_at":int(time.time()),"current":__version__}
        try:
            info=check_update()
            receipt["version"]=info["version"]
            receipt["status"]=apply(info,home,automatic=automatic)
            receipt["ok"]=True
        except UpdateError as exc:
            receipt.update(ok=False,status="error",error=exc.code)
        except (OSError,ValueError,RuntimeError,zipfile.BadZipFile,KeyError,TypeError):
            receipt.update(ok=False,status="error",error="installation")
        save(home,RESULT,receipt)
        return receipt


def state(home=HOME):
    return {"ok":True,"version":__version__,"managed":managed(home),
            "auto":managed(home) and enabled(home),"last":load(home,RESULT) if managed(home) else {}}


_kicked=0.


def on_use():
    """No daemon, timer, scheduled job, account lookup or update during discovery."""
    global _kicked
    if sys.platform!="win32" or time.monotonic()<_kicked:
        return
    _kicked=time.monotonic()+30
    try:
        if not managed() or not enabled() or not due(load(HOME,RESULT),time.time()):return
        python=HOME/"pipeline-venv/Scripts/python.exe"
        subprocess.Popen([str(python),"-I","-B",str(Path(__file__).resolve()),"--on-use"],
                         stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                         close_fds=True,creationflags=CREATE_NO_WINDOW,cwd=HOME)
    except OSError:
        pass  # Auto-check availability is never a reason to retry an input.


def cli(args):
    p=argparse.ArgumentParser(prog="skyuse update",description="Check, apply or configure verified stable updates.",
                              allow_abbrev=False)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--check",action="store_true",help="Check GitHub without installing.")
    group.add_argument("--status",action="store_true",help="Read local settings and the last result.")
    group.add_argument("--auto",choices=("on","off"),help="Managed Windows installation only. Check on use.")
    group.add_argument("--apply",action="store_true",help="Apply a newer, attested stable release when idle.")
    p.add_argument("--json",action="store_true")
    options=p.parse_args(args)
    if options.check:
        from skyuse_update import cli as check_cli
        return check_cli(args)
    try:
        if options.auto:
            if not managed():
                raise UpdateError("unmanaged","Use the release installer to update this installation.")
            if options.auto=="on":
                trusted_tool("gh")
                trusted_tool("pwsh")
            save(HOME,POLICY,{"schema":1,"auto":options.auto=="on"})
        result=perform() if options.apply else state()
    except UpdateError as exc:
        result={"ok":False,"status":"error","error":exc.code,"message":str(exc)}
    except OSError:
        result={"ok":False,"status":"error","error":"settings"}
    if options.json:
        print(json.dumps(result,ensure_ascii=True))
    elif not result.get("ok"):
        print("SkyUse update failed: "+str(result.get("message",result.get("error"))),file=sys.stderr)
    elif "status" in result:
        print("SkyUse "+result.get("version",__version__)+"    "+result["status"])
    else:
        print("SkyUse "+__version__+"    automatic updates "+("on" if result["auto"] else "off"))
        if result.get("last"):
            print("Last check    "+str(result["last"].get("status","unknown")))
    return 0 if result.get("ok") else 1


if __name__=="__main__":
    if sys.argv[1:]==["--on-use"]:
        result=perform(automatic=True)
        raise SystemExit(0 if result.get("ok") else 1)
    raise SystemExit(cli(sys.argv[1:]))
