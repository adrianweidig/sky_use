"""Wayland. A portal-selected window, no desktop-wide grant or input emulation."""
from __future__ import annotations

from contextlib import nullcontext
import os
import secrets
import threading
from time import perf_counter as clock, sleep

from portable_stream import Window, region_for

BUS = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
API = "org.freedesktop.portal.ScreenCast"
REQUEST = "org.freedesktop.portal.Request"
SESSION = "org.freedesktop.portal.Session"
PICK = Window(1,1,"Desktopportal","Ein Fenster freigeben",(0,0,0,0))
FIRST_FRAME_TIMEOUT = 8.0


def selected(streams):
    if len(streams) != 1 or streams[0][1].get("source_type") != 2:
        raise RuntimeError("Das Portal muss genau ein einzelnes Fenster bestätigen.")
    node, props = streams[0]
    serial = props.get("pipewire-serial")
    if type(node) is not int or node < 1 or (serial is not None and (type(serial) is not int or serial < 1)):
        raise ValueError("Ungültige PipeWire-Quelle.")
    return ("target-object",str(serial)) if serial else ("path",str(node))


def unpack(sample, gst):
    # Keep the owning Caps alive. Gst-Python 1.26 can return a context
    # manager over the borrowed structure. Older bindings return it directly.
    caps = sample.get_caps()
    view = caps.get_structure(0)
    with (view if hasattr(view, "__enter__") else nullcontext(view)) as info:
        w, h = info.get_value("width"), info.get_value("height")
        region_for(None, (w,h))
        if info.get_string("format") != "BGRA":
            raise RuntimeError("PipeWire-Farbformat geändert.")
    buffer = sample.get_buffer()
    ok, mapping = buffer.map(gst.MapFlags.READ)
    if not ok:
        raise RuntimeError("PipeWire-Bild nicht verfügbar.")
    try:
        # Our negotiated system-memory format has no alignment padding.
        if len(mapping.data) != 4*w*h:
            raise RuntimeError("PipeWire-Zeilenformat nicht unterstützt.")
        return (w,h),bytes(mapping.data)
    finally:
        buffer.unmap(mapping)


class Subscription:
    def __init__(self):
        try:
            import gi
            gi.require_version("Gst","1.0")
            from gi.repository import Gio, GLib, Gst
        except (ValueError, ImportError):
            raise RuntimeError("Wayland erfordert Python GI, GStreamer und das PipeWire-Plugin.") from None
        self.gio, self.glib, self.gst = Gio, GLib, Gst
        self.stop, self.ready, self.attached = threading.Event(),threading.Event(),threading.Event()
        self.reason, self.feed, self.session, self.pipeline, self.fd = "",None,None,None,None
        self.thread = threading.Thread(target=self.worker,daemon=True)
        self.thread.start()

    def dbus(self, path, interface, name, args=None):
        return self.bus.call_sync(BUS,path,interface,name,args,None,
                                  self.gio.DBusCallFlags.NONE,4000,None).unpack()

    def request(self, name, *args, **options):
        variant = self.glib.Variant
        token = "skyuse"+secrets.token_hex(10)
        sender = self.bus.get_unique_name()[1:].replace(".","_")
        path = f"{PATH}/request/{sender}/{token}"
        options["handle_token"] = variant("s",token)
        response = []
        def answer(bus,owner,p,interface,member,result,data):
            if p == path:
                response.append(result.unpack())
        idx = self.bus.signal_subscribe(BUS,REQUEST,"Response",None,None,
                                         self.gio.DBusSignalFlags.NONE,answer,None)
        try:
            signature = {"CreateSession":"(a{sv})","SelectSources":"(oa{sv})","Start":"(osa{sv})"}[name]
            path, = self.dbus(PATH, API, name, variant(signature,(*args,options)))
            end = clock()+90
            while not response and clock()<end and not self.stop.is_set():
                self.context.iteration(False)
                sleep(.01)
            if not response:
                self.dbus(path,REQUEST,"Close")
                raise RuntimeError("Zeit für die Fensterfreigabe abgelaufen.")
            code, result = response[0]
            if code:
                raise RuntimeError("Fensterfreigabe im Portal abgebrochen oder abgelehnt.")
            return result
        finally:
            self.bus.signal_unsubscribe(idx)

    def prepare(self):
        variant = self.glib.Variant
        options, = self.dbus(PATH,"org.freedesktop.DBus.Properties","GetAll",variant("(s)",(API,)))
        if not (options.get("AvailableSourceTypes",0) & 2):
            raise RuntimeError("Dieses Portal bietet keine einzelne Fensterfreigabe.")
        result = self.request("CreateSession",session_handle_token=variant("s","skyuse"+secrets.token_hex(8)))
        self.session = result["session_handle"]
        self.closed_id = self.bus.signal_subscribe(BUS,SESSION,"Closed",self.session,None,
                         self.gio.DBusSignalFlags.NONE,lambda *_: self.stop.set(),None)
        self.request("SelectSources",self.session,types=variant("u",2),multiple=variant("b",False))
        key, value = selected(self.request("Start",self.session,"")["streams"])
        body, fds = self.bus.call_with_unix_fd_list_sync(BUS,PATH,API,"OpenPipeWireRemote",
                       variant("(oa{sv})",(self.session,{})),None,self.gio.DBusCallFlags.NONE,5000,None,None)
        self.fd = fds.get(body.unpack()[0])
        gst = self.gst
        gst.init(None)
        self.pipeline = gst.parse_launch("pipewiresrc name=video ! queue max-size-buffers=1 leaky=downstream "
            "! videoconvert ! video/x-raw,format=BGRA ! appsink name=latest max-buffers=1 drop=true sync=false")
        src = self.pipeline.get_by_name("video")
        src.set_property("fd",self.fd)
        src.set_property(key,value)
        # A portal grant covers one source. A link failure must not select a
        # default source, follow a replacement or leave the last frame live.
        policy = gst.Structure.new_empty("props")
        for field in ("node.dont-reconnect", "node.dont-fallback", "node.dont-move"):
            policy.set_value(field, True)
        src.set_property("stream-properties", policy)
        self.sink = self.pipeline.get_by_name("latest")
        if self.pipeline.set_state(gst.State.PLAYING) == gst.StateChangeReturn.FAILURE:
            raise RuntimeError("PipeWire-Stream konnte nicht gestartet werden.")

    def worker(self):
        self.context = self.glib.MainContext.new()
        self.context.push_thread_default()
        try:
            self.bus = self.gio.bus_get_sync(self.gio.BusType.SESSION,None)
            self.prepare()
            bus = self.pipeline.get_bus()
            # Start the deadline only after the user has chosen the window.
            # A static desktop may legitimately pause after the first frame.
            deadline = clock() + FIRST_FRAME_TIMEOUT
            while not self.stop.is_set():
                while self.context.pending():
                    self.context.iteration(False)
                if self.stop.is_set() or bus.pop_filtered(self.gst.MessageType.ERROR | self.gst.MessageType.EOS):
                    break
                sample = self.sink.emit("try-pull-sample",50_000_000)
                if sample is None:
                    if not self.ready.is_set() and clock() >= deadline:
                        raise RuntimeError("Kein erstes PipeWire-Bild erhalten. Fensterfreigabe erneut prüfen.")
                    continue
                at = clock()
                size, data = unpack(sample,self.gst)
                if not self.ready.is_set():
                    self.size = size
                    self.ready.set()
                    if not self.attached.wait(4):
                        break
                if self.stop.is_set() or self.feed.closed.is_set():
                    break
                if self.feed.size != size:
                    raise RuntimeError("Freigegebene Fenstergröße geändert. Erneut auswählen.")
                self.feed.push(data,at)
        except RuntimeError as err:
            self.reason = str(err)
        except Exception:
            self.reason = "Portal oder PipeWire ist nicht verfügbar. Freigabe und GStreamer prüfen."
        finally:
            self.reason = self.reason or "Das Portal hat die Aufnahme gestoppt."
            self.ready.set()
            if self.feed:
                self.feed.close(self.reason)
            if self.pipeline:
                self.pipeline.set_state(self.gst.State.NULL)
            if self.fd is not None:
                os.close(self.fd)
            if self.session:
                if hasattr(self,"closed_id"):
                    self.bus.signal_unsubscribe(self.closed_id)
                try:
                    self.dbus(self.session,SESSION,"Close")
                except Exception:
                    pass
            self.context.pop_thread_default()

    def close(self):
        self.stop.set()
        self.attached.set()
        self.thread.join(1)


class Driver:
    name = "Wayland ScreenCast"
    read_only, input = True, False
    source = target = None

    def windows(self):
        return [PICK]

    def select(self, target):
        self.source = Subscription()
        if not self.source.ready.wait(110) or self.source.reason:
            reason = self.source.reason or "Fensterfreigabe abgelaufen."
            self.close()
            raise RuntimeError(reason)
        self.target = Window(1,1,target.app,"Freigegebenes Fenster",(0,0,*self.source.size))
        return self.target

    def current(self, window):
        if window != self.target or self.source.reason:
            raise RuntimeError("Fensterfreigabe beendet.")
        return self.target

    def foreground(self):
        # For local observation, the portal-selected source is authoritative.
        # This is not a claim about compositor keyboard focus.
        return 1 if self.source and not self.source.reason and not self.source.stop.is_set() else 0

    def capture(self, target, feed):
        self.source.feed = feed
        self.source.attached.set()
        return self.source

    def access(self, *_):
        raise RuntimeError("Das Desktopportal liefert nur Fensterpixel. OCR verwenden.")

    def close(self):
        if self.source:
            self.source.close()
            self.source = self.target = None
