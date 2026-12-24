"""Opt-in test of the actual Windows pointer layer in an owned neutral window."""
from contextlib import nullcontext
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import subprocess
import sys
import time

SCRIPTS=Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0,str(SCRIPTS))


def test_live(observer=None):
    preview=sys.argv[1:]==["--apply","--preview"]
    if (sys.argv[1:]!=["--apply"] and not preview) or sys.platform!="win32":
        raise SystemExit("Windows only. Use --apply to open the neutral surface and send two real clicks.")
    import engine,sky
    from skyuse import Desktop
    import indicator as hud
    from indicator import api,U,P,I,fore,physical
    point_window=api(U,"WindowFromPoint",P,W.POINT)
    root=api(U,"GetAncestor",P,P,W.UINT)
    get_rect=api(U,"GetWindowRect",I,P,P)
    visible=api(U,"IsWindowVisible",I,P)
    assert engine.native("desktop")["desktop"]=="interactive"
    reserve=sky.Session()
    reserve.reserve()
    child=None
    try:
        child=subprocess.Popen([sys._base_executable,"-I","-B",str(SCRIPTS/"demo.py"),"--quick"],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
        window=child.stdout.readline().strip()
        assert window.endswith("."+str(child.pid))
        hwnd=int(window.split(".")[0])
        with Desktop() as app:
            found=app.invoke("skydive_windows",query="Testfeld",titles=False)["windows"]
            assert sum(r["window"]==window for r in found)==1
            reserve.close()
            opened=app.invoke("skydive_start",window=window,goal="Grünen Punkt verfolgen und den gelben Kreis treffen.",
                              activate=True,idle_seconds=30)
            s=opened["session"]
            overlay=engine.indicator
            layer=overlay.cursor_hwnd
            assert layer and not visible(layer)
            def execute(step,apply=True):
                result=app.invoke("skydive_run",session=s,plan=[step],apply=apply)
                assert not result.get("error"),result.get("error")
                return result["steps"][0]
            if preview:
                from base64 import b64decode
                from io import BytesIO
                from PIL import Image
                _,_,w,h=opened["stream"]["bounds"]
                region=[10,h-231,w-20,210]
                time.sleep(.2)
                item=app.invoke("skydive_observe",session=s,region=region,preview=True)
                with Image.open(BytesIO(b64decode(item["_preview_jpeg"]))) as im:
                    pts=[(x,y) for y in range(im.height) for x in range(im.width)
                         if (lambda r,g,b:r>235 and 185<g<225 and b<100)(*im.getpixel((x,y)))]
                assert len(pts)>400
                center=[round(sum(dim)/len(pts)) for dim in zip(*pts)]
                step=dict(action="click",target="Gelber Kreis",via="preview",
                          point=center,anchor=item["preview"]["anchor"])
                assert not execute(step,False)["applied"]
                chosen=execute(step)
                assert chosen["applied"] and chosen["source"]=="preview"
                time.sleep(.22)
                child.stdin.write("score\n")
                child.stdin.flush()
                hits=json.loads(child.stdout.readline())
                assert (hits["click"],hits["star"],hits["other"])==(0,1,0)
                print("Verified screenshot-relative target, dry run and one live receipt. No model or text lookup.")
                return
            def check(kind,seen=True):
                requested=time.monotonic()
                until=time.monotonic()+.55
                while time.monotonic()<until:
                    app.check()
                    if overlay.cursor_visible==seen and bool(visible(layer))==seen:
                        if not seen:break
                        p=W.POINT()
                        rect=W.RECT()
                        assert physical(C.byref(p)) and get_rect(layer,C.byref(rect))
                        if (rect.left+rect.right,rect.top+rect.bottom)==(2*p.x,2*p.y):break
                    time.sleep(.007)
                assert overlay.cursor_visible==seen and bool(visible(layer))==seen
                assert fore()==hwnd
                if not seen:
                    assert not overlay.pointer.last
                    return
                p=W.POINT()
                rect=W.RECT()
                assert physical(C.byref(p)) and get_rect(layer,C.byref(rect))
                assert (rect.left+rect.right,rect.top+rect.bottom)==(2*p.x,2*p.y)
                assert overlay.pointer.last.kind==kind and overlay.pointer.last.point==(p.x,p.y)
                assert root(point_window(p),2)==hwnd
                print(kind,"position confirmed after",round(1000*(time.monotonic()-requested),1),"ms")
            yellow=dict(via="color",target="gelb",colors={"gelb":"#ffcc47"})
            execute(dict(action="move",**yellow),False)
            check("",False)
            with observer(hwnd,overlay) if observer else nullcontext():
                time.sleep(.38)
                hit=execute(dict(action="click",via="color",target="grün",colors={"grün":"#00dc91"},follow_ms=1850))
                check("click")
                time.sleep(.48)
                execute(dict(action="move",**yellow))
                check("move")
                time.sleep(.41)
                execute(dict(action="click",**yellow))
                check("click")
                time.sleep(.94)
                check("",False)
                child.stdin.write("score\n")
                child.stdin.flush()
                hits=json.loads(child.stdout.readline())
                assert (hits["click"],hits["star"],hits["other"])==(1,1,0) and hits["moves"]>0
                print("Verified",hits["moves"],"moves observed,",hit["samples"],
                      "samples, two hits, no misses, exact physical hotspot, focus, click-through and expiry.")
            assert app.invoke("skydive_stop",session=s)["stopped"]
            assert not overlay.cursor_hwnd and not visible(layer)
    finally:
        reserve.close()
        if child:
            try:child.stdin.close()
            except OSError:pass
            child.wait(5)


if __name__=="__main__":test_live()
