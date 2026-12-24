"""Shared admission and ordering of local model work for watch and control."""
from contextlib import nullcontext
import io
import math
import threading
from time import perf_counter as clock
from PIL import Image

from .transport import remote_region


class ConcurrencyWindow:
    """Keep spare capacity for bursts. Grow only on fresh completions, shrink on slow ones."""
    def __init__(self,ceiling,target_ms=None):
        if target_ms is not None and (type(target_ms) is not int or not 50<=target_ms<=3000):
            raise ValueError("Ungültiges Latenzziel.")
        self.ceiling,self.target=ceiling,target_ms
        self.limit=ceiling if target_ms is None else 1
        self.after=-1
        self.fast=self.increases=self.reductions=0
        self.backoff=0

    def feedback(self,frame,sent_frame,age_ms):
        # Calls launched before a resize must not train the new window.
        if self.target is None or frame<=self.after:return
        if age_ms>self.target:
            self.fast=0
            if self.limit==1:return
            self.limit=max(1,int(self.limit*self.target/age_ms))
            self.reductions+=1
            self.backoff=min(32,4*self.reductions)
        elif age_ms<.72*self.target and self.limit<self.ceiling:
            self.fast+=1
            if self.fast<max(2,self.limit)+self.backoff:return
            self.limit+=1
            self.increases+=1
            self.backoff=0
            self.fast=0
        else:
            self.fast=0
            return
        self.after=sent_frame


def check_schedule(parallel,stagger_ms,latency_target_ms,remote):
    if type(parallel) is not int or not 1<=parallel<=16 or remote and parallel!=1:
        raise ValueError("parallel erlaubt 1 bis 16 lokale Anfragen oder eine externe Anfrage.")
    if type(stagger_ms) is not int or not 0<=stagger_ms<=3000:
        raise ValueError("stagger_ms muss zwischen 0 und 3000 liegen.")
    return ConcurrencyWindow(parallel,latency_target_ms)


def live_schedule(settings,parallel=None,stagger_ms=None,latency_target_ms=None,*,expiry=None):
    """Use a model's defaults only in the absence of an explicit schedule."""
    defaults=getattr(settings,"live",None)
    if defaults is not None and parallel is None and stagger_ms is None and latency_target_ms is None:
        parallel,stagger_ms,latency_target_ms=defaults.parallel,defaults.stagger_ms,defaults.latency_target_ms
        if expiry is not None and latency_target_ms is not None:
            latency_target_ms=min(expiry,latency_target_ms)
    if parallel is None:parallel=1
    if stagger_ms is None:stagger_ms=0
    check_schedule(parallel,stagger_ms,latency_target_ms,getattr(getattr(settings,"decision",settings),"remote",False))
    if expiry is not None and latency_target_ms is not None and latency_target_ms>expiry:
        raise ValueError("latency_target_ms darf max_age_ms nicht übersteigen.")
    return dict(parallel=parallel,stagger_ms=stagger_ms,latency_target_ms=latency_target_ms)


class FramePool:
    """Bounded live inference. A busy lane skips frames, it never queues them."""
    needs_pixels=True
    def __init__(self,task,options,valid,remote=False,parallel=1,stagger_ms=0,latency_target_ms=None):
        self.window=check_schedule(parallel,stagger_ms,latency_target_ms,remote)
        self.task,self.options,self.valid,self.remote=task,options,valid,remote
        self.result=self.error=None
        self.stopped=False
        self.stagger=stagger_ms/1000
        self.last_sent=-math.inf
        self.sent_frame=self.published=-1
        self.discarded=self.submitted=self.max_active=0
        self.lock=threading.Lock()
        self.pending=[threading.Event() for _ in range(parallel)]
        self.jobs=[None]*parallel
        self.closed=threading.Event()
        self.workers=[threading.Thread(target=self.pump,args=(i,),name=f"SkyUse-decision-{i}",daemon=True)
                      for i in range(parallel)]
        for worker in self.workers:worker.start()

    def infer(self,jpeg,state):
        raise NotImplementedError

    def offer(self,source,at,context):
        now=clock()
        if (self.closed.is_set() or self.error or self.stopped or self.sent_frame>=source.frame or now-self.last_sent<self.stagger
                or not self.valid()):return
        with self.lock:
            if self.closed.is_set() or self.stopped or self.error or self.sent_frame>=source.frame:return
            if len(self.jobs)-self.jobs.count(None)>=self.window.limit:return
            lane=next((i for i,v in enumerate(self.jobs) if v is None and not self.task.lanes[i].locked()),None)
            if lane is None:return
            self.jobs[lane]=(source.size,bytes(source.pixels) if self.needs_pixels else None,at,source.frame,dict(context))
            self.submitted+=1
            self.max_active=max(self.max_active,len(self.jobs)-self.jobs.count(None))
            self.last_sent,self.sent_frame=now,source.frame
            self.pending[lane].set()

    def pump(self,lane):
        event=self.pending[lane]
        while event.wait():
            if self.closed.is_set():return
            event.clear()
            size,pixels,at,frame,state=self.jobs[lane]
            try:
                data=None
                if pixels is not None:
                    im=Image.frombuffer("RGB",size,pixels,"raw","BGRX",0,1)
                    if self.thumbnail:im.thumbnail(self.thumbnail,Image.Resampling.BILINEAR)
                    buf=io.BytesIO()
                    im.save(buf,format="JPEG",quality=87)
                    data=buf.getvalue()
                # Prevent a previous block's pending inference from filling
                # another server slot while the current block starts.
                with self.task.lanes[lane], remote_region() if self.remote else nullcontext():
                    if self.closed.is_set() or self.stopped or self.error:return
                    if not self.valid():continue
                    if clock()-at>.25:continue
                    answer,elapsed=self.infer(data,state)
                if self.closed.is_set():return
                if not self.valid():continue
                with self.lock:
                    if self.closed.is_set() or self.stopped or self.error:return
                    if frame>self.published:
                        self.window.feedback(frame,self.sent_frame,(clock()-at)*1000)
                        self.published=frame
                        self.result=(at,frame,answer,elapsed)
                        self.stopped=answer.get("choice") in ("STOP","SAFETY_BLOCK")
                    else:self.discarded+=1
            except Exception:
                with self.lock:
                    if self.closed.is_set() or self.stopped or self.error:return
                    if not self.valid():continue
                    if frame>self.published:
                        self.published=frame
                        self.result=None
                        check="skyuse check" if self.needs_pixels else "skyuse check --motion"
                        self.error=f"Modellantwort fehlt oder ist ungültig. Anschluss mit {check} prüfen."
                        return
                    self.discarded+=1
            finally:
                with self.lock:self.jobs[lane]=None
                del pixels
                im=buf=data=None

    def close(self):
        with self.lock:self.closed.set()
        for event in self.pending:event.set()
        deadline=clock()+.08
        for worker in self.workers:worker.join(max(0,deadline-clock()))

    def report(self):
        return {"parallel":len(self.jobs),"sent":self.submitted,"max_active":self.max_active,
                "latency_target_ms":self.window.target,"limit_at_end":self.window.limit,
                "increases":self.window.increases,"reductions":self.window.reductions,
                "older_discarded":self.discarded,"stagger_ms":round(1000*self.stagger)}
