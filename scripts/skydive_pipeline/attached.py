"""Use the current capture, input guards, stop event and goal for a pipeline step."""
import engine

from .native import Native
from .observer import Observer
from .pipeline import Pipeline
from .safety import windows_confirmation
from .types import Snapshot


class AttachedNative(Native):
    def open(self,window,activate=False):
        self.check()
        stats=engine.native("stats")
        if stats["window"]!=window or (activate and not stats["foreground"]):
            raise RuntimeError("Aktuelles Fenster prüfen und bei Bedarf focus verwenden.")
        self.opened=True
        return stats

    def call(self, cmd, **args):
        return engine.native(cmd,**args)

    def activity(self,name):
        engine.notice(name)

    def close(self):
        if self.opened:
            self.opened=False
            engine.native("disarm")
            if not engine.dll.sky_watch(0):
                engine.native("forget")


class AttachedObserver(Observer):
    def __init__(self,native):
        self.native=native

    def start(self):
        return self

    def snapshot(self,after=0,timeout=3,generation=None):
        self.native.check()
        gen=generation or engine.native("stats")["generation"]
        event=engine.live.wait(gen,after=after,timeout=timeout)
        self.native.check()
        return Snapshot(event["frame"],gen,event["change"]) if event else None

    def close(self):
        pass


def run_attached(req):
    task=engine.task
    if not task or not engine.live:
        raise ValueError("Sitzung mit Auftragsziel und aktivem Bildstrom erforderlich.")
    if type(req.get("apply",False)) is not bool or type(req.get("interactive_approval",False)) is not bool:
        raise ValueError("Ungültige Eingabefreigabe.")
    if req.get("goal") is not None or req.get("window") is not None:
        raise ValueError("Fenster und Ziel sind bereits in der Sitzung festgelegt.")
    stats=engine.native("stats")
    if req.get("apply") and not stats["foreground"]:
        return {"error":"Zielfenster im Hintergrund.","code":"focus_required","stream":stats,"steps":[]}
    confirm=windows_confirmation if req.get("interactive_approval") else None
    owner=AttachedNative(task.settings.appearance)
    pipeline=Pipeline(task.settings,owner,confirm,AttachedObserver,task=task)
    result=pipeline.run(stats["window"],task.goal,req.get("steps"),req.get("apply",False))
    if not engine.dll.sky_watch(0):
        result["stream"]=engine.describe()
    return result
