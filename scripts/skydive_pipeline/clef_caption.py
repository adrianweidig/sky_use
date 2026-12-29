"""Bounded visual size controls. A verified size change ends the current WGC feed."""
from time import perf_counter as clock, sleep

from . import clef_pixels as px
from .clef_pixels import require


def validate(step):
    require(set(step)=={"action","via","window_state"} and step["action"]=="click"
            and step["via"]=="clef_window" and step["window_state"] in ("maximized","restored"),
            "Größenwechsel erfordert nur click, clef_window und den Fensterzustand.")


def title_bounds(image):
    """Find one horizontal dash, square and diagonal cross, all in the same row."""
    mask=px.edges(image)
    w,h=image.size
    for y in range(h):
        line=mask.crop((0,y,w,y+1))
        if line.histogram()[255] > w*.65:
            mask.paste(0,(0,y,w,y+1))
    found=[]
    for a,b in px._runs(mask.getprojection()[0],2):
        box=mask.crop((a,0,b,h)).getbbox()
        if not box or b-a<6 or b-a>h:
            continue
        found.append((a,box[1],b,box[3]))
    valid=[]
    for i in range(len(found)-2):
        left,mid,right=found[i:i+3]
        x,y=px.center(mid)
        lx,ly=px.center(left)
        rx,ry=px.center(right)
        gap=rx-x
        if not (gap>=16 and .75*gap<=x-lx<=1.25*gap and .1*gap<w-rx<1.3*gap
                and max(abs(y-ly),abs(y-ry))<=max(4,h*.19)
                and left[3]-left[1] <= (left[2]-left[0])*.48
                and px.square_icon(image,mid) and not px.square_icon(image,right)):
            continue
        # The close symbol must have ink at all four corners and at the centre.
        cross=mask.crop(right)
        dx,dy=cross.size
        if not .65*dx<=dy<=1.4*dx:
            continue
        if not all(cross.crop((a*dx//3,b*dy//3,(a+1)*dx//3,(b+1)*dy//3)).getbbox()
                   for a,b in ((0,0),(2,0),(1,1),(0,2),(2,2))):
            continue
        l=max(0,left[0]-7)
        r=min(w,right[2]+7)
        t=max(0,min(mid[1],right[1],left[1])-6)
        d=min(h,max(mid[3],right[3],left[3])+6)
        if min(left[0]-l,r-right[2],min(mid[1],right[1])-t,d-max(mid[3],right[3]))<3:
            continue
        valid.append(((l,t,r,d),mid))
    require(len(valid)==1,"Keine eindeutige Fensterleiste aus Strich, Quadrat und Kreuz.")
    return valid[0]


def execute(host, step, apply, head):
    validate(step)
    width,height=head["bounds"][2:]
    scale=head["dpi"]/96
    w=min(320,round(155*scale))
    h=min(76,round(36*scale))
    require(width>2*w and height>3*h,"Fenster zu klein für einen sicheren Größenwechsel.")
    region=[width-w,0,w,h]
    image,seq,age=px.read(host.dll,head,region)
    require(age<=450,"Fensterleiste veraltet.")
    (l,t,r,d),(a,b,c,e)=title_bounds(image)
    # Detect and verify on the same limited crop before asking for a position.
    crop=image.crop((l,t,r,d))
    boxes=px.segments(crop)
    require(len(boxes)==3 and px.square_icon(crop,boxes[1]),"Fensterknöpfe nicht trennbar.")
    inner=[width-w+a-2,b-2,c-a+4,e-b+4]
    request=dict(action="click",via="clef_pixels",target="Window size button with a square outline",
                 region=[width-w+l,t,r-l,d-t],within=inner,window_state=step["window_state"])
    receipt=px.execute(host,request,apply,head)
    receipt.update(via="clef_window",scope="caption",discovery_frame=seq)
    return receipt


def last_input():
    # Detect even a brief takeover between the two controller lifetimes.
    import ctypes as c
    class Input(c.Structure):
        _fields_=[("size",c.c_uint32),("stamp",c.c_uint32)]
    event=Input(c.sizeof(Input),0)
    require(c.windll.user32.GetLastInputInfo(c.byref(event)), "Eingabestatus nicht lesbar.")
    return event.stamp


def paired(invoke, args):
    """Own only the requested control session and its single same-window successor."""
    import sky
    import engine
    from . import clef_vision
    from .config import Settings
    plan=args["plan"]
    require(set(args)=={"session","plan","apply"} and len(plan)==2,
            "Größenfolge nur mit zwei expliziten Schritten und eigener Steuerung.")
    for step in plan:
        validate(step)
    require(plan[0]["window_state"]!=plan[1]["window_state"],"Doppelter Fensterzustand.")
    initial=args["session"]
    head=invoke("skyuse_status",dict(session=initial))
    require(head.get("access")=="control" and head.get("foreground") and not head.get("modal")
            and not head.get("model_stream"),"Unveränderte eigene Vordergrundsteuerung erforderlich.")
    window=head["window"]
    goal="Change only this window's size using its title bar. Stop on uncertainty."
    identity=clef_vision.binding(Settings.load()).identity()
    start=clock()
    first=invoke("skyuse_run",dict(args,plan=plan[:1]))
    if first.get("error") or not args["apply"]:
        return dict(first,deferred_steps=1)
    results=first.get("steps",[])
    active=None
    baseline=last_input()
    def guard():
        require(last_input()==baseline,"Manuelle Übernahme oder Stopp.")
        if any(engine.U.GetAsyncKeyState(k)&0x8000 for k in (1,2,4,16,17,18,27,91,92)):
            raise RuntimeError("Manuelle Übernahme oder Stopp.")
        require(px.cursor(engine,head)==tuple(results[0]["point"]),"Manuelle Übernahme oder Stopp.")
        zoomed,actual=px.geometry(engine,head)
        require(zoomed==(plan[0]["window_state"]=="maximized") and
                list(actual)==results[0]["new_size"],"Größe oder Fensterzuordnung verändert.")
        require(clef_vision.binding(Settings.load()).identity()==identity,"Clef-Verbindung geändert.")
    try:
        require(first.get("restart_capture") and len(results)==1 and results[0].get("applied")
                and results[0].get("window_state")==plan[0]["window_state"],
                "Größenwechsel nicht bestätigt.")
        guard()
        then=clock()
        closed=invoke("skyuse_stop",dict(session=initial))
        # A normal explicit stop and a worker already retired with exit code zero
        # are both clean. Never accept a manual, idle, focus or unknown shutdown.
        require(closed.get("stopped") and not closed.get("requires_user_resume")
                and not closed.get("error") and closed.get("code") in (None,"capture_ended","already_stopped"),
                "Aufnahmestopp nicht eindeutig bestätigt. "+str(closed.get("code","unbekannt")))
        while sky.desktop_access()["controller_active"] and clock()-then<.18:
            guard()
            sleep(.006)
        guard()
        require(not sky.desktop_access()["controller_active"],"Steuerung belegt.")
        # Use the same short-lived local controller as Desktop. Keep the
        # named lease, watchdog, permission checks, indicator and receipt path.
        require(engine.task is None and engine.live is None and engine.watcher is None
                and engine.indicator is None,"Lokale Steuerung belegt.")
        active=sky.Session()
        state=active.open(window,False,False,15,goal=goal,access="control")
        require(state["window"]==window and state["foreground"] and not state.get("modal")
                and state["dpi"]==head["dpi"] and not active.stopped.is_set(),
                "Keine frische Aufnahme im selben Fenster.")
        guard()
        rebind=round((clock()-then)*1000,2)
        active.busy=True
        second=active.dispatch(dict(op="run",plan=plan[1:],apply=True))
        results.extend(second.get("steps",[]))
        require(not second.get("error") and len(results)==2 and results[1].get("applied")
                and results[1].get("window_state")==plan[1]["window_state"],
                second.get("error") or "Zweiter Größenwechsel nicht bestätigt.")
        return dict(steps=results,scope="caption",restart_capture=True,session_ended=True,
                    rebind_ms=rebind,sequence_ms=round((clock()-start)*1000,2))
    except (ValueError,RuntimeError,KeyError,OSError) as exc:
        return dict(error=str(exc),steps=results,stopped=True,check_effect_before_retry=True)
    finally:
        if active:
            active.close()
