"""SkyUse. One selected window at a time, continuous inference across explicit switches."""
import ctypes as C
import base64
from ctypes import wintypes as W
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import sys
import time
from risk import SYSTEM_APPS, category as risk_category, plan_warning
from skydive_pipeline.motion import architecture, library
from skydive_pipeline.native import finish_move, stream_error
from skydive_pipeline.gesture import Drag
from skydive_pipeline.cursor_motion import DragPath, Flight, move_sink, validate_speed
from skydive_pipeline import draft, goal_evidence, owned_dialog, clef_vision, input_review
from skydive_pipeline.preview_target import ChangedTarget, MissingTarget
from skydive_pipeline.feedback import GuardStop, OBSERVATIONS, OPTIONS as FEEDBACK_OPTIONS
from skydive_pipeline.label_wait import LabelGate, LabelStop, validate_label

ROOT = Path(__file__).resolve().parent

clock = time.perf_counter
U = C.WinDLL("user32", use_last_error=True)
K = C.WinDLL("kernel32", use_last_error=True)
D = C.WinDLL("dwmapi")
U.GetForegroundWindow.restype = W.HWND
U.SetThreadDpiAwarenessContext.argtypes = [C.c_void_p]
U.SetThreadDpiAwarenessContext.restype = C.c_void_p
U.IsWindowVisible.argtypes = U.IsIconic.argtypes = U.GetWindowTextLengthW.argtypes = [W.HWND]
U.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
D.DwmGetWindowAttribute.argtypes = [W.HWND, W.DWORD, C.c_void_p, W.DWORD]
U.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,C.c_int]
U.GetWindowThreadProcessId.argtypes = [W.HWND,C.POINTER(W.DWORD)]
U.SetThreadDpiAwarenessContext(C.c_void_p(-4))
K.OpenProcess.restype = W.HANDLE
K.CloseHandle.argtypes = [W.HANDLE]
K.QueryFullProcessImageNameW.argtypes = [W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)]
dll = library("stream-31.dll")
dll.sky_call.argtypes = [C.c_wchar_p]
dll.sky_call.restype = C.c_wchar_p
dll.sky_watch.argtypes = [C.c_int]
dll.sky_watch.restype = C.c_int


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


class UiSearchTimeout(RuntimeError):
    """Only the native wait loop can attest that a provider missed its deadline."""


class ConfirmationNeeded(ValueError):
    """Report the matched category without reflecting typed text or a screen label."""
    def __init__(self,effect,source):
        super().__init__("Kritischer Schritt. skyuse_pipeline mit Windows-Bestätigung verwenden.")
        self.details=dict(code="confirmation_required",effect=effect,source=source,
            requires_user_confirmation=True,
            next="Schritt angehalten. Vorherige Eingaben prüfen. Nur die einzelne beauftragte Aktion mit sichtbarem Ziel über skyuse_pipeline und interactive_approval bestätigen lassen. Sonst an den Nutzer übergeben.")


indicator=None
task=None
watcher=None
_reviewed_field=ContextVar("reviewed_field",default=None)


def review_keys():
    """Bind the owner-approved keyboard operation without exposing any handles."""
    binding=native("key_recipient").get("binding")
    # Older local libraries provide five fields. Current libraries also
    # bind the keyboard layout of the focused control's thread.
    ensure(type(binding) is str and re.fullmatch(r"[1-9][0-9]{0,19}(?:\.[1-9][0-9]{0,19}){4,5}",binding),
           "Tastaturziel nicht prüfbar.")

    @contextmanager
    def scoped():
        ensure(_reviewed_field.get() is None and native("key_recipient").get("binding")==binding,
               "Tastaturziel seit Freigabe gewechselt.")
        token=_reviewed_field.set(binding)
        try:
            yield
        finally:
            _reviewed_field.reset(token)
    return scoped()


def notice(activity,seconds=1.15):
    if indicator is not None:indicator.activity_for(activity,seconds)


def native(cmd, **args):
    if cmd in ("arm","keyboard") or (cmd=="send" and args.get("kind")!="up") or (cmd=="chord" and args.get("codes")):
        input_review.check()
    if cmd in ("keyboard","chord") and _reviewed_field.get() is not None:
        args["reviewed_field"]=_reviewed_field.get()
    if cmd in ("open","switch"):
        args["indicator"]=bool(indicator and indicator.hwnd)
    if cmd=="keyboard" and "text" in args and input_review.active():
        with input_review.cancel_handle(K) as signal:
            raw=dll.sky_call(json.dumps(dict(cmd=cmd,review_stop=signal,**args),ensure_ascii=True,allow_nan=False))
    else:
        raw = dll.sky_call(json.dumps(dict(cmd=cmd, **args), ensure_ascii=True, allow_nan=False))
    result = json.loads(raw)
    if "error" in result:
        if cmd=="controls" and result.get("uia_timeout") is True and "hresult" not in result:
            raise UiSearchTimeout(stream_error(cmd,result))
        raise RuntimeError(stream_error(cmd,result))
    if cmd=="send":
        point=result.pop("pointer",None)
        if indicator and point:indicator.pointer.show(args["kind"],point)
    if cmd in ("keyboard","chord","switch") and indicator and getattr(indicator,"pointer",None):
        indicator.pointer.clear()
    if cmd=="switch" and indicator:indicator.move(args["hwnd"])
    if cmd=="switch" and watcher:watcher.switch(result)
    return result


def windows(query="", titles=False, include_minimized=False):
    if include_minimized:
        ensure(not titles and query.lower().endswith(".exe") and len(query)>4,
               "Minimierte Fenster nur mit exaktem EXE-Namen und ohne Titel suchen.")
    desktop=native("desktop")["desktop"]
    ensure(desktop!="locked","Windows ist gesperrt. Nach dem Entsperren die Fenster abfragen.")
    ensure(desktop=="interactive","Kein aktiver Windows-Desktop. Lokale Anmeldung prüfen.")
    items = []
    @C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def visit(hwnd, _):
        iconic=bool(U.IsIconic(hwnd))
        if not U.IsWindowVisible(hwnd) or (iconic and not include_minimized) or not U.GetWindowTextLengthW(hwnd):
            return True
        cloaked = W.DWORD()
        D.DwmGetWindowAttribute(hwnd, 14, C.byref(cloaked), 4)
        if cloaked.value:
            return True
        pid = W.DWORD()
        U.GetWindowThreadProcessId(hwnd, C.byref(pid))
        title = C.create_unicode_buffer(256)
        if not include_minimized and (titles or query):
            U.GetWindowTextW(hwnd, title, len(title))
        path = C.create_unicode_buffer(1024)
        handle = K.OpenProcess(0x1000, False, pid.value)
        if handle:
            try:
                K.QueryFullProcessImageNameW(handle, 0, path, C.byref(W.DWORD(len(path))))
            finally:
                K.CloseHandle(handle)
        exe = Path(path.value).name
        if include_minimized and query.casefold()!=exe.casefold():return True
        if query.casefold() in (title.value+" "+exe).casefold():
            entry = dict(window=f"{hwnd}.{pid.value}", app=exe, active=hwnd==U.GetForegroundWindow())
            if iconic:
                items.append(dict(entry,minimized=True))
                return True
            box = W.RECT()
            if D.DwmGetWindowAttribute(hwnd, 9, C.byref(box), C.sizeof(box)) == 0 or U.GetWindowRect(hwnd, C.byref(box)):
                entry["bounds"] = [box.left, box.top, box.right-box.left, box.bottom-box.top]
            if titles:
                entry["title"] = title.value[:96]
            items.append(entry)
        return True
    # EnumWindows can be called from a different thread than module initialization.
    # Keep DWM bounds, the fallback API and SendInput in the same physical pixel space.
    previous=U.SetThreadDpiAwarenessContext(C.c_void_p(-4))
    ensure(previous,"Physische Fensterkoordinaten sind auf diesem Desktop nicht verfügbar.")
    try:
        ensure(U.EnumWindows(visit, 0),"Windows konnte die sichtbaren Fenster nicht bestimmen.")
    finally:
        U.SetThreadDpiAwarenessContext(previous)
    return items


def status():
    from skydive_pipeline.task import connection_status
    from skydive_pipeline.config import Settings
    return dict(**connection_status(Settings.load()),
                desktop=native("desktop")["desktop"],
                capture="Windows.Graphics.Capture (D3D11)",
                architecture=architecture(), executable=str(ROOT))


def number(value, low, high, name):
    ensure(type(value) is int and low <= value <= high, f"{name} muss ganzzahlig zwischen {low} und {high} liegen.")
    return value


def norm(s):
    return " ".join(s.casefold().split()).strip()


def center(box):
    x,y,w,h = box
    return x+w//2, y+h//2


def timing(t):
    return round((clock()-t)*1000, 2)


def decision_scope(region):
    from contextlib import nullcontext
    from skydive_pipeline.transport import remote_region
    if not getattr(task.settings.decision,"remote",False):return nullcontext()
    ensure(region and region.get("region") and native("stats")["foreground"] and not dll.sky_watch(0),
           "Externe Analyse braucht einen expliziten Ausschnitt im aktiven Fenster.")
    return remote_region()


def model_image(region):
    ensure(task is not None,"Sitzung mit Auftragsziel erforderlich.")
    ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
    notice("decision",3)
    raw=native("vision",size=1280,**region)
    return base64.b64decode(raw["jpeg"],validate=True),raw


def choose(goal, options, region=None):
    with task.inference,decision_scope(region):
        image,_=model_image(region or {})
        index,info=task.choose(image,goal,options)
    ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
    return index,info


live=None
_grounding={}


def describe():
    from skydive_pipeline import image_compute
    s=owned_dialog.annotate(native("stats"))
    s["image_compute"]=image_compute.status()
    if getattr(task,"simulation",None):
        if not s.get("foreground"):task.simulation.close()
        s[task.simulation.field]=task.simulation.status()
    s["vision_stream"]=live.report() if live else {"state":"native_only"}
    s["fps_scope"]="capture_average"
    s["cursor_speed"]=getattr(task,"cursor_speed","balanced")
    if "age_ms" in s:
        s["recent_presentation"]=s["age_ms"]<1000
    if (live and s["vision_stream"].get("state")=="live"
            and s["vision_stream"].get("generation")!=s.get("generation")):
        s["vision_stream"]={"state":"switching","generation":s.get("generation")}
    s["indicator"]=bool(indicator and indicator.hwnd)
    if indicator:s["overlay"]={"style":"compact","glow":getattr(indicator,"current_glow",indicator.appearance.glow),"edges":indicator.edge_count,
                               "access":getattr(indicator,"access","control"),"visible":bool(getattr(indicator,"painted",False)),
                               "cursor":indicator.pointer.enabled,"cursor_visible":indicator.cursor_visible,
                               "cursor_renderer":getattr(indicator,"cursor_renderer","pillow")}
    if task:s["task"]=task.describe()
    if watcher:s["model_stream"]=watcher.report()
    return s


def _native_event(stats, after, timeout):
    """Wait for a capture without synthesizing a change score or running the encoder."""
    deadline=clock()+timeout
    current=stats
    while True:
        ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
        ensure(all(current[k]==stats[k] for k in ("window","generation","bounds")),
               "Bildstrom gewechselt. Aktuellen Stand erneut prüfen.")
        if current["frames"]>after:
            return {"frame":current["frames"],"source":"native"}
        left=deadline-clock()
        if left<=0:return None
        current=native("wait",after=after,ms=max(1,min(50,int(left*1000))))


def observe(timeout_ms,threshold=0,region=None,after_input=None):
    number(timeout_ms,0,60000,"timeout_ms")
    ensure(type(threshold) in (float,int) and 0<=threshold<=2,"Ungültige Änderungsschwelle.")
    ensure(not threshold or live is not None,
           "Änderungsschwellen erfordern den Live-Encoder. Ohne Encoder mit after_frame auf ein neues Bild warten.")
    stats=native("stats")
    indices=None
    if region:
        validate({"target":"read","region":region})
        x,y,w,h=region
        width,height=stats["bounds"][2:]
        ensure(w and h and x+w<=width and y+h<=height,"Ausschnitt außerhalb des Fensters.")
        indices=[j*10+i for j in range(6) for i in range(10)
                 if i*width<(x+w)*10 and (i+1)*width>x*10 and
                 j*height<(y+h)*6 and (j+1)*height>y*6]
    after=(stats["frames"] if threshold else 0) if after_input is None else number(
        after_input,0,stats["frames"],"after_frame")
    if threshold:notice("observe",timeout_ms/1000+.1)
    try:
        if live is None:
            hit=_native_event(stats,after,timeout_ms/1000)
        else:
            hit=live.wait(stats["generation"],after,threshold,timeout_ms/1000,indices)
    finally:
        if threshold:notice("live",.3)
    latest=describe()
    if after_input is not None:
        ensure((latest["window"],latest["generation"])==(stats["window"],stats["generation"]),
               "Bildstrom gewechselt. Aktuellen Stand erneut prüfen.")
        if hit:ensure(hit["frame"]>after,"Bildfolge ist nicht aktuell.")
    return {"stream":latest,"event":hit,"timed_out":hit is None}


def visual(goal, region, tracking=False):
    from skydive_pipeline.grounding import parse_box
    from skydive_pipeline.visual import locate_image
    ensure(task is not None,"Sitzung mit Auftragsziel erforderlich.")
    ensure(task.settings.grounding is not None,"Zusätzlicher Zielerkennungsdienst fehlt. Sichtbares Ziel über UIA, OCR oder Vorschau auswählen.")
    verifier=task.decision()
    image,raw=model_image(region)
    notice("vision",4)
    found=task.call(locate_image,task.settings.grounding,goal,image)
    box=parse_box(found,raw["box"])
    ensure(box is not None and "box" in found,"Ziel nicht eindeutig im Livebild gefunden.")
    ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
    notice("decision",3)
    ensure(task.call(verifier.verify_target,task.goal,goal,found["box"],image),
           "Das visuelle Ziel ist nicht hinreichend bestätigt.")
    ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
    x,y=center(box)
    if tracking:
        fresh=native("compare",x=x,y=y,radius=46)
        ensure(fresh["change"]<.025 and fresh["contrast"]>=12,"Ziel hat sich während der Prüfung bewegt.")
    return (x,y),dict(source="vision",frame=raw["frame"],samples=1,label=goal,
                      model=task.settings.grounding.model,verified_by=task.settings.decision.model)


KEYS={"enter":13,"tab":9,"backspace":8,"space":32,"delete":46,"insert":45,
      "left":37,"up":38,"right":39,"down":40,"home":36,"end":35,"pageup":33,"pagedown":34,
      **{chr(i).lower():i for i in range(65,91)},**{str(i):48+i for i in range(10)},
      **{"f"+str(i):111+i for i in range(1,13)}}


def keycodes(value):
    ensure(type(value) is str,"key erwartet eine Taste oder Kombination.")
    parts=[s.strip().lower() for s in value.split("+")]
    mods=parts[:-1]
    ensure(parts[-1] in KEYS and set(mods)<={"ctrl","shift","alt"} and
           len(set(mods))==len(mods)<=2,"Unbekannte Taste. Beispiel Ctrl+L, Enter, Shift+Tab.")
    if "alt" in mods:
        ensure(parts[-1] in ("left","right","up","down","home","enter"),"Diese Alt-Kombination ist fensterübergreifend. focus verwenden.")
    return [{"ctrl":17,"shift":16,"alt":18}[k] for k in mods]+[KEYS[parts[-1]]]


def holdcodes(keys):
    ensure(type(keys) is list and 1<=len(keys)<=6,"hold erwartet 1–6 Tasten in keys.")
    codes=[]
    for key in keys:
        ensure(type(key) is str and key.lower() in KEYS,"Unbekannte Halte-Taste.")
        vk=KEYS[key.lower()]
        ensure((vk==32 or 37<=vk<=40 or 48<=vk<=57 or 65<=vk<=90) and vk not in codes,
               "Pfeiltasten, Leertaste (space), Buchstaben und Ziffern jeweils nur einmal halten.")
        codes.append(vk)
    return codes


def window_id(value):
    ensure(type(value) is str and re.fullmatch(r"[1-9]\d{0,9}\.[1-9]\d{0,9}",value),
           "Fensterkennung aus windows erforderlich.")
    hwnd,pid=map(int,value.split("."))
    ensure(hwnd<=0xffffffff and pid<=0xffffffff,"Ungültige Fensterkennung.")
    return dict(hwnd=hwnd,pid=pid)


def validate(step):
    ensure(type(step) is dict,"Erwartet wird ein Aktionsobjekt.")
    validate_speed(step)
    op=step.get("action")
    if step.get("via")=="clef_window":
        if "window_state" in step:
            from skydive_pipeline import clef_caption
            return clef_caption.validate(step)
        from skydive_pipeline import clef_window
        return clef_window.validate(step)
    if step.get("via")=="clef_pixels":
        from skydive_pipeline import clef_pixels
        return clef_pixels.validate(step)
    if op=="wait_label":
        return validate_label(step,accessibility="uia")
    if op=="draft":
        ensure(set(step)<={"action","target","region","text","wait_ms"},"Unpassendes Feld bei draft.")
        number(step.get("wait_ms",0),0,10000,"wait_ms")
        draft.validate(step.get("target"),step.get("region"),step.get("text"))
        return
    if op in ("key","hold","type","focus","wait_change"):
        fields={"key":{"key"},"hold":{"keys","duration_ms"},"type":{"text"},"focus":{"window"},"wait_change":{"threshold","timeout_ms","region"}}
        ensure(set(step)<=fields[op]|{"action","wait_ms"},"Unpassendes Feld bei "+op)
        number(step.get("wait_ms",0),0,10000,"wait_ms")
        if op=="key":keycodes(step.get("key"))
        elif op=="hold":
            holdcodes(step.get("keys"))
            number(step.get("duration_ms"),16,2500,"duration_ms")
        elif op=="type":
            s=step.get("text")
            ensure(type(s) is str and 0<len(s.encode("utf-16-le"))<=8192 and
                   all(ord(c)>=32 and ord(c)!=127 for c in s),
                   "Einzeiliger Text mit bis zu 4096 UTF-16-Einheiten. Mehrzeilige Entwürfe mit draft einfügen.")
        elif op=="focus":window_id(step.get("window"))
        else:
            number(step.get("timeout_ms",3000),1,60000,"timeout_ms")
            value=step.get("threshold",.08)
            ensure(type(value) in (float,int) and 0<value<=2,"Ungültige Änderungsschwelle.")
            if "region" in step:validate({"target":"read","region":step["region"]})
        return
    allowed={"target","action","via","region","colors","tolerance","ticks","follow_ms","history",
             "to","wait_ms","choices","duration_ms","anchor","point","speed","waypoints"}
    ensure(isinstance(step,dict) and set(step)<=allowed,"Unbekannte Felder im Schritt.")
    goal=step.get("target")
    ensure(isinstance(goal,str) and 0<len(goal.strip())<=200,"Kurze Zielbeschreibung fehlt.")
    action=step.get("action","click")
    via=step.get("via","auto")
    ensure(action in ("move","click","right","middle","double","wheel","hwheel","drag"),"Unbekannte Mausaktion.")
    ensure(via in ("auto","uia","ocr","decision","clef","vision","color","preview"),"Unbekannter Auswahlmodus.")
    from skydive_pipeline.preview_target import validate_point
    validate_point(step)
    if "anchor" in step:
        ensure(isinstance(step["anchor"],str) and re.fullmatch("[0-9a-f]{16}",step["anchor"])
               and via in ("auto","uia","ocr","preview") and not step.get("follow_ms"),"Ungültige Zielreferenz.")
    if "region" in step:
        b=step["region"]
        ensure(type(b) is list and len(b)==4 and all(type(v) is int and 0<=v<=32768 for v in b),
               "region erwartet [x,y,Breite,Höhe].")
    number(step.get("wait_ms",0),0,10000,"wait_ms")
    number(step.get("history",1),1,3,"history")
    if "history" in step: ensure(via=="vision","history erfordert vision.")
    if action in ("wheel","hwheel"):
        ensure(number(step.get("ticks",0),-12,12,"ticks")!=0,"ticks darf nicht 0 sein.")
    else: ensure("ticks" not in step,"ticks erfordert wheel oder hwheel.")
    if action=="drag":
        point=step.get("to")
        ensure(type(point) is list and len(point)==2 and all(type(v) is int and 0<=v<=32768 for v in point),
               "drag erfordert ein Endziel to=[x,y].")
        number(step.get("duration_ms",180),60,2500,"duration_ms")
    else: ensure("to" not in step and "duration_ms" not in step,"Endpunkt erfordert drag.")
    if via=="color":
        colors=step.get("colors")
        ensure(isinstance(colors,dict) and 1<=len(colors)<=12,
               "colors erwartet 1 bis 12 benannte Farben.")
        ensure(all(isinstance(k,str) and k.strip() and len(k)<=200 for k in colors),
               "Farbnamen müssen 1 bis 200 Zeichen lang sein.")
        ensure(all(isinstance(v,str) and re.fullmatch("#[0-9a-fA-F]{6}",v) for v in colors.values()),
               "Farbwerte im Format #RRGGBB angeben.")
        ensure(len(set(v.lower() for v in colors.values()))==len(colors),"Doppelte Farbwerte.")
        number(step.get("tolerance",16),0,45,"tolerance")
    else: ensure(not {"colors","tolerance"}&set(step),"Farboptionen erfordern color.")
    number(step.get("follow_ms",0),0,15000,"follow_ms")
    ensure(not step.get("follow_ms") or (action in ("move","click") and via in ("color","vision")),
           "Nachführung erfordert move oder click mit color oder vision.")
    if "choices" in step:
        names=step["choices"]
        ensure(via in ("decision","clef") and isinstance(names,list) and 1<=len(names)<=32 and
               all(isinstance(s,str) and 0<len(s)<=100 for s in names),"choices erfordert decision und Beschriftungen.")


def region_of(step):
    return {"region":step["region"]} if "region" in step else {}


def visible_controls(region):
    from skydive_pipeline.targets import controls
    return controls(native("controls",**region),region.get("region"))


def find_exact(data, goal):
    matches = [c for c in data if norm(c["label"])==norm(goal)]
    ensure(len(matches)<2,"Ziel mehrfach sichtbar. Ausschnitt eingrenzen.")
    return matches[0] if matches else None


def locate(step,*,permit=None,route=None):
    expected=None
    if step.get("via")=="preview":
        ensure(task is not None,"Aktive Sitzung erforderlich.")
        view=task.anchors.reference(native("stats"),step)
        raw=native("vision",region=list(view.region),size=1024)
        ensure(tuple(raw["box"])==view.region,"Bildbereich geändert.")
        point,end=view.verify(base64.b64decode(raw["jpeg"],validate=True),step)
        return point,dict(source="preview",label=step["target"],frame=raw["frame"],compare_radius=view.compare_radius,
                          **({"route_points":view.route_points} if step.get("waypoints") else {}),
                          **({"end_point":list(end),"end_compare_radius":view.end_compare_radius} if end else {}))
    if "anchor" in step:
        ensure(task is not None,"Aktive Sitzung erforderlich.")
        step,expected=task.anchors.restrict(native("stats"),step)
    goal=step["target"]
    via=step.get("via","auto")
    region=region_of(step)
    if via=="vision":
        return visual(goal,region)
    candidates=[]
    meta={}
    source="controls"
    if via!="ocr":
        try:
            candidates=visible_controls(region)
        except RuntimeError:
            if via in ("uia","clef") or dll.sky_watch(0):raise
    target=find_exact(candidates,goal)
    if via=="ocr" or (via not in ("uia","clef") and (not candidates or (not target and via=="auto"))):
        source="ocr"
        try:
            raw=native("ocr",**region)
        except RuntimeError:
            raise
        candidates=raw["targets"]
        if route:
            from skydive_pipeline.targets import visible
            route.recheck(visible(candidates,step["region"]))
        if permit:
            from skydive_pipeline.targets import visible
            context=permit.verify(step,visible(candidates,step["region"]))
            # Compare the entire context label with the same pinned OCR frame.
            cx,cy=center(context)
            ref=native("compare",x=cx,y=cy,radius=max(context[2:])//2+2)
            ensure(ref["change"]==0 and ref["contrast"]>=12,"Auftragskontext hat sich verändert.")
        target=find_exact(candidates,goal)
        meta["frame"]=raw["frame"]
    # A visible label can be resolved locally before invoking semantic vision.
    if (via=="auto" and not target and task and task.settings.grounding and task.settings.decision_mode=="model"
            and not getattr(task.settings.decision,"remote",False)):
        from skydive_pipeline.task import model_status
        ready=model_status(task.settings)
        if ready["grounding"]["ready"] and ready["decision"]["ready"]:
            return visual(goal,region)
    if via in ("decision","clef"):
        if "choices" in step:
            allowed={norm(n) for n in step["choices"]}
            candidates=[c for c in candidates if norm(c["label"]) in allowed]
            ensure(bool(candidates),"Keine zugelassene Beschriftung sichtbar.")
        if target and via!="clef":
            ensure(target in candidates,"Ziel außerhalb der zulässigen Auswahl.")
            candidates=[target]
        opts=[f'{c["role"]} {json.dumps(c["label"],ensure_ascii=False)} bei {center(c["box"])}'
              for c in candidates]
        if via=="clef":
            clef_vision.binding(task.settings)
            ensure(opts and len(opts)==len(step["choices"]) and
                   len({norm(c["label"]) for c in candidates})==len(opts),
                   "Clef-Auswahl unvollständig oder mehrdeutig.")
            rx,ry,rw,rh=step["region"]
            ensure(rw>=4 and rh>=4,"Clef-Ausschnitt zu klein.")
            opts=[f'{c["role"]} {json.dumps(c["label"],ensure_ascii=False)} '
                  f'at image x={(center(c["box"])[0]-rx)/rw:.1%}, y={(center(c["box"])[1]-ry)/rh:.1%}'
                  for c in candidates]
            with task.inference:
                head,started,image,raw,signature=clef_vision.sample(
                    getattr(task,"last_visual_click",None),lambda:model_image(region),
                    lambda:native("stats"),lambda:dll.sky_watch(0),step["region"])
                selected,info=task.choose(image,goal,opts)
                ensure(type(selected) is int and 0<=selected<len(opts),"Ungültige Bildauswahl.")
                clef_vision.current(head,native("stats"),started,dll.sky_watch(0))
                ensure(target is None or candidates[selected]==target,"Clef widerspricht dem eindeutigen Ziel.")
                info["vision_frame"]=raw["frame"]
            clef_vision.binding(task.settings)
            target=candidates[selected]
            meta.update(info,model_input="image",vision_select_ms=timing(started),
                        _started=started,_target=target,_signature=signature)
        elif target is not None:
            meta["decision"]="exact-label"
        else:
            ensure(bool(opts),"Keine sichtbaren Ziele für die Auswahl.")
            selected, info=choose(goal,opts,region)
            meta.update(info)
            target=candidates[selected]
        ensure(sum(norm(c["label"])==norm(target["label"]) for c in candidates)==1,
               "Beschriftung mehrfach sichtbar. Ausschnitt eingrenzen.")
    ensure(target is not None,"Keine eindeutige sichtbare Beschriftung gefunden.")
    if expected is not None:
        from skydive_pipeline.anchors import check_match
        check_match(expected,target)
    if source=="controls":
        if via=="clef":
            x,y=center(target["box"])
            ensure(native("compare",x=x,y=y,radius=24)["change"]==0,"Clef-Bild geändert.")
        if meta.get("model"):
            fresh=find_exact(visible_controls(region),target["label"])
            ensure(target==fresh,"Windows-Bedienelement hat sich geändert.")
        x,y=center(target["box"])
        if via=="clef":
            # Never replace the model's reference with a possibly changed crop.
            meta["frame"]=meta["vision_frame"]
        else:
            bounds=native("stats")["bounds"]
            a,b=max(0,x-56),max(0,y-56)
            meta["frame"]=native("pin",region=[a,b,min(113,bounds[2]-a),min(113,bounds[3]-b)])["frame"]
    meta.update(source="uia" if source=="controls" else "ocr",label=target["label"])
    return center(target["box"]),meta

def track(step, apply):
    if step.get("via")=="vision":
        (x,y),meta=visual(step["target"],region_of(step),tracking=True)
        meta["video_samples"]=meta.pop("samples")
        meta["seed"]=[x,y]
        return follow(step,apply,"match",{"x":x,"y":y},meta)
    colors=step["colors"]
    names=list(colors)
    meta={"source":"color"}
    if len(names)>1:
        exact=[i for i,n in enumerate(names) if norm(n)==norm(step["target"])]
        if len(exact)==1:
            index=exact[0]
            meta["decision"]="exact-color"
        else:
            index,decision=choose(step["target"],names,region_of(step))
            meta.update(decision)
        ensure(not exact or exact==[index],"Farbwahl widerspricht dem eindeutigen Zielnamen.")
    else:
        index=0
        ensure(norm(step["target"])==norm(names[0]),"Einzelne Farbe braucht exakt den angegebenen Zielnamen.")
    name=names[index]
    spec=dict(rgb=int(colors[name][1:],16),tolerance=step.get("tolerance",16),**region_of(step))
    meta["label"]=name
    return follow(step,apply,"color",spec,meta)


_color_motion=deque(maxlen=8)


def aim(trail,point,box,meta):
    """Estimate motion over recent distinct frames, then constrain it to the visible surface."""
    if len(trail)<3:return point
    end,x,y=trail[-1]
    start,a,b=trail[0]
    if end-start<24 or end-start>165:return point
    vx,vy=(x-a)/(end-start),(y-b)/(end-start)
    # Frame arrivals jitter. Check the actual direction and cross-track error
    # rather than assuming equal steps in time.
    length=((x-a)**2+(y-b)**2)**.5
    if length<4 or length>150:return point
    last=0.
    for _,px,py in trail:
        progress=((px-a)*(x-a)+(py-b)*(y-b))/length
        drift=abs((px-a)*(y-b)-(py-b)*(x-a))/length
        if progress<last-2 or drift>4 or progress-last>80:return point
        last=progress
    # Typical click delivery on this machine takes 25–45 ms. Keep the point
    # inside the observed target and on the same contiguous colour.
    def offset(speed,size):
        limit=min(16,int(size*.36))
        return max(-limit,min(limit,round(speed*39)))
    dx,dy=offset(vx,box[2]),offset(vy,box[3])
    if abs(dx)+abs(dy)<2:return point
    checked=native("lead",x=x,y=y,dx=dx,dy=dy)
    meta["measured_point"]=[x,y]
    meta["checked_frame"]=checked["frame"]
    return checked["x"],checked["y"]


def input_boundary(receipt, fallback):
    """Prefer the native frame fence recorded after dispatch, including long text/drag actions."""
    frame = receipt.get("input_frame") if isinstance(receipt,dict) else None
    return max(frame,fallback) if type(frame) is int else fallback


def follow(step,apply,method,spec,meta):
    duration=step.get("follow_ms",0)
    if duration and apply:notice("follow",duration/1000+.15)
    # A click immediately following a colour track can reuse its last few positions.
    key=(spec.get("rgb"),spec.get("tolerance"),tuple(spec.get("region",())))
    trail=deque(maxlen=8)
    if method=="color" and not duration and _color_motion and _color_motion[0]==key:
        trail.extend(_color_motion[1])
    _color_motion.clear()
    if trail and step.get("action")=="click":
        current=native("stats")
        if current["age_ms"]>10:
            native("wait",after=current["frames"],ms=45)
    deadline=clock()+duration/1000
    count=0
    timings=[]
    last=None
    while True:
        t=clock()
        hit=native(method,**spec)
        ensure("box" in hit,"Farbziel fehlt, ist verdeckt oder mehrdeutig.")
        box=hit["box"]
        point=center(box)
        stamp=hit["timestamp"]
        while trail and stamp-trail[0][0]>135:trail.popleft()
        if not trail or stamp>trail[-1][0]:
            trail.append((stamp,*point))
        if last:
            limit=max(35,max(box[2:])*1.5)
            ensure(abs(point[0]-last[0])<limit and abs(point[1]-last[1])<limit,
                   "Ziel ist gesprungen. Nachführung angehalten.")
        if duration and apply:
            native("send",kind="move",x=point[0],y=point[1])
        if method=="match":
            spec.update(lastX=point[0],lastY=point[1])
        timings.append(timing(t))
        count+=1
        last=point
        if clock()>=deadline:
            break
        tick={"frames":hit["frame"]}
        while clock()<deadline:
            tick=native("wait",after=hit["frame"],ms=min(80,max(1,int((deadline-clock())*1000))))
            if tick["frames"]>hit["frame"]:break
        if clock()>=deadline and step.get("action")!="click":break
        if clock()>=deadline and tick["frames"]==hit["frame"]:
            native("wait",after=hit["frame"],ms=45)
    if method=="color" and duration and step.get("action")=="move":
        _color_motion.extend((key,tuple(trail)))
    if step.get("action")=="click" and len(trail)>1:
        point=aim(trail,point,box,meta)
    if duration and step.get("action")=="click":
        current=native("stats")
        ensure(current["age_ms"]<=95 and current["frames"]-hit["frame"]<=1 and count>=2,
               "Kein frisches Ziel zum Abschließen der Nachführung.")
        if apply:
            notice("click")
            stamp=clock()
            receipt=native("send",kind="click",x=point[0],y=point[1])
            meta["input_frame"]=input_boundary(receipt,hit["frame"])
            meta["input_ms"]=timing(stamp)
            meta["clicked_after_tracking"]=True
    meta.update(frame=hit["frame"],samples=count,tracking_ms=round(sum(timings)/count,2),
                tracking_p95_ms=sorted(timings)[min(count-1,int(count*.95))])
    return point,meta


def motion_guard(guard):
    input_review.check()
    ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
    if guard:guard.check()


def sample_sender(before):
    return move_sink(dll,before,lambda x,y:native("send",kind="move",x=x,y=y),indicator)


def separate_reviewed_click(before,step,point,guard):
    """Keep distinct reviewed singles outside the user's double-click interval."""
    if not input_review.active() or task is None:
        return None
    kind=step.get("action")
    if kind not in ("click","right","middle","double"):
        return None
    button="click" if kind=="double" else kind
    interval=U.GetDoubleClickTime()
    extent=(U.GetSystemMetrics(36),U.GetSystemMetrics(37))
    ensure(type(interval) is int and 0<interval<=5000 and
           all(type(v) is int and v>0 for v in extent),"Klickabstand nicht prüfbar.")
    last=getattr(task,"reviewed_click",None)
    if last and last[3]==button:
        deadline=clef_vision.repeat_deadline(last,before,point,extent)
        if deadline>clock():
            input_review.check(deadline-clock())
            def stable():
                motion_guard(guard)
                state=native("stats")
                ensure(state["foreground"] and all(state[k]==before[k] for k in ("window","generation","bounds")),
                       "Fenster während der Klickpause verändert.")
                task.anchors.restrict(state,step)
            clef_vision.wait_until(deadline,stable)
            stable()
    return button,interval/1000+.016


def pointer_approach(before,point,step,guard):
    if not before.get("timed_pointer"):
        return 0
    origin=native("motion_origin").get("local")
    if origin is None:return 0
    path=Flight.plan(origin,point,dpi=before["dpi"],
                     speed=step.get("speed",getattr(task,"cursor_speed","balanced")))
    if not path.seconds:return 0
    input_review.check(path.seconds)
    moves=path.play(sample_sender(before),lambda:motion_guard(guard))
    motion_guard(guard)
    return moves


def execute_step(step,apply,after_input=None,gesture=None,guard=None,permit=None,route=None,flow=None):
    t=clock()
    pause=step.get("wait_ms",0)
    if pause:
        until=clock()+pause/1000
        while clock()<until:
            ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
            time.sleep(min(.03,max(0,until-clock())))
    if guard and step.get("action")!="wait_change":
        guard.ready()
    before=native("stats")
    kind=step.get("action","click")
    if apply:
        window=step.get("window") if kind=="focus" else before["window"]
        hwnd,pid=map(int,window.split("."))
        actual=W.DWORD()
        U.GetWindowThreadProcessId(hwnd,C.byref(actual))
        ensure(actual.value==pid,"Fenster wurde geschlossen oder ersetzt.")
        handle=K.OpenProcess(0x1000,False,pid)
        ensure(bool(handle),"Prozesskontext ist nicht lesbar.")
        try:
            path=C.create_unicode_buffer(32768)
            size=W.DWORD(len(path))
            ensure(K.QueryFullProcessImageNameW(handle,0,path,C.byref(size)),"Prozessname ist nicht lesbar.")
            ensure(Path(path.value).name.casefold() not in SYSTEM_APPS,
                   "System- und Terminalfenster sind für Eingaben gesperrt.")
        finally:
            K.CloseHandle(handle)
        effect=risk_category(step.get("target",""),step.get("text",""),
                             key=step.get("key","") if kind=="key" else "")
        if effect and not permit:raise ConfirmationNeeded(effect,"request")
    notice(kind if apply else "preview")
    if step.get("via")=="clef_window":
        if "window_state" in step:
            from skydive_pipeline import clef_caption
            ensure(not (permit or guard or route),"Fenstergröße nur als eigener Bildplan.")
            return clef_caption.execute(sys.modules[__name__],step,apply,before)
        ensure(flow is not None and not (permit or guard or route),"Fenstersuche nur als eigene Bildfolge.")
        return flow.step(step,apply)
    if step.get("via")=="clef_pixels":
        from skydive_pipeline import clef_pixels
        ensure(not (permit or guard or route),"Bildklick separat ohne Zielpfad ausführen.")
        return clef_pixels.execute(sys.modules[__name__],step,apply,before)
    if kind=="focus":
        if getattr(task,"simulation",None):task.simulation.close()
        _color_motion.clear()
        _grounding.clear()
        changed=native("switch",activate=apply,**window_id(step["window"]))
        return dict(action=kind,window=changed["window"],activation=changed["activation"],applied=apply,elapsed_ms=timing(t))
    if kind=="draft":
        def check():
            ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
            if guard:guard.check()
        info=draft.transact(dll,before["window"],before["bounds"],step["target"],step["region"],
                            step["text"],check,mode="write" if apply else "preview",focused=True)
        return dict(action=kind,window=before["window"],applied=apply,elapsed_ms=timing(t),**info,
                    **({"input_frame":before["frames"]} if apply else {}))
    if kind=="hold":
        codes=holdcodes(step["keys"])
        ms=step["duration_ms"]
        if apply:
            if guard:guard.check()
            notice("hold",ms/1000+.25)
            input_review.check(ms/1000)
            native("chord",codes=codes,ttl_ms=ms+80)
            try:
                until=clock()+ms/1000
                while True:
                    input_review.check()
                    ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
                    left=until-clock()
                    if left<=0:break
                    time.sleep(min(.008,left))
            finally:
                receipt=native("disarm") if dll.sky_watch(0) else native("chord",codes=[])
        return dict(action=kind,window=before["window"],applied=apply,keys=step["keys"],
                    duration_ms=ms,elapsed_ms=timing(t),input_frame=input_boundary(receipt,before["frames"]) if apply else None)
    if kind in ("key","type"):
        args={"codes":keycodes(step["key"])} if kind=="key" else {"text":step["text"]}
        if guard:guard.check()
        if apply:receipt=native("keyboard",**args)
        return dict(action=kind,window=before["window"],applied=apply,elapsed_ms=timing(t),
                    **({"input_frame":input_boundary(receipt,before["frames"])} if apply else {}),
                    **({"characters":len(step["text"])} if kind=="type" else {"key":step["key"]}))
    if kind=="wait_change":
        event=observe(step.get("timeout_ms",3000),step.get("threshold",.08),step.get("region"),after_input)["event"]
        ensure(event,"Keine ausreichende visuelle Änderung. Folge gestoppt.")
        return dict(action=kind,applied=False,event=event,elapsed_ms=timing(t))
    tracking=step.get("via")=="color" or bool(step.get("follow_ms"))
    if tracking:
        point,meta=track(step,apply)
    else:
        point,meta=locate(step,permit=permit,route=route) if permit or route else locate(step)
    x,y=point
    visual_start=meta.pop("_started",None)
    visual_target=meta.pop("_target",None)
    signature=meta.pop("_signature",None)
    effect=risk_category(label=meta.get("label",""))
    if effect and not permit:raise ConfirmationNeeded(effect,"visible_label")
    spacing=separate_reviewed_click(before,step,point,guard) if apply else None
    if not tracking:
        radius=meta.pop("compare_radius",46)
        check=native("compare",x=x,y=y,radius=radius)
        if radius>46:
            ensure(check["change"]==0,"Umriss des Bildziels hat sich verändert.")
        ensure(check["change"]<.025 and check["contrast"]>=12,"Ziel hat sich verändert oder ist nicht sichtbar.")
        meta["checked_frame"]=check["frame"]
    if kind=="drag":
        x2,y2=meta.get("end_point",step["to"])
        ensure(x2<before["bounds"][2] and y2<before["bounds"][3],"Endpunkt außerhalb des Fensters.")
        drag_path=DragPath.plan((x,y),(x2,y2),bounds=before["bounds"][2:],
                                waypoints=meta.pop("route_points",step.get("waypoints",())),
                                dpi=before.get("dpi",96),speed=step.get("speed",getattr(task,"cursor_speed","balanced")),
                                duration_ms=step.get("duration_ms"))
    send=apply and not step.get("follow_ms")
    if send:
        notice(kind)
        if guard:guard.check()
        current=native("stats")
        if "anchor" in step:
            task.anchors.restrict(current,step)
        if route:route.current()
        if permit:
            ensure(check["change"]==0,"Ziel hat sich verändert.")
            permit.spend(step)
            meta.pop("label",None)
            meta[permit.scope.flag]=True
        meta["input_frame"]=current["frames"]
    if send and not (tracking or permit or route or visual_start is not None):
        # Never route across other windows, or turn a game/look event into a glide.
        approach=pointer_approach(before,point,step,guard)
        if approach:
            meta["approach_moves"]=approach
            if kind!="move":
                current=native("stats")
                if "anchor" in step:task.anchors.restrict(current,step)
                check=native("compare",x=x,y=y,radius=radius)
                ensure(check["change"]<.025 and check["contrast"]>=12
                       and (radius<=46 or check["change"]==0),
                       "Ziel hat sich während der Bewegung verändert.")
                meta["checked_frame"]=check["frame"]
                meta["input_frame"]=current["frames"]
    if kind=="drag" and step.get("via")=="preview":
        # Only a preview pins both locations. Recheck the drop area last, before button down.
        end=native("compare",x=x2,y=y2,radius=meta.pop("end_compare_radius"))
        ensure(end["change"]==0 and end["contrast"]>=12,"Ziehziel hat sich verändert oder ist nicht sichtbar.")
        meta["end_checked_frame"]=end["frame"]
        if send:meta["input_frame"]=end["frame"]
    if send:
        start=clock()
        if visual_start is not None:
            def stable():
                clef_vision.current(before,native("stats"),visual_start,dll.sky_watch(0))
                if guard:guard.check()
            stable()
            cursor=W.POINT()
            ensure(U.GetPhysicalCursorPos(C.byref(cursor)),"Mausposition fehlt.")
            left,top,w,h=before["bounds"]
            origin=cursor.x-left,cursor.y-top
            ensure(0<=origin[0]<w and 0<=origin[1]<h,"Zeiger außerhalb des Zielfensters.")
            meta["moves"]=clef_vision.motion(origin,point,sample_sender(before),stable,
                dpi=before.get("dpi",96),speed=getattr(task,"cursor_speed","balanced"),
                budget=visual_start+.450-clock())
            due=clef_vision.repeat_deadline(getattr(task,"last_visual_click",None),before,point,
                    (U.GetSystemMetrics(36),U.GetSystemMetrics(37)))  # SM_CX/YDOUBLECLK
            if due>clock():
                waiting=clock()
                clef_vision.wait_until(due,stable)
                meta["single_click_wait_ms"]=timing(waiting)
                stable()
            ensure(visual_target==find_exact(visible_controls(region_of(step)),visual_target["label"]),
                   "Clef-Ziel verschoben.")
            check=native("compare",x=x,y=y,radius=46)
            ensure(check["change"]==0 and check["contrast"]>=12,"Clef-Ziel geändert.")
            clef_vision.binding(task.settings)
            stable()
            meta["vision_to_input_ms"]=timing(visual_start)
            meta["_vision_start"]=visual_start
        if kind=="drag":
            gesture=gesture or Drag()
            sample=sample_sender(before)
            input_review.check(sum(p.seconds for p in drag_path.segments))
            gesture.begin()
            native("send",kind="down",x=x,y=y)
            gesture.pressed((x,y))
            def drag_move(px,py):
                sample(px,py)
                gesture.moved((px,py))
            motion_guard(guard)
            # Confirm the held origin after the down receipt. Preserve the
            # Windows 7 ms cadence for explicitly timed legacy drags.
            drag_move(x,y)
            drag_path.play(drag_move,lambda:motion_guard(guard),clock=clock,sleep=time.sleep,
                           tick=.007 if "duration_ms" in step else .008)
            motion_guard(guard)
            receipt=native("send",kind="up",x=x2,y=y2)
            gesture.released()
            meta.update(end_point=[x2,y2],moves=gesture.moves)
        elif kind!="move" or not meta.get("approach_moves"):
            input_review.check()
            receipt=native("send",kind=kind,x=x,y=y,ticks=step.get("ticks",0))
            if spacing:
                task.reviewed_click=(before["window"],before["generation"],point,spacing[0],clock()+spacing[1])
            if visual_start is not None:
                task.last_visual_click=(before["window"],before["generation"],point,signature,
                                        clock()+U.GetDoubleClickTime()/1000+.016)
        if kind!="move":meta["input_frame"]=input_boundary(receipt,meta["input_frame"])
        meta["input_ms"]=timing(start)
    if apply and kind=="move":
        # A timed approach or follow already sent the destination. Never resend it.
        motion_guard(guard)
        current=finish_move(native,before,point)
        if "anchor" in step:task.anchors.restrict(current,step)
        meta["input_frame"]=current["frames"]
    meta.update(action=kind, point=[x,y], applied=apply, elapsed_ms=timing(t), first_frame=before["frames"])
    return meta


def scan_label(region,source):
    if source=="uia":
        rows=visible_controls({"region":region})
        return rows,native("stats")["frames"]
    from skydive_pipeline.targets import visible
    raw=native("ocr",region=region)
    return visible(raw["targets"],region),raw["frame"]


def run_route(req):
    from contextlib import contextmanager
    from skydive_pipeline.goal_route import Route
    path=Route(req,task,describe,scan_label,
               lambda seq,t:native("wait",after=seq,ms=max(1,int(t*1000))),
               lambda:bool(dll.sky_watch(0)))
    @contextmanager
    def arm():
        native("arm")
        try:yield
        finally:
            native("disarm")
            if not dll.sky_watch(0):native("forget")
    def send(step,permit,route):
        validate(step)
        _grounding.clear()
        return execute_step(step,True,permit=permit,route=route)
    return path.follow(arm,send)


def run(plan,apply,*,guard=None,permit=None):
    ensure(type(plan) is list and 1<=len(plan)<=32,"Erwartet wird ein JSON-Array mit 1–32 Schritten.")
    ensure(type(apply) is bool,"Ungültige Eingabefreigabe.")
    for step in plan:
        validate(step)
        ensure(not apply or "action" in step,"Für eine Eingabe muss action ausdrücklich angegeben sein.")
        ensure(live is not None or step.get("action")!="wait_change",
               "wait_change erfordert den Live-Encoder. Kein Schritt ausgeführt.")
    clef_vision.check_plan(plan,apply)
    window_search=any(s.get("via")=="clef_window" for s in plan)
    pixels=window_search or any(s.get("via")=="clef_pixels" for s in plan)
    if window_search:
        from skydive_pipeline import clef_window
        ensure(not (guard or permit or getattr(task,"simulation",None)),
               "Fenstersuche ohne zusätzliche Eingabefreigaben ausführen.")
        caption=any("window_state" in s for s in plan)
        if caption:
            ensure(len(plan)==1 and plan[0].get("via")=="clef_window",
                   "Nach Größenänderungen die Aufnahme im Client erneuern.")
        else:
            clef_window.check_plan(plan,apply)
    elif pixels:
        ensure(len(plan)==1 and not (guard or permit or getattr(task,"simulation",None)),
               "Reine Bildauswahl einzeln und ohne zusätzliche Eingabefreigaben ausführen.")
        ensure(not apply or "effect_region" in plan[0] or "window_state" in plan[0],
               "Für den Bildklick ist ein Kontrollbereich oder Fensterzustand erforderlich.")
    if pixels or any(s.get("via")=="clef" for s in plan):
        ensure(task is not None,"Sitzung mit Auftragsziel erforderlich.")
        clef_vision.binding(task.settings)
    if permit:
        ensure(apply and plan==[permit.step],"Ein Zielverweis gilt nur für einen einzelnen Klick.")
    else:
        warning=plan_warning(plan,windows=True,apply=apply)
        if warning:return warning
    gate=None
    if any(s.get("action")=="wait_label" for s in plan):
        gate=LabelGate(plan,lambda:native("stats"),scan_label,
                       lambda seq,t:native("wait",after=seq,ms=max(1,int(t*1000))),
                       lambda:bool(dll.sky_watch(0)),dll)
    results=[]
    gesture=Drag()
    visual_clock=None
    try:
        if pixels:
            from skydive_pipeline import clef_pixels
            capture_refreshed=clef_pixels.prepare(sys.modules[__name__],native("stats"))
            if window_search:
                flow=None if caption else clef_window.WindowFlow(sys.modules[__name__],native("stats"),plan)
        if apply and plan[0].get("action")!="focus":
            state=native("stats")
            if not state["foreground"]:
                if owned_dialog.annotate(state).get("modal"):
                    return {"error":"Zielfenster durch Dialog blockiert.","code":"dialog_pending",
                            "stream":state,"steps":[],"check_effect_before_retry":True}
                return {"error":"Zielfenster im Hintergrund. Keine Eingabe ausgeführt.","code":"focus_required",
                        "stream":state,"steps":[],"focus_step":{"action":"focus","window":state["window"]}}
            native("arm")
        for i,step in enumerate(plan):
            try:
                if step.get("via") in ("uia","color","decision","clef","clef_pixels","clef_window","ocr") or step.get("action") in ("type","draft","key","hold"):
                    _grounding.clear()
                # The UI may repaint before the input call returns. Include those frames in wait_change.
                if apply and step.get("via")=="clef":
                    evidence=plan[i+1]
                    rows,_=scan_label(evidence["region"],evidence.get("via","ocr"))
                    ensure(not find_exact(rows,evidence["target"]),"Erfolgsmerkmal bereits vor dem Klick sichtbar.")
                args=(step,apply,results[-1].get("input_frame") if results else None)
                kwargs={"guard":guard} if guard else {}
                if window_search:kwargs["flow"]=flow
                if permit:kwargs["permit"]=permit
                if step.get("action")=="wait_label":
                    _grounding.clear()
                    previous=next((s["input_frame"] for s in reversed(results) if s.get("input_frame") is not None),None)
                    result=gate.wait(step,i+1,previous) if apply else dict(action="wait_label",applied=False,checked=False)
                elif apply and step.get("action")=="drag":
                    gesture=Drag()
                    result=execute_step(*args,gesture=gesture,**kwargs)
                else:result=execute_step(*args,**kwargs)
                if pixels:
                    result["capture_refreshed"]=capture_refreshed
                if apply and step.get("via")=="clef":
                    visual_clock=result.pop("_vision_start")
                elif visual_clock is not None and step.get("action")=="wait_label":
                    result["vision_to_confirmation_ms"]=timing(visual_clock)
                    visual_clock=None
                results.append(result)
                if guard:guard.sent(result)
                if task:task.progress([result])
                if pixels and result.get("effect_error"):
                    return {"error":result["effect_error"],"code":"pixel_effect_unconfirmed",
                            "steps":results,"stopped":True,"check_effect_before_retry":True}
                if pixels and result.get("restart_capture"):
                    return {"steps":results,"restart_capture":True,
                            "next":"Größe bestätigt. Sitzung schließen und vor weiteren Eingaben neu aufnehmen."}
                if window_search:
                    # Each confirmation already used a frame strictly after dispatch.
                    if not apply:break
                    continue
                if apply and not guard and i+1<len(plan):
                    nxt=plan[i+1].get("action")
                    if result["action"] not in ("move","focus",*OBSERVATIONS) and nxt not in ("key","type","hold",*OBSERVATIONS):
                        # A repaint during the input already counts. Never discard it and then
                        # wait an extra timeout on a now static surface.
                        seq=result.get("input_frame")
                        if seq is None:seq=native("stats")["frames"]
                        native("wait",after=seq,ms=55 if nxt=="focus" else 140)
                    elif nxt in ("type","key") and result["action"] in ("click","double","key"):
                        seq=result.get("input_frame")
                        if seq is None:seq=native("stats")["frames"]
                        native("wait",after=seq,ms=22)
            finally:
                if not pixels and not dll.sky_watch(0) and not _grounding:native("forget")
        return {"steps":results,"stream":describe()}
    except Exception as exc:
        detail=exc.details if isinstance(exc,(ChangedTarget,ConfirmationNeeded,GuardStop,LabelStop,draft.DraftError)) else gesture.error()
        if apply and (pixels or any(s.get("via")=="clef" for s in plan)):
            detail["check_effect_before_retry"]=True
        if isinstance(exc,draft.DraftError) and any(r.get("applied") for r in results):
            detail["check_effect_before_retry"]=True
        if isinstance(exc,MissingTarget):
            detail=dict(code="preview_no_target",
                        next="Den vollständigen Zielrand in einen neuen Ausschnitt aufnehmen und das Ziel prüfen.")
        if isinstance(exc,(ChangedTarget,MissingTarget)) and not results:
            detail.update(check_effect_before_retry=False)
        if isinstance(exc,ConfirmationNeeded):
            detail={**detail,"preview_only":not apply,"preflight":False,
                    "critical_steps":[dict(step=i+1,effect=detail["effect"])]}
            if not apply or not any(s.get("applied") for s in results):
                detail.update(check_effect_before_retry=False,
                    next="Keine Eingabe ausgeführt. Sichtbares Ziel einzeln über skyuse_pipeline mit interactive_approval bestätigen lassen.")
        return {"error":str(exc),"steps":results,"stopped":True,"check_effect_before_retry":apply,**detail}
    finally:
        native("disarm")


def verify_goal(region, timeout_ms, *, wait_for_effect=False):
    """Wait for a repaint after input, without ever replaying the input."""
    # An observer records zero actions even after another authorized worker
    # changed its window. Honour an explicit wait, preserving quick probes.
    limit = 15.0 if wait_for_effect else (1.5 if task.performed else .2)
    deadline=clock()+min(timeout_ms/1000,limit)
    stats=native("stats")
    while True:
        for source in ("controls","ocr"):
            try:
                raw=native(source,**region)
            except RuntimeError:
                if source!="controls" or dll.sky_watch(0):raise
                continue
            proof=goal_evidence.evaluate(task.success,raw,source,stats["frames"],
                                         windows=True,region=region.get("region"))
            if source=="controls" and proof.get("reason")=="incomplete" and not proof["matches"]:
                continue  # An independent OCR pass may still confirm the label.
            if proof["status"]!="not_observed":break
        ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
        if proof["status"]!="not_observed" or clock()>=deadline:break
        frame=proof["frame"]
        timeout=max(0,deadline-clock())
        if live is None:
            if not _native_event(stats,frame,timeout):break
        elif not live.wait(stats["generation"],after=frame,timeout=timeout):break
        # UI Automation has no frame ID. Associate the next lookup with
        # the new paint, not the pre-wait frame from the first iteration.
        updated=native("stats")
        ensure(all(updated[k]==stats[k] for k in ("window","generation","bounds")),
               "Bildstrom gewechselt. Aktuellen Stand erneut prüfen.")
        stats=updated
    return proof


def preview(region, *, marks=False):
    """Return one explicitly requested foreground crop to the calling client."""
    from io import BytesIO
    from PIL import Image
    validate({"target":"read","region":region})
    before=native("stats")
    x,y,w,h=region
    ew,eh=before["bounds"][2:]
    from skydive_pipeline.live_scope import whole_preview
    ensure((min(w,h)>=8 and w*h<=4_000_000 and x+w<=ew and y+h<=eh and (w,h)!=(ew,eh))
           or whole_preview(before,region,marks=marks),
           "Vorschau erfordert einen begrenzten, gültigen Fensterausschnitt.")
    ensure(before["foreground"] and not dll.sky_watch(0),"Vorschau nur im aktiven Zielfenster.")
    notice("observe",.45)
    try:
        raw=native("vision",region=region,size=1024,**({"marks":True} if marks else {}))
        ensure(raw.get("box")==region,"Abweichender Bildausschnitt verworfen.")
        data=raw["jpeg"]
        ensure(isinstance(data,str) and 0<len(data)<=1800000,"Vorschau zu groß. Ausschnitt verkleinern.")
        jpeg=base64.b64decode(data,validate=True)
        with Image.open(BytesIO(jpeg),formats=("JPEG",)) as im:
            width,height=im.size
            scale=min(1.,1024/max(w,h))
            ensure(im.format=="JPEG" and max(width,height)<=1024 and abs(width-w*scale)<=.501 and
                   abs(height-h*scale)<=.501,"Unerwartete Größe der Vorschau.")
            im.verify()
        target={}
        if marks:
            from skydive_pipeline.vision_marks import mark_preview
            jpeg,target=mark_preview(jpeg,region,raw.get("mark_targets"))
            data=base64.b64encode(jpeg).decode("ascii")
        after=native("stats")
        ensure(after["foreground"] and not dll.sky_watch(0) and
               all(before[k]==after[k] for k in ("window","generation","bounds")),
               "Fokus oder Fenster geändert. Bild verworfen.")
        if task:
            if marks:task.anchors.last_preview=None
            else:target=task.anchors.preview(after,region,jpeg)
        return {"preview":{"region":region,"width":width,"height":height,**target,
                           "frame":raw["frame"],"mimeType":"image/jpeg"},"_preview_jpeg":data}
    finally:native("forget")


def request(req, *, observer=False):
    if task:task.before_input(req)
    result=_request(req, observer=observer)
    return task.receipt(result) if task else result


def _text_advice(req, stream, observer):
    """Only explicit facts or label choices. The worker supplies the access mode."""
    background = observer and not req.get("verify_goal")

    def check(current):
        ensure(background or current["foreground"], "Nicht im Vordergrund.")
        ensure(all(current[k] == stream[k] for k in ("window", "generation", "bounds")),
               "Bildstrom gewechselt. Aktuellen Stand erneut prüfen.")
        ensure(not dll.sky_watch(0) and native("desktop")["desktop"] == "interactive",
               "Manuelle Übernahme oder Stopp.")

    with task.inference:
        check(native("stats"))
        if "suggest" in req:
            advice = task.suggest(req["suggest"], guard=lambda: check(native("stats")))
        else:
            advice = task.assess_text(req["facts"], req["assess"], guard=lambda: check(native("stats")))
        latest = describe()
        check(latest)
    return advice, latest


def _read_after_timeout(before, region, match):
    """One exact text lookup, with no control references or adjacent text."""
    def check(state):
        if (dll.sky_watch(0) or native("desktop")["desktop"]!="interactive"
                or any(state[k]!=before[k] for k in ("window","generation","bounds"))):
            raise RuntimeError("Lesesitzung gestoppt oder Fenster verändert.")
    current=native("stats")
    check(current)
    notice("ocr")
    scan=native("ocr",region=region)
    state=describe()
    check(state)
    frame=scan.get("frame")
    rows=scan.get("targets")
    if (type(frame) is not int or frame<1 or not before["frames"]<=current["frames"]<=frame<=state["frames"]
            or not isinstance(rows,list) or len(rows)>=400 or scan.get("incomplete") or scan.get("truncated")):
        raise RuntimeError("Unvollständige oder veraltete Texterkennung.")
    from skydive_pipeline.targets import visible
    hits=[]
    for row in visible(rows,region):
        label=row["label"]
        if norm(label)==match:
            if row.get("truncated") or len(label.encode("utf-16-le","surrogatepass"))>=240:
                raise RuntimeError("Abgeschnittene OCR-Beschriftung.")
            hits.append(dict(label=label,role="text",box=row["box"]))
    return dict(stream=state, source="ocr", fallback="uia_timeout", frame=frame,
                targets=hits[:64], count=len(hits), truncated=len(hits)>64)


def _request(req, *, observer=False):
    op=req["op"]
    if op=="apps":
        from skydive_pipeline.learning import session_launch
        def check_launch():
            ensure(native("desktop")["desktop"]=="interactive","Windows gesperrt oder Desktop inaktiv. Keine Eingabe.")
            ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
        return session_launch(req,task,check_launch)
    if op=="control":
        from skydive_pipeline.control import run_control
        return run_control(sys.modules[__name__],req)
    if op=="stats":return describe()
    if op=="observe":
        if "suggest" in req:
            from skydive_pipeline.label_choice import validate_request
            validate_request(req)
        ensure(not ("assess" in req and "assessments" in req),"assess oder assessments angeben.")
        if "facts" in req:
            ensure("assess" in req and not req.get("preview"),"facts erfordert assess ohne Vorschau.")
        visible=req.get("preview",False)
        if "preview" in req or "marks" in req:
            from skydive_pipeline.vision_marks import validate_preview
            validate_preview(req)
        started=clock()
        after=number(req["after_frame"],0,2147483647,"after_frame") if "after_frame" in req else None
        result=observe(req.get("timeout_ms",30000),req.get("threshold",0),req.get("region"),after)
        if req.get("verify_goal") and not result["timed_out"]:
            observed=result["stream"]
        if visible and not result["timed_out"]:
            result.update(preview(req["region"],marks=True) if req.get("marks") else preview(req["region"]))
            if after is not None:
                ensure(result["preview"]["frame"]>after,"Vorschau nicht aktualisiert.")
            return result
        if not result["timed_out"] and ("facts" in req or "suggest" in req):
            field = "suggestion" if "suggest" in req else "assessment"
            result[field], result["stream"] = _text_advice(req, result["stream"], observer)
        elif not result["timed_out"] and ("assess" in req or "assessments" in req):
            from skydive_pipeline.connection import require_input
            require_input(task.settings,"image")
            region={"region":req["region"]} if req.get("region") else {}
            try:
                with task.inference,decision_scope(region):
                    image,raw=model_image(region)
                    if "assessments" in req:assessment=task.assess_many(image,req["assessments"])
                    else:assessment=task.assess(image,req["assess"])
                ensure(not dll.sky_watch(0),"Manuelle Übernahme oder Stopp.")
                result["assessment"]=dict(assessment,frame=raw["frame"],advisory=True)
                result["stream"]=describe()
            finally:native("forget")
        if not result["timed_out"] and req.get("verify_goal"):
            ensure(task and task.success,"Kein sichtbares Erfolgskriterium hinterlegt.")
            region={"region":req["region"]} if req.get("region") else {}
            notice("verify")
            try:
                remaining=max(0,req.get("timeout_ms",30000)-1000*(clock()-started))
                proof=verify_goal(region,remaining,wait_for_effect=observer and "timeout_ms" in req)
                result["stream"]=describe()
                result["verification"]=goal_evidence.bound(proof,observed,result["stream"],after or 0)
            finally:native("forget")
        return result
    if op=="pipeline":
        from skydive_pipeline.attached import run_attached
        return run_attached(req)
    if op=="run_route":
        return run_route(req)
    if op in ("run_simulation","run_task_click"):
        ensure((op=="run_task_click")==(req.get("task_click") is True),"Ungültige Klickfreigabe.")
        from skydive_pipeline.simulation import ticket
        permit=ticket(task,req)
        return run(req["plan"],True,permit=permit)
    if op=="run":
        ensure(not (req.get("simulation_click") or req.get("task_click") or req.get("route_by_label")),
               "Auftragsklick oder Zielpfad benötigt eine eigene Operation.")
        ensure(not FEEDBACK_OPTIONS.intersection(req),
               "Rückmeldung über run_feedback anfordern.")
        return run(req["plan"],req["apply"])
    if op in ("run_feedback","run_guarded","run_settled"):
        from skydive_pipeline.feedback import run_with_feedback
        ensure(("settle_ms" in req) == (op=="run_settled"),"Ruheprüfung über run_settled anfordern.")
        if op!="run_settled":
            ensure(("guard_region" in req) == (op=="run_guarded"),"Kontrollbereich über run_guarded anfordern.")
        ensure("preview_region" in req or "goal_region" in req or "guard_region" in req,"Ausschnitt für die Rückmeldung fehlt.")
        verify=(lambda args: _request(dict(op="observe",**args))) if task and task.success else None
        return run_with_feedback(req,dll,describe,run,preview,check_goal=verify)
    if op=="inspect":
        notice("ocr" if req.get("ocr") else "inspect")
        region={}
        if req.get("region") is not None:
            validate({"target":"read","region":req["region"]})
            region["region"]=list(req["region"])
        try:
            match=norm(str(req.get("match") or ""))
            # The worker owns the observer flag. No request parameter can
            # opt a controller, whole window or explicit source into recovery.
            eligible=(observer is True and bool(region) and "ocr" not in req and
                      isinstance(req.get("match"),str) and 0<len(match)<120)
            before=native("stats") if eligible else None
            try:
                targets=native("ocr",**region)["targets"] if req.get("ocr") else visible_controls(region)
            except UiSearchTimeout:
                if not before:
                    raise
                x,y,w,h=region["region"]
                width,height=before["bounds"][2:]
                if min(w,h)<4 or x+w>width or y+h>height or (w,h)==(width,height):
                    raise
                return _read_after_timeout(before,region["region"],match)
            # Rank matches over the whole scan before either output limit.
            # Keep source order within each group and preserve ambiguous hits.
            details={}
            if match:
                exact, partial = [], []
                for item in targets:
                    name = norm(item["label"])
                    if name == match:
                        exact.append(item)
                    elif match in name:
                        partial.append(item)
                targets = exact + partial
                details["exact_matches"] = len(exact)
            state=describe()
            shown=targets[:64]
            if task is not None and hasattr(task,"anchors"):
                shown=task.anchors.issue(state,shown,"ocr" if req.get("ocr") else "uia",req.get("region"))
            return {"stream":state,"count":len(targets),"targets":shown,"truncated":len(targets)>64,**details}
        finally:
            _grounding.clear()
            native("forget")
    raise ValueError("Unbekannter Sitzungsbefehl.")
