"""Visual activity from consented PCM, without opening a device or recognizing speech."""
from __future__ import annotations

import cmath
from dataclasses import dataclass
from functools import lru_cache
import math

from .media_audio import AudioBlock, _values


@dataclass(frozen=True)
class Level:
    sample: int
    rms_db: float
    peak_db: float
    intensity: float
    active: bool
    clipped: bool
    bands: tuple[float,...]


def _db(v):
    return 20*math.log10(max(1.e-5,min(1.,v)))


def _smooth(old,current,up,down):
    seconds=up if current>old else down
    return current+(old-current)*math.exp(-.020/seconds)


@lru_cache(maxsize=8)
def _window(length):
    return tuple(.5-.5*math.cos(2*math.pi*i/(length-1)) for i in range(length))


@lru_cache(maxsize=16)
def _twiddle(span):
    return tuple(cmath.exp(-2j*math.pi*i/span) for i in range(span//2))


def _spectrum(values, rate):
    """20 ms Hann window, zero padded to a power of two, six display bands."""
    length=len(values)
    n=1<<(length-1).bit_length()
    mean=sum(values)/length
    buf=[(s-mean)*w/32768 for s,w in zip(values,_window(length))]
    buf.extend([0.]*(n-length))
    j=0
    for i in range(1,n):
        bit=n>>1
        while j&bit:
            j^=bit
            bit>>=1
        j|=bit
        if i<j:
            buf[i],buf[j]=buf[j],buf[i]
    width=2
    while width<=n:
        half=width//2
        factors=_twiddle(width)
        for start in range(0,n,width):
            for i,factor in enumerate(factors,start):
                a=buf[i]
                b=buf[i+half]*factor
                buf[i],buf[i+half]=a+b,a-b
        width*=2
    edges=(70,180,360,720,1440,2600,min(rate//2,6500))
    gains=[]
    for lo,hi in zip(edges,edges[1:]):
        bins=buf[math.ceil(lo*n/rate):math.ceil(hi*n/rate)]
        energy=sum(abs(v)**2 for v in bins)
        gains.append(min(1.,math.sqrt(energy*16/(3*length*n))))
    return gains


class AudioMeter:
    """A noise-relative indicator with independent attack, release and idle thresholds.

    Each frame advances the visual envelope only. No gain, gating or trimming
    is applied to PCM, and this result cannot authorize a wake or a command.
    """
    def __init__(self, rate, *, attack_ms=32, release_ms=170, activity_frames=3,
                 on_db=12, off_db=6, auto_gain=True):
        if (type(rate) is not int or rate not in (8000,12000,16000,22050,24000,32000,44100,48000)
                or not all(type(v) in (float,int) and 1<=v<=3000 for v in (attack_ms,release_ms))
                or type(activity_frames) is not int or not 1<=activity_frames<=50
                or not all(type(v) in (int,float) for v in (on_db,off_db))
                or not 0<=off_db<on_db<=60 or type(auto_gain) is not bool):
            raise ValueError("invalid_meter")
        self.rate=rate
        self.attack=attack_ms/1000
        self.release=release_ms/1000
        self.threshold,self.idle=on_db,off_db
        self.frames=activity_frames
        self.auto_gain=auto_gain
        self.clear()

    def clear(self):
        self.last=None
        self.noise=-62.
        self._level=self._gain=0.
        self._bands=(0.,)*6
        self._on=self._off=0
        self._active=False

    def push(self,block):
        if (type(block) is not AudioBlock or type(block.sample) is not int or not 0<=block.sample<2**60
                or block.rate!=self.rate or type(block.data) is not bytes
                or len(block.data)!=2*(self.rate//50)):
            raise ValueError("invalid_meter_sample")
        if self.last is not None:
            expected=self.last.sample+self.rate//50
            if block.sample<expected:
                raise ValueError("repeated_sample")
            if block.sample!=expected:
                self.clear()
        values=_values(block.data)
        peak=max(map(abs,values))
        mean=sum(values)/len(values)
        rms=math.sqrt(max(0.,sum(s*s for s in values)/len(values)-mean*mean))/32768
        db=_db(rms)
        delta=db-self.noise
        self._on=self._on+1 if delta>=self.threshold and db>=-58 else 0
        self._off=self._off+1 if delta<=self.idle or db<-65 else 0
        if self._on>=self.frames:
            self._active=True
        elif self._off>=self.frames:
            self._active=False
        self.noise=_smooth(self.noise,min(-24.,max(-85.,db)),12. if self._active else 1.8,.22)
        ceiling=max(0.,min(24.,-16.-db)) if self.auto_gain and self._active else 0.
        self._gain=_smooth(self._gain,ceiling,.16,.07)
        value=max(0.,min(1.,(db+self._gain-max(-62.,self.noise+3))/42))
        self._level=_smooth(self._level,value,self.attack,self.release)
        raw=_spectrum(values,self.rate) if rms>1e-5 else [0.]*6
        self._bands=tuple(_smooth(old,max(0.,min(1.,(_db(v)+self._gain+60)/54)),
                                  self.attack,self.release) for old,v in zip(self._bands,raw))
        self.last=Level(block.sample,round(db,2),round(_db(peak/32768),2),self._level,
                        self._active,peak>=32767,self._bands)
        return self.last


def levels(pcm, rate):
    """Measure a bounded in-memory reply. Zero-pad only the last analysis frame."""
    meter=AudioMeter(rate)
    width=2*(rate//50)
    if type(pcm) is not bytes or len(pcm)%2 or len(pcm)>120*rate:
        raise ValueError("invalid_meter_clip")
    for start in range(0,len(pcm),width):
        yield meter.push(AudioBlock(start//2,rate,pcm[start:start+width].ljust(width,b"\0")))
