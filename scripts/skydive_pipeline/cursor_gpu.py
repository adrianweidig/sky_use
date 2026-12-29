"""Windows-only optional cursor effects. No captures, focus changes or input calls."""
from __future__ import annotations

import ctypes as C
from dataclasses import dataclass, field
import threading

from .brand import MAX_DPI, arrow
from .pointer import RADIUS, is_pressed, raster, ribbon


@dataclass(frozen=True)
class Sprite:
    width: int
    values: tuple[float, ...]
    _args: tuple = field(repr=False,compare=False)

    @property
    def height(self):
        return self.width

    def software(self):
        return raster(*self._args)


def plan(dpi, kind, phase, fade, current, age):
    """Reuse the pointer's confirmed history. Send only relative geometry to the GPU."""
    center=round(RADIUS*dpi/96)
    count=0
    trail=[0.]*20
    if current.trail and age<.08:
        for i,(_,end,release,strength,remaining,amount) in enumerate(ribbon(center,current,age)):
            if i>=5:
                break
            factor=strength/(center*.86)
            trail[4*i:4*i+4]=[end[0]*release,end[1]*release,
                              min(1.,factor*remaining), max(0.,factor*(remaining-amount))]
            count+=1
    rings=(2 if kind=="double" else 1) if phase>=0 else 0
    blue=kind in ("right","middle","wheel","hwheel")
    values=(center*2,max(phase,0)/20,is_pressed(kind,phase),(8-fade)/8,
            blue,rings,count,0,*trail)
    return Sprite(center*2,values,(dpi,kind,phase,fade,current,age))


def atlas(edge):
    return b"".join(arrow(edge,pressed).convert("RGBa").tobytes("raw","BGRa")
                    for pressed in (False,True))


class CursorGPU:
    """One indicator thread. D3D11 to a reusable buffer, or an owned composition surface."""
    def __init__(self, library, *, target=None):
        self._owner=threading.get_ident()
        self._target=target
        self.edge=0
        self._pixels=None
        self._open=library.sky_cursor_open
        self._paint=library.sky_cursor_paint
        self._close=library.sky_cursor_close
        self._open.argtypes=[C.c_uint,C.c_void_p,C.c_uint,C.c_void_p]
        self._paint.argtypes=[C.c_void_p,C.c_uint,C.c_void_p,C.c_uint]
        self._close.argtypes=[]
        self._open.restype=self._paint.restype=C.c_int32
        self._close.restype=None

    @property
    def mode(self):
        return "directcomposition" if self._target else "d3d11"

    def _thread(self):
        if threading.get_ident()!=self._owner:
            raise RuntimeError("cursor_owner_changed")

    def prepare(self,dpi):
        self._thread()
        if type(dpi) is not int or not 1<=dpi<=4096:
            raise ValueError("invalid_dpi")
        edge=2*round(RADIUS*max(96,min(MAX_DPI,dpi))/96)
        if edge==self.edge:
            return
        self.close()
        data=atlas(edge)
        pixels=None if self._target else (C.c_ubyte*(edge*edge*4))()
        if self._open(edge,data,len(data),self._target)!=0:
            raise RuntimeError("cursor_acceleration_unavailable")
        self.edge=edge
        self._pixels=pixels

    def draw(self, sprite):
        """Return premultiplied BGRA, valid only until the next render on this thread."""
        self._thread()
        if not self.edge or type(sprite) is not Sprite or self.edge!=sprite.width or len(sprite.values)!=28:
            raise ValueError("invalid_cursor_sprite")
        data=(C.c_float*28)(*sprite.values)
        n=0 if self._pixels is None else C.sizeof(self._pixels)
        if self._paint(C.byref(data),C.sizeof(data),self._pixels,n)!=0:
            raise RuntimeError("cursor_render_failed")
        return self._pixels

    def close(self):
        self._thread()
        if self.edge:
            self._close()
        self.edge=0
        self._pixels=None
