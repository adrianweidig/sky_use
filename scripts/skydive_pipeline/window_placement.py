"""One explicit placement request on an existing, exactly identified window."""
import re
import time
from . import ownership


def check_request(req):
    if (set(req) != {"query","window","placement","apply"} or
            not isinstance(req["query"],str) or
            not re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]{1,92}\.exe',req["query"],re.I) or
            req["placement"] not in ("restore","minimize") or req["apply"] is not True):
        raise ValueError("Fensterzustand erfordert exakte EXE, window, placement und apply=true.")


def change(req):
    check_request(req)
    import sky
    import engine as e
    ident = e.window_id(req["window"])
    name = req["query"].casefold()
    if name in e.SYSTEM_APPS:
        raise ValueError("Geschütztes Systemfenster.")
    u,hwnd = e.U,ident["hwnd"]
    u.ShowWindowAsync.argtypes = [e.W.HWND, e.C.c_int]
    lease = sky.Session()
    desired = req["placement"] == "minimize"
    try:
        lease.acquire("control")
        def check():
            if (sky.K.WaitForSingleObject(lease.event,0)!=258 or
                any(u.GetAsyncKeyState(k)&0x8000 for k in (1,2,4,16,17,18,27,91,92))):
                raise RuntimeError("Manuelle Übernahme oder Stopp.")
            rows = e.windows(query=req["query"],include_minimized=True)
            match = next((r for r in rows if r["window"]==req["window"]
                          and r["app"].casefold()==name),None)
            if not match:
                raise RuntimeError("Fenster nicht mehr eindeutig zugeordnet.")
            return match
        before = check()
        if bool(before.get("minimized")) == desired:
            return dict(window=req["window"],changed=False,minimized=desired)
        if desired and not before["active"]:
            raise RuntimeError("Nur das aktive Fenster minimieren.")
        if not e.native("access_check",**ident).get("allowed") or check()!=before:
            raise RuntimeError("Fenster vor der Zustandsänderung verändert.")
        if not u.ShowWindowAsync(hwnd,6 if desired else 9):
            raise RuntimeError("Fensterzustand konnte nicht geändert werden.")
        end = time.monotonic()+1.2
        while time.monotonic()<end:
            row = check()
            if bool(row.get("minimized")) == desired:
                return dict(window=req["window"],changed=True,minimized=desired,active=row["active"])
            time.sleep(.025)
        return dict(error="Fensterzustand unbestätigt.", check_effect_before_retry=True)
    finally:
        try:
            ownership.release(lease)
        finally:
            if lease.event:
                sky.K.CloseHandle(lease.event)
                lease.event = None
