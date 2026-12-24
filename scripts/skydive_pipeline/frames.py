"""Only the current window's latest live pixels. One buffer per subscriber, no backlog."""
import ctypes as C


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
        if (any(type(v) is not int or v<0 or v>2147483647 for v in (x,y,w,h,dw,dh))
                or min(dw,dh)<4 or dw>w or dh>h or dw*dh>36000000):
            raise ValueError("Ungültiger Bildausschnitt.")
        self.region=tuple(region)
        self.size=dw,dh
        self.pixels=bytearray(dw*dh*4)
        self.ptr=(C.c_ubyte*len(self.pixels)).from_buffer(self.pixels)
        self.frame=0
        self.skipped=0
        self.count=0
        self.age_ms=0.

    def next(self):
        """Return a borrowed BGRA buffer valid until the next call, or None on timeout."""
        age=C.c_double()
        seq=self.read(self.generation,self.frame,*self.region,*self.size,self.ptr,len(self.pixels),C.byref(age))
        if seq<0:
            raise RuntimeError("Stream beendet oder Ausschnitt veraltet. Ziel erneut prüfen.")
        if seq==0:
            return None
        if self.frame:
            self.skipped+=max(0,seq-self.frame-1)
        self.frame,self.age_ms=seq,age.value
        self.count+=1
        return self.pixels
