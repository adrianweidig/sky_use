"""Only the current window's latest live pixels. One buffer per subscriber, no backlog."""
import ctypes as C
import math


class RegionStream:
    def __new__(cls,dll,generation,region,size=None):
        # A platform feed can supply the same latest-frame interface without
        # loading a Windows capture library. Do not probe a ctypes DLL for it.
        if getattr(type(dll),"sky_stream_view",None) is not None:
            return dll.sky_stream_view(generation,region,size)
        return super().__new__(cls)

    def __init__(self,dll,generation,region,size=None):
        self.read=dll.sky_region_scaled
        self.read.argtypes=[C.c_uint,C.c_uint,C.c_int,C.c_int,C.c_int,C.c_int,C.c_int,C.c_int,
                            C.c_void_p,C.c_uint,C.POINTER(C.c_double)]
        self.read.restype=C.c_int
        self.generation=generation
        x,y,w,h=region
        dw,dh=size if size is not None else (w,h)
        if (type(generation) is not int or not 1<=generation<2**32
                or any(type(v) is not int or v<0 or v>2147483647 for v in (x,y,w,h,dw,dh))
                or min(dw,dh)<4 or dw>w or dh>h or dw*dh>36000000):
            raise ValueError("Ungültiger Bildausschnitt.")
        self.region=tuple(region)
        self.size=dw,dh
        self.layout_path=None
        self._layout=None
        self._mask=None
        if self.size!=(w,h) and dw*dh<=1280*900:
            self._layout=getattr(dll,"sky_region_layout",None)
            if self._layout is not None:
                self._layout.argtypes=[*self.read.argtypes,C.c_void_p,C.c_uint,C.POINTER(C.c_uint)]
                self._layout.restype=C.c_int
        self.pixels=bytearray(dw*dh*4)
        self.ptr=(C.c_ubyte*len(self.pixels)).from_buffer(self.pixels)
        self.frame=0
        self.skipped=0
        self.count=0
        self.age_ms=0.

    def _after(self):
        if type(self.frame) is not int or not 0<=self.frame<2**32:
            raise ValueError("Ungültige Bildnummer.")
        return self.frame

    def _accept(self,seq,age):
        if seq<=self.frame or not math.isfinite(age) or age<0:
            raise RuntimeError("Stream beendet oder Ausschnitt veraltet. Ziel erneut prüfen.")
        if self.frame:
            self.skipped+=seq-self.frame-1
        self.frame,self.age_ms=seq,age
        self.count+=1

    def next(self):
        """Return a borrowed BGRA buffer valid until the next call, or None on timeout."""
        self.layout_path=None
        age=C.c_double()
        try:
            seq=self.read(self.generation,self._after(),*self.region,*self.size,self.ptr,
                          len(self.pixels),C.byref(age))
            if seq==0:
                return None
            self._accept(seq,age.value)
            return self.pixels
        except BaseException:
            C.memset(self.ptr,0,len(self.pixels))
            raise

    def next_layout(self):
        """One frame and its own mask. No extra reads on timeout, stale frame or refusal."""
        from .graphics import mode
        self.layout_path=None
        if self._layout is None or mode()!="auto":
            pixels=self.next()
            return (pixels,None) if pixels is not None else None
        if self._mask is None:
            self._mask=(C.c_ubyte*(self.size[0]*self.size[1]))()
        age,path=C.c_double(),C.c_uint()
        try:
            seq=self._layout(self.generation,self._after(),*self.region,*self.size,self.ptr,
                             len(self.pixels),C.byref(age),self._mask,len(self._mask),C.byref(path))
            if seq==0:
                return None
            if path.value not in (1,2):
                raise RuntimeError("layout_source_changed")
            from PIL import Image
            mask=Image.frombytes("L",self.size,bytes(self._mask))
            self._accept(seq,age.value)
            self.layout_path="d3d11_fused" if path.value==1 else "native_cpu"
            return self.pixels,mask
        except BaseException:
            C.memset(self.ptr,0,len(self.pixels))
            raise
        finally:
            C.memset(self._mask,0,len(self._mask))


class VideoStream:
    """Borrow the latest tightly packed Y/UV planes from a bound Windows crop."""
    PATHS = {1: "d3d", 2: "gpu_scale_cpu_nv12", 3: "software"}

    def __init__(self, dll, generation, region, size, *, check=None):
        x,y,w,h = region
        dw,dh = size
        if (type(generation) is not int or not 1 <= generation < 2**32
                or any(type(v) is not int or not 0 <= v < 2**31 for v in (x,y,w,h,dw,dh))
                or not (4 <= dw <= min(w,16384) and 4 <= dh <= min(h,16384))
                or dw%2 or dh%2 or dw*dh > 36000000):
            raise ValueError("invalid_video_crop")
        self.read = dll.sky_region_nv12
        self.read.argtypes = [C.c_uint,C.c_uint,*([C.c_int]*6),C.c_void_p,C.c_uint,
                              C.POINTER(C.c_double),C.POINTER(C.c_uint)]
        self.read.restype = C.c_int
        self.generation, self.region, self.size = generation, tuple(region), (dw,dh)
        self.pixels = bytearray(dw*dh*3//2)
        self.ptr = (C.c_ubyte*len(self.pixels)).from_buffer(self.pixels)
        self.frame = self.skipped = self.count = 0
        self.age_ms = 0.
        self.path = None
        self.closed = False
        self.check = check

    def __enter__(self):
        if self.closed:
            raise RuntimeError("video_closed")
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.closed = True
        C.memset(self.ptr,0,len(self.pixels))

    def next(self):
        if self.closed:
            raise RuntimeError("video_closed")
        age, path = C.c_double(), C.c_uint()
        try:
            if self.check:
                self.check()
            seq = self.read(self.generation,self.frame,*self.region,*self.size,self.ptr,
                            len(self.pixels),C.byref(age),C.byref(path))
            if self.check:
                self.check()
        except BaseException:
            self.close()
            raise
        if not seq:
            return None
        if (seq <= self.frame or path.value not in self.PATHS or not math.isfinite(age.value)
                or age.value < 0):
            self.close()
            raise RuntimeError("video_source_changed")
        if self.frame:
            self.skipped += seq - self.frame - 1
        self.frame, self.age_ms, self.path = seq, age.value, self.PATHS[path.value]
        self.count += 1
        return memoryview(self.pixels).toreadonly()
