"""Non-activating Windows panel for test/plugins.py --readers.

A separate process draws an incrementing neutral label. No input, clipboard,
screen capture, online access or user window inspection is needed here.
"""
import ctypes as C
from ctypes import wintypes as W
import os
import secrets
import sys
import threading
import time

U=C.WinDLL("user32",use_last_error=True)
U.CreateWindowExW.argtypes=[W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,W.HWND,W.HMENU,W.HINSTANCE,C.c_void_p]
U.CreateWindowExW.restype=W.HWND
U.SetWindowPos.argtypes=[W.HWND,W.HWND,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT]
U.SetWindowTextW.argtypes=[W.HWND,W.LPCWSTR]
U.DestroyWindow.argtypes=[W.HWND]
U.PeekMessageW.argtypes=[C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT]
U.DispatchMessageW.argtypes=[C.POINTER(W.MSG)]
U.GetForegroundWindow.restype=W.HWND
U.SetThreadDpiAwarenessContext(C.c_void_p(-4))
delayed=sys.argv[1:]==["--evidence","--delayed"]
evidence=delayed or sys.argv[1:]==["--evidence"]
tag="SkyUse-Panel-"+secrets.token_hex(8 if evidence else 4)
width,height=(680,238) if evidence else (480,172)
# NOACTIVATE + TOOLWINDOW, initially hidden. SWP_SHOWWINDOW|NOACTIVATE
# without activating or raising the panel above topmost windows.
hwnd=U.CreateWindowExW(0x08000080,"STATIC",tag,0x80C00000|0x0001|0x0200,
                        32,174,width,height,None,None,None,None)
if not hwnd or not U.SetWindowPos(hwnd,0,32,174,width,height,0x0050):
    raise C.WinError(C.get_last_error())
if evidence:
    # Unwired controls. A cropped search should see zero or one matching
    # button. An unrestricted inspection must preserve both matches.
    for x,label in ((32,"Proof location"),(268,"Spare"),(478,"Proof location")):
        if not U.CreateWindowExW(0,"BUTTON",label,0x50000000,x,52,146,52,hwnd,None,None,None):
            raise C.WinError(C.get_last_error())
done=threading.Event()
def close_on_eof():
    sys.stdin.buffer.read(1)
    done.set()

threading.Thread(target=close_on_eof,daemon=True).start()
start=time.monotonic()
try:
    msg=W.MSG()
    index=0
    U.UpdateWindow(W.HWND(hwnd))
    while time.monotonic()-start<70 and not done.is_set():
        # Wake for synchronous cross-process UI Automation messages as well
        # as queued paints. A fixed sleep per message can exhaust the scan budget.
        if delayed:
            # Exercise a slow UIA provider without delaying any other process.
            done.wait(.027)
        else:
            U.MsgWaitForMultipleObjectsEx(0,None,18,0x04FF,0x0004)  # QS_ALLINPUT, MWMO_INPUTAVAILABLE
        while U.PeekMessageW(C.byref(msg),None,0,0,1):
            U.TranslateMessage(C.byref(msg))
            U.DispatchMessageW(C.byref(msg))
        if U.GetForegroundWindow()==hwnd:raise RuntimeError("The test panel unexpectedly gained focus.")
        pos=1 if evidence else int((time.monotonic()-start)*5)+1
        if pos!=index:
            U.SetWindowTextW(hwnd,f"{tag}    ·    {pos:04d}")
            U.InvalidateRect(W.HWND(hwnd),None,True)
            U.UpdateWindow(W.HWND(hwnd))
            if not index:
                print(f"{hwnd}.{os.getpid()}",tag,flush=True)
            index=pos
finally:
    U.DestroyWindow(hwnd)
