"""Follow the unique visible branch of a client's authorized OCR click plan.

A plan is a menu of alternatives. It is not a script to replay. All recognition
stays in a single foreground crop. No suggestion or inferred action is added.
"""
from time import perf_counter as clock
from .anchors import normalized
from .feedback import identity, inside, invalid_dimensions
from .simulation import ticket
from risk import category


def require(ok, message="Ungültiger Zielpfad."):
    if not ok:
        raise ValueError(message)


def alternatives(req):
    require(set(req)<= {"op","session","plan","route_by_label","apply","goal_region"}
            and req.get("route_by_label") is True and req.get("apply") is True)
    plan=req.get("plan")
    roi=req.get("goal_region")
    require(type(plan) is list and 1<=len(plan)<=32 and type(roi) is list and len(roi)==4
            and not invalid_dimensions(roi) and roi[2]*roi[3]<=1_000_000,
            "Zielpfad erfordert 1–32 Alternativen und eine kleine goal_region.")
    out={}
    for pos,item in enumerate(plan,1):
        require(type(item) is dict and set(item)<={"action","via","target","context"}
                and item.get("action")=="click" and item.get("via","ocr")=="ocr")
        text=item.get("target")
        require(type(text) is str and text.isprintable() and text.strip() and len(text)<=200)
        name=normalized(text)
        require(name not in out,"Jede Alternative muss eine eigene Beschriftung haben.")
        effect=category(text)
        require(effect!="system" and bool(effect)==("context" in item)
                and (not effect or type(item["context"]) is str),
                "Kritische Alternative benötigt den ausdrücklich freigegebenen Kontext.")
        out[name]=(pos,text,item.get("context"))
    return out


class RouteStop(ValueError):
    def __init__(self,reason):
        self.reason=reason
        super().__init__("Zielpfad gestoppt. Zustand prüfen, keine Eingabe wiederholen.")


class Route:
    def __init__(self,req,task,state,scan,advance,stopped):
        self.options=alternatives(req)
        require(task and task.success,"Zielpfad erfordert ein success_label beim Sitzungsstart.")
        self.goal=normalized(task.success)
        require(self.goal not in self.options,"Das Ziel darf keine Klickalternative sein.")
        self.task,self.state,self.scan=task,state,scan
        self.advance,self.stopped=advance,stopped
        self.box=req["goal_region"]
        self.binding=identity(state())
        size=self.binding[2][2:]
        require(tuple(self.box[2:])!=size and inside(self.box,(0,0,*size)))
        for _,target,context in self.options.values():
            if context is not None:
                require(task.simulation is not None,"Keine Auftragsfreigabe für diese Alternative.")
                task.simulation.authorize_pair(target,context)
        self.selected=None
        self.seen=set()
        self.frame=0
        self.scans=0

    def current(self):
        if self.stopped():
            raise RuntimeError("Manuelle Übernahme oder Stopp.")
        state=self.state()
        if identity(state)!=self.binding:
            raise RouteStop("window_changed")
        return state

    def choose(self,rows):
        hits=[]
        goals=[]
        for row in rows:
            key=normalized(row["label"])
            if key==self.goal:goals.append((key,row))
            elif key in self.options:hits.append((key,row))
        candidates=goals or hits
        if not candidates:return None,None
        if len(candidates)!=1:raise RouteStop("ambiguous")
        key,row=candidates[0]
        if not row.get("confidence",100)>=80 or not inside(row["box"],self.box):
            raise RouteStop("uncertain")
        return key,row

    def recheck(self,rows):
        # Called inside the input backend on its own pinned OCR image.
        self.current()
        key,_=self.choose(rows)
        if key is None or key!=self.selected or key in self.seen:
            raise RouteStop("changed")

    def next(self,after):
        deadline=clock()+1.5
        last=after
        while clock()<deadline:
            now=self.current()["frames"]
            if now<=last:
                self.advance(last,max(.001,min(.05,deadline-clock())))
                continue
            rows,frame=self.scan(self.box,"ocr")
            self.scans+=1
            if type(frame) is not int or frame<now or frame>self.current()["frames"]:
                raise RouteStop("stale")
            self.frame=last=frame
            key,hit=self.choose(rows)
            if clock()>deadline:break
            if key==self.goal:return None
            if key in self.seen:
                if key!=self.selected:raise RouteStop("cycle")
                continue # Old screen during repaint. Never click the same state twice.
            if key is None:continue
            self.selected=key
            pos,text,context=self.options[key]
            anchor=self.task.anchors.issue(self.current(),[hit],"ocr",self.box)[0]["anchor"]
            step=dict(action="click",via="ocr",target=text,anchor=anchor)
            permit=None
            if context is not None:
                permit=ticket(self.task,dict(plan=[step],apply=True,task_click=True,context=context))
            return pos,step,permit
        self.current()
        raise RouteStop("no_progress")

    def follow(self,arm,send):
        steps=[]
        result=dict(steps=steps,goal_reached=False,route_by_label=True)
        try:
            with arm():
                after=0
                while True:
                    choice=self.next(after)
                    if choice is None:
                        result.update(stream=self.current(),goal_reached=True,
                            verification=dict(source="ocr",matched=True,matches=1,frame=self.frame),
                            feedback=dict(state="matched",checks=self.scans),
                            next="Erfolgsbeschriftung sichtbar. Eigene Sitzung beenden.")
                        return result
                    pos,step,permit=choice
                    receipt=send(step,permit,self)
                    receipt.pop("label",None)
                    receipt["route_choice"]=pos
                    steps.append(receipt)
                    self.task.progress([receipt])
                    self.seen.add(self.selected)
                    after=max(self.frame,receipt["input_frame"])
        except Exception as exc:
            code="route_"+exc.reason if isinstance(exc,RouteStop) else "route_interrupted"
            result.update(error=str(exc)[:240],code=code,stopped=True,
                          check_effect_before_retry=True,feedback=dict(state="unverified",checks=self.scans),
                          next="Wirkung der protokollierten Schritte prüfen. Keinen Plan wiederholen.")
            return result
