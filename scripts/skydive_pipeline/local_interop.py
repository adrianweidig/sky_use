"""Guarded in-process interoperability for an existing SkyUse session owner.

No transport, account, global window discovery or session lookup. A remote
record can never grant access, spend an approval or clear an operating-system
guard. The owner chooses the region and authorizes actions out of band.
"""
from __future__ import annotations

import base64
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from functools import wraps
import threading
import time

from .annotations import ANNOTATIONS, Canvases, identifier, point, points, require, text
from .command_updates import KEYBOARD, POINTER, TASKS, Updates, copy_value
from .task_workspace import TaskQueue
from .local_events import Receipts
from .cursor_motion import validate_speed
from .input_review import Stop
from .preview_target import open_image
from .session_access import require_access


@dataclass(frozen=True)
class Delivery:
    """Local timing and frame boundaries. No target, text, coordinates or image."""
    generation: int
    review_frame: int
    input_frame: int
    review_ms: float
    execution_ms: float
    observed_frame: int | None = None
    observation_ms: float | None = None


@dataclass(frozen=True)
class Picture:
    frame: int
    stamp_ms: int
    size: tuple[int,int]
    jpeg: bytes = field(repr=False)

    def outline(self):
        """Return a high-contrast mask of this already-delivered image only."""
        from .image_compute import edges
        with open_image(self.jpeg) as image:
            require(image.size==self.size,"incorrect_shape")
            return edges(image)

    def layout(self):
        """Visual candidates in preview coordinates, never input authorization."""
        from .clef_layout import detect
        with open_image(self.jpeg) as image:
            require(image.size==self.size,"incorrect_shape")
            return tuple(detect(image))


@dataclass(frozen=True)
class Intent:
    """Visible to the trusted reviewer only. No anchor, window or session token."""
    command_id: str
    frame: int
    kind: str
    action: dict = field(repr=False)


@dataclass(frozen=True)
class Calibration:
    """Signed source units for one upward or rightward notch."""
    up: int | None = None
    right: int | None = None

    def ticks(self, dx, dy):
        require(type(dx) is int and type(dy) is int and bool(dx)!=bool(dy),"ambiguous_scroll")
        unit=self.up if dy else self.right
        delta=dy if dy else dx
        require(type(unit) is int and 0<abs(unit)<=2**31 and delta%unit==0 and
                0<abs(delta//unit)<=12,"uncalibrated_scroll")
        return ("wheel" if dy else "hwheel"),delta//unit


def _keys(command, required, optional=()):
    require(set(required)<=command.keys()<=set(required)|set(optional)|{"type"},"invalid_command_fields")


def input_action(command, size, calibration, label=None, *, origin=None):
    """Build a bounded SkyUse step. The owner still adds an independent preview anchor."""
    kind=command["type"]
    if kind in POINTER:
        target=text(label,160)
        action=dict(action=kind,target=target,via="preview")
        if kind=="drag":
            _keys(command,("from","to"),("points","speed","ms"))
            a,b=point(command["from"],size),point(command["to"],size)
            action.update(point=list(a),to=list(b))
            if "points" in command:
                route=points(command["points"],size)
                require(len(route)<=32)
                action["waypoints"]=list(map(list,route))
            if "ms" in command:
                action["duration_ms"]=command["ms"]
        else:
            extras={"move":(),"click":("button",),"scroll":("dx","dy")}[kind]
            if "relative" in command:
                _keys(command,("relative",*extras),("speed",))
                delta=command["relative"]
                require(type(delta) is dict and delta.keys()=={"x","y"} and origin is not None
                        and all(type(n) is int and abs(n)<=2048 for n in delta.values()),
                        "invalid_relative_position")
                # A trusted point on this same preview, never a global cursor reading.
                ox,oy=point(origin,size)
                p={"x":ox+delta["x"],"y":oy+delta["y"]}
            elif "absolute" in command:
                _keys(command,("absolute",*extras),("speed",))
                p=command["absolute"]
            else:
                _keys(command,("x","y",*extras),("speed",))
                p={key:command[key] for key in ("x","y")}
            action["point"]=list(point(p,size))
            if kind=="click":
                choices={"left":"click","right":"right","middle":"middle","double":"double"}
                button=command["button"]
                require(type(button) is str and button in choices,"unsupported_button")
                action["action"]=choices[button]
            if kind=="scroll":
                action["action"],action["ticks"]=calibration.ticks(command["dx"],command["dy"])
        if "speed" in command:
            action["speed"]=command["speed"]
        validate_speed(action)
        return action
    if kind=="text":
        _keys(command,("text",))
        value=command["text"]
        require(type(value) is str and value.isprintable()
                and 0<len(value.encode("utf-16-le"))<=8192,"invalid_text")
        return dict(action="type",text=value)
    if kind=="hold":
        _keys(command,("key","ms"))
        held=command["key"]
        if type(held) is str:
            held=[held]
        require(type(held) is list and 1<=len(held)<=6 and
                all(type(k) is str and 0<len(k)<=10 for k in held) and
                type(command["ms"]) is int and 16<=command["ms"]<=2500,"invalid_hold")
        return dict(action="hold",keys=held,duration_ms=command["ms"])
    if kind in ("press","hotkey"):
        key="key" if kind=="press" else "name"
        if kind=="press" and "character" in command:
            _keys(command,("character",))
            char=command["character"]
            require(type(char) is str and len(char)==1 and char.isprintable(),"invalid_character")
            return dict(action="type",text=char)
        _keys(command,(key,))
        value=text(command[key],60)
        require(kind=="hotkey" or "+" not in value)
        return dict(action="key",key=value)
    raise ValueError("unsupported_input")


def _owner_operation(fn):
    """Keep host callbacks from replacing a picture or re-entering dispatch."""
    @wraps(fn)
    def invoke(self, *args, **kwargs):
        require(threading.get_ident() == self._owner, "wrong_owner")
        if self._busy:
            # A callback may swallow the exception. Invalidate this operation
            # as well so that the outer call cannot dispatch its old intent.
            self.interrupt()
            raise ValueError("reentrant_control")
        self._busy = True
        try:
            require(not self.tasks.closed,"stopped")
            return fn(self, *args, **kwargs)
        except BaseException:
            self.events.add("error")
            raise
        finally:
            self._busy = False
    return invoke


class LocalControl:
    """One host-owned region, one command under review and no automatic replay."""

    def __init__(self, *, state, observe, run, validate, anchors, region, access, safety,
                 approve=None, label=None, calibration=None, clock=time.perf_counter,
                 review_keys=None):
        require(access in ("control","observe") and callable(safety),"missing_host_policy")
        self._state,self._observe,self._run,self._validate=state,observe,run,validate
        self._safety,self._approve,self._label=safety,approve,label
        self._review_keys=review_keys
        self._anchors,self._access=anchors,access
        self._clock=clock
        self._owner=threading.get_ident()
        self._busy=False
        self._stop=Stop()
        self.calibration=calibration or Calibration()
        self.region=tuple(region)
        initial=state()
        self._identity=self._bind(initial)
        x,y,w,h=self.region
        require(all(type(v) is int and v>=0 for v in self.region) and min(w,h)>=8
                and w*h<=4_000_000 and x+w<=initial["bounds"][2] and y+h<=initial["bounds"][3]
                and (w,h)!=tuple(initial["bounds"][2:]),"invalid_host_crop")
        self._frame=self._stamp=0
        # 0 = no input in flight. None = uncertain delivery, so establish
        # a conservative boundary on the first independent read afterwards.
        self._after_input=0
        self.last_delivery=None
        self._completed=None
        self._reference=self._pending=self._origin=self._size=None
        self._expires=0
        self._updates=Updates()
        self.events=Receipts()
        self.tasks=TaskQueue(events=self.events)
        self.canvases=None

    @staticmethod
    def _bind(state):
        require(type(state) is dict and state.get("foreground") is True
                and type(state.get("generation")) is int and state["generation"]>0,
                "no_foreground_picture")
        return state["window"],state["generation"],tuple(state["bounds"])

    def _check(self, *, picture=True):
        require(threading.get_ident()==self._owner,"wrong_owner")
        require(not self._stop.is_set() and not self.tasks.closed,"stopped")
        state=self._state()
        require(not self._stop.is_set() and not self.tasks.closed,"stopped")
        require(self._bind(state)==self._identity,"window_changed")
        if picture:
            require(self._frame and self._clock()<self._expires and state["frames"]>=self._frame,
                    "expired_picture")
            if self._reference is not None:
                require(self._anchors.last_preview is self._reference,"replaced_picture")
        return state

    def interrupt(self):
        """May be signalled by the owner from another thread. Never resume after it."""
        self._stop.set()

    def close(self):
        self.interrupt()
        require(threading.get_ident()==self._owner,"wrong_owner")
        self._cancel()
        self.last_delivery=self._completed=None
        self._reference=self._origin=None
        if self.canvases is not None:
            self.canvases.clear()
        self.tasks.close()

    def _cancel(self):
        self._pending=None
        self._updates.reset()
        if self.canvases is not None:
            for canvas in self.canvases.items.values():
                canvas.pending=None

    def __enter__(self):
        self._check(picture=False)
        return self

    def __exit__(self, *_):
        self.close()

    @_owner_operation
    def capture(self, *, after=None, timeout_ms=1000, origin=None):
        """Only the fixed host-selected crop. The local timestamp identifies delivery."""
        return self._capture(after=after,timeout_ms=timeout_ms,origin=origin)

    def _capture(self, *, after=None, timeout_ms=1000, origin=None):
        current=self._check(picture=False)
        require(type(timeout_ms) is int and 1<=timeout_ms<=10000)
        if after is not None:
            require(type(after) is int and after>0 and after in (self._frame,self._after_input))
        if self._after_input is None:
            latest=current.get("frames")
            require(type(latest) is int and latest>=self._frame,"invalid_input_boundary")
            self._after_input=latest
        if self._after_input:
            after=max(self._after_input,after or 0)
        self._cancel()
        self._reference=self._origin=None
        self._expires=0
        frame,size,jpeg=self._picture(after,timeout_ms)
        if self._size!=size or self.canvases is None:
            if self.canvases is not None:
                self.canvases.clear()
            self.canvases=Canvases(size,clock=self._clock)
        else:
            self.canvases.get("overlay").clear()
        if origin is not None:
            self._origin=dict(zip(("x","y"),point(origin,size)))
        self._size=size
        self._frame=frame
        self._after_input=0
        # NTP epoch in milliseconds by this profile's own convention. The host
        # issues this value. It is not proof of the capture time on another system.
        self._stamp=max(self._stamp+1,time.time_ns()//1_000_000+2_208_988_800_000)
        observed=self._clock()
        if self._completed is not None:
            # First successful independent read only. A changed picture is
            # still not proof that the intended result was achieved.
            self.last_delivery=replace(self.last_delivery,observed_frame=frame,
                    observation_ms=round(max(0.,observed-self._completed)*1000,3))
            self._completed=None
        self._expires=observed+45
        return Picture(frame,self._stamp,size,jpeg)

    def _picture(self,after,timeout_ms,*,previous=None):
        options=dict(region=list(self.region),preview=True,timeout_ms=timeout_ms)
        if after is not None:
            options["after_frame"]=after
        self.events.add("inspectStarted")
        result=self._observe(options)
        require(type(result) is dict and not result.get("error") and not result.get("timed_out")
                and type(result.get("preview")) is dict,"picture_unavailable")
        meta=result["preview"]
        frame=meta.get("frame")
        require(tuple(meta.get("region",()))==self.region and type(frame) is int and frame>0
                and frame>=self._frame and (after is None or frame>after),"invalid_frame")
        encoded=result.get("_preview_jpeg")
        require(type(encoded) is str and 0<len(encoded)<=1_800_000,"invalid_picture")
        jpeg=base64.b64decode(encoded,validate=True)
        with open_image(jpeg) as image:
            size=image.size
            if previous is not None:
                # Keys have no pointer marker. Re-check the entire approved
                # crop on a newer frame, using the original in-memory key.
                require(size==previous.size and previous.index(image)==previous.cells,
                        "changed_keyboard_picture")
        require(size==(meta.get("width"),meta.get("height")),"incorrect_shape")
        state=self._check(picture=False)
        require(frame<=state["frames"],"future_frame")
        if self._access=="control":
            ref=self._anchors.last_preview
            require(ref is not None and ref is not previous and ref.token==meta.get("anchor") and ref.identity==self._identity
                    and ref.region==self.region and ref.size==size,"unbound_picture")
            self._reference=ref
        self.events.add("frameTelemetry",frame=frame)
        return frame,size,jpeg

    @_owner_operation
    def control_point(self, goal, *, picture, accessible, ocr):
        """Suggest one current preview point. Never send input or consume an approval."""
        from .targets import corroborated_point
        self._check()
        require(type(picture) is Picture and picture.frame==self._frame
                and picture.stamp_ms==self._stamp and picture.size==self._size,"stale_capture")
        for data in (accessible,ocr):
            require(type(data) is dict and type(data.get("frame")) is int
                    and data["frame"]==self._frame,"stale_capture")
        with open_image(picture.jpeg) as image:
            require(image.size==self._size and self._reference is not None
                    and self._reference.index(image)==self._reference.cells,"replaced_picture")
            return corroborated_point(goal,accessible,ocr,self.region,image)

    def layer(self, *, at=None):
        self._check()
        return self.canvases.get("overlay").layer(self.region,at=at)

    def _allowed(self, completed):
        require(completed.stamp==self._stamp,"stale_capture")
        self.events.add("safetyStarted",frame=self._frame)
        try:
            decision=self._safety(completed.uid,self._frame,copy_value(completed.command))
        except BaseException:
            self.events.add("safetyFinished",frame=self._frame,outcome="unavailable")
            raise
        outcome=decision if type(decision) is str and decision in ("allowed","blocked","cancelled") else "unavailable"
        self.events.add("safetyFinished",frame=self._frame,outcome=outcome)
        require(type(decision) is str and decision=="allowed","not_allowed")
        self._check()

    @_owner_operation
    def update(self, record):
        """Process metadata or stage one input. The command stream cannot invoke commit."""
        try:
            self._check()
            if self._pending is not None:
                record=copy_value(record)
            if (self._pending is not None and type(record) is dict and record.get("op")=="cancelled"
                    and record.get("command_id")==self._pending[0].uid):
                require(record.keys()=={"command_id","op","input_video_capture_ntp_ms"}
                        and type(record["input_video_capture_ntp_ms"]) is int
                        and record["input_video_capture_ntp_ms"]==self._stamp)
                self._cancel()
                return dict(status="cancelled")
            item=self._updates.push(record,self._stamp)
            if item is None:
                if record["op"]=="cancelled":
                    self._cancel()
                    return dict(status="cancelled")
                return dict(status="assembling")
            command=item.command
            kind=command["type"]
            self.events.add("commands",frame=self._frame)
            if kind in ("stop","hangup"):
                _keys(command,())
                self.close()
                return dict(status="stopped" if kind=="stop" else "closed")
            if kind in ("release","cancelConfirmation"):
                _keys(command,())
                self._cancel()
                # SkyUse's synchronous run always disarms in its own finally
                # block. No unbounded OS hold is accepted by this profile.
                return dict(status="released" if kind=="release" else "cancelled")
            self._allowed(item)
            if kind=="confirm":
                _keys(command,())
                require(self._pending is not None,"nothing_to_confirm")
                return dict(status="host_approval_required",command_id=self._pending[0].uid)
            require(self._pending is None,"review_in_progress")
            if kind in ANNOTATIONS:
                return self.canvases.apply(command)
            if kind in TASKS:
                result=self.tasks.apply(command)
                self.tasks.remember(result["taskID"],"harness",result["state"],kind="receipt")
                return result
            if kind=="inspect":
                _keys(command,())
                return self._capture()
            if kind=="wait":
                _keys(command,("ms",))
                return self._capture(after=self._frame,timeout_ms=command["ms"])
            if kind=="sleep":
                _keys(command,("ms",))
                ms=command["ms"]
                require(type(ms) is int and 0<=ms<=10000,"invalid_delay")
                deadline=self._clock()+ms/1000
                while self._clock()<deadline:
                    self._stop.wait(max(0.,min(.025,deadline-self._clock())))
                    self._check()
                return dict(status="elapsed")
            require(kind in POINTER|KEYBOARD)
            require_access(self._access,"run")
            self.tasks.require_active()
            require(self._reference is not None and callable(self._approve),"reviewer_unavailable")
            label=None
            if kind in POINTER:
                require(callable(self._label),"missing_target")
                label=self._label(self._frame,copy_value(command))
            step=input_action(command,self._size,self.calibration,label,origin=self._origin)
            if kind in POINTER:
                step["anchor"]=self._reference.token
            self._validate(copy_value(step))
            scope=self._review_keys() if kind in KEYBOARD and self._review_keys is not None else nullcontext()
            self._check()
            self.tasks.require_active()
            self._pending=item,step,self.tasks.revision,scope,self._clock()
            self.events.add("accepted",frame=self._frame)
            return dict(status="host_approval_required",command_id=item.uid)
        except BaseException:
            self._cancel()
            raise

    @_owner_operation
    def commit(self, command_id):
        """Spend a local approval once. Never retry a failed or uncertain run."""
        try:
            self._check()
            require_access(self._access,"run")
            require(self._pending is not None and self._updates.uid is None,"no_ready_action")
            item,step,revision,scope,ready=self._pending
            self._pending=None
            require(identifier(command_id)==item.uid,"changed_command")
            require(self.tasks.revision==revision,"task_changed")
            self._allowed(item)
            visible=copy_value(step)
            visible.pop("anchor",None)
            intent=Intent(item.uid,self._frame,item.command["type"],visible)
            require(self._approve(intent) is True,"approval_missing")
            state=self._check()
            self._allowed(item)
            require(self._reference is self._anchors.last_preview and
                    self._reference.identity==self._bind(state),"stale_target")
            self._validate(copy_value(step))
            self._check()
            require(self.tasks.revision==revision,"task_changed")
            self.tasks.require_active()
            if item.command["type"] in KEYBOARD:
                # The re-read cannot extend the original review deadline or
                # become another proposal. Fail closed even on a timeout.
                try:
                    self._picture(self._frame,1000,previous=self._reference)
                    self._check()
                    require(self.tasks.revision==revision,"task_changed")
                except BaseException:
                    self._expires=0
                    raise
            active_task=self.tasks.active
            deadline=self._expires
            # This picture is spent even if the worker fails after delivery.
            self._expires=0
            self._reference=self._origin=None
            self._after_input=None
            self.last_delivery=self._completed=None
            try:
                def current():
                    return not self.tasks.closed and self.tasks.revision==revision
                with scope, self._stop.scope(self._clock,deadline,current):
                    require(not self._stop.is_set() and not self.tasks.closed,"stopped")
                    require(self.tasks.revision==revision,"task_changed")
                    started=self._clock()
                    result=self._run(copy_value(step))
                    completed=self._clock()
            except BaseException:
                self.events.add("tool",frame=self._frame,outcome="uncertain")
                raise
            if (type(result) is not dict or result.get("error") or result.get("stopped") or
                    type(result.get("steps")) is not list or len(result["steps"])!=1 or
                    type(result["steps"][0]) is not dict or result["steps"][0].get("applied") is not True or
                    result["steps"][0].get("action")!=step["action"]):
                self.events.add("tool",frame=self._frame,outcome="uncertain")
                raise RuntimeError("unconfirmed_input_check_effect_before_retry")
            # A frame arriving during typing, approach or drag cannot prove
            # the result. Legacy owners without a receipt use the current
            # generation-local frame number after the operation returns.
            newest=self._check(picture=False).get("frames")
            boundary=result["steps"][0].get("input_frame",newest)
            if not (type(newest) is int and type(boundary) is int and
                    self._frame<=boundary<=newest):
                self.events.add("tool",frame=self._frame,outcome="uncertain")
                raise RuntimeError("invalid_input_boundary_check_effect_before_retry")
            self._after_input=boundary
            self.last_delivery=Delivery(self._identity[1],self._frame,boundary,
                    round(max(0.,started-ready)*1000,3),round(max(0.,completed-started)*1000,3))
            self._completed=completed
            self.events.add("tool",frame=self._frame,outcome="dispatched")
            if active_task is not None and self.tasks.revision==revision:
                self.tasks.remember(active_task,"harness",step["action"],kind="receipt")
            return dict(status="dispatched",action=step["action"],frame=self._frame,input_frame=boundary,
                        requires_fresh_picture=True)
        except BaseException:
            self._cancel()
            raise
