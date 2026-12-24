"""Adapt a visual axis to the response observed in a live window.

The caller supplies the visible handle location and key meanings at runtime.
The servo can only suppress keys of the current, time-limited model decision.
There is no event or process interface here, only pixels, time and keys.
"""
from bisect import bisect_right
from collections import deque
from math import atan2, cos, sin, hypot, pi, isfinite, log
from statistics import median

from .motion import Tracker


def wrap(angle):
    return atan2(sin(angle),cos(angle))


def arrival(dx,dy,vx,vy,speed,lag):
    """Earliest meeting with a moving point after a delayed radial response.

    With r measured at the end of the delay, solve |r+v*t| = speed*t
    for nonnegative t. Rationalizing the approaching branch also covers
    equal speeds, and avoids cancellation when radial motion dominates.
    """
    if speed<=0:return None
    x,y=dx+vx*lag,dy+vy*lag
    rr=x*x+y*y
    if rr<1.e-10:return lag
    a=speed*speed-vx*vx-vy*vy
    dot=x*vx+y*vy
    disc=dot*dot+a*rr
    if disc<0:return None
    root=disc**.5
    if dot<0:return lag+rr/(root-dot)
    if a>0:return lag+(dot+root)/a
    return None


def distance(rgb,reference):
    return sum((a-b)**2 for a,b in zip(rgb,reference))**.5


def chromaticity(rgb):
    """Keep colour proportions independent of overall brightness."""
    norm=max(1.,hypot(*rgb))
    return tuple(v/norm for v in rgb)


class Response:
    """Identify gain and delay from issued commands and measured motion.

    The direction that is down now need not be the cause of the last change
    on screen. Fit the integral of a short input history at different delays
    to measured displacements. The fitted delay excludes one sample interval.
    """
    def __init__(self,angular):
        self.angular=angular
        self.limit=pi if angular else 1.
        self.gains=deque(maxlen=13)
        self.delays=deque(maxlen=13)
        self.direction=0
        self.reset()

    def reset(self):
        self.direction=0
        self.orders=deque(maxlen=192)
        self.samples=deque(maxlen=60)
        self.points=deque(maxlen=6)
        self.periods=deque(maxlen=18)
        self.next_fit=0.

    @property
    def gain(self):
        return median(self.gains) if self.gains else self.limit

    @property
    def delay(self):
        period=median(self.periods) if self.periods else 1/60
        return median(self.delays)+period if self.delays else .05

    def change(self,command,t):
        if self.direction==command:return
        total=0.
        if self.orders:
            at,prev,area=self.orders[-1]
            total=area+prev*(t-at)
        self.orders.append((t,command,total))
        self.direction=command

    @staticmethod
    def _area(orders,t):
        i=bisect_right(orders,(t,2))-1
        if i<0:return 0.
        start,direction,area=orders[i]
        return area+(t-start)*direction

    def _fit(self):
        if len(self.samples)<6 or not self.orders:return
        orders=list(self.orders)
        samples=list(self.samples)
        area=self._area
        power=sum(delta*delta for _,_,delta in samples)
        if power<1.e-7:return
        best=None
        # Do not infer motion or lag from uncorrelated background changes.
        for n in range(37):
            lag=n*.005
            cross=square=0.
            for start,end,delta in samples:
                u=area(orders,end-lag)-area(orders,start-lag)
                cross+=u*delta
                square+=u*u
            if cross<=0 or square<.0005:continue
            gain=cross/square
            quality=cross*gain/power
            if quality<.45 or not self.limit*.08<gain<self.limit*5:continue
            if best is None or quality>best[0]:best=quality,lag,gain
        if best:
            _,lag,gain=best
            self.delays.append(lag)
            self.gains.append(gain)

    def update(self,value,t):
        if self.points:
            dt=t-self.points[-1][0]
            if not 0<dt<.12:self.points.clear()
            else:self.periods.append(dt)
        self.points.append((t,value))
        while len(self.points)>2 and t-self.points[1][0]>=.04:self.points.popleft()
        start,previous=self.points[0]
        if t-start<.025:return
        delta=value-previous
        if self.angular:delta=wrap(delta)
        if abs(delta)>self.limit*.2:return
        self.samples.append((start,t,delta))
        while self.samples and t-self.samples[0][0]>2.0:self.samples.popleft()
        if t>=self.next_fit:
            self._fit()
            self.next_fit=t+.12

    def choose(self,error,tolerance,dt):
        # Account for work already requested, including the tail of an input
        # which has since been released. No future key is assumed to be held.
        rate=self.gain
        if self.points and self.orders:
            t=self.points[-1][0]
            lag=median(self.delays) if self.delays else max(0.,.05-dt)
            error-=rate*(self._area(self.orders,t)-self._area(self.orders,t-lag))
        step=rate*max(.008,min(.065,dt))
        if abs(error)<=max(step*.50,tolerance*.70):return 0
        def loss(u):
            remaining=max(0,abs(error-u*step)-tolerance*.45)
            return remaining**2+step**2*(.04*abs(u)+.03*(u!=self.direction))
        return min((0,-1,1),key=loss)


class VisualServo:
    def __init__(self,size,config,allowed):
        if (not isinstance(config,dict) or not {"axis","origin","negative","positive"}<=config.keys()
                or config.keys()-{"axis","origin","negative","positive","approach","separate","clearance","contrast"}):
            raise ValueError("Achse, Startposition und Tastenpaar angeben.")
        self.axis=config["axis"]
        if self.axis not in ("horizontal","vertical","angle"):raise ValueError("Unbekannte Achse.")
        self.origin=config["origin"]
        if (not isinstance(self.origin,(list,tuple)) or len(self.origin)!=2
                or any(type(v) is not int or not 0<=v<=1000 for v in self.origin)):
            raise ValueError("Startposition in Tausendsteln des Bildausschnitts angeben.")
        self.width,self.height=size
        self.point=tuple(u*v/1000 for u,v in zip(size,self.origin))
        self.angular=self.axis=="angle"
        self.keys=set(allowed)
        if "clearance" in config and (not self.angular or "approach" in config):
            raise ValueError("Freifahren setzt eine Drehachse ohne gleichzeitigen Annäherungsmodus voraus.")
        self.controls={k:config[k] for k in ("negative","positive","approach","separate","clearance") if k in config}
        if (not set(self.controls.values())<=self.keys or len(set(self.controls.values()))!=len(self.controls)):
            raise ValueError("Jede Steuertaste muss separat freigegeben und eindeutig sein.")
        self.tracker=Tracker(*size,contrast=config.get("contrast",45))
        self.model=Response(self.angular)
        self.marker=self.reference=self.preferred=self.at=None
        self.marker_seen=None
        self.current=self.target=None
        self.dt=1/60
        self.locked=self.count=0
        self.target_frames=self.risk_frames=self.exclusions=0
        self.static_exclusions=0
        self.transient_exclusions=0
        self.alert=False
        self.contact=None
        self.flow=deque(maxlen=72)
        self.traces=deque(maxlen=12)
        self.inspect_ids=deque(maxlen=256)
        self.last_angle=None
        self.locations=deque(maxlen=64)
        self.push_start=None
        self.push_after=0.
        self.pushes=0
        self.crossing=None
        self.clearances=0

    def _anchor(self,tracks,t):
        if self.reference is None:
            candidates=[]
            for o in tracks:
                d=hypot(o.x-self.point[0],o.y-self.point[1])
                if o.edge or o.scale<6 or o.scale>min(self.width,self.height)*.32:continue
                if d>max(6,o.scale*.48) or min(o.w,o.h)<3:continue
                if self.angular and (o.anisotropy<.085 or o.asymmetry<.04):continue
                candidates.append((d/o.scale+.15*(1-o.anisotropy if self.angular else 0),o.id,o))
            if not candidates:return None
            obj=min(candidates)[2]
            self.reference=obj.scale,obj.color,obj.mass,obj.anisotropy,obj.density
            self.chroma=chromaticity(obj.color)
            self.skew=obj.asymmetry
            return obj
        scale,color,mass,elongation,density=self.reference
        age=t-self.marker_seen
        x,y,vx,vy=self.marker_pose
        px,py=x+vx*min(age,.15),y+vy*min(age,.15)
        scores=[]
        for o in tracks:
            size=abs(log(o.scale/scale))
            amount=abs(log(o.mass/mass))
            if size>.6 or amount>1.25 or min(o.w,o.h)<3:continue
            delta=distance(o.color,color)
            if self.angular:
                # A pointer can be first observed under a fade. Treat overall
                # brightness as weak evidence when the colour ratios agree.
                chroma=distance(chromaticity(o.color),self.chroma)
                delta=min(delta,.18*delta+160*chroma)
            if delta>125:continue
            shift=hypot(px-o.x,py-o.y)
            is_same=o.id==self.marker.id and age<.22
            # A distant lookalike already in view before the last observation
            # cannot be the newly occluded handle. The tracker updates objects
            # in place, so use the immutable last accepted pose for this gate.
            distant=not is_same and shift>scale*1.25
            if distant and o.birth<self.marker_seen:
                continue
            # A brief change of lighting or orientation is more likely than a
            # simultaneous large change of shape, scale, colour and position.
            shape=abs(o.anisotropy-elongation)+abs(o.density-density)
            score=delta/65+size*2+.6*amount+1.5*shape
            if self.angular:
                # Do not transfer a directional handle to a similarly sized,
                # nearly symmetric component during temporary occlusion.
                weak=(o.anisotropy<min(.16,max(.075,elongation*.55))
                      or o.asymmetry<min(.13,max(.036,self.skew*.38)))
                if not is_same and (weak or chroma>.15):continue
                # Do not let a newly lit, similarly shaped background item
                # replace the last trusted pose. A nonlocal match is stronger
                # evidence only if shape and color agree independently.
                if distant and (chroma>.067 or size>.34 or amount>.68 or
                                abs(o.anisotropy-elongation)>.16 or
                                o.asymmetry<min(.22,.55*self.skew)):
                    continue
                score+=min(1.7,7*chroma)+min(.6,abs(o.asymmetry-self.skew))
                if weak:score+=1.
            if score>(3.6 if is_same else 2.25):continue
            score+=min(2.2,shift/scale)*max(.12,1-age*4)
            if is_same:score-=1.
            scores.append((score,o.id,o,distant))
        if not scores:return None
        best=min(scores)
        if self.angular and best[3] and any(
                choice[1]!=best[1] and choice[0]-best[0]<.16 for choice in scores):
            return None
        return best[2]

    def _velocity_of_effect(self,tracks,m):
        # Learn the propagation rate of visible feedback originating at the
        # marker. Unrelated or inbound tracks never calibrate the estimate.
        for o in tracks:
            if (o.id==m.id or o.id in self.inspect_ids or o.seen<4 or o.time-o.birth>.24
                    or o.travel<m.scale*.8 or o.scale>m.scale*.9):continue
            if not self.locations:continue
            at,x,y,a=min(self.locations,key=lambda v:abs(o.birth-v[0]))
            if abs(at-o.birth)>.075:continue
            u,v=o.origin[0]-x,o.origin[1]-y
            if hypot(u,v)>m.scale*2:continue
            speed=hypot(o.vx,o.vy)
            if speed<=0 or (u*o.vx+v*o.vy)<0:continue
            if abs(wrap(atan2(o.vy,o.vx)-a))>.55:continue
            self.inspect_ids.append(o.id)
            self.flow.append(speed)
            if o.anisotropy>.7:
                self.traces.append((speed,o.scale,o.color))

    def _repeated_trace(self,o):
        """Recognize a recurring short indicator by its observed signature.

        Require several independent emissions from the current handle.
        A reversal of the very same tracked component is still a risk.
        """
        if (len(self.traces)<5 or o.anisotropy<.7 or o.id in self.inspect_ids):
            return False
        speed=hypot(o.vx,o.vy)
        count=sum(abs(speed-rate)<.23*rate and abs(o.scale-length)<.28*length and
                  distance(o.color,rgb)<42. for rate,length,rgb in self.traces)
        return count>=max(4,len(self.traces)//2)

    def _approach_history(self,o,m,mx,my,t,margin,d):
        """Check evidence for closing motion before issuing a separation key.

        A persistent track ID can bridge an occlusion. Its old velocity is
        not evidence for the displacement of a newly appearing component.
        Use only its most recent contiguous path. Also reject a nearby glint
        and large oscillations inconsistent with the fitted velocity.
        """
        points=getattr(o,"points",None)
        if points is None:return True
        count=0
        previous=t
        outer=d
        worst=0.
        for at,x,y in reversed(points):
            if previous-at>.11:break
            previous=at
            age=t-at
            outer=max(outer,hypot(x-m.x+mx*age,y-m.y+my*age))
            worst=max(worst,hypot(x-o.x+o.vx*age,y-o.y+o.vy*age))
            count+=1
        if count<3:return False
        span=self.reference[0]
        if outer<=max(margin,d)+max(1.8,.09*span):return False
        travel=(t-previous)*hypot(o.vx,o.vy)
        return worst<=max(3.,.12*min(span,o.scale)+.22*travel)

    def _aim(self,m,items,t):
        targets=[]
        self.alert=False
        self.contact=None
        self.crossing=None
        speed=median(self.flow) if len(self.flow)>=3 else 0.
        scale=self.reference[0]
        feedback=set(self.inspect_ids)
        # Jitter in the centroid of a rotating, otherwise stationary marker
        # must not turn a parallel trajectory into an approaching object.
        mx,my=(0.,0.) if m.settled else (m.vx,m.vy)
        for o in items:
            if o.id==m.id or o.seen<3 or o.edge or o.scale<scale*.16:continue
            if (o.travel<max(1.7,min(scale*.2,o.scale*.12)) or min(o.w,o.h)<2
                    or o.scale>self.tracker.diagonal*.35):continue
            if o.settled:
                self.static_exclusions+=1
                continue
            dx,dy=o.x-m.x,o.y-m.y
            d=max(1.,hypot(dx,dy))
            margin=.38*(o.scale+scale)
            # A highlight born around the handle has no observed approach.
            # An independently arriving contour has an exterior history.
            if (getattr(o,"resizing",False) or
                    (d<margin and getattr(o,"points",None) and all(
                     hypot(x-m.x+mx*(t-s),y-m.y+my*(t-s))<margin for s,x,y in o.points))):
                self.transient_exclusions+=1
                continue
            vx,vy=o.vx-mx,o.vy-my
            rel=hypot(vx,vy)
            close=-(dx*vx+dy*vy)/d
            # The marker can produce fast visual feedback. It is not a new
            # alignment target. Keep the collision channel for incoming lines.
            if self.angular and close<=0 and (o.id in feedback or (
                    o.scale<scale*.9 and o.anisotropy>.60
                    and (d<2*scale or speed and abs(hypot(o.vx,o.vy)-speed)<.30*speed))):
                self.exclusions+=1
                continue
            closest=close*d/max(1.,rel*rel)
            miss=hypot(dx+vx*closest,dy+vy*closest)
            if close>0 and miss<margin and closest>0:
                urgent=(d-margin)/max(close,1.)<self.model.delay+max(.075,self.dt*3)
                early=("clearance" in self.controls and o.seen>=5 and
                       self.model.delay+.14<closest<1.10 and miss<.9*margin)
            else:urgent=early=False
            if urgent or early:
                if self.angular and self._repeated_trace(o):
                    self.exclusions+=1
                    continue
                if self._approach_history(o,m,mx,my,t,margin,d):
                    if urgent:
                        self.alert=True
                        self.contact=o
                    elif early:
                        # Two normals lead out of a crossing sweep. Choose the
                        # near side, breaking ties by the shortest rotation.
                        normal=atan2(vy,vx)+pi/2
                        side=(dy*vx-dx*vy)/rel
                        err=wrap(normal-self.last_angle)
                        if (side>.18*margin or abs(side)<=.18*margin and abs(err)>pi/2):
                            err=wrap(err+pi)
                        if self.crossing is None or closest<self.crossing[0]:
                            self.crossing=(closest,err)
                else:self.transient_exclusions+=1
            if o.scale<scale*.46 or min(o.w,o.h)<scale*.22 or o.anisotropy>.87:continue
            penalty=0.
            if self.angular:
                look=self.model.delay*.6
                if speed:
                    eta=arrival(dx,dy,o.vx,o.vy,speed,self.model.delay*.65)
                    # Preserve a sole target even if no meeting is predicted.
                    # When alternatives exist, prefer a response inside the view.
                    if eta is None:
                        penalty=.54
                    else:
                        look=min(1.6,eta)
                        px,py=o.x+eta*o.vx,o.y+eta*o.vy
                        if not (-o.w/2<px<self.width+o.w/2 and -o.h/2<py<self.height+o.h/2):
                            penalty=.46
                        else:penalty=min(.26,.26*max(0.,eta-1.))
                angle=atan2(dy+o.vy*look,dx+o.vx*look)
                error=wrap(angle-self.last_angle)
                tol=atan2(.19*o.scale,max(1.,d))
                work=abs(error)/pi
            else:
                vertical=self.axis=="vertical"
                offset=(dy if vertical else dx)+(o.vy if vertical else o.vx)*self.model.delay
                span=self.height if vertical else self.width
                error=offset/span
                tol=.2*(o.h if vertical else o.w)/span
                work=abs(error)
            urgency=max(0.,1-max(0.,closest)/1.6)*max(0.,1-miss/max(margin*2,1.)) if close>0 else 0.
            cost=d/self.tracker.diagonal+.39*work-.48*urgency-.08*(self.preferred==o.id)+penalty
            if (self.angular and "separate" in self.controls and close>0 and
                    miss<margin and o.seen>=5 and rel>1.):
                # The nearest or best-aligned item can be the wrong one when
                # the axis takes time to turn. Compare time to first overlap
                # with the measured time required to align and obtain feedback.
                contact=closest-(margin**2-miss**2)**.5/rel
                turn=abs(error)/self.model.gain
                travel=max(0.,d-margin-close*turn)/(speed+close) if speed else 0.
                slack=contact-turn-travel-self.model.delay
                cost-=.72*min(1.,max(0.,1-slack/.5))*(1-.4*(miss/margin)**2)
            targets.append((cost,o.id,error,tol,d,o))
        if not targets:
            self.target=None
            return
        _,self.preferred,self.error,self.tolerance,self.range,self.target=min(targets)

    def observe(self,bgra,t):
        if not isfinite(t):raise ValueError("Ungültige Bildzeit.")
        if self.at is not None:
            if t<=self.at:return self.status()
            if t-self.at>.25:self.release()
            else:self.dt=.8*self.dt+.2*(t-self.at)
        self.at=t
        self.count+=1
        items=self.tracker.update(bgra,t)
        self.current=m=self._anchor(items,t)
        self.target=None
        self.crossing=None
        self.alert=False
        self.contact=None
        if not m:return self.status()
        changed=self.marker is None or self.marker.id!=m.id
        self.marker=m
        self.marker_seen=t
        self.marker_pose=m.x,m.y,m.vx,m.vy
        self.locked+=1
        if changed:
            self.model.points.clear()
        if self.angular:
            a=m.angle
            if self.last_angle is not None and not changed:
                diff=wrap(a-self.last_angle)
                if abs(diff)>pi*.68 and m.asymmetry<.16:a=wrap(a+pi)
            self.last_angle=a
            self.locations.append((t,m.x,m.y,a))
            self._velocity_of_effect(items,m)
            value=a
        else:value=m.x/self.width if self.axis=="horizontal" else m.y/self.height
        self.model.update(value,t)
        self._aim(m,items,t)
        self.target_frames+=int(self.target is not None)
        self.risk_frames+=int(self.alert)
        return self.status()

    def status(self):
        return {"marker_visible":self.current is not None,"motion_target":self.target is not None,
                "overlap_risk":self.alert}

    def relation(self):
        """Observed, unprojected relative position. Only meaningful for this pair of tracks."""
        m,o=self.current,self.target
        if m is None or o is None:return None
        dx,dy=o.x-m.x,o.y-m.y
        if self.angular:
            relative=wrap(atan2(dy,dx)-self.last_angle)
            band=atan2(.18*o.scale,max(1,hypot(dx,dy)))
        elif self.axis=="horizontal":relative,band=dx,.2*o.w
        else:relative,band=dy,.2*o.h
        return m.id,o.id,0 if abs(relative)<=band else 1 if relative>0 else -1

    def plan(self,approved,t):
        if not approved or self.current is None or self.at is None or not 0<=t-self.at<=.15:
            return ()
        chosen=set(approved)&self.keys
        extra=chosen-set(self.controls.values())
        direction=0
        m=self.current
        avoid=self.controls.get("separate")
        if self.alert and avoid in chosen:extra.add(avoid)
        clear=self.controls.get("clearance")
        moving_aside=(clear in chosen and self.crossing and not self.alert and t>=self.push_after)
        if moving_aside or self.target is not None:
            if moving_aside:
                error=self.crossing[1]
                direction=self.model.choose(error,.20,self.dt)
                span=self.reference[0]
                short=self.push_start is None or t-self.push_start<min(.095,max(.04,3*self.dt))
                tx=m.x+cos(self.last_angle)*span
                ty=m.y+sin(self.last_angle)*span
                if (abs(error)<.76 and short and hypot(m.vx,m.vy)<3*span
                        and 0<tx<self.width and 0<ty<self.height):
                    extra.add(clear)
            else:direction=self.model.choose(self.error,self.tolerance,self.dt)
            axis=self.controls["positive" if direction>0 else "negative"]
            if direction and axis in chosen:extra.add(axis)
            else:direction=0
            approach=self.controls.get("approach")
            if (approach in chosen and not self.alert and abs(self.error)<=max(self.tolerance,.1)
                    and self.range>3*m.scale and hypot(m.vx,m.vy)<self.range*.28
                    and (not self.angular or self._advance(t,m))):
                extra.add(approach)
        return tuple(key for key in approved if key in extra)

    def _advance(self,t,m):
        """Pulse forward only after seeing the response to the previous input."""
        if t<self.push_after or self.target.seen<5:return False
        if self.push_start is not None and t-self.push_start>=min(.065,max(.03,2*self.dt)):
            return False
        # A visible target may already be within reach of the measured
        # feedback. Let the current response finish before moving the origin.
        span=self.reference[0]
        rate=median(self.flow) if len(self.flow)>=5 else 0.
        if self.range<max(4*span,.80*rate):return False
        o=self.target
        vx,vy=(0.,0.) if m.settled else (m.vx,m.vy)
        if hypot(vx,vy)>min(2*span,self.range*.16):return False
        closing=((m.x-o.x)*(o.vx-vx)+(m.y-o.y)*(o.vy-vy))/self.range
        return closing<self.range*.12

    def issued(self,keys,t):
        direction=int(self.controls["positive"] in keys)-int(self.controls["negative"] in keys)
        self.model.change(direction,t)
        push=self.controls.get("approach") or self.controls.get("clearance")
        if self.angular and push:
            if push in keys:
                if self.push_start is None:
                    self.push_start=t
                    if "clearance" in self.controls:self.clearances+=1
                    else:self.pushes+=1
            elif self.push_start is not None:
                self.push_start=None
                self.push_after=t+self.model.delay+max(.12,self.dt*3)

    def act(self,approved,t):
        """Synchronous adapter for offline consumers where plan equals output."""
        keys=self.plan(approved,t)
        self.issued(keys,t)
        return keys

    def release(self):
        self.current=self.target=None
        self.model.reset()
        self.push_start=None
        self.push_after=0.
        self.locations.clear()
        self.crossing=None
        self.last_angle=None
        self.alert=False
        self.contact=None

    def report(self):
        return {"frames":self.count,"tracked":self.locked,"gain":round(self.model.gain,3),
                "advance_pulses":self.pushes,"clearance_pulses":self.clearances,
                "target_frames":self.target_frames,"risk_frames":self.risk_frames,
                "feedback_excluded":self.exclusions,"stationary_excluded":self.static_exclusions,
                "transient_excluded":self.transient_exclusions,
                "gain_samples":len(self.model.gains),"delay_ms":round(self.model.delay*1000),
                "feedback_samples":len(self.flow),"feedback_px_s":round(median(self.flow)) if self.flow else None}
