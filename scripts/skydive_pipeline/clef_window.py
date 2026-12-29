"""On-demand Clef search in one foreground window. No coordinates from the model."""
from dataclasses import dataclass, field
from math import isfinite
from time import perf_counter as clock

from PIL import Image, ImageChops

from . import clef_layout as layout
from . import clef_pixels as pixels
from . import clef_vision as visual
from .clef_pixels import require
from .frames import RegionStream

VIA = "clef_window"
MAX_STEPS = 8


def validate(step):
    require(set(step)<={"action","via","target","expect"} and step.get("via")==VIA
            and step.get("action")=="click","Fenstersuche erlaubt nur Bildklicks ohne Koordinaten.")
    for key in ("target","expect") if "expect" in step else ("target",):
        value = step.get(key)
        require(type(value) is str and value.isprintable() and 0<len(value.strip())
                and len(value)<=200, "Kurze sichtbare Zielbeschreibung erforderlich.")


def check_plan(plan, apply):
    require(1<=len(plan)<=MAX_STEPS, "Bis zu acht Bildklicks pro Fensterfolge.")
    for s in plan:
        validate(s)
    require(not any("expect" in step for step in plan[:-1]),
            "Nur der letzte Klick erhält expect. Jeder Zwischenschritt erwartet das nächste neue Ziel.")
    require(not apply or "expect" in plan[-1],"Ein neues sichtbares Abschlussmerkmal in expect angeben.")
    order = [s["target"].strip().casefold() for s in plan]
    if "expect" in plan[-1]:
        order.append(plan[-1]["expect"].strip().casefold())
    require(len(order)==len(set(order)), "Bildfolge ohne wiederholte Ziele angeben.")


@dataclass
class Match:
    image: Image.Image
    boxes: list
    box: tuple
    stamp: float
    frame: int
    meta: dict
    signatures: dict = field(default_factory=dict,repr=False)
    review_pixels: bytes | None = field(default=None,repr=False,compare=False)


class WindowFlow:
    """The next new target doubles as positive visual evidence for the preceding action."""

    def __init__(self, host, head, plan):
        self.host, self.head, self.plan = host, head, plan
        self.task = host.task
        self.endpoint = visual.binding(self.task.settings)
        self.index = 0
        self.pending = None
        self.width,self.height = head["bounds"][2:]
        self.view = RegionStream(host.dll,head["generation"],[0,0,self.width,self.height],
                                 layout.size_for(self.width,self.height))

    def guard(self, stamp=None):
        host = self.host
        if host.dll.sky_watch(0):
            raise RuntimeError("Manuelle Übernahme oder Stopp.")
        state = host.native("stats")
        require(state["foreground"] and all(state[k]==self.head[k]
                for k in ("window","bounds","dpi","generation")), "Fenster oder Bildstrom verändert.")
        if stamp is not None:
            require(clock()-stamp <= .450, "Fensterentscheidung veraltet. Keine weitere Eingabe.")

    def binding(self):
        require(visual.binding(self.task.settings).identity()==self.endpoint.identity(),
                "Lokale Clef-Verbindung verändert. Sitzung beenden.")

    def capture(self, after=0, *, with_layout=False, retain=False, review=None):
        self.view.frame = after
        mask = None
        if with_layout and getattr(self.view,"next_layout",None) is not None:
            frame = self.view.next_layout()
            if frame is None:
                return None
            buf,mask = frame
        else:
            buf = self.view.next()
        if buf is None:
            return None
        age = self.view.age_ms
        require(isfinite(age) and age>=0,"Ungültiges Bildalter.")
        stamp = clock()-age/1000
        # Compare every byte, including the last pixel. Never trust a frame
        # number, a digest or the identity of a recycled stream buffer.
        packed = type(buf) in (bytes,bytearray) and len(buf)==4*self.view.size[0]*self.view.size[1]
        if (packed and review is not None and review.image.size==self.view.size
                and review.review_pixels is not None and buf==review.review_pixels):
            return review.image,self.view.frame,stamp
        saved = None
        if retain and packed:
            if getattr(self.view,"layout_path",None)=="d3d11_fused":
                # The combined shader stores its mask in X. The independent
                # color read uses 255 there. No B, G or R byte is altered.
                copy = bytearray(buf)
                copy[3::4] = b"\xff"*(len(copy)//4)
                buf = copy
            saved = buf = bytes(buf)
        image = Image.frombytes("RGB",self.view.size,buf,"raw","BGRX")
        if with_layout:
            if retain:
                return image,self.view.frame,stamp,mask,saved
            return image,self.view.frame,stamp,mask
        return image,self.view.frame,stamp

    def find(self, target, previous=None, after=0):
        started = clock()
        base = previous.image if previous else None
        old = previous.signatures if previous else {}
        if previous and not old:
            old = {b:layout.signature(base,b) for b in previous.boxes}
        with self.task.inference:
            self.guard()
            self.binding()
            self.host.notice("decision",1)
            while True:
                self.guard()
                require(clock()-started<1.2,"Kein neues Bildziel nach der Eingabe.")
                sample = self.capture(after,with_layout=True,retain=True)
                if sample is None:
                    continue
                image,seq,stamp,mask,saved = sample
                require(seq>after,"Kein neuer Aufnahmezeitpunkt.")
                after = seq
                self.guard(stamp)
                boxes = layout.detect(image,mask=mask)
                unchanged = set()
                candidates = layout.items(image,boxes,base,unchanged=unchanged)
                if candidates or base is None:
                    break
            require(candidates,"Keine visuell trennbaren Bedienelemente im Fenster.")
            box,meta = layout.locate(self.task,target,image,candidates,lambda:self.guard(stamp))
            # Only exact per-pixel equality permits reusing a thumbnail.
            # Points, match decisions and confidence always come from this frame.
            reused = {b:old[b] for b in unchanged if b in old}
            signatures = layout.unique(image,box,boxes,old.values(),reused=reused)
            self.guard(stamp)
        x,y = pixels.center(box)
        pt = [int(x*self.width/image.width),int(y*self.height/image.height)]
        meta.update(source="window_pixels",via=VIA,model=visual.MODEL,model_input="image",
                    point=pt,vision_frame=seq,window_items=len(boxes),candidates=len(candidates),
                    search_size=list(image.size),vision_select_ms=self.host.timing(stamp))
        if mask is not None:
            meta["layout_compute"] = self.view.layout_path
        return Match(image,boxes,box,stamp,seq,meta,signatures,saved)

    def verify(self, match):
        self.guard(match.stamp)
        sample = self.capture(review=match)
        require(sample is not None,"Kein aktuelles Kontrollbild.")
        current,number,stamp = sample
        require(number>=match.frame and stamp>=match.stamp-.004,"Veraltetes Kontrollbild.")
        if current is match.image:
            self.binding()
            self.guard(match.stamp)
            return number
        area = layout.expand(match.box,match.image.size)
        delta = ImageChops.difference(match.image.crop(area),current.crop(area))
        require(not delta.getbbox(),"Bildziel hat sich verändert.")
        # Also reject displaced controls, overlays and duplicates outside the target.
        if ImageChops.difference(match.image,current).getbbox():
            boxes = layout.detect(current)
            require(boxes==match.boxes,"Fensteraufbau verändert.")
            layout.unique(current,match.box,boxes,[])
        self.binding()
        self.guard(match.stamp)
        return number

    def step(self, step, apply):
        i = self.index
        require(i<len(self.plan) and step==self.plan[i],"Bildfolge verändert.")
        host = self.host
        began = clock()
        match,self.pending = self.pending,None
        if i==0:
            match = self.find(step["target"])
        require(match is not None, "Vorherige Bildwirkung fehlt.")
        meta = dict(match.meta,action="click",applied=False,step=i+1,
                    reused_confirmation=i>0)
        meta["checked_frame"] = self.verify(match)
        if not apply:
            return dict(meta,deferred_steps=len(self.plan)-1,elapsed_ms=host.timing(began))
        point = tuple(meta["point"])
        deadline = visual.repeat_deadline(getattr(self.task,"last_visual_click",None),self.head,point,
                                         (host.U.GetSystemMetrics(36),host.U.GetSystemMetrics(37)))
        fresh = lambda:self.guard(match.stamp)
        if deadline>clock():
            visual.wait_until(deadline,fresh)
        meta["moves"] = pixels.move(host,self.head,point,fresh,match.stamp+.450-clock())
        meta["checked_frame"] = self.verify(match)
        fresh()
        match.review_pixels = None
        meta["vision_to_input_ms"] = host.timing(match.stamp)
        receipt = host.native("send",kind="click",x=point[0],y=point[1])
        self.task.last_visual_click = (self.head["window"],self.head["generation"],point,None,
                                       clock()+host.U.GetDoubleClickTime()/1000+.016)
        meta.update(applied=True,input_frame=receipt["input_frame"])
        self.index += 1
        more = self.index<len(self.plan)
        target = self.plan[self.index]["target"] if more else step["expect"]
        try:
            proof = self.find(target,match,receipt["input_frame"])
            self.verify(proof)
            meta.update(effect="next_target" if more else "expected_visual",
                        effect_frame=proof.frame,effect_confidence=proof.meta["confidence"],
                        effect_decision_ms=proof.meta["decision_ms"],
                        effect_model_calls=proof.meta["model_calls"],
                        vision_to_confirmation_ms=host.timing(match.stamp))
            if more:
                self.pending = proof
        except (RuntimeError, ValueError, OSError, KeyError, TypeError) as err:
            # Preserve the input receipt even when the visual follow-up fails.
            meta["effect_error"] = str(err) or "Bildwirkung nicht bestätigt."
        meta["elapsed_ms"] = host.timing(began)
        return meta
