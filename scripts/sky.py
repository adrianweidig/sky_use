"""Local command and short-lived session host. Bytes on a local named pipe, no pickle, no TCP listener."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import argparse
from contextlib import ExitStack
import ctypes as C
from ctypes import wintypes as W
import json
import os
import queue
import re
import secrets
import subprocess
import threading
import time
from engine import K, dll, ensure, native, request, status, windows, U
import engine
from continuous import NativeEncoder
from skydive_pipeline import ownership, session_access, session_end

MAX = 60000
PIPE_REPLY_SECONDS = 5.0
MAX_PREVIEW = 2*1024*1024
STOP = session_access.CONTROL_EVENT
# The control event is part of the 4.0 wire contract. Readers share only
# a separate emergency stop, not the control event or each other's tokens.
OBSERVERS_STOP = session_access.OBSERVERS_EVENT
K.CreateEventW.restype = K.OpenEventW.restype = K.CreateNamedPipeW.restype = W.HANDLE
K.SetEvent.argtypes=[W.HANDLE]
K.WaitForSingleObject.argtypes=[W.HANDLE,W.DWORD]
K.CreateNamedPipeW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_void_p]
K.ConnectNamedPipe.argtypes=[W.HANDLE,C.c_void_p]
K.DisconnectNamedPipe.argtypes=K.FlushFileBuffers.argtypes=[W.HANDLE]
K.ReadFile.argtypes=K.WriteFile.argtypes=[W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p]
K.CallNamedPipeW.argtypes=[W.LPCWSTR,C.c_void_p,W.DWORD,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),W.DWORD]
K.OpenThread.argtypes=[W.DWORD,W.BOOL,W.DWORD]
K.OpenThread.restype=W.HANDLE
K.CancelSynchronousIo.argtypes=[W.HANDLE]


def pack(obj,limit=MAX):
    body=json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    ensure(len(body)<=limit,"Nachricht zu groß. Auswahl verkleinern.")
    return body


def emit(obj):
    sys.stdout.buffer.write(pack(obj)+b"\n")
    sys.stdout.buffer.flush()


def pipe_name(token):
    ensure(re.fullmatch("[0-9a-f]{24}",token),"Ungültige Sitzungskennung.")
    return r"\\.\pipe\SkydiveLocal-"+token


def response_limit(req):
    if (req.get("op") == "observe" and req.get("preview") is True
            or req.get("op") in ("run_feedback","run_guarded","run_settled") and req.get("apply") is True and "preview_region" in req):
        return MAX_PREVIEW
    return MAX


def client(token, req):
    data=pack(req)
    session_end.focus_request(token,req)
    capacity=response_limit(req)
    buf=C.create_string_buffer(capacity)
    n=W.DWORD()
    if not K.CallNamedPipeW(pipe_name(token),data,len(data),buf,capacity,C.byref(n),750):
        return session_end.unavailable(token,req.get("op"),C.get_last_error())
    return json.loads(buf.raw[:n.value])


def display_state():
    if engine.live is None:return "native_only"
    if engine.live.state!="live":return engine.live.state
    watcher=engine.watcher
    if watcher is None:return "live"
    return {"warming":"model_query","live":"model_live"}.get(watcher.state,"model_idle")


class Session:
    def __init__(self):
        self.event=None
        self.access="control"
        self.done=threading.Event()
        self.stopped=threading.Event()
        self.monitor=None
        self.end_reason=None
        self.until=time.monotonic()+120
        self.busy=False
        self.idle=600

    def watch(self):
        U.SetThreadDpiAwarenessContext(C.c_void_p(-4))
        while not self.done.is_set():
            stop=K.WaitForSingleObject(self.event,8)==0
            timeout=self.idle>0 and not self.busy and time.monotonic()>self.until
            hud=engine.indicator
            indicator_lost=hud is not None and not hud.hwnd
            if dll.sky_watch(stop or timeout or indicator_lost):
                if not self.done.is_set():
                    if stop:self.end_reason=session_end.End.MANUAL
                    elif timeout:self.end_reason=session_end.End.IDLE
                    elif indicator_lost:self.end_reason=session_end.End.INDICATOR
                    else:
                        try:native("stats")
                        except RuntimeError as exc:self.end_reason=session_end.classify(str(exc))
                self.stopped.set()
                if engine.live:engine.live.signal()
                if hud:hud.stop()
                return

    def reserve(self,access="control"):
        session_access.check_update_lock()
        if self.event:
            ensure(access==self.access,"Sitzungszugriff kann nicht gewechselt werden.")
            return
        ensure(access in ("control","observe"),"Ungültiger Sitzungszugriff.")
        C.set_last_error(0)
        self.event=K.CreateEventW(None,True,False,OBSERVERS_STOP if access=="observe" else STOP)
        existing=C.get_last_error()==183
        ensure(self.event,"Stoppsignal konnte nicht eingerichtet werden.")
        if existing and access=="control":
            K.CloseHandle(self.event)
            self.event=None
            raise session_access.ControlBusy(session_access.BUSY)
        self.access=access
        session_access.check_update_lock()
        ensure(K.WaitForSingleObject(self.event,0)==258,"Stopp aktiv. Neue Sitzung erst nach Freigabe.")

    def acquire(self,mode):
        if mode=="observe":
            self.reserve("observe")
            return
        try:
            self.reserve()
            if not getattr(self,"_input_owner",None):
                self._input_owner=ownership.reserve()
        except session_access.ControlBusy:
            if mode!="auto":raise
            if self.event:
                K.CloseHandle(self.event)
                self.event=None
            self.reserve("observe")

    def _local_state(self,owner):
        if (not self.event or self.done.is_set() or self.stopped.is_set() or owner is None
                or owner is not engine.task or dll.sky_watch(0)):
            raise RuntimeError("Lokale Fensteraufnahme beendet oder gewechselt.")
        return native("stats")

    def local_control(self,region,*,safety,approve=None,label=None,calibration=None):
        """Owner-thread integration only. Never registers an IPC or MCP command."""
        from skydive_pipeline.local_interop import LocalControl
        owner=engine.task
        def state():
            return self._local_state(owner)
        def observed(options):
            state()
            return self.dispatch(dict(op="observe",**options))
        def run(step):
            state()
            return self.dispatch(dict(op="run",plan=[step],apply=True))
        state()
        return LocalControl(state=state,observe=observed,run=run,validate=engine.validate,
                            anchors=owner.anchors,region=region,access=self.access,safety=safety,
                            approve=approve,label=label,calibration=calibration,
                            review_keys=engine.review_keys)

    def encoded_stream(self,region,size,options=None):
        """In-process cropped packets from the current host, without a new capture."""
        from skydive_pipeline.encoded_video import EncodedStream
        from skydive_pipeline.vision_marks import validate_preview
        validate_preview(dict(region=list(region),preview=True))
        owner=engine.task
        state=self._local_state(owner)
        x,y,w,h=region
        width,height=state["bounds"][2:]
        ensure(x+w<=width and y+h<=height and (w,h)!=(width,height) and w*h<=4_000_000,
               "Video benötigt einen lokalen Teilausschnitt.")
        def check():
            current=self._local_state(owner)
            ensure(current["foreground"] and all(current[k]==state[k] for k in ("window","generation","bounds")),
                   "Videobereich nicht mehr aktiv.")
        return EncodedStream(dll,state["generation"],region,size,options,check=check)

    def dispatch(self,req):
        session_access.require_access(self.access,req["op"])
        try:
            result=request(req, observer=self.access=="observe")
        except (ValueError,RuntimeError) as exc:
            if str(exc)!="Manuelle Übernahme oder Stopp.":raise
            result={"error":str(exc)}
        if isinstance(result,dict) and result.get("error")=="Manuelle Übernahme oder Stopp.":
            reason=self.end_reason
            if reason is None:
                try:native("stats")
                except RuntimeError as exc:reason=session_end.classify(str(exc))
            session_end.interruption(result,reason,manual=K.WaitForSingleObject(self.event,0)!=258)
        return session_access.report(result,self.access)

    def open(self,window,activate,continuous=False,idle=600,*,goal=None,success_label=None,
             model_watch=None,model_region=None,parallel=None,stagger_ms=None,latency_target_ms=None,assessments=None,
             simulation_rules=None,task_permissions=None,access="control",cursor_speed="balanced"):
        from skydive_pipeline.cursor_motion import preset
        preset(cursor_speed)
        mode=session_access.select(access,activate,permissions=simulation_rules is not None or task_permissions is not None)
        target=engine.window_id(window)
        from skydive_pipeline.task import Task
        from skydive_pipeline.config import Settings
        task=Task(goal,Settings.load(),success_label)
        task.cursor_speed=cursor_speed
        if assessments is not None:
            ensure(model_watch is None,"model_watch oder assessments angeben.")
            ensure(not getattr(task.settings.decision,"remote",False),"Mehrfachbewertung nur für lokale Dienste.")
            from skydive_pipeline.task import clean_proposals
            model_watch=clean_proposals(assessments)
        elif model_watch is not None:
            from skydive_pipeline.task import clean_text
            model_watch=clean_text(model_watch,250)
        ensure(model_region is None or model_watch is not None,"model_region erfordert model_watch oder assessments.")
        from skydive_pipeline.inference import live_schedule
        schedule=live_schedule(task.settings,parallel,stagger_ms,latency_target_ms)
        ensure(model_watch is not None or (parallel is None and stagger_ms is None and latency_target_ms is None),
               "Parallelität beim Start erfordert model_watch oder assessments.")
        if model_watch is not None:
            from skydive_pipeline.connection import require_input
            require_input(task.settings,"image")
            ensure(continuous and task.settings.decision_mode=="model","Modellbeobachtung braucht Bildstrom und Modellmodus.")
        self.idle=engine.number(idle,0,3600,"idle_seconds")
        self.until=time.monotonic()+self.idle
        self.acquire(mode)
        from indicator import Indicator
        ensure(native("desktop")["desktop"]=="interactive","Windows gesperrt oder Desktop inaktiv. Keine Eingabe.")
        engine.task=task
        engine.indicator=Indicator(target["hwnd"],display_state,task.settings.appearance,
                                   access=self.access,cursor_dll=dll)
        result=native("open",activate=activate,**target)
        if simulation_rules is not None or task_permissions is not None:
            from skydive_pipeline.simulation import request as request_simulation
            from skydive_pipeline.native import Native
            def owner():
                app=Native().context(window)["app"]
                title=C.create_unicode_buffer(1024)
                ensure(U.GetWindowTextW(target["hwnd"],title,len(title))<len(title)-1,"Fenstertitel nicht prüfbar.")
                return app,title.value
            task.simulation=request_simulation(simulation_rules,lambda:native("stats"),owner,grant=task_permissions)
            self.until=time.monotonic()+self.idle
        result["indicator"]=bool(engine.indicator.hwnd)
        if continuous:
            ensure(os.environ.get("SKYDIVE_VISION_BACKEND","native").casefold()=="native",
                   "Nur der native Bildstrom ist freigegeben. Für Modelle skyuse_pipeline verwenden.")
            engine.live=NativeEncoder(dll)
            if model_watch is not None:
                from skydive_pipeline.watcher import DecisionStream
                engine.watcher=DecisionStream(dll,task,result,model_watch,model_region,U.GetForegroundWindow,**schedule)
        result=engine.describe()
        self.monitor=threading.Thread(target=self.watch,daemon=True)
        self.monitor.start()
        return session_access.report(result,self.access)

    def close(self):
        if not self.event:return
        self.done.set()
        # ExitStack runs every teardown even if a reader or the indicator fails.
        # Publish availability last, after the process-wide input lease is gone.
        with ExitStack() as cleanup:
            event=self.event
            cleanup.callback(setattr,self,"event",None)
            cleanup.callback(K.CloseHandle,event)
            cleanup.callback(ownership.release,self)
            cleanup.callback(engine._grounding.clear)
            cleanup.callback(engine._color_motion.clear)
            from skydive_pipeline import image_compute
            cleanup.callback(image_compute.close)
            engine.task=None
            hud,engine.indicator=engine.indicator,None
            if hud:cleanup.callback(hud.stop)
            cleanup.callback(native,"close")
            encoder,engine.live=engine.live,None
            if encoder:cleanup.callback(encoder.close)
            watcher,engine.watcher=engine.watcher,None
            if watcher:cleanup.callback(watcher.stop)
            if self.monitor:
                self.monitor.join(1)
                try:native("disarm")
                except RuntimeError:pass

    def serve(self,token,stream):
        # Restricted to this machine. Only the starter receives the random pipe identifier.
        handle=K.CreateNamedPipeW(pipe_name(token),0x80003,0x0e,1,MAX,MAX,750,None)
        ensure(handle!=C.c_void_p(-1).value,"Lokaler Sitzungskanal kann nicht geöffnet werden.")
        requests=queue.SimpleQueue()
        responses=queue.SimpleQueue()
        writing=threading.Event()
        shutdown=threading.Event()
        listening=threading.Event()

        def transport():
            # This thread only touches this pipe. Cancelling its I/O must never
            # cancel a capture, model call or file operation on the main thread.
            try:
                listening.wait()
                buf=C.create_string_buffer(MAX)
                n=W.DWORD()
                while not shutdown.is_set():
                    if not K.ConnectNamedPipe(handle,None) and C.get_last_error()!=535:return
                    if not K.ReadFile(handle,buf,MAX,C.byref(n),None):return
                    requests.put(buf.raw[:n.value])
                    response=responses.get()
                    if response is None or shutdown.is_set():return
                    out,last=response
                    if not K.WriteFile(handle,out,len(out),C.byref(n),None) or n.value!=len(out):return
                    if not K.FlushFileBuffers(handle):return
                    K.DisconnectNamedPipe(handle)
                    writing.clear()
                    if last:return
            finally:
                K.CloseHandle(handle)
                requests.put(None)

        channel=threading.Thread(target=transport,daemon=True)
        try:
            channel.start()
        except BaseException:
            K.CloseHandle(handle)
            raise
        # The worker waits until its thread handle is pinned. A native thread
        # ID alone can be reused after a disconnect.
        tid=K.OpenThread(1,False,channel.native_id)
        try:
            ensure(tid,"Lokaler Sitzungskanal kann nicht überwacht werden.")
            listening.set()
            emit(session_access.report(dict(session=token,stream=stream,idle_seconds=self.idle),self.access))
            sys.stdout.close()
            closing=False
            deadline=0
            while not self.stopped.is_set():
                try:message=requests.get(timeout=.06)
                except queue.Empty:
                    # Bound even the final ACK after the capture watchdog exited.
                    if writing.is_set() and time.monotonic()>=deadline:break
                    if not closing and not self.stopped.is_set():native("stats")
                    continue
                if message is None or self.stopped.is_set() or closing:break
                self.busy=True
                try:
                    req=json.loads(message)
                    closing=req["op"]=="stop"
                    # The caller may close its target as soon as stop is acknowledged.
                    if closing:self.close()
                    limit=response_limit(req)
                    out=pack({"stopped":True} if closing else self.dispatch(req),limit)
                except Exception as exc:
                    closing=self.event is None
                    out=pack({"error":str(exc)[:320]})
                finally:
                    self.until=time.monotonic()+self.idle
                    self.busy=False
                deadline=time.monotonic()+PIPE_REPLY_SECONDS
                writing.set()
                responses.put((out,closing))
        finally:
            shutdown.set()
            listening.set()
            responses.put(None)
            if tid:
                try:
                    for _ in range(5):
                        if not channel.is_alive():break
                        K.CancelSynchronousIo(tid)
                        channel.join(.04)
                finally:K.CloseHandle(tid)


def desktop_access():
    active=session_access.event_exists
    return {"controller_active":active(STOP),"readers_active":active(OBSERVERS_STOP)}


def stop():
    """CLI --all only. The session-scoped stop never signals either event."""
    sent=False
    for event_name in (STOP,OBSERVERS_STOP):
        event=K.OpenEventW(2,False,event_name)
        if event:
            try:
                ensure(K.SetEvent(event),"Stoppsignal fehlgeschlagen.")
                sent=True
            finally:K.CloseHandle(event)
    return {"stop_requested":True} if sent else {"stopped":False,"active":False}


def start(window,activate=False,native_only=False,idle_seconds=600,*,goal=None,success_label=None,
          model_watch=None,model_region=None,parallel=None,stagger_ms=None,latency_target_ms=None,assessments=None,
          simulation_rules=None,task_permissions=None,access="control",cursor_speed="balanced"):
    from skydive_pipeline.cursor_motion import preset
    preset(cursor_speed)
    session_access.select(access,activate,permissions=simulation_rules is not None or task_permissions is not None)
    engine.window_id(window)
    engine.number(idle_seconds,0,3600,"idle_seconds")
    # Keep agent prompts out of process command lines. Validate inside the worker too.
    ensure(isinstance(goal,str) and 1<=len(goal.strip())<=600 and len(goal)<=600,"Kurzes Auftragsziel (goal) erforderlich.")
    token=secrets.token_hex(12)
    context=pack({"goal":goal,"token":token,"access":access,"success_label":success_label,"model_watch":model_watch,"model_region":model_region,
                  "cursor_speed":cursor_speed,
                  "parallel":parallel,"stagger_ms":stagger_ms,"latency_target_ms":latency_target_ms,
                  "assessments":assessments,"simulation_rules":simulation_rules,"task_permissions":task_permissions})
    worker=Path(__file__).resolve().parents[1]/"pipeline-venv"/"Scripts"/"python.exe"
    if not worker.is_file():worker=Path(sys.executable)
    cmd=[str(worker),"-I","-B",str(Path(__file__).resolve()),"serve",window,"--idle",str(idle_seconds),"--report-owner"]
    if activate:cmd.append("--activate")
    if native_only:cmd.append("--native")
    process=subprocess.Popen(cmd,cwd=Path(__file__).resolve().parent,stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    with process.stdin:
        owner=session_end.read_owner(process)
        if activate:session_end.allow_focus(process,owner)
        process.stdin.write(context)
    response=process.stdout.readline(MAX+1)
    process.stdout.close()
    ensure(response,"Start der Sitzung fehlgeschlagen.")
    result=json.loads(response)
    if result.get("session")==token:session_end.remember(token,process,owner)
    return result


def main():
    if sys.argv[1:2] and sys.argv[1] in ("freefall","native","local-mcp","background","references","local-model","app","companion","indicator","update","pilot","live","dictate","studio","learn","lernmodus","memory","routines","launcher","shortcut"):
        from skyuse_companion import command
        raise SystemExit(command(Path(__file__).resolve().parents[1], sys.argv[1], sys.argv[2:]))
    parser=argparse.ArgumentParser(prog="skyuse")
    sub=parser.add_subparsers(dest="op",required=True)
    ls=sub.add_parser("windows")
    ls.add_argument("query",nargs="?",default="")
    ls.add_argument("--titles",action="store_true")
    sub.add_parser("status").add_argument("target",nargs="?")
    sub.add_parser("capabilities",help="Alle Werkzeuge und zulässigen Aktionen als JSON")
    halt=sub.add_parser("stop").add_mutually_exclusive_group(required=True)
    halt.add_argument("target",nargs="?")
    halt.add_argument("--all",action="store_true")
    for action in ("start","inspect","run","serve","observe"):
        p=sub.add_parser(action)
        p.add_argument("target")
        if action=="serve":p.add_argument("--report-owner",action="store_true",help=argparse.SUPPRESS)
        if action in ("start","run","serve"):p.add_argument("--activate",action="store_true")
        if action in ("start","serve"):
            p.add_argument("--native",action="store_true")
            p.add_argument("--idle",type=int,default=600)
        if action=="start":
            p.add_argument("--access",choices=session_access.MODES,default="control")
            p.add_argument("--cursor-speed",choices=("deliberate","balanced","fast"),default="balanced",
                           help="Zeigertempo für diese Sitzung. Pro Aktion mit speed anpassbar.")
            group=p.add_mutually_exclusive_group()
            group.add_argument("--model-watch")
            group.add_argument("--assessments",nargs="+")
            p.add_argument("--model-region",type=int,nargs=4)
            p.add_argument("--parallel",type=int)
            p.add_argument("--stagger-ms",type=int)
            p.add_argument("--latency-target-ms",type=int)
        if action in ("start","run","inspect"):
            p.add_argument("--goal",required=action=="start")
            p.add_argument("--success-label")
        if action=="observe":
            p.add_argument("--threshold",type=float,default=0.)
            p.add_argument("--after-frame",type=int)
            group=p.add_mutually_exclusive_group()
            group.add_argument("--assess")
            p.add_argument("--facts")
            group.add_argument("--assessments",nargs="+")
            p.add_argument("--verify-goal",action="store_true")
            p.add_argument("--timeout",type=int,default=30000)
            p.add_argument("--region",type=int,nargs=4)
        if action=="inspect":
            p.add_argument("--ocr",action="store_true")
            p.add_argument("--region",type=int,nargs=4)
            p.add_argument("--match")
        if action=="run":
            p.add_argument("--apply",action="store_true")
            p.add_argument("--guard-region",type=int,nargs=4,metavar=("X","Y","W","H"),
                           help="Lokalen Kontrollbereich vor jeder Eingabe prüfen und bei Änderung stoppen.")
            p.add_argument("--goal-region",type=int,nargs=4,metavar=("X","Y","W","H"),
                           help="Prüft success_label nach dem Plan lokal in der laufenden Sitzung.")
            p.add_argument("--plan",help="JSON array, otherwise read UTF-8 from stdin.")
        if action=="serve":p.add_argument("token",nargs="?",help=argparse.SUPPRESS)
    demo_parser=sub.add_parser("demo")
    demo_parser.add_argument("--apply",action="store_true")
    demo_parser.add_argument("--quick",action="store_true",help="Kurzer Maustest im eigenen Fenster ohne Modellstart")
    a=parser.parse_args()
    if a.op=="windows":return {"windows":windows(a.query,a.titles)}
    if a.op=="demo":
        from demo import demo
        return demo(a.apply,quick=a.quick)
    if a.op=="capabilities":
        from skytools import TOOLS,VERSION
        return {"version":VERSION,"tools":TOOLS}
    if a.op=="status" and not a.target:
        from skytools import invoke
        return invoke("skyuse_status",{})
    if a.op=="stop" and a.all:return stop()
    if a.op=="start":
        return start(a.target,a.activate,a.native,a.idle,goal=a.goal,success_label=a.success_label,access=a.access,
                     cursor_speed=a.cursor_speed,model_watch=a.model_watch,model_region=a.model_region,parallel=a.parallel,
                     stagger_ms=a.stagger_ms,latency_target_ms=a.latency_target_ms,assessments=a.assessments)
    if a.op=="observe":
        args={"op":"observe","timeout_ms":a.timeout,"threshold":a.threshold,"region":a.region,
              "assess":a.assess,"facts":a.facts,"assessments":a.assessments,"verify_goal":a.verify_goal,"after_frame":a.after_frame}
        return client(a.target,{k:v for k,v in args.items() if v is not None})
    if a.op in ("status","stop"):
        return client(a.target,{"op":"stats" if a.op=="status" else "stop"})
    if a.op=="run":
        source=a.plan if a.plan else sys.stdin.buffer.read(MAX+1).decode("utf-8-sig")
        ensure(len(source)<=MAX,"Auftrag zu lang.")
        req={"op":"run","plan":json.loads(source),"apply":a.apply}
        if a.goal_region is not None or a.guard_region is not None:
            from skydive_pipeline.feedback import validate_options
            if a.goal_region is not None:
                ensure("." not in a.target and not a.success_label,
                       "Für --goal-region die Sitzung mit hinterlegtem --success-label angeben.")
                req.update(op="run_feedback",goal_region=a.goal_region)
            if a.guard_region is not None:
                req.update(op="run_guarded",guard_region=a.guard_region)
            validate_options(req)
        ensure(not a.activate or a.apply,"Aktivierung bei run erfordert --apply.")
    elif a.op=="inspect":
        req={"op":"inspect","region":a.region,"ocr":a.ocr,"match":a.match}
    if a.op!="serve" and "." not in a.target:
        ensure(not getattr(a,"activate",False),"Sitzungsfenster bereits festgelegt.")
        return client(a.target,req)
    s=Session()
    try:
        if a.op=="serve":
            if a.report_owner:print("skyuse-owner",os.getpid(),flush=True)
            context=json.loads(sys.stdin.buffer.read(MAX+1))
            a.token=context.get("token",a.token)  # 4.0 launchers passed it as a positional argument.
            pipe_name(a.token)
        else:
            context={"goal":a.goal,"success_label":a.success_label}
        stream=s.open(a.target,getattr(a,"activate",False),a.op=="serve" and not a.native,getattr(a,"idle",600),
                      goal=context["goal"],success_label=context.get("success_label"),
                      cursor_speed=context.get("cursor_speed","balanced"),
                      model_watch=context.get("model_watch"),model_region=context.get("model_region"),
                      parallel=context.get("parallel"),stagger_ms=context.get("stagger_ms"),
                      latency_target_ms=context.get("latency_target_ms"),assessments=context.get("assessments"),
                      simulation_rules=context.get("simulation_rules"),task_permissions=context.get("task_permissions"),
                      access=context.get("access","control"))
        if a.op=="serve":
            try:
                s.serve(a.token,stream)
            except RuntimeError as exc:
                reason=session_end.classify(str(exc))
                if reason is None:raise
                s.end_reason=reason
            if s.end_reason is not None:raise SystemExit(int(s.end_reason))
            return
        return s.dispatch(req)
    finally:
        s.close()


if __name__=="__main__":
    try:
        result=main()
        if result is not None:
            emit(result)
            if "error" in result:sys.exit(1)
    except Exception as exc:
        if not sys.stdout.closed:emit({"error":str(exc)[:400]})
        sys.exit(1)
