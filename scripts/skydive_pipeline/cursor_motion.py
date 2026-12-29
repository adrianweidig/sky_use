"""Monotonic, window-local pointer movement. The caller retains its input guard."""
from dataclasses import dataclass
import math
import os
import time

TICK = .008
GLIDE_TICK = 1 / 240
RATES = {"deliberate": 2600, "balanced": 5200, "fast": None}
_NORMAL = 1 - 8 * math.exp(-7)


def reduced_motion():
    return os.environ.get("SKYUSE_REDUCED_MOTION")=="1"


def preset(value):
    if type(value) is not str or value not in RATES:
        raise ValueError("cursor_speed erwartet deliberate, balanced oder fast.")
    return value


def validate_speed(step):
    if "waypoints" in step:
        points = step["waypoints"]
        if (step.get("action") != "drag" or step.get("via") in ("color", "clef", "clef_pixels", "clef_window")
                or type(points) is not list or not 1 <= len(points) <= 32
                or any(type(p) is not list or len(p) != 2 or any(
                    type(v) is not int or not 0 <= v <= 32768 for v in p) for p in points)):
            raise ValueError("waypoints erfordert 1 bis 32 Zwischenpunkte einer Ziehbewegung.")
    if "speed" not in step:
        return
    speed = step["speed"]
    if (step.get("action","click") not in ("move", "click", "right", "middle", "double", "wheel", "hwheel", "drag")
            or "duration_ms" in step or step.get("follow_ms") or step.get("via") in
            ("color", "clef_pixels", "clef_window", "clef")):
        raise ValueError("speed erfordert eine einzelne Zeigeraktion ohne Nachführung oder Dauer.")
    if type(speed) is str and speed in RATES:
        return
    if type(speed) not in (int, float) or not 1 <= speed <= 1.7976931348623157e308:
        raise ValueError("speed erwartet deliberate, balanced, fast oder mindestens 1 Punkt/s.")


def duration(distance, speed="balanced", *, drag=False, local=True):
    """Seconds for a distance in logical desktop points, before pixel rounding."""
    validate_speed(dict(action="move", speed=speed))
    if type(distance) not in (int, float) or not 0 <= distance <= 1e12:
        raise ValueError("invalid_distance")
    if type(speed) is str:
        if speed == "fast" and not drag:
            return 0.
        rate = RATES[speed] or RATES["balanced"]
        if local and not drag:
            distance = 600 * math.log1p(distance / 100) / math.log(7)
    else:
        if speed > 5200 and not drag:
            return 0.
        rate = float(speed)
    return math.ceil(distance / rate * 1e9) / 1e9


def fraction(t, *, tracking=False):
    """A smooth flight or a normalized critically damped approach."""
    if t <= 0:
        return 0.
    if t >= 1:
        return 1.
    if not tracking:
        return t*t*(3 - 2*t)
    return max(0., min(1., (1 - (1 + 7*t)*math.exp(-7*t)) / _NORMAL))


def glide(t):
    """Integrate a smooth velocity ramp over each outer quarter of the trip.

    Position, velocity and acceleration join continuously. The middle half
    has a bounded speed of 4/3 times the average, even over long distances.
    """
    u = min(t, 1-t)
    if u <= 0:
        return 0. if t <= 0 else 1.
    if u < .25:
        x = 4*u
        travel = x*x*x*(1-.5*x)/3
    else:
        travel = (u-.125)*4/3
    return travel if t < .5 else 1-travel


def spring(offset, velocity, omega, elapsed):
    """Analytic critical damping with velocity continuity on a new sample."""
    if elapsed < 0 or omega <= 0:
        raise ValueError("invalid_spring")
    if elapsed * omega >= 16:
        return 0., 0.
    decay = math.exp(-omega * elapsed)
    drive = velocity + offset * omega
    return ((offset + drive * elapsed) * decay,
            (velocity - drive * omega * elapsed) * decay)


def pixel(v):
    return math.floor(v + .5) if v >= 0 else math.ceil(v - .5)


@dataclass(frozen=True)
class Flight:
    origin: tuple[int, int]
    target: tuple[int, int]
    seconds: float
    smooth: bool = False

    @property
    def tick(self):
        return GLIDE_TICK if self.smooth else TICK

    @classmethod
    def plan(cls, origin, target, *, dpi=96, speed="balanced", drag=False,
             duration_ms=None, local=True, reduced=None):
        for p in (origin, target):
            if (type(p) not in (tuple, list) or len(p) != 2 or
                    any(type(v) is not int or abs(v) > 2**31 - 1 for v in p)):
                raise ValueError("invalid_position")
        if type(dpi) is not int or not 1 <= dpi <= 4096:
            raise ValueError("invalid_dpi")
        distance = math.dist(origin, target) * 96 / dpi
        seconds = duration(distance, speed, drag=drag, local=local)
        if duration_ms is not None:
            if type(duration_ms) is not int or not 1 <= duration_ms <= 2500:
                raise ValueError("invalid_duration")
            seconds = duration_ms / 1000
        if reduced is None:
            reduced = reduced_motion()
        if not distance or (reduced and not drag):
            seconds = 0.
        # Held input must remain within the existing SkyUse drag lease.
        if drag and seconds > 2.5:
            raise ValueError("Ziehbewegung dauert länger als 2500 ms.")
        return cls(tuple(origin), tuple(target), seconds, local and not drag and type(speed) is str)

    def at(self, elapsed):
        if not self.seconds or elapsed >= self.seconds:
            return self.target
        amount = (glide if self.smooth else fraction)(elapsed / self.seconds)
        return tuple(pixel(a + (b-a)*amount) for a, b in zip(self.origin, self.target))

    def samples(self):
        """Deterministic ideal frames, including one exact final destination."""
        previous = self.origin
        tick = self.tick
        n = max(1, math.ceil(self.seconds / tick))
        for index in range(1,n+1):
            t = self.seconds if index == n else index*tick
            point = self.at(t)
            if point != previous and (point != self.target or t >= self.seconds):
                yield t, point
                previous = point

    def play(self, send, check, *, clock=time.perf_counter, sleep=time.sleep, tick=None):
        """Advance by actual elapsed time. Skip missed ticks and duplicate pixels."""
        if tick is None:
            tick = self.tick
        if not 0 < tick <= .050:
            raise ValueError("invalid_motion_tick")
        check()
        if self.origin == self.target:
            return 0
        started = clock()
        last = self.origin
        count = 0
        due = min(tick, self.seconds)
        while True:
            remaining = started + due - clock()
            if remaining > 0:
                sleep(min(tick, remaining))
            check()
            elapsed = max(0., clock() - started)
            if elapsed + 1e-9 < due:
                continue
            elapsed = max(elapsed, due)
            point = self.at(elapsed)
            if point != last and (point != self.target or elapsed >= self.seconds):
                send(*point)
                last = point
                count += 1
            if elapsed >= self.seconds:
                break
            due = min(self.seconds, (math.floor((elapsed + 1e-9) / tick) + 1)*tick)
        return count


@dataclass(frozen=True)
class DragPath:
    """One bounded press with exact, ordered corners and one final release."""
    segments: tuple[Flight, ...]

    @classmethod
    def plan(cls, origin, target, *, bounds, waypoints=(), dpi=96, speed="balanced",
             duration_ms=None):
        if (type(waypoints) not in (tuple, list) or len(waypoints) > 32
                or len(bounds) != 2 or any(type(v) is not int or v < 1 for v in bounds)):
            raise ValueError("invalid_drag_route")
        route = [origin, *waypoints, target]
        for point in route:
            if (type(point) not in (tuple, list) or len(point) != 2 or
                any(type(v) is not int or not 0 <= v < cap for v,cap in zip(point,bounds))):
                raise ValueError("Ziehpunkt außerhalb des Fensters.")
        if type(dpi) is not int or not 1 <= dpi <= 4096:
            raise ValueError("invalid_dpi")
        distances = [math.dist(a,b) for a,b in zip(route,route[1:])]
        if not all(distances):
            raise ValueError("Leerer Ziehabschnitt.")
        total = sum(distances)
        seconds = duration(total * 96 / dpi, speed, drag=True)
        if duration_ms is not None:
            if type(duration_ms) is not int or not 60 <= duration_ms <= 2500:
                raise ValueError("invalid_duration")
            seconds = duration_ms / 1000
        if seconds > 2.5:
            raise ValueError("Ziehbewegung dauert länger als 2500 ms.")
        return cls(tuple(Flight(tuple(a),tuple(b),seconds*d/total)
                         for a,b,d in zip(route,route[1:],distances)))

    @property
    def target(self):
        return self.segments[-1].target

    def play(self, send, check, *, clock=time.perf_counter, sleep=time.sleep, tick=TICK):
        # A late callback may skip redundant samples, never a requested corner.
        started = clock()
        limit = started + 2.5 + .08
        def guarded():
            check()
            if clock() >= limit:
                raise RuntimeError("Zeitrahmen für Ziehbewegung überschritten.")
        count = 0
        due = started
        for plan in self.segments:
            due += plan.seconds
            guarded()
            part = Flight(plan.origin, plan.target, max(0., due-clock()))
            count += part.play(send,guarded,clock=clock,sleep=sleep,tick=tick)
        guarded()
        return count


def move_sink(dll, state, fallback, indicator):
    """Use one typed, generation-checked native sample or the older guarded route."""
    if state.get("motion_samples") is not True:
        return fallback
    import ctypes as C
    sample = dll.sky_move_sample
    sample.argtypes = [C.c_uint32,C.c_int32,C.c_int32,C.POINTER(C.c_int32)]
    sample.restype = C.c_int32
    generation = state["generation"]
    physical = (C.c_int32*2)()

    def emit(x,y):
        code = sample(generation,x,y,physical)
        if code != 1:
            if indicator:
                indicator.pointer.clear()
            raise RuntimeError(f"Zeigerbewegung unterbrochen (0x{code & 0xffffffff:08x}).")
        if indicator:
            indicator.pointer.show("move",tuple(physical))
    return emit
