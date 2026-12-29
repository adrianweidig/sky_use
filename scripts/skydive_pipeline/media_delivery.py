"""Paced packets and host-reported media pressure. Does not open a transport."""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
import math
import time

from .media_packets import Packetizer


def _number(value, high):
    return type(value) in (float,int) and 0 <= value <= high


@dataclass(frozen=True)
class LinkSample:
    """One local receiver report. The host supplies units and authenticates its source."""
    rtt_ms: float
    loss: float
    retransmitted: float
    jitter_ms: float
    delay_ms: float
    available_bps: int | None = None

    def __post_init__(self):
        if not (_number(self.rtt_ms,60_000) and _number(self.loss,1)
                and _number(self.retransmitted,1) and _number(self.jitter_ms,60_000)
                and _number(self.delay_ms,60_000) and
                (self.available_bps is None or type(self.available_bps) is int
                 and 0<=self.available_bps<=100_000_000_000)):
            raise ValueError("invalid_link_sample")


class MediaDelivery:
    """One caller-driven packet track, adapting only after explicit receiver data.

    Use a single consumer per source. Never replay a packet or use the client's
    bitrate estimate as a reason to expand the region or change generation.
    """
    def __init__(self, stream, payload_type, *, mtu=1200, clock=time.monotonic):
        stream._active()
        if stream.options.codec=="jpeg":
            raise ValueError("jpeg_has_no_packet_track")
        self.source = stream
        self.track = Packetizer(stream.options.codec,payload_type,mtu=mtu)
        self.clock = clock
        self.ceiling = self.target = stream.bitrate
        self.fps = self.maximum = stream.options.fps
        self.due = self._last = self._report = self._delay = None
        self.signals = ()
        self._bad = self._good = 0
        self.degraded = False
        self._sizes = deque(maxlen=240)
        self._paths = Counter()
        self.sent = self.stalls = self._last_serial = 0
        self._accepted = None
        self._age = 0.
        self._closed = False
        stream.request_keyframe()

    def _active(self):
        if self._closed:
            raise RuntimeError("packet_track_closed")
        self.source._active()
        try:
            if self.source.check:
                self.source.check()
            current=self.clock()
            if (type(current) not in (int,float) or not math.isfinite(current) or
                    self._last is not None and current<self._last):
                raise ValueError("non_monotonic_time")
            self._last=current
            return current
        except BaseException:
            self._closed=True
            self.source.close()
            raise

    def feedback(self, data):
        """Forward a verified PLI only on this track."""
        self._active()
        self.track.feedback(data,self.source)

    def report(self, sample):
        """Use a conservative local policy with hysteresis and bounded recovery."""
        now=self._active()
        if type(sample) is not LinkSample:
            raise ValueError("invalid_link_sample")
        if self._report is not None and now-self._report < .2:
            raise ValueError("report_too_frequent")
        if self._report is not None and now-self._report > 5:
            self._bad=self._good=0
            self._delay=None
        self._report=now
        pressure={"rtt":sample.rtt_ms>=300,"packetLoss":sample.loss>=.04,
                  "retransmissions":sample.retransmitted>=.08,"jitter":sample.jitter_ms>=55,
                  "uploadBacklog":sample.delay_ms>=200 or self._delay is not None and
                                  sample.delay_ms-self._delay>=70 or
                                  sample.available_bps is not None and sample.available_bps<self.target}
        self.signals=tuple(name for name,active in pressure.items() if active)
        self._delay=sample.delay_ms
        self._bad,self._good=(self._bad+1,0) if self.signals else (0,self._good+1)
        if self._bad>=2:
            self.degraded=True
            self._bad=0
            limit=sample.available_bps
            candidate=self.target*3//4
            if limit is not None:
                candidate=min(candidate,limit*4//5)
            self.target=max(64_000,candidate)
            self.fps=max(min(5,self.maximum),self.fps*3//4)
        elif self._good>=5:
            self._good=0
            room=self.ceiling if sample.available_bps is None else sample.available_bps*9//10
            self.target=max(self.target,min(room,self.ceiling,self.target+self.ceiling//8))
            self.fps=min(self.maximum,self.fps+max(1,self.maximum//8))
            self.degraded=self.target<self.ceiling or self.fps<self.maximum
        if self.source.bitrate!=self.target:
            self.source.set_bitrate(self.target)
        return self.status()

    def next(self):
        now=self._active()
        interval=1/self.fps
        refresh=self.source.refresh
        if (not refresh and self.due is not None and
                now+min(.001,interval*.025)<self.due):
            return None
        try:
            if self._last_serial and self.source.frame!=self._last_serial:
                raise RuntimeError("multiple_video_consumers")
            picture=self.source.next()
            if picture is None:
                self.stalls+=1
                return None
            batch=self.track.video(picture)
            self._last_serial=picture.frame
            self._paths[picture.path]+=1
            self._age=picture.age_ms
            self._accepted=picture.bitrate
            self._sizes.append((now,self.track.total_bytes))
            self.sent+=1
            self.due=(now if self.due is None or refresh or
                      abs(now-self.due)>=interval else self.due)+interval
            return batch
        except BaseException:
            self._closed=True
            self.source.close()
            raise

    def status(self):
        """Only counters and timing. No frame, metadata from the desktop or packet data."""
        fps=bps=0.
        if len(self._sizes)>1:
            t0,n0=self._sizes[0]
            t1,n1=self._sizes[-1]
            if t1>t0:
                fps=(len(self._sizes)-1)/(t1-t0)
                bps=8*(n1-n0)/(t1-t0)
        return dict(frames=self.sent,packets=self.track.sent,bytes=self.track.total_bytes,
                    waiting=self.stalls,paths=dict(self._paths),degraded=self.degraded,
                    signals=self.signals,requested_bps=self.target,accepted_bps=self._accepted,
                    target_fps=self.fps,measured_fps=round(fps,2),measured_bps=round(bps),
                    latest_age_ms=round(self._age,2))
