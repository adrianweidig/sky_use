import ctypes as C,sys,json,threading,queue,os,time
from ctypes import wintypes as W
import tkinter as tk
u=C.windll.user32
u.SetThreadDpiAwarenessContext(C.c_void_p(-4))
u.CreateWindowExW.restype=u.GetAncestor.restype=u.GetForegroundWindow.restype=W.HWND
root=tk.Tk()
mode=sys.argv[1]
root.title("Skydive Lab "+mode)
root.geometry("570x220+"+str(150 if mode=="A" else 790)+"+320")
root.resizable(False,False)
root.configure(background="#132940")
tk.Label(root,text="SKYDIVE   /   "+mode,fg="#ffffff",bg="#132940",font=("Segoe UI",-19,"bold")).place(x=32,y=21)
root.update()
hwnd=u.GetAncestor(root.winfo_id(),2)
edit=u.CreateWindowExW(0x200,"EDIT","",0x50010080|(0x20 if mode=="P" else 0),32,82,500,40,root.winfo_id(),120,0,0)
assert edit
q=queue.Queue()
def read():
    for line in sys.stdin:q.put(line.strip())
    q.put("stop")
threading.Thread(target=read,daemon=True).start()
print(f"{hwnd}.{os.getpid()}",flush=True)
label=tk.Label(root,text="Test",fg="#72cffa",bg="#132940",font=("Segoe UI",-15))
label.place(x=32,y=160)
t=time.monotonic()
def update():
    if u.GetForegroundWindow()==hwnd:u.SetFocus(edit)
    label.configure(text="Test    ·    "+str(round((time.monotonic()-t)*10)))
    while not q.empty():
        x=q.get()
        if x=="stop":root.destroy();return
        if x=="read":
            b=C.create_unicode_buffer(256)
            u.GetWindowTextW(edit,b,256)
            print(json.dumps(b.value),flush=True)
    if time.monotonic()-t>90:root.destroy()
    else:root.after(35,update)
update()
root.mainloop()
