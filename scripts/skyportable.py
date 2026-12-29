"""Per-process MCP runtime for macOS and Linux. No display is opened on discovery."""
from __future__ import annotations

import atexit
import base64
from collections import deque
from contextlib import contextmanager, nullcontext
from hashlib import sha256
import os
from pathlib import Path
import secrets
import shutil
import sys
import threading
from time import perf_counter as clock

from portable_stream import Feed, region_for
from portable_input import Guard, BLOCKED, INTERRUPTED, MOUSE, validate, require, number, chord
from portable_targets import Lookup, difference, jpeg
from skydive_pipeline import __version__
from skydive_pipeline.anchors import normalized
from skydive_pipeline.config import Settings
from skydive_pipeline.inference import live_schedule
from skydive_pipeline.gesture import Drag
from skydive_pipeline.preview_target import ChangedTarget
from skydive_pipeline import goal_evidence, ownership, session_access
from skydive_pipeline.feedback import GuardStop
from skydive_pipeline.label_wait import LabelGate, LabelStop
from skydive_pipeline.motion import architecture
from skydive_pipeline.task import Task
from skydive_pipeline.transport import remote_region
from skydive_pipeline.watcher import DecisionStream


def backend():
    if sys.platform == "darwin":
        from desktop_macos import Driver
    elif os.getenv("XDG_SESSION_TYPE", "").lower() == "wayland" or os.getenv("WAYLAND_DISPLAY"):
        from desktop_portal import Driver
    elif sys.platform == "linux":
        from desktop_x11 import Driver
    else:
        raise RuntimeError("Kein passender Desktop-Adapter.")
    return Driver()


def lease():
    """Only one local MCP host may own input. Advisory lock is released on exit."""
    import fcntl
    home = Path.home()/".cache"/"SkyUse"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(home/"desktop.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BlockingIOError:
        os.close(fd)
        raise session_access.ControlBusy(session_access.BUSY) from None
    except Exception:
        os.close(fd)
        raise


class Desktop:
    ensure, number, norm, holdcodes = map(staticmethod, (require, number, normalized, chord))

    def __init__(self):
        self.driver = self.guard = self.dll = self.live = self.task = self.watcher = None
        self.window = self.token = self.fd = None
        self.access = "control"
        self.lock = threading.RLock()
        self.generation = self.idle = self.until = 0
        self.busy = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def notice(self, *_):
        # The portal and macOS provide their own capture indicator.
        pass

    @property
    def io(self):
        if self.driver is None:
            self.driver = backend()
        return self.driver

    def status(self):
        from skydive_pipeline.task import connection_status
        cfg = Settings.load()
        d = self.io
        return dict(name="SkyUse", version=__version__, backend=d.name, architecture=architecture(),
                    input=d.input and not d.read_only, read_only=d.read_only, ocr=bool(shutil.which("tesseract")),
                    **({"wayland":d.portal_status()} if d.read_only and hasattr(d,"portal_status") else {}),
                    **({"input_hint":d.input_hint} if not d.input and hasattr(d,"input_hint") else {}),
                    **connection_status(cfg), active=bool(self.token and not self.dll.closed.is_set()),
                    remote=bool(getattr(cfg.decision,"remote",False)),
                    continuous_encoder="window-events", rg_required=False)

    def windows(self, query="", titles=False):
        items = []
        foreground = self.io.foreground()
        for w in self.io.windows():
            if not self.io.read_only and query.casefold() not in (w.app + " " + w.title).casefold():
                continue
            items.append(dict(window=w.token, app=w.app, bounds=list(w.bounds), foreground=w.xid == foreground,
                              **({"title":w.title} if titles else {})))
        return items

    def detach(self):
        if getattr(self.task,"simulation",None):
            self.task.simulation.close()
        if self.watcher:
            self.watcher.stop()
            self.watcher = None
        if self.guard:
            self.guard.close()
            self.guard = None
        if self.live:
            self.live.close()
            self.live = None
        if self.dll:
            self.dll.close()
            self.dll = None
        self.window = self.lookup = None

    def close(self):
        with self.lock:
            try:
                self.detach()
            finally:
                self.token = self.task = None
                if self.fd is not None:
                    os.close(self.fd)
                    self.fd = None
                ownership.release(self)
                if self.driver:
                    self.driver.close()
                    self.driver = None

    def _expire(self, token, feed):
        feed.closed.wait()
        with self.lock:
            if self.token == token and self.dll is feed:
                # The client may be idle at stdin. Stop capture on Esc/idle
                # even if no subsequent MCP command is ever received.
                if self.watcher:
                    self.watcher.stop()
                    self.watcher = None
                if self.live:
                    self.live.close()
                    self.live = None
                if self.fd is not None:
                    os.close(self.fd)
                    self.fd = None
                ownership.release(self)

    def attach(self, identifier, activate):
        candidates = [w for w in self.io.windows() if w.token == identifier]
        require(len(candidates) == 1, "Fenster nicht sichtbar. Erneut auflisten.")
        target = candidates[0]
        if self.io.read_only:
            require(not activate, "Portal erlaubt nur Beobachtung. activate weglassen.")
        if activate:
            require(self.io.input, getattr(self.io, "input_hint", "Keine Eingabefreigabe."))
            require(target.app.casefold() not in BLOCKED, "Gesperrtes Systemfenster.")
            _, buttons, esc, extra = self.io.states()
            if buttons or esc or extra:
                raise RuntimeError("Manuelle Übernahme oder Stopp.")
        self.detach()
        if self.io.read_only:
            target = self.io.select(target)
        if activate:
            self.io.activate(target)
        self.window = self.io.current(target)
        self.generation += 1
        self.dll = Feed(self.generation, self.window.bounds[2:])
        self.live = self.io.capture(self.window, self.dll)
        require(self.dll.read(timeout=4) is not None, "Fenster liefert keine Bilder.")
        # A caller can use start() without invoke(). Give the watchdog its
        # initial deadline before it sees the new stream.
        self.until = clock()+self.idle
        self.guard = Guard(self.io, self.window, self.dll,
                           lambda: float("inf") if self.busy or not self.idle else self.until)
        self.guard.cursor_speed=getattr(self.task,"cursor_speed","balanced")
        if self.access=="control" and self.task.settings.appearance.cursor:self.guard.enable_cursor()
        self.lookup = Lookup(self.io, self.window, self.dll, self.task)
        threading.Thread(target=self._expire, args=(self.token,self.dll), daemon=True).start()

    def acquire(self, mode):
        self.access = "observe" if mode == "observe" else "control"
        if self.access == "observe":
            return
        try:
            self.fd = lease()
            self._input_owner = ownership.reserve()
        except session_access.ControlBusy:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            if mode != "auto":
                raise
            self.access = "observe"

    def start(self, window, goal, success_label=None, activate=False, idle_seconds=600, access=None,
              cursor_speed="balanced", **opts):
        from skydive_pipeline.cursor_motion import preset
        preset(cursor_speed)
        if self.token and self.dll.closed.is_set():
            self.close()
        require(not self.token, "Live-Sitzung belegt.")
        if access is None:
            access = "observe" if self.io.read_only else "control"
        mode = session_access.select(access,activate,portal=self.io.read_only,
                                     permissions=bool({"simulation_rules","task_permissions"} & set(opts)))
        require(not ("model_watch" in opts and "assessments" in opts), "Nur eine Bewertungsart angeben.")
        self.idle = number(idle_seconds, 0, 3600, "idle_seconds")
        settings = Settings.load()
        question = opts.get("model_watch", opts.get("assessments"))
        region = opts.get("model_region")
        schedule = live_schedule(settings, opts.get("parallel"), opts.get("stagger_ms"),
                                 opts.get("latency_target_ms"))
        self.task = Task(goal, settings, success_label)
        self.task.cursor_speed=cursor_speed
        if question is not None:
            from skydive_pipeline.connection import require_input
            require_input(settings,"image")
        if question is not None and getattr(settings.decision,"remote",False):
            require(not self.io.read_only and region is not None,"Aktives Fenster und model_region erforderlich.")
        self.token = secrets.token_hex(12)
        try:
            self.acquire(mode)
            self.attach(window, activate)
            if "simulation_rules" in opts or "task_permissions" in opts:
                from skydive_pipeline.simulation import request as request_simulation
                require(not self.io.read_only and self.io.input and self.window.app.casefold() not in BLOCKED,
                        "Auftragsfreigabe hier nicht verfügbar.")
                def owner():
                    current = self.io.current(self.window)
                    return current.app,current.title
                self.task.simulation = request_simulation(opts.get("simulation_rules"),self.stats,owner,
                                                            grant=opts.get("task_permissions"))
            if question is not None:
                self.model_scope(region, require_active=False)
                self.watcher = DecisionStream(self.dll, self.task, self.stats(), question, region,
                                              self.io.foreground, **schedule)
            self.until = clock() + self.idle
            return session_access.report(dict(session=self.token, stream=self.stats(), idle_seconds=self.idle),self.access)
        except BaseException:
            self.close()
            raise

    def check(self):
        if not self.dll or self.dll.closed.is_set():
            raise RuntimeError(self.dll.reason if self.dll else "Sitzung beendet.")

    def stats(self):
        self.check()
        win = self.io.current(self.window)
        require(win.bounds[2:] == self.dll.size, "Fenstergröße geändert. Neu prüfen.")
        frame = self.dll.read()
        result = dict(window=win.token,bounds=list(win.bounds),generation=self.generation,
                      cursor_speed=getattr(self.task,"cursor_speed","balanced"),
                      foreground=self.io.foreground() == win.xid, frames=frame.frame,
                      last_frame_age_ms=round((clock()-frame.at)*1000,1), backend=self.io.name,
                      input=bool(self.io.input and self.access=="control" and not self.io.read_only),task=self.task.describe())
        if self.watcher:
            result["model_stream"] = self.watcher.report()
        if getattr(self.task,"simulation",None):
            if not result.get("foreground"):self.task.simulation.close()
            result[self.task.simulation.field]=self.task.simulation.status()
        cursor=self.guard.cursor
        result["overlay"]=dict(cursor=bool(cursor and cursor.ready),cursor_visible=bool(cursor and cursor.visible))
        if self.io.read_only:
            result.pop("foreground")
            result.update(portal_selected=True,read_only=True)
        return session_access.report(result,self.access)

    def native(self, name, **params):
        if name == "stats":
            return self.stats()
        if name == "forget":
            return
        if name == "ocr":
            targets, frame = self.lookup.scan(params.get("region"), "ocr")
            return dict(targets=targets, frame=frame.frame)
        raise ValueError("Unbekannte native Aktion.")

    def frames(self, region, size=None):
        self.check()
        return self.dll.sky_stream_view(self.generation, region, size)

    def model_scope(self, region, require_active=True):
        self.check()
        rect = region_for(region, self.dll.size)
        if require_active:
            require(self.io.foreground() == self.window.xid, INTERRUPTED)
        if getattr(self.task.settings.decision, "remote", False):
            require(not self.io.read_only, "Keine externe Bildübermittlung im Desktopportal.")
            require(region is not None and rect[2:] != self.dll.size,
                    "Externe Bildanalyse erfordert einen expliziten Teilausschnitt.")
            return remote_region()
        return nullcontext()

    @contextmanager
    def input_context(self, window, keys, apply):
        require(window == self.window.token, "Falsches Zielfenster.")
        guard = self.guard
        def valid():
            return (self.guard is guard and not guard.feed.closed.is_set() and
                    self.io.foreground() == guard.target.xid and self.io.current(guard.target) == guard.target)
        def write(desired, ttl_ms):
            require(valid() and set(desired) <= keys, "Keine Freigabe für diese Eingabe.")
            if apply:
                if desired:
                    number(ttl_ms,16,500,"ttl_ms")
                    guard.field("control")
                guard.keys(tuple(desired), ttl_ms)
        with (guard.arm() if apply else nullcontext()):
            require(valid(), INTERRUPTED)
            yield valid, write

    @contextmanager
    def hold(self, window, title, allowed, *, apply=False):
        require(apply is True and title and title == self.window.title, "Freigabe und Fenstertitel erforderlich.")
        with self.input_context(window, set(chord(list(allowed))), True) as (_, update):
            yield lambda keys, ttl_ms=185: update(chord(list(keys)) if keys else (), ttl_ms)

    def observe(self, opts, previous=None):
        suggest = "suggest" in opts
        if suggest:
            from skydive_pipeline.label_choice import validate_request
            validate_request(opts)
        require(not ("assess" in opts and "assessments" in opts), "Nur eine Bewertungsart angeben.")
        if "preview" in opts or "marks" in opts:
            from skydive_pipeline.vision_marks import validate_preview
            validate_preview(opts)
        if "facts" in opts:
            require("assess" in opts and not opts.get("preview"),"facts erfordert assess ohne Vorschau.")
        if suggest or "facts" in opts:
            token, target, feed = self.token, self.window, self.dll
            task, access, generation = self.task, self.access, self.generation
        threshold = opts.get("threshold", 0)
        require(type(threshold) in (float,int) and 0 <= threshold <= 2, "Ungültige Schwelle.")
        region = region_for(opts.get("region"), self.dll.size)
        deadline = clock() + number(opts.get("timeout_ms",3000),0,60000,"timeout_ms") / 1000
        after = number(opts.get("after_frame",0),0,2147483647,"after_frame")
        old = previous if previous is not None else self.dll.read()
        if threshold:
            after = max(after, old.frame)
        diff = 0.
        first = True
        while True:
            # A zero-time poll can still return a frame. Bound retries when
            # evaluating the crop takes longer than the frame interval.
            remaining = deadline - clock()
            frame = self.dll.read(after, timeout=max(0,remaining)) if first or remaining > 0 else None
            first = False
            if frame is None:
                return dict(stream=self.stats(), timed_out=True, event=None,
                            next="Kein neues Bild bestätigt. Wirkung prüfen und Eingabe nicht wiederholen.")
            if threshold:
                diff = difference(old.crop(region),frame.crop(region))
                if diff < threshold:
                    after = frame.frame
                    continue
            break
        state = self.stats()
        result = dict(stream=state, timed_out=False, frame=frame.frame, change=round(diff,5),
                      event=dict(frame=frame.frame, change=round(diff,5)) if threshold else None)
        if opts.get("preview"):
            from skydive_pipeline.live_scope import whole_preview
            require((state.get("foreground") or state.get("portal_selected")) and "region" in opts and
                    ((tuple(region[2:]) != tuple(self.dll.size) and region[2]*region[3] <= 4_000_000)
                     or whole_preview(state,region,marks=opts.get("marks"))),
                    "Vorschau nur für einen engen Vordergrund-Ausschnitt.")
            crop = frame.crop(region)
            require(crop.size == region[2:], "Abweichender Bildausschnitt verworfen.")
            marked = opts.get("marks", False)
            target = {}
            if marked:
                # jpeg() thumbnails its argument. Run OCR on the original crop
                # first, without a second feed read or an accessibility lookup.
                from portable_targets import ocr
                from skydive_pipeline.vision_marks import mark_preview
                rows = ocr(crop, region)
                data, target = mark_preview(jpeg(crop, 1024), region, rows)
                current = self.io.current(self.window)
                require(current.token == state["window"] and list(current.bounds) == state["bounds"]
                        and self.generation == state["generation"], INTERRUPTED)
            else:
                data = jpeg(crop, 1024)
            require(len(data)<=1_350_000, "Vorschau zu groß. Ausschnitt verkleinern.")
            self.check()
            require(self.io.foreground()==self.window.xid, INTERRUPTED)
            if marked:
                self.task.anchors.last_preview = None
            elif not self.io.read_only:
                target = self.task.anchors.preview(state,region,data)
            result.update(_preview_jpeg=base64.b64encode(data).decode("ascii"),
                          preview=dict(frame=frame.frame, region=list(region), mimeType="image/jpeg",**target))
            return result
        if suggest or "facts" in opts:
            def text_state():
                # current() in stats verifies the original window and application.
                # A changing title, such as a counter, does not change that identity.
                self.check()
                require(token and self.token == token and self.task is task and self.access == access
                        and self.window is target and self.dll is feed, INTERRUPTED)
                current = self.stats()
                require(current["window"] == state["window"] == target.token
                        and current["generation"] == state["generation"] == feed.generation == generation, INTERRUPTED)
                if self.io.read_only:  # portal selection must still be active
                    require(self.io.foreground() == target.xid, INTERRUPTED)
                else:
                    require((access == "observe" and not opts.get("verify_goal"))
                            or current["foreground"], INTERRUPTED)
                self.check()
                return current

            with task.inference:
                text_state()
                opinion = (task.suggest(opts["suggest"], guard=text_state) if suggest else
                           task.assess_text(opts["facts"], opts["assess"], guard=text_state))
                result["stream"] = text_state()
                result["suggestion" if suggest else "assessment"] = opinion
        elif "assess" in opts or "assessments" in opts:
            from skydive_pipeline.connection import require_input
            require_input(self.task.settings,"image")
            with self.task.inference, self.model_scope(opts.get("region")):
                data = jpeg(frame.crop(region), 768)
                require(self.io.foreground() == self.window.xid, INTERRUPTED)
                opinion = (self.task.assess(data, opts["assess"]) if "assess" in opts else
                           self.task.assess_many(data, opts["assessments"]))
            self.check()
            require(self.io.foreground()==self.window.xid, INTERRUPTED)
            result["assessment"] = dict(opinion, frame=frame.frame, advisory=True)
        if opts.get("verify_goal"):
            require(self.task.success, "Kein sichtbares Erfolgskriterium hinterlegt.")
            # A pointer hover can produce an earlier frame than the click's
            # effect. Only re-read on a new frame, never repeat input or
            # treat a duplicate label as a transient miss.
            until = min(deadline, clock()+.9)
            head = state["frames"]
            for attempt in range(3):
                rows, seen = self.lookup.scan(region,"ocr")
                self.check()
                scan = dict(targets=rows, frame=getattr(seen, "frame", None))
                proof = goal_evidence.evaluate(self.task.success, scan, "ocr", head)
                if proof["status"] != "not_observed" or not opts.get("after_frame") or attempt==2 or clock()>=until:
                    break
                fresh = self.dll.read(seen.frame, timeout=max(0,until-clock()))
                if fresh is None:
                    break
                head = fresh.frame
                require(self.io.foreground()==self.window.xid, INTERRUPTED)
        if opts.get("include_targets") or opts.get("match") or opts.get("ocr"):
            result.update(self.lookup.inspect(self.stats(), opts))
        if opts.get("verify_goal"):
            result["stream"] = self.stats()
            result["verification"] = goal_evidence.bound(proof, state, result["stream"], after)
        return result

    def local_control(self,region,*,safety,approve=None,label=None,calibration=None):
        """Bind only the existing desktop owner, with its immutable access mode."""
        from skydive_pipeline.local_interop import LocalControl
        owner=self.task
        def state():
            require(owner is not None and owner is self.task and self.token,"Aufnahme beendet.")
            return self.stats()
        def ask(name,**args):
            state()
            return self.invoke(name,dict(session=self.token,**args))
        state()
        return LocalControl(state=state,observe=lambda opts:ask("observe",**opts),
                            run=lambda step:ask("run",plan=[step],apply=True),validate=validate,
                            anchors=owner.anchors,region=region,access=self.access,safety=safety,
                            approve=approve,label=label,calibration=calibration)

    def run_route(self, args):
        from skydive_pipeline.goal_route import Route
        def scan(box,source):
            rows,frame = self.lookup.scan(box,source)
            return rows,frame.frame
        path = Route(args,self.task,self.stats,scan,self.dll.read,lambda:bool(self.dll.sky_watch(0)))
        def send(step,permit,route):
            validate(step,permit=permit)
            point,meta=self.lookup.resolve(self.stats(),step,permit=permit,route=route)
            current=route.current()
            self.task.anchors.restrict(current,step)
            if permit:
                permit.spend(step)
                meta[permit.scope.flag]=True
            self.guard.mouse(step,point,immediate=True)
            return dict(action="click",window=self.window.token,applied=True,
                        point=list(point),input_frame=current["frames"],**meta)
        return path.follow(self.guard.arm,send)

    def run(self, plan, apply, *, guard=None, permit=None):
        require(type(apply) is bool and type(plan) is list and 1 <= len(plan) <= 32, "Ungültiger Plan.")
        from risk import plan_warning
        if permit:
            require(apply and plan==[permit.step],"Ein Zielverweis gilt nur für einen einzelnen Klick.")
        else:
            warning = plan_warning(plan,windows=False,apply=apply)
            if warning:return warning
        for step in plan:
            validate(step,permit=permit)
        gate = None
        if any(s.get("action") == "wait_label" for s in plan):
            def scan(region, source):
                rows, frame = self.lookup.scan(region, source)
                return rows, frame.frame
            gate = LabelGate(plan,self.stats,scan,self.dll.read,lambda:self.dll.sky_watch(0),self.dll)
        continuous = apply and (guard is not None or gate is not None)
        steps, previous = [], None
        gesture=Drag()
        try:
            # A guarded plan stays armed across its waits and checks. No focus
            # change is allowed, so a handoff between actions still stops it.
            with (self.guard.arm() if continuous else nullcontext()):
                for pos,step in enumerate(plan,1):
                    self.check()
                    action = step["action"]
                    item = dict(action=action, applied=False, window=self.window.token)
                    if apply:
                        self.guard.delay(step.get("wait_ms", 0))
                    if action == "focus":
                        if not apply:
                            require(step["window"] == self.window.token,
                                    "Vorschau über Fenstergrenzen erst nach bestätigtem Wechsel.")
                        else:
                            self.attach(step["window"], True)
                            previous = None
                            item.update(window=self.window.token, applied=True, model_watch="stopped")
                    elif action == "wait_label":
                        if apply:
                            item = gate.wait(step,pos,previous.frame if previous else None)
                        else:
                            item["checked"] = False
                    elif action == "wait_change":
                        if apply:
                            event = self.observe({**step, "threshold": step.get("threshold", .08)}, previous)["event"]
                            require(event, "Keine ausreichende visuelle Änderung. Folge gestoppt.")
                            item["event"] = event
                    else:
                        with (self.guard.arm() if apply and not continuous else nullcontext()):
                            if guard:guard.ready()
                            if action in MOUSE:
                                extra = {"permit":permit} if permit else {}
                                point, meta = self.lookup.resolve(self.stats(), step,**extra)
                                original = step
                                route_points = meta.pop("route_points",None)
                                item.update(point=list(point), **meta)
                                if action == "drag":
                                    if "end_point" in meta:step=dict(step,to=meta["end_point"])
                                    if route_points:step=dict(step,waypoints=route_points)
                                    require(all(t < cap for t,cap in zip(step["to"],self.dll.size)),
                                            "Endpunkt außerhalb des Fensters.")
                            if apply:
                                if guard:guard.check()
                                previous = self.dll.read()
                                if "anchor" in step:
                                    self.task.anchors.restrict(self.stats(),step)
                                if permit:
                                    permit.spend(step)
                                    item[permit.scope.flag]=True
                                if action in MOUSE:
                                    def recheck():
                                        nonlocal previous
                                        if guard:guard.check()
                                        p,checked=self.lookup.resolve(self.stats(),original)
                                        require(tuple(p)==tuple(point) and checked["source"]==meta["source"]
                                                and checked.get("end_point")==meta.get("end_point")
                                                and checked.get("route_points")==route_points,
                                                "Ziel während der Bewegung verändert.")
                                        if "anchor" in original:
                                            self.task.anchors.restrict(self.stats(),original)
                                        previous=self.dll.read()
                                        item["checked_frame"]=checked["checked_frame"]
                                    if action=="drag":gesture=Drag()
                                    self.guard.mouse(step,point,gesture if action=="drag" else None,
                                                     recheck=recheck,immediate=bool(permit))
                                    if action=="drag":item.update(end_point=step["to"],moves=gesture.moves)
                                else:
                                    self.guard.keyboard(step)
                                # A reviewed single step needs the boundary after
                                # release. Multi-step plans keep their pre-action
                                # sample for the existing change detector.
                                from skydive_pipeline import input_review
                                boundary=self.dll.read() if input_review.active() else previous
                                item.update(applied=True, input_frame=boundary.frame)
                    self.task.progress([item])
                    steps.append(item)
                    if guard:guard.sent(item)
                return dict(steps=steps,stream=self.stats())
        except Exception as exc:
            # A failed focus change may already have detached the first
            # window but allocated the next feed without a working guard.
            if not self.dll or not self.guard or not self.live:
                self.close()
            detail=exc.details if isinstance(exc,(ChangedTarget,GuardStop,LabelStop)) else gesture.error()
            return {"error":str(exc)[:280],"steps":steps,"check_effect_before_retry":apply,**detail}

    def invoke(self, name, args=None, **params):
        if args is None:
            import skytools
            return skytools.invoke(name, params, local=self)
        with self.lock:
            self.busy = True
            try:
                key=name.removeprefix("skyuse_")
                if self.task and self.token and args.get("session")==self.token:
                    session_access.require_access(self.access,key)
                    self.task.before_input(args)
                result=self.dispatch(key,args)
                if self.token and args.get("session")==self.token:
                    session_access.report(result,self.access)
                return self.task.receipt(result) if self.task else result
            finally:
                self.until = clock()+self.idle
                self.busy = False

    def dispatch(self, key, args):
        if key == "windows":
            result = dict(windows=self.windows(**args))
            if self.io.read_only:
                result["next"] = "Die Person wählt ein Fenster im Desktopportal. Nur Lesen, keine Eingabe."
            elif not result["windows"]:
                result["next"] = "Nur sichtbare Fenster sind erreichbar. Ausgeblendete App zuerst normal öffnen."
            return result
        if key == "status" and not args:
            return self.status()
        if key == "start":
            return self.start(**args)
        require(self.token and secrets.compare_digest(args["session"],self.token), "Unbekannte Sitzung.")
        session_access.require_access(self.access,key)
        if key == "stop":
            self.close()
            return dict(stopped=True)
        self.check()
        if key == "apps":
            from skydive_pipeline.learning import session_launch
            require(not self.io.read_only and self.io.input, "Keine Eingabeberechtigung.")
            return session_launch(args, self.task, self.check)
        if key == "status":
            return self.stats()
        if key == "inspect":
            return self.lookup.inspect(self.stats(),args)
        if key == "observe":
            return self.observe(args)
        if key == "run":
            require(not self.io.read_only, "Das Portal erlaubt nur Beobachtung.")
            if args.get("route_by_label"):
                return self.run_route(args)
            if args.get("simulation_click") or args.get("task_click"):
                from skydive_pipeline.simulation import ticket
                return self.run(args["plan"],True,permit=ticket(self.task,args))
            from skydive_pipeline.feedback import run_with_feedback
            return run_with_feedback(args, self.dll, self.stats, self.run,
                                     lambda box: self.observe(dict(region=box, preview=True)),
                                     check_goal=self.observe if self.task and self.task.success else None)
        if key == "control":
            require(not self.io.read_only, "Das Portal erlaubt nur Beobachtung.")
            from skydive_pipeline.control import run_control
            self.model_scope(args.get("region"))
            return run_control(self,args)
        raise ValueError("Unbekanntes Werkzeug.")


class Sessions:
    """Multiple window streams in one stdio host. Each has a separate driver."""
    def __init__(self):
        self.discovery = Desktop()
        self.sessions = {}
        self._closed = deque(maxlen=32)
        self.lock = threading.RLock()

    def _retire(self, token):
        self.sessions.pop(token).close()
        # A safety stop can close the stream before the client asks to release
        # it. Retain only a small, process-local set of receipts for cleanup.
        self._closed.append(sha256(token.encode()).digest())

    def invoke(self, name, args):
        with self.lock:
            for token, session in list(self.sessions.items()):
                if session.dll is not None and session.dll.closed.is_set():
                    # Preserve the last reason for the next scoped call, then
                    # discard the expired stream on that call or a new start.
                    if name=="skyuse_start":
                        self._retire(token)
            if name=="skyuse_start":
                desktop=Desktop()
                try:
                    result=desktop.invoke(name,args)
                    self.sessions[desktop.token]=desktop
                    return result
                except BaseException:
                    desktop.close()
                    raise
            if "session" not in args:
                value=self.discovery.invoke(name,args)
                if name=="skyuse_status":
                    living=[s for s in self.sessions.values() if s.dll and not s.dll.closed.is_set()]
                    value.update(active=bool(living),session_modes=["observe"] if value.get("read_only") else list(session_access.MODES),
                                 own_readers=sum(s.access=="observe" for s in living),
                                 own_controller=any(s.access=="control" for s in living))
                return value
            token=args["session"]
            if (name == "skyuse_stop" and len(args) == 1 and isinstance(token, str)
                    and token not in self.sessions and sha256(token.encode()).digest() in self._closed):
                return dict(stopped=True, already_ended=True, code="already_stopped", input_state="stopped")
            require(token in self.sessions,"Unbekannte Sitzung.")
            desktop=self.sessions[token]
        try:
            return desktop.invoke(name,args)
        finally:
            if not desktop.token or (desktop.dll and desktop.dll.closed.is_set()):
                with self.lock:
                    if self.sessions.get(token) is desktop:
                        self._retire(token)

    def close(self):
        with self.lock:
            for session in self.sessions.values():
                session.close()
            self.sessions.clear()
            self._closed.clear()
            self.discovery.close()


_local = Sessions()
invoke = _local.invoke
atexit.register(_local.close)
