"""Read-only UIA/WGC benchmark. Only a separate, nonactivating synthetic Win32 window."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import threading
import time

U=C.WinDLL("user32",use_last_error=True)
U.GetForegroundWindow.restype=W.HWND
U.SetThreadDpiAwarenessContext(C.c_void_p(-4))
U.CreateWindowExW.argtypes=[W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,
                          W.HWND,W.HMENU,W.HINSTANCE,C.c_void_p]
U.CreateWindowExW.restype=W.HWND
U.GetWindowThreadProcessId.argtypes=[W.HWND,C.POINTER(W.DWORD)]
U.SetWindowPos.argtypes=[W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT]
U.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
U.DestroyWindow.argtypes=[W.HWND]
AREA=[2960,0,880,200]
SELECT=[3740,70,95,80]


def fixture():
    # Entirely outside all monitor rectangles, bottom of Z-order, never a focus target.
    x=U.GetSystemMetrics(76)-4000
    y=U.GetSystemMetrics(77)
    def create(kind,text,bounds,parent=None):
        h=U.CreateWindowExW(0 if parent else 0x08000080,kind,text,
              0x50000000 if parent else 0x82000000,*bounds,parent,None,None,None)
        if not h:raise C.WinError(C.get_last_error())
        return h
    win=create("STATIC","SkyUse neutral test",[x,y,3840,2088])
    try:
        # Distinct but equally labelled targets and a large unrelated branch.
        create("BUTTON","Schließen",[3753,78,60,60],win)
        create("BUTTON","Close",[3771,0,69,48],win)
        branch=create("STATIC","More controls",[50,280,3050,1650],win)
        for i in range(360):
            create("BUTTON","Schließen" if i%20==0 else f"Option {i}",
                   [10+i%18*165,15+i//18*80,140,55],branch)
        if not U.SetWindowPos(win,1,x,y,3840,2088,0x0050):raise C.WinError(C.get_last_error())
        U.RedrawWindow(win,None,None,0x0185)
        C.WinDLL("dwmapi").DwmFlush()
        if U.GetForegroundWindow()==win:raise RuntimeError("Unexpected focus.")
        print(int(win),flush=True)
        def done():
            sys.stdin.buffer.read(1)
            U.PostMessageW(win,0x8001,0,0)
        threading.Thread(target=done,daemon=True).start()
        msg=W.MSG()
        while U.GetMessageW(C.byref(msg),None,0,0)>0:
            if msg.message==0x8001:break
            U.TranslateMessage(C.byref(msg))
            U.DispatchMessageW(C.byref(msg))
    finally:U.DestroyWindow(win)
    os._exit(0)


def main():
    installed="--installed" in sys.argv
    root=Path(os.environ["LOCALAPPDATA"])/"SkydiveLocal" if installed else Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root/"scripts"))
    import engine as e
    if e.native("desktop")["desktop"]!="interactive":raise RuntimeError("Interactive session required.")
    # A venv launcher on Windows spawns an additional process. Bind the
    # window strictly to the PID of the base interpreter we started.
    p=sp.Popen([sys._base_executable,"-I","-B",__file__,"--fixture"],stdin=sp.PIPE,stdout=sp.PIPE,
               creationflags=sp.CREATE_NO_WINDOW)
    try:
        win=int(p.stdout.readline())
        pid=W.DWORD()
        U.GetWindowThreadProcessId(win,C.byref(pid))
        assert pid.value==p.pid and U.GetForegroundWindow()!=win
        e.native("open",hwnd=win,pid=p.pid,activate=False)
        try:
            def timed(fn):
                start=time.perf_counter()
                result=fn()
                return result,round(1000*(time.perf_counter()-start),1)
            view,first=timed(lambda:e.request({"op":"inspect","region":AREA}))
            step=dict(action="click",via="uia",region=SELECT,target="Schließen")
            point,meta=e.locate(step)
            check=e.native("compare",x=point[0],y=point[1],radius=46)
            assert list(point)==[3783,108] and meta["source"]=="uia"
            row,second=timed(lambda:e.run([step],False))
            stats=e.native("controls",region=SELECT)
            assert U.GetForegroundWindow()!=win
            result=dict(source="installed" if installed else "checkout",size=view["stream"]["bounds"][2:],
                        active=view["stream"]["foreground"],targets=view["targets"],inspect_ms=first,
                        dry_run_ms=second,steps=row["steps"],error=row.get("error"),
                        visited=stats.get("visited"),queries=stats.get("queries"),point=point,check=check)
            print(json.dumps(result,ensure_ascii=True),flush=True)
            assert {i["label"] for i in view["targets"]}=={"Schließen","Close"}
            if check["contrast"]==0 and row.get("error")=="Ziel hat sich verändert oder ist nicht sichtbar.":
                # DWM can supply a blank surface for wholly offscreen windows.
                # That is grounds for a safe refusal, never an executed click.
                assert not row["steps"] and not view["stream"]["foreground"]
                print("UIA resolved. Offscreen video blank, final visual guard refused the dry run.")
                return
            assert not row.get("error") and not row["steps"][0]["applied"]
            assert row["steps"][0]["point"]==[3783,108] and not view["stream"]["foreground"]
        finally:e.native("close")
    finally:
        p.stdin.close()
        p.wait(timeout=10)


if __name__=="__main__":
    if "--fixture" in sys.argv:fixture()
    else:main()
