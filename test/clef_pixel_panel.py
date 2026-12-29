"""A single painted Windows surface. No child windows, target labels or UIA provider."""
import os
import sys
import time
import json
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from clef_panel import C,W,U,G,Monitor,WNDPROC


class Paint(C.Structure):
    _fields_ = [("hdc",W.HDC),("erase",W.BOOL),("paint",W.RECT),
                ("restore",W.BOOL),("update",W.BOOL),("reserved",C.c_byte*32)]


U.BeginPaint.argtypes = [W.HWND,C.POINTER(Paint)]
U.BeginPaint.restype = W.HDC
U.EndPaint.argtypes = [W.HWND,C.POINTER(Paint)]
U.ShowWindow.argtypes = [W.HWND,C.c_int]
G.CreateCompatibleDC.argtypes = [W.HDC]
G.CreateCompatibleDC.restype = W.HDC
G.CreateCompatibleBitmap.argtypes = [W.HDC,C.c_int,C.c_int]
G.CreateCompatibleBitmap.restype = W.HBITMAP
G.DeleteDC.argtypes = [W.HDC]
G.BitBlt.argtypes = [W.HDC,C.c_int,C.c_int,C.c_int,C.c_int,W.HDC,C.c_int,C.c_int,W.DWORD]


def run(folder,interactive):
    folder.mkdir(exist_ok=False)
    pid = os.getpid()
    pt,monitor = W.POINT(),Monitor(C.sizeof(Monitor))
    if not U.GetPhysicalCursorPos(C.byref(pt)) or not U.GetMonitorInfoW(
            U.MonitorFromPoint(pt,2),C.byref(monitor)):
        raise C.WinError()
    wa = monitor.work
    x = min(max(pt.x-300,wa.left),wa.right-600)
    y = min(max(pt.y-128,wa.top),wa.bottom-256)
    title = f"SkyUse Pixel Lab {pid}"
    win = U.CreateWindowExW(0,"STATIC",title,0x80000100,x,y,600,256,None,None,None,None)
    if not win:
        raise C.WinError(C.get_last_error())
    state = dict(window=f"{win}.{pid}",name=title,events=[],wrong=0,double=0)
    # An external observer can check the count. The selector receives no
    # sequence, button metadata or ground truth.
    order = (1,0,2,1,2,0,1,2,1,0)
    brushes = [G.CreateSolidBrush(v) for v in (0x372F28,0xC8BAB1,0xFF6122,0x86DF50)]
    tick = 0

    def save():
        f = folder/"state.part"
        f.write_text(json.dumps(state),encoding="utf-8")
        f.replace(folder/"state.json")

    def paint(dc):
        count = len(state["events"])
        target = order[count] if count<len(order) and not state["wrong"] else None
        def fill(x,y,w,h,idx):
            box = W.RECT(x,y,x+w,y+h)
            U.FillRect(dc,C.byref(box),brushes[idx])
        fill(0,0,600,256,0)
        G.SetBkMode(dc,1)
        G.SetTextColor.argtypes = [W.HDC,W.DWORD]
        G.SetTextColor(dc,0xFFFFFF)
        label = "SkyUse     Clef Flash     Pixeltest"
        G.TextOutW(dc,20,16,label,len(label))
        for i,cx in enumerate((132,300,468)):
            old = G.SelectObject(dc,brushes[2 if i==target else 1])
            G.Ellipse(dc,cx-35,70,cx+35,140)
            G.SelectObject(dc,old)
        fill(48,180,504,40,1 if count%2==0 else 3)
        fill((tick*5)%568,248,32,8,2)

    @WNDPROC
    def handler(hwnd,msg,wp,lp):
        if msg == 0xF:
            ps = Paint()
            dc = U.BeginPaint(hwnd,C.byref(ps))
            tmp = G.CreateCompatibleDC(dc)
            buf = G.CreateCompatibleBitmap(dc,600,256)
            old = G.SelectObject(tmp,buf)
            try:
                paint(tmp)
                G.BitBlt(dc,0,0,600,256,tmp,0,0,0xCC0020)
            finally:
                G.SelectObject(tmp,old)
                G.DeleteObject(buf)
                G.DeleteDC(tmp)
                U.EndPaint(hwnd,C.byref(ps))
            return 0
        if msg == 0x14:
            return 1
        if msg == 0x203:
            state["double"] += 1
            save()
            return 0
        if msg == 0x202:
            n = len(state["events"])
            x,y = lp&65535,(lp>>16)&65535
            hit = next((i for i,cx in enumerate((132,300,468))
                        if (cx-x)**2+(105-y)**2 < 35**2),None)
            match = n<len(order) and hit==order[n]
            state["wrong"] += int(not match)
            state["events"].append(dict(hit=hit,matched=match))
            U.InvalidateRect(win,None,False)
            U.UpdateWindow(win)
            save()
            return 0
        return U.CallWindowProcW(original,hwnd,msg,wp,lp)

    try:
        original = U.SetWindowLongPtrW(win,-4,handler)
        if not original:
            raise C.WinError()
        if interactive:
            U.ShowWindow(win,5)
        else:
            U.SetWindowPos(win,1,x,y,600,256,0x50)
        save()
        end = time.monotonic()+120
        msg = W.MSG()
        while U.IsWindow(win) and time.monotonic()<end and not (folder/"stop").exists():
            while U.PeekMessageW(C.byref(msg),None,0,0,1):
                U.TranslateMessage(C.byref(msg))
                U.DispatchMessageW(C.byref(msg))
            now = int(time.monotonic()*40)
            if now != tick:
                tick = now
                strip = W.RECT(0,248,600,256)
                U.InvalidateRect(win,C.byref(strip),False)
            U.MsgWaitForMultipleObjectsEx(0,None,10,0x04FF,0x0004)
    finally:
        U.DestroyWindow(win)
        for brush in brushes:
            G.DeleteObject(brush)


if __name__=="__main__":
    run(Path(sys.argv[1]), sys.argv[2:]==["--interactive"])
