"""Non-activating cursor feedback on X11 and AppKit. No injection or screen capture.

One local helper keeps the AppKit event loop on its main thread. The guard
writes only completed synthetic events, with a non-blocking pipe and expiry.
Closing the pipe, including a parent process exit, removes the surface.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from time import monotonic

if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"skydive_pipeline"))
    from pointer import Pointer, HOLD, FADE
else:
    from .pointer import Pointer, HOLD, FADE


class Surface:
    def __init__(self,io):
        self.mark=Pointer()
        self.io=io
        self.visible=self.ready=False
        self.child=subprocess.Popen([sys.executable,"-I","-B",str(Path(__file__).resolve()),"--surface"],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
        os.set_blocking(self.child.stdin.fileno(),False)
        self.thread=threading.Thread(target=self.listen,daemon=True,name="SkyUse cursor status")
        self.thread.start()

    def listen(self):
        try:
            with self.child.stdout as stream:
                for line in stream:
                    if line.startswith(b"window "):
                        number=int(line[7:])
                        if number<=0:return
                        self.io.cursor_owner=(self.child.pid,number)
                        self.ready=True
                    elif line in (b"on\n",b"off\n"):
                        self.visible=line==b"on\n"
        except (ValueError,OSError):pass
        finally:
            self.ready=self.visible=False
            if getattr(self.io,"cursor_owner",(0,0))[0]==self.child.pid:
                self.io.cursor_owner=(0,0)

    def send(self,payload):
        try:
            data=json.dumps(payload).encode("ascii")+b"\n"
            if os.write(self.child.stdin.fileno(),data)!=len(data):self.child.stdin.close()
        except (OSError,ValueError):
            self.child.stdin.close()

    def show(self,kind,point):
        self.mark.show(kind,point)
        if self.mark.last:self.send([kind,point,self.mark.last.time])

    def check(self,position,window):
        last=self.mark.last
        if last and (position!=last.point or monotonic()-last.time>=HOLD+FADE or self.io.foreground()!=window.xid):
            self.clear()

    def clear(self):
        if self.mark.last:
            self.mark.clear()
            self.send(None)

    def close(self):
        self.child.stdin.close()
        try:self.child.wait(.6)
        except subprocess.TimeoutExpired:
            self.child.terminate()
            self.child.wait(1)
        self.thread.join(.2)


class XLayer:
    def __init__(self):
        from Xlib import X, Xatom, display
        from Xlib.ext import shape
        self.d=display.Display()
        self.X,self.shape=X,shape
        screen=self.d.screen()
        if not self.d.has_extension("SHAPE"):raise RuntimeError("SHAPE missing")
        v=self.d.shape_query_version()
        if (v.major_version,v.minor_version)<(1,1):raise RuntimeError("SHAPE input missing")
        fmt=self.d.display.info
        if (screen.root_depth!=24 or fmt.image_byte_order!=X.LSBFirst or
                not any(f.depth==24 and f.bits_per_pixel==32 for f in fmt.pixmap_formats)):
            raise RuntimeError("Unsupported root visual")
        self.win=screen.root.create_window(0,0,1,1,0,screen.root_depth,X.InputOutput,
                                         X.CopyFromParent,override_redirect=True)
        self.win.shape_rectangles(shape.SO.Set,shape.SK.Input,X.Unsorted,0,0,[])
        if self.win.shape_get_rectangles(shape.SK.Input).rectangles:
            raise RuntimeError("Nonempty input region")
        self.number=self.win.id
        self.gc=self.win.create_gc()
        self.payload=4*int(fmt.max_request_length)-64
        resources=screen.root.get_property(Xatom.RESOURCE_MANAGER,Xatom.STRING,0,65536)
        import re
        dpi=bytes(resources.value) if resources is not None and resources.format==8 else b""
        m=re.search(rb"(?m)^[ \t]*Xft\.dpi[ \t]*:[ \t]*([0-9]{1,4}(?:\.[0-9]+)?)[ \t]*\r?$",dpi)
        self.dpi=min(480,max(96,round(float(m[1])))) if m else 96

    def draw(self,x,y,image):
        import re
        w,h=image.size
        alpha=image.getchannel("A").tobytes()
        rects=[(m.start(),row,m.end()-m.start(),1) for row in range(h)
               for m in re.finditer(rb"[\x60-\xff]+",alpha[row*w:row*w+w])]
        s=self.shape
        self.win.configure(x=x,y=y,width=w,height=h,stack_mode=self.X.Above)
        self.win.shape_rectangles(s.SO.Set,s.SK.Bounding,self.X.Unsorted,0,0,rects)
        self.win.map()
        # A 500% mark exceeds the X11 core request limit. Preserve every
        # physical pixel, even on a server with a small maximum request.
        stride=4*w
        rows=self.payload//stride
        if not rows:raise RuntimeError("X11 image row exceeds request size")
        raw=image.convert("RGB").tobytes("raw","BGRX")
        for top in range(0,h,rows):
            bottom=min(h,top+rows)
            self.win.put_image(self.gc,0,top,w,bottom-top,self.X.ZPixmap,24,0,raw[stride*top:stride*bottom])
        self.d.sync()

    def hide(self):
        self.win.unmap()
        self.d.sync()

    def pump(self):
        while self.d.pending_events():self.d.next_event()

    def close(self):
        self.win.destroy()
        self.d.close()


class MacLayer:
    dpi=192

    def __init__(self):
        import AppKit as ns
        self.ns=ns
        self.app=ns.NSApplication.sharedApplication()
        self.app.setActivationPolicy_(ns.NSApplicationActivationPolicyAccessory)
        rect=ns.NSMakeRect(0,0,68,68)
        self.win=ns.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            rect,ns.NSWindowStyleMaskBorderless|ns.NSWindowStyleMaskNonactivatingPanel,
            ns.NSBackingStoreBuffered,False)
        w=self.win
        w.setHidesOnDeactivate_(False)
        w.setOpaque_(False)
        w.setHasShadow_(False)
        w.setBackgroundColor_(ns.NSColor.clearColor())
        w.setIgnoresMouseEvents_(True)
        if not w.ignoresMouseEvents():raise RuntimeError("Panel is interactive")
        w.setLevel_(ns.NSFloatingWindowLevel)
        w.setCollectionBehavior_(ns.NSWindowCollectionBehaviorCanJoinAllSpaces |
                                 ns.NSWindowCollectionBehaviorFullScreenAuxiliary)
        self.view=ns.NSImageView.alloc().initWithFrame_(rect)
        w.setContentView_(self.view)
        self.number=int(w.windowNumber())
        if self.number<=0:raise RuntimeError("Panel unavailable")

    def draw(self,x,y,image):
        import io
        from Foundation import NSData
        ns=self.ns
        data=io.BytesIO()
        image.save(data,format="PNG",compress_level=1)
        raw=data.getvalue()
        icon=ns.NSImage.alloc().initWithData_(NSData.dataWithBytes_length_(raw,len(raw)))
        w,h=image.width//2,image.height//2
        icon.setSize_(ns.NSMakeSize(w,h))
        self.view.setImage_(icon)
        # Input is in Quartz points, render() at 2x in backing pixels.
        left,top=x+w//2,y+h//2
        base=ns.NSScreen.screens()[0].frame().size.height
        self.win.setFrameOrigin_(ns.NSMakePoint(left,base-top-h))
        self.win.orderFrontRegardless()
        self.win.displayIfNeeded()

    def pump(self):
        from Foundation import NSRunLoop,NSDate
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(.001))

    def hide(self):self.win.orderOut_(None)
    def close(self):self.hide()


def main():
    from contextlib import nullcontext
    if sys.platform=="darwin":
        from objc import autorelease_pool as pool
        layer=MacLayer()
    elif sys.platform=="linux":
        pool=nullcontext
        layer=XLayer()
    else:raise SystemExit(2)
    pointer=Pointer()
    pointer.prepare(layer.dpi)
    print("window",layer.number,flush=True)
    import select
    last=None
    pending=b""
    try:
        while True:
            if select.select([0],[],[],.012 if pointer.last else .08)[0]:
                buf=os.read(0,8192)
                if not buf:break
                lines=(pending+buf).split(b"\n")
                pending=lines.pop()
                for line in lines:
                    item=json.loads(line)
                    if item is None:pointer.clear()
                    else:pointer.show(*item)
            with pool():
                layer.pump()
                mark=pointer.last
                frame=pointer.frame(mark.point,True,layer.dpi) if mark else None
                if frame is not None:
                    if not last or last[:2]!=frame[:2] or last[2] is not frame[2]:
                        layer.draw(*frame)
                    if not last:print("on",flush=True)
                elif last:
                    layer.hide()
                    print("off",flush=True)
                last=frame
    finally:
        layer.close()


if __name__=="__main__" and sys.argv[1:]==["--surface"]:main()
