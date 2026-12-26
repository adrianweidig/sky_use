"""In-process access to the same SkyUse tools for trusted local visual controllers.

MCP inputs never load external code. A client must opt in to all real input.
"""
import sys

if sys.platform in ("darwin","linux"):
    from skyportable import Desktop
else:
    from contextlib import contextmanager
    import ctypes as C
    from ctypes import wintypes as W
    import secrets
    import time

    import engine
    import sky
    import skytools
    from skydive_pipeline import session_access
    from skydive_pipeline.frames import RegionStream
    from skydive_pipeline.native import Native
    from risk import SYSTEM_APPS

    engine.U.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,C.c_int]


    class Desktop:
        windows=staticmethod(sky.windows)
        status=staticmethod(sky.status)

        def __init__(self):
            self.session=self.token=None
            self.armed=False

        def __enter__(self):
            return self

        def __exit__(self,*exc):
            if self.token:self.invoke("skyuse_stop",session=self.token)

        def invoke(self,name,**params):
            # Some tools (e.g. launching an app without a token) run before
            # client(). An active reader cannot use this shortcut for input.
            if self.session and self.session.access!="control":
                op=skytools.canonical_name(name).removeprefix("skyuse_")
                if op!="windows":
                    session_access.require_access(self.session.access,op)
            return skytools.invoke(name,params,local=self)

        def start(self,window,activate=False,native_only=False,idle_seconds=600,**context):
            engine.ensure(self.session is None,"Sitzung ist bereits geöffnet.")
            session=sky.Session()
            try:
                stats=session.open(window,activate,not native_only,idle_seconds,**context)
                result=session_access.report(dict(session=secrets.token_hex(12),stream=stats,
                                                  idle_seconds=idle_seconds),session.access)
            except BaseException:
                session.close()
                raise
            self.session,self.token=session,result["session"]
            return result

        def client(self,token,request):
            engine.ensure(self.token and token==self.token,"Unbekannte Sitzung.")
            if request["op"]=="stop":
                self.session.close()
                self.session=self.token=None
                return {"stopped":True}
            engine.ensure(not self.armed or request["op"] in ("stats","observe","inspect"),
                          "Tastatursteuerung ist aktiv.")
            self.check()
            try:
                self.session.busy=True
                return self.session.dispatch(request)
            finally:
                self.session.until=time.monotonic()+self.session.idle
                self.session.busy=self.armed

        def check(self):
            if not self.session or self.session.stopped.is_set() or engine.dll.sky_watch(0):
                if self.session:engine.native("stats")
                raise RuntimeError("SkyUse wurde angehalten.")

        def frames(self,region,size=None):
            self.check()
            stats=engine.native("stats")
            return RegionStream(engine.dll,stats["generation"],region,size=size)

        @contextmanager
        def hold(self,window,title,allowed,*,apply=False):
            """Short key leases, only in the named foreground window, released on every exit."""
            self.check()
            session_access.require_access(self.session.access,"hold")
            engine.ensure(apply is True and not self.armed and bool(title),"Freigabe und Fenstertitel erforderlich.")
            meta=Native().context(window)
            engine.ensure(meta["app"] not in SYSTEM_APPS,"Dieses Fenster ist für Eingaben gesperrt.")
            expected=engine.window_id(window)["hwnd"]
            codes=frozenset(engine.holdcodes(list(allowed)))
            buf=C.create_unicode_buffer(512)
            def verify():
                self.check()
                engine.U.GetWindowTextW(expected,buf,len(buf))
                engine.ensure(buf.value==title and engine.U.GetForegroundWindow()==expected,
                              "Fenster, Titel oder Tastaturfokus gewechselt.")
            def update(keys,ttl_ms=185):
                engine.ensure(self.armed and self.session is owner,"Tastensteuerung beendet.")
                requested=engine.holdcodes(list(keys)) if keys else []
                engine.ensure(set(requested)<=codes,"Taste ist nicht freigegeben.")
                engine.number(ttl_ms,16,500,"ttl_ms")
                verify()
                engine.native("chord",codes=requested,ttl_ms=ttl_ms)
            owner=self.session
            verify()
            engine.ensure(engine.native("stats")["window"]==window,"Falsches Zielfenster.")
            engine.native("arm")
            self.armed=owner.busy=True
            try:
                if engine.task:engine.task.progress([{"action":"hold","applied":True}])
                yield update
            finally:
                self.armed=owner.busy=False
                owner.until=time.monotonic()+owner.idle
                if self.session is owner:engine.native("disarm")
