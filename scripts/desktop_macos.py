"""macOS 14+ adapter. One SCWindow at one stream pixel per screen point."""
from __future__ import annotations

import platform
from threading import Event
from time import perf_counter as clock, sleep

import AppKit
import ApplicationServices as AX
import CoreMedia as CM
import dispatch
import objc
import Quartz as CG
import ScreenCaptureKit as SC
from Foundation import NSObject

from portable_stream import Window

CONTROL = {**dict(zip("asdfhgzxcv", (0,1,2,3,4,5,6,7,8,9))),
           **dict(zip("bqweryt", (11,12,13,14,15,16,17))),
           **dict(zip("1234659870", (18,19,20,21,22,23,25,26,28,29))),
           **dict(zip("ouip", (31,32,34,35))), "l":37,"j":38,"k":40,"n":45,"m":46,
           "space":49,"tab":48,"shift":56,"ctrl":55,"control":59,"esc":53,"left":123,"right":124,
           "down":125,"up":126,"home":115,"end":119,"pageup":116,"pagedown":121}
PERMISSION = ("macOS benötigt Bildschirmaufnahme für den startenden Client. "
              "Unter Datenschutz & Sicherheit freigeben und Client neu öffnen.")
INPUT = ("Für Eingaben benötigt der Client Bedienungshilfen und Eingabeüberwachung. "
         "Freigaben in Datenschutz & Sicherheit prüfen und Client neu öffnen.")


def attribute(item, key):
    if item is None:
        return None
    status, value = AX.AXUIElementCopyAttributeValue(item, key, None)
    return value if status == AX.kAXErrorSuccess else None


def box(item):
    result = []
    for key, typ in (("AXPosition", AX.kAXValueTypeCGPoint), ("AXSize", AX.kAXValueTypeCGSize)):
        encoded = attribute(item,key)
        if encoded is None:
            return None
        ok, value = AX.AXValueGetValue(encoded, typ, None)
        if not ok:
            return None
        result.extend(round(float(v)) for v in value)
    return tuple(result)


def safe_bounds(a,b):
    return a is not None and len(a) == 4 and max(abs(i-j) for i,j in zip(a,b)) <= 2


def application(target):
    app = AX.AXUIElementCreateApplication(target.pid)
    AX.AXUIElementSetMessagingTimeout(app,.3)
    return app


def system_window(target, app):
    matches = [w for w in attribute(app,"AXWindows") or ()
               if attribute(w,"AXTitle") == target.title and safe_bounds(box(w),target.bounds)]
    if len(matches) != 1:
        raise RuntimeError("Kein eindeutig passendes macOS-Fenster.")
    return matches[0]


def pixels(buffer, size):
    width, height = size
    if ((CG.CVPixelBufferGetWidth(buffer), CG.CVPixelBufferGetHeight(buffer)) != size
            or CG.CVPixelBufferGetPixelFormatType(buffer) != CG.kCVPixelFormatType_32BGRA):
        raise RuntimeError("Unerwartetes macOS-Bildformat.")
    stride = CG.CVPixelBufferGetBytesPerRow(buffer)
    if stride < width*4 or stride*height > CG.CVPixelBufferGetDataSize(buffer):
        raise RuntimeError("Ungültige Bildzeilen.")
    if CG.CVPixelBufferLockBaseAddress(buffer, CG.kCVPixelBufferLock_ReadOnly) != 0:
        raise RuntimeError("Kein Zugriff auf das Fensterbild.")
    try:
        data = CG.CVPixelBufferGetBaseAddress(buffer).as_buffer(stride*height)
        if stride == width*4:
            return bytes(data)
        return b"".join(data[y*stride:y*stride+width*4] for y in range(height))
    finally:
        CG.CVPixelBufferUnlockBaseAddress(buffer, CG.kCVPixelBufferLock_ReadOnly)


class SkyUseCaptureSink(NSObject, protocols=[objc.protocolNamed("SCStreamOutput"),
                                            objc.protocolNamed("SCStreamDelegate")]):
    def stream_didStopWithError_(self, stream, err):
        self.feed.close("ScreenCaptureKit hat die Aufnahme beendet.")

    def stream_didOutputSampleBuffer_ofType_(self, stream, sample, kind):
        if self.feed.closed.is_set() or kind != SC.SCStreamOutputTypeScreen:
            return
        try:
            now = clock()
            if not CM.CMSampleBufferIsValid(sample):
                return
            attachments = CM.CMSampleBufferGetSampleAttachmentsArray(sample, False)
            if not attachments or attachments[0].get(SC.SCStreamFrameInfoStatus) != SC.SCFrameStatusComplete:
                return
            buf = CM.CMSampleBufferGetImageBuffer(sample)
            if buf is not None:
                self.feed.push(pixels(buf,self.feed.size),now)
        except Exception:
            self.feed.close("Fehler beim Lesen des ScreenCaptureKit-Bildes.")


class Capture:
    def __init__(self, target, feed):
        if not CG.CGPreflightScreenCaptureAccess():
            raise RuntimeError(PERMISSION)
        self.feed = feed
        found = []
        ready = Event()
        def complete(content, error):
            if content and not error:
                found.extend(w for w in content.windows() if w.windowID() == target.xid
                             and w.owningApplication() and w.owningApplication().processID() == target.pid)
            ready.set()
        SC.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            True,True,complete)
        if not ready.wait(4) or len(found) != 1:
            raise RuntimeError("Fenster ist nicht für ScreenCaptureKit verfügbar.")
        self.sink = SkyUseCaptureSink.alloc().init()
        self.sink.feed = feed
        self.queue = dispatch.dispatch_queue_create(b"skyuse.video",None)
        filt = SC.SCContentFilter.alloc().initWithDesktopIndependentWindow_(found[0])
        cfg = SC.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(feed.size[0])
        cfg.setHeight_(feed.size[1])
        cfg.setIgnoreShadowsSingleWindow_(True)
        cfg.setScalesToFit_(True)
        cfg.setQueueDepth_(3)
        cfg.setPixelFormat_(CG.kCVPixelFormatType_32BGRA)
        cfg.setMinimumFrameInterval_(CM.CMTimeMake(1,90))
        cfg.setShowsCursor_(False)
        cfg.setCapturesAudio_(False)
        self.stream = SC.SCStream.alloc().initWithFilter_configuration_delegate_(filt,cfg,self.sink)
        ok, err = self.stream.addStreamOutput_type_sampleHandlerQueue_error_(
            self.sink, SC.SCStreamOutputTypeScreen, self.queue, None)
        if not ok or err:
            raise RuntimeError("Videoausgabe für ScreenCaptureKit fehlgeschlagen.")
        def started(error):
            if error:
                feed.close("macOS hat den Fensterstream abgelehnt. Aufnahmefreigabe prüfen.")
        self.stream.startCaptureWithCompletionHandler_(started)

    def close(self):
        self.feed.close()
        if self.stream is not None:
            stream, self.stream = self.stream, None
            stream.stopCaptureWithCompletionHandler_(lambda error: None)


def window_info(info):
    bounds = info.get(CG.kCGWindowBounds,{})
    geometry = tuple(round(float(bounds.get(k,0))) for k in ("X","Y","Width","Height"))
    return Window(int(info[CG.kCGWindowNumber]), int(info[CG.kCGWindowOwnerPID]),
                  str(info.get(CG.kCGWindowOwnerName,"")),str(info.get(CG.kCGWindowName,"")), geometry)


class Driver:
    name = "macOS ScreenCaptureKit"
    cursor_supported = True
    cursor_owner = (0,0)
    input_hint = INPUT
    read_only = False
    capture = staticmethod(Capture)

    def __init__(self):
        if int(platform.mac_ver()[0].split(".")[0]) < 14:
            raise RuntimeError("macOS 14 oder neuer erforderlich.")
        self.held = set()

    @property
    def input(self):
        return bool(AX.AXIsProcessTrusted() and CG.CGPreflightListenEventAccess() and
                    CG.CGPreflightPostEventAccess())

    def visible(self):
        return CG.CGWindowListCopyWindowInfo(
            CG.kCGWindowListOptionOnScreenOnly | CG.kCGWindowListExcludeDesktopElements,
            CG.kCGNullWindowID) or ()

    def windows(self):
        if not CG.CGPreflightScreenCaptureAccess():
            raise RuntimeError(PERMISSION)
        return [w for info in self.visible() if info.get(CG.kCGWindowLayer) == 0
                and (w := window_info(info)).title and min(w.bounds[2:]) >= 8]

    def current(self, window):
        items = CG.CGWindowListCopyWindowInfo(CG.kCGWindowListOptionIncludingWindow,window.xid) or ()
        for info in items:
            w = window_info(info)
            if (info.get(CG.kCGWindowIsOnscreen) and w.token == window.token and w.app == window.app
                    and info.get(CG.kCGWindowLayer) == 0):
                return w
        raise RuntimeError("Fenster nicht mehr sichtbar.")

    def foreground(self):
        active = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        for info in self.visible():
            if info.get(CG.kCGWindowLayer) == 0 and info.get(CG.kCGWindowAlpha,1) > 0:
                w = window_info(info)
                if not active or active.processIdentifier() != w.pid:
                    return 0
                if AX.AXIsProcessTrusted():
                    win = attribute(application(w),"AXFocusedWindow")
                    if not safe_bounds(box(win),w.bounds) or attribute(win,"AXTitle") != w.title:
                        return 0
                return w.xid
        return 0

    def activate(self, target):
        if not self.input:
            raise RuntimeError(INPUT)
        item = system_window(target, application(target))
        active = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(target.pid)
        if active is not None and self.foreground() != target.xid:
            active.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
            AX.AXUIElementPerformAction(item, "AXRaise")
            until = clock()+.75
            while self.foreground() != target.xid and clock() < until:
                sleep(.018)
        if self.foreground() != target.xid:
            raise RuntimeError("Fokuswechsel. Eingabe angehalten.")

    def access(self, target, focus=False):
        if not AX.AXIsProcessTrusted():
            raise RuntimeError(INPUT)
        app = application(target)
        root = system_window(target, app)
        if focus:
            item = attribute(app,"AXFocusedUIElement")
            role = attribute(item,"AXRole")
            owner = attribute(item,"AXWindow")
            if attribute(item,"AXHidden") or attribute(item,"AXEnabled") == False:
                raise RuntimeError("Tastaturziel nicht prüfbar. Eingabe angehalten.")
            if not role or not owner or not safe_bounds(box(owner),target.bounds) or attribute(owner,"AXTitle") != target.title:
                raise RuntimeError("Tastaturziel nicht prüfbar. Eingabe angehalten.")
            private = attribute(item,"AXSubrole") == "AXSecureTextField" or attribute(item,"AXProtectedContent")
            editable = role in ("AXTextField","AXTextArea","AXComboBox","AXSearchField") or attribute(item,"AXEditable")
            kind = "private" if private else "edit" if editable else "control"
            return kind, item
        todo, result, count = [root], [], 0
        until = clock()+1.2
        while todo:
            count += 1
            if count > 900 or clock() > until:
                raise RuntimeError("Bedienungshilfen unvollständig. OCR verwenden.")
            node = todo.pop()
            role = attribute(node,"AXRole")
            if (role in ("AXTextField","AXTextArea","AXComboBox","AXSearchField")
                    or attribute(node,"AXProtectedContent") or attribute(node,"AXHidden")):
                continue
            if count > 1:
                name = attribute(node,"AXTitle") or attribute(node,"AXDescription")
                rect = box(node) if name else None
                if name and rect and len(str(name)) <= 250:
                    left, top = target.bounds[:2]
                    result.append(dict(label=str(name),role=str(role),
                                       box=[rect[0]-left,rect[1]-top,*rect[2:]]))
            todo.extend(attribute(node,"AXChildren") or ())
        return result

    def point(self):
        p = CG.CGEventGetLocation(CG.CGEventCreate(None))
        return round(p.x),round(p.y)

    def states(self):
        state = CG.kCGEventSourceStateCombinedSessionState
        pos = self.point()
        buttons = {k for k,i in ((1,0),(2,2),(3,1)) if CG.CGEventSourceButtonState(state,i)}
        if not CG.CGPreflightListenEventAccess():
            return pos,buttons,False,True
        down = {i for i in range(128) if CG.CGEventSourceKeyState(state,i)}
        return pos,buttons,CONTROL["esc"] in down,bool(down - {CONTROL[k] for k in self.held})

    def hit(self, target):
        x,y = self.point()
        for meta in self.visible():
            if meta.get(CG.kCGWindowAlpha,1) <= 0:
                continue
            w = window_info(meta)
            if (w.pid,w.xid)==self.cursor_owner:continue
            left,top,width,height = w.bounds
            if left <= x < left+width and top <= y < top+height:
                return w.token == target.token
        return False

    def post(self, event):
        if not event:
            raise RuntimeError("Kein Eingabeereignis verfügbar.")
        CG.CGEventPost(CG.kCGHIDEventTap, event)
        sleep(.005)

    def motion(self, x, y, drag=False):
        self.post(CG.CGEventCreateMouseEvent(None,CG.kCGEventLeftMouseDragged if drag else
                  CG.kCGEventMouseMoved,(x,y),CG.kCGMouseButtonLeft))

    def button(self, button, down, count=1):
        right = button == 3
        kinds = (CG.kCGEventRightMouseUp,CG.kCGEventRightMouseDown) if right else (
                 CG.kCGEventLeftMouseUp,CG.kCGEventLeftMouseDown)
        event = CG.CGEventCreateMouseEvent(None,kinds[int(down)],self.point(),
                CG.kCGMouseButtonRight if right else CG.kCGMouseButtonLeft)
        CG.CGEventSetIntegerValueField(event, CG.kCGMouseEventClickState, count)
        self.post(event)

    def scroll(self,ticks):
        self.post(CG.CGEventCreateScrollWheelEvent(None,CG.kCGScrollEventUnitLine,1,ticks))

    def key(self,key,down):
        if down:
            self.held.add(key)
        else:
            self.held.discard(key)
        event = CG.CGEventCreateKeyboardEvent(None,CONTROL[key],down)
        flags = ((CG.kCGEventFlagMaskCommand if "ctrl" in self.held else 0) |
                 (CG.kCGEventFlagMaskControl if "control" in self.held else 0) |
                 (CG.kCGEventFlagMaskShift if "shift" in self.held else 0))
        CG.CGEventSetFlags(event,flags)
        self.post(event)

    def text_units(self,text):
        return text

    def type_unit(self,char):
        for down in (True, False):
            event = CG.CGEventCreateKeyboardEvent(None,0,down)
            CG.CGEventSetFlags(event,0)
            CG.CGEventKeyboardSetUnicodeString(event,len(char.encode("utf-16-le"))//2,char)
            self.post(event)

    def close(self):
        pass
