"""Continuously evaluate the latest foreground pixels without queuing images."""
import threading
from time import perf_counter as clock

from .frames import RegionStream
from .connection import assert_current, BindingChanged, require_input
from .task import clean_text,clean_proposals
from .inference import FramePool,check_schedule


class Advice(FramePool):
    thumbnail=None

    def infer(self,jpeg,state):
        if isinstance(self.options,list):answer=self.task.assess_many(jpeg,self.options)
        else:answer=self.task.assess(jpeg,self.options)
        return answer,answer.get("elapsed_ms",0)


class DecisionStream:
    """Optional live model advice. No input channel and no screen persistence."""
    def __init__(self, dll, task, stats, question, region, foreground, *,
                 parallel=1,stagger_ms=0,latency_target_ms=None):
        require_input(task.settings,"image")
        self.remote=getattr(task.settings.decision,"remote",False)
        check_schedule(parallel,stagger_ms,latency_target_ms,self.remote)
        self.schedule=dict(parallel=parallel,stagger_ms=stagger_ms,latency_target_ms=latency_target_ms)
        self.pool=None
        self.dll, self.task, self.foreground = dll, task, foreground
        if isinstance(question,list):
            if self.remote:raise ValueError("Mehrfachbewertung nur für lokale Dienste.")
            self.question=clean_proposals(question)
        else:self.question=clean_text(question,250)
        self.initial = stats["window"]
        self.region = region
        if region is None and self.remote:
            raise ValueError("Für externe Bildanalyse ist model_region erforderlich.")
        self.closed = threading.Event()
        self.lock = threading.Lock()
        self.source = None
        self.count = 0
        self._attach(stats)
        self.worker = threading.Thread(target=self._pump, name="SkyUse-live-decision",daemon=True)
        self.worker.start()

    def _attach(self, stats):
        with self.lock:
            self.result = None
            self.source = None
            self.state = "warming"
            screen = getattr(type(self.dll), "is_screen", False) is True
            if (screen != (stats.get("is_screen") is True) or screen and (
                    self.remote or stats.get("read_only") is not True or stats.get("input") is not False
                    or stats["window"] != self.initial or self.dll.source != self.initial)):
                raise ValueError("Bildschirmbeobachtung benötigt eine lokale, schreibgeschützte Quelle.")
            if self.region is not None and stats["window"] != self.initial:
                self.state = "outside_region"
                return
            w,h = stats["bounds"][2:]
            roi = self.region if self.region is not None else (0,0,w,h)
            if (not isinstance(roi,(list,tuple)) or len(roi)!=4 or any(type(v)!=int for v in roi)
                    or roi[0]+roi[2]>w or roi[1]+roi[3]>h):
                raise ValueError("Modellausschnitt liegt außerhalb des Fensters.")
            factor = min(1.,768/max(roi[2],roi[3],1))
            size = tuple(max(4,round(v*factor)) for v in roi[2:])
            stream = RegionStream(self.dll,stats["generation"],roi,size)
            # Screen scopes have no HWND. Compare the opaque selection itself.
            identity = self.initial if screen else int(stats["window"].split(".")[0])
            self.source = (stream,identity)

    def switch(self, stats):
        self._attach(stats)

    def report(self):
        with self.lock:
            r = dict(state=self.state,processed=self.count,model=self.task.settings.decision.model,advisory=True)
            try:assert_current(self.task.settings.decision)
            except BindingChanged:
                r["state"]="unavailable"
                return r
            if self.pool:r["requests"]=self.pool.report()
            if self.task.control_running.is_set():r["state"]="paused"
            elif self.source and self.foreground()!=self.source[1]:
                r["state"]="background"
            elif self.result:
                value, at = self.result
                r["latest"] = dict(value,age_ms=round((clock()-at)*1000,1))
                if r["latest"]["age_ms"]>1500:r["state"]="stale"
            return r

    def stop(self):
        self.closed.set()
        self.worker.join(.2)

    def _valid(self, source):
        return (not self.closed.is_set() and not self.task.control_running.is_set()
                and self.source is source and not self.dll.sky_watch(0))

    def _run(self,source):
        stream,hwnd=source
        def visible():
            return self._valid(source) and self.foreground()==hwnd
        pool=Advice(self.task,self.question,visible,self.remote,**self.schedule)
        self.pool=pool
        last=-1
        try:
            while visible():
                if pool.error:raise RuntimeError(pool.error)
                result=pool.result
                if result and result[1]>last:
                    captured,last,answer,_=result
                    with self.lock:
                        if not visible():return
                        self.state="live"
                        self.count+=1
                        self.result=(dict(answer,frame=last,generation=stream.generation),captured)
                if stream.next() is None or not 0<=stream.age_ms<=250:continue
                pool.offer(stream,clock()-stream.age_ms/1000,{})
        finally:
            pool.close()
            with self.lock:
                self.pool=None
                if self.source is source:
                    self.result=None
                    self.state="paused" if self.task.control_running.is_set() else "background"

    def _pump(self):
        while not self.closed.is_set():
            source=self.source
            if not source or not self._valid(source):
                self.closed.wait(.06)
                continue
            stream,hwnd=source
            if self.foreground()!=hwnd:
                with self.lock:
                    if source is self.source:
                        self.state,self.result="background",None
                self.closed.wait(.08)
                continue
            try:
                assert_current(self.task.settings.decision)
                self._run(source)
            except BindingChanged:
                with self.lock:
                    self.state,self.result="unavailable",None
                return
            except (OSError,ValueError,RuntimeError,TypeError,KeyError):
                with self.lock:
                    if self.source is source:
                        self.state="unavailable"
                        self.result=None
                # A failed local endpoint must not create a request storm.
                if self.closed.wait(2):return
