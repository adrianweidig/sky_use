"""Opt-in live browser test. Uses only an isolated Chrome app and its visible receipts."""
import argparse
import ctypes
from ctypes import wintypes as W
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
PAGE="""<!doctype html>
<html lang="de"><meta charset="utf-8"><title>MARK loading</title>
<style>
 body { font: 20px system-ui; margin: 4rem; color:#e7f2fe; background:#142236 }
 button, input { font:inherit; border: 2px solid #87c4f6; padding: 1rem; border-radius: 6px }
 button { background:#234663; color:white; cursor:pointer }
 input { width:13em; margin-left:1em }
 output { display:block; margin-top:1.75em; color:#8eeac1 }
</style>
<h1>SkyUse · Eingabetest</h1>
<p>Isoliertes lokales Testfenster</p>
<button id="panel" aria-label="Steuertest">Steuertest</button>
<input id="edit" aria-label="Testfeld" autocomplete="off" spellcheck="false">
<output id="result">Bereit</output>
<script>
 const panel=document.querySelector('#panel'), edit=document.querySelector('#edit');
 function show(id,label){
   document.title='MARK '+id;
   document.querySelector('#result').textContent=label;
 }
 panel.addEventListener('click',()=>show('control','Steuerfläche aktiv'));
 panel.addEventListener('keydown',e=>{if(e.key==='p')show('accepted','Steuertaste empfangen')});
 edit.addEventListener('focus',()=>show('editing','Textfeld aktiv'));
 edit.addEventListener('input',()=>show(edit.value==='Rosa 42'?'exact':'partial','Text wird geprüft'));
 requestAnimationFrame(()=>requestAnimationFrame(()=>show('ready','Bereit')));
</script></html>"""


def exercise(chrome, folder):
    from skyuse import Desktop
    prefix="SkyUse-"+secrets.token_hex(6)
    page=folder/"neutral.html"
    page.write_text(PAGE.replace("MARK",prefix),encoding="utf-8")
    user=ctypes.WinDLL("user32")
    user.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
    user.GetWindowThreadProcessId.argtypes=[W.HWND,ctypes.POINTER(W.DWORD)]
    child=subprocess.Popen([str(chrome),"--user-data-dir="+str(folder/"profile"),
        # Fresh Chrome profiles can report hidden even while focused on an unattended display.
        # Only the temporary fixture process should keep drawing in that case.
        "--disable-backgrounding-occluded-windows","--no-first-run","--no-default-browser-check","--disable-sync","--disable-background-networking",
        "--window-size=980,570","--app="+page.as_uri()])
    window=None
    try:
        with Desktop() as app:
            def fixture():
                entries=app.invoke("skydive_windows",query=prefix,titles=True)["windows"]
                return [item for item in entries if item["window"].endswith("."+str(child.pid))
                        and item["app"].lower()=="chrome.exe" and prefix in item["title"]]
            def receipt(name, timeout=2):
                until=time.monotonic()+timeout
                while time.monotonic()<until and child.poll() is None:
                    items=fixture()
                    if (len(items)==1 and (window is None or items[0]["window"]==window)
                        and prefix+" "+name in items[0]["title"]):
                        return items[0]["window"]
                    time.sleep(.06)
                raise AssertionError("Missing test receipt: "+name)
            until=time.monotonic()+12
            while time.monotonic()<until and child.poll() is None:
                rows=fixture()
                if len(rows)==1:
                    window=rows[0]["window"]
                    break
                time.sleep(.08)
            if window is None:
                raise RuntimeError("The Chrome fixture did not open.")
            receipt("ready",15)
            started=app.invoke("skydive_start",window=window,activate=True,
                goal="Im isolierten Testfenster Steuertasten und Texteingabe prüfen.")
            token=started["session"]
            def run(**step):
                return app.invoke("skydive_run",session=token,plan=[step],apply=True)
            def click(label):
                start=time.monotonic()
                while True:
                    found=app.invoke("skydive_inspect",session=token,match=label)
                    targets=[t for t in found["targets"] if t["label"]==label]
                    if targets or time.monotonic()-start>3:
                        break
                    time.sleep(.16)
                if len(targets)!=1:
                    raise AssertionError(f"Expected one test target for {label}, got {len(targets)}")
                result=run(action="click",target=label,anchor=targets[0]["anchor"])
                if result.get("error"):
                    raise AssertionError(result["error"])
            time.sleep(.2)
            click("Steuertest")
            receipt("control")
            if run(action="key",key="p").get("error"):
                raise AssertionError("Single control key failed.")
            receipt("accepted")
            click("Testfeld")
            receipt("editing")
            for step in (dict(action="key",key="p"),dict(action="hold",keys=["q"],duration_ms=80)):
                result=run(**step)
                if result.get("code")!="text_field_focused" or result.get("steps"):
                    raise AssertionError("Wrong result: "+str(result.get("code","accepted")))
                time.sleep(.12)
                receipt("editing")
            if run(action="type",text="Rosa 42").get("error"):
                raise AssertionError("Explicit neutral text failed.")
            receipt("exact")
            print("PASS: two verified anchors, control P, edit blocked P and hold, exact text.")
    finally:
        if window and child.poll() is None:
            hwnd=int(window.split(".")[0])
            owner=W.DWORD()
            user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
            if owner.value==child.pid:
                user.PostMessageW(hwnd,0x10,0,0)  # WM_CLOSE, exact fixture only
        child.wait(timeout=10)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply",action="store_true",required=True)
    p.add_argument("--chrome",type=Path,required=True,help="Absolute path of the Chrome executable")
    a=p.parse_args()
    if sys.platform!="win32" or not a.chrome.is_absolute() or a.chrome.name.lower()!="chrome.exe":
        p.error("Expected an installed Chrome on Windows.")
    with tempfile.TemporaryDirectory(prefix="skyuse-chrome-") as root:
        exercise(a.chrome,Path(root))
