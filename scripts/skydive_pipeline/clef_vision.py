"""Opt-in local visual clicks. No model discovery by scanning or lifecycle commands."""
from time import perf_counter as clock, sleep
from math import isfinite
from .cursor_motion import Flight

MODEL = "Cloudflare/clef-flash"


def binding(settings):
    from .connection import PublishedDecision, require_input
    ep = require_input(settings, "image")
    if (not isinstance(ep, PublishedDecision) or ep.model != MODEL or ep.remote
            or ep.token_env or ep.checkpoint
            or ep.protocol != "systemone" or ep.auth_ref != "none"):
        raise ValueError("Clef Flash mit Bildfreigabe in Eclipse vLLM auswählen.")
    return ep


def check_plan(plan, apply):
    for i, step in enumerate(plan):
        if step.get("via") != "clef":
            continue
        if (step.get("action") != "click" or not step.get("region") or not step.get("choices")
                or len(set(step["choices"])) != len(step["choices"])):
            raise ValueError("Clef braucht click, region und eindeutige choices.")
        if apply and (i+1 == len(plan) or plan[i+1].get("action") != "wait_label"):
            raise ValueError("Nach einem Clef-Klick ist wait_label erforderlich.")


def _flight(start, end, dpi, speed, budget):
    plan = Flight.plan(start, end, dpi=dpi, speed=speed)
    cap = .24 if speed == "deliberate" else 16/120
    if budget is not None:
        # Leave time for the final pixel comparison. The guard still owns
        # the absolute deadline and can reject a delayed or changed picture.
        if budget <= 0:
            raise RuntimeError("Bildziel vor der Bewegung veraltet.")
        cap = min(cap,max(0.,budget-.020))
    return Flight(plan.origin,plan.target,min(plan.seconds,cap),plan.smooth)


def trajectory(start, end, *, dpi=96, speed="balanced", budget=None):
    yield from _flight(start,end,dpi,speed,budget).samples()


def motion(start,end,move,check,*,dpi=96,speed="balanced",budget=None):
    plan = _flight(start,end,dpi,speed,budget)
    began = clock()
    count = 0
    last = plan.origin
    for delay, point in plan.samples():
        left = began+delay-clock()
        if left < -plan.tick and point != plan.target:
            continue
        if left > 0:
            sleep(left)
        check()
        # A guard or a scheduler stall can consume multiple nominal samples.
        # Send only the current position. Never catch up with historic events.
        elapsed = max(delay,clock()-began)
        point = plan.at(elapsed)
        if point!=last and (point!=plan.target or elapsed>=plan.seconds):
            move(*point)
            last = point
            count += 1
        if elapsed>=plan.seconds:
            break
    return count


def current(before, now, started, stopped):
    age = clock()-started
    if (stopped or not now["foreground"] or
            before.get("dpi")!=now.get("dpi") or
            any(before[k]!=now[k] for k in ("window","bounds","generation"))
            or not 0<=age<=.45):
        raise RuntimeError("Clef-Ziel veraltet oder Steuerung unterbrochen.")


# Two single-click requests in a row can become WM_LBUTTONDBLCLK. The
# interval is a user setting. It does not apply to a different target.
def repeat_deadline(last, state, point=None, extent=(0, 0)):
    if not last:
        return 0
    window, generation, location, _, until = last
    if (window, generation) != (state["window"], state["generation"]):
        return 0
    if point is not None and any(abs(a-b) > d for a,b,d in zip(point, location, extent)):
        return 0
    return until


def wait_until(until, check):
    while True:
        seconds = until - clock()
        if seconds <= 0:
            return
        check()
        sleep(min(.010, seconds))


def sample(previous, read, stats, stopped, region):
    # If the identical crop is requested again, defer sampling so a fresh
    # decision fits the click interval. Only a session-local digest survives.
    head = stats()
    started = clock()
    image, raw = read()
    signature = (tuple(region), hash(image))
    due = repeat_deadline(previous, head)
    if due > clock() + .25 and previous[3] == signature:
        def safe():
            status = stats()
            if stopped() or not status["foreground"] or status.get("dpi")!=head.get("dpi") or any(
                    head[k] != status[k] for k in ("window", "bounds", "generation")):
                raise RuntimeError("Clef-Steuerung unterbrochen.")
        wait_until(due - .25, safe)
        safe()
        head = stats()
        started = clock()
        image, raw = read()
        signature = (tuple(region), hash(image))
    if raw.get("box") != region or raw["frame"] < head["frames"]:
        raise RuntimeError("Clef-Ausschnitt oder Bildfolge verändert.")
    if raw["frame"] == head["frames"]:
        age=head["age_ms"]
        if not isfinite(age) or age<0:
            raise RuntimeError("Ungültiges Bildalter.")
        started -= age/1000
    current(head, stats(), started, stopped())
    return head, started, image, raw, signature


def changed_tiles(previous, image, tile=64):
    """Return one aligned region covering all changed pixels, in capture coordinates."""
    from PIL import ImageChops
    if previous is None or previous.size != image.size:
        return (0,0,*image.size)
    box = ImageChops.difference(previous,image).getbbox()
    if not box:
        return None
    x,y,r,b=box
    return (x//tile*tile,y//tile*tile,min(image.width,((r+tile-1)//tile)*tile),
            min(image.height,((b+tile-1)//tile)*tile))
