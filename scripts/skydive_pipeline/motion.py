"""Online tracking of connected components across a stream of window pixels."""
from collections import defaultdict,deque
import ctypes
from ctypes import c_float,c_int,c_uint,c_void_p,c_ubyte
from math import hypot,isfinite
from pathlib import Path
import platform
import sys
import sysconfig

def architecture():
    # Emulated x64 Python reports the physical CPU as ARM64. Load DLLs for
    # the interpreter ABI even if Python is running under Windows emulation.
    abi=sysconfig.get_platform().casefold()
    if abi=="win-amd64":return "x64"
    if abi=="win-arm64":return "ARM64"
    if abi=="win32":return "x86"
    if sys.platform in ("darwin","linux"):
        cpu=platform.machine().lower()
        if cpu in ("aarch64","arm64"):return "ARM64" if ctypes.sizeof(c_void_p)==8 else "arm"
        if cpu in ("x86_64","amd64","i386","i586","i686"):return "x64" if ctypes.sizeof(c_void_p)==8 else "x86"
        return cpu or abi
    raise OSError("Keine Desktop-Schnittstelle für diese Python-Plattform.")

def library(name):
    folder=Path(__file__).resolve().parents[1]
    if sys.platform=="win32":
        abi=architecture()
        if abi in ("x64","x86"):folder=folder/abi
        lib=ctypes.WinDLL(str(folder/name))
    else:
        if name!="features.dll":raise OSError("Diese Komponente erfordert Windows.")
        file="libskyuse_vision"+(".dylib" if sys.platform=="darwin" else ".so")
        filename=folder/file
        if not filename.exists():
            filename=folder.parent/"native"/"target"/"release"/file
        lib=ctypes.CDLL(str(filename))
    if name=="features.dll" and lib.skyuse_vision_abi()!=1:
        raise OSError("Unpassende Version der SkyUse-Bildanalyse.")
    return lib


class Track:
    __slots__=("id","x","y","vx","vy","w","h","color","mass","angle","anisotropy","asymmetry",
               "contrast","density","edge","seen","time","birth","points","origin","travel","scale",
               "rest","last_near","settled","sizes","resizing")
    def __init__(self,id,t,d):
        self.id=id
        self.vx=self.vy=self.travel=0.
        self.points=deque(maxlen=32)
        self.sizes=deque(maxlen=16)
        self.seen=0
        self.birth=t
        self.origin=d[:2]
        self.rest=(t,*self.origin)
        self.last_near=t
        self.settled=False
        self.measure(t,d)

    def at(self,t):
        elapsed=t-self.time
        return self.x+self.vx*elapsed,self.y+self.vy*elapsed

    def measure(self,t,d):
        x,y,w,h,r,g,b,n,self.angle,self.anisotropy,self.asymmetry,self.contrast,self.density,self.edge=d
        self.time=t
        self.seen+=1
        self.w,self.h=w,h
        self.mass=n
        self.scale=hypot(w,h)
        sizes=self.sizes
        sizes.append((t,self.scale,x,y))
        while len(sizes)>2 and t-sizes[0][0]>.135:sizes.popleft()
        # A growing outline can shift its center as it spreads. Its box is a
        # poor basis for extrapolating translation until the extent stabilizes.
        _,base,bx,by=sizes[0]
        change=abs(self.scale-base)
        self.resizing=(change>max(4.,.36*min(base,self.scale))
                       and change>hypot(x-bx,y-by))
        self.x,self.y=x,y
        self.travel=max(self.travel,hypot(x-self.origin[0],y-self.origin[1]))
        # A transient occlusion can shift the centroid of a stationary label.
        # Track the dwell time separately from the lifetime maximum travel.
        since,rx,ry=self.rest
        if hypot(x-rx,y-ry)<=max(1.7,min(5.,self.scale*.09)):
            self.last_near=t
            self.settled=t-since>=.23
        elif not self.settled or t-self.last_near>.10:
            self.rest=(t,x,y)
            self.last_near=t
            self.settled=False
        self.color=(r,g,b)
        pts=self.points
        pts.append((t,x,y))
        while len(pts)>3 and pts[0][0]<t-.185:pts.popleft()
        if len(pts)<2 or t-pts[0][0]<.012:return
        # Least-squares velocity over measured time, not nominal refresh rate.
        st=su=sv=sst=sut=svt=0.
        for at,u,v in pts:
            z=at-t
            st+=z;su+=u;sv+=v;sst+=z*z;sut+=u*z;svt+=v*z
        count=len(pts)
        norm=count*sst-st*st
        if norm<1e-10:return
        vx=(count*sut-st*su)/norm
        vy=(count*svt-st*sv)/norm
        mix=.6 if len(pts)>3 else 1.
        self.vx+=(vx-self.vx)*mix
        self.vy+=(vy-self.vy)*mix


class Tracker:
    """All coordinates are in the image. Colors are determined by the live scene."""
    def __init__(self,width,height,contrast=45,capacity=1024):
        if not (8<=width<=16384 and 8<=height<=16384 and width*height<=36000000
                and 5<=contrast<=255 and 1<=capacity<=32768):
            raise ValueError("Invalid tracking parameters.")
        self.width=width
        self.height=height
        self.diagonal=hypot(width,height)
        self.cell=max(16,int(self.diagonal/36))
        self.extract=library("features.dll").features
        self.extract.argtypes=[c_void_p,c_uint,c_int,c_int,c_void_p,c_int,c_int]
        self.extract.restype=c_int
        self.buf=((c_float*14)*capacity)()
        self.contrast=contrast
        self.items=[]
        self.number=0
        self.last=None

    def update(self,bgra,t):
        if not isfinite(t) or (self.last is not None and t<self.last):
            raise ValueError("A monotonic frame timestamp is required.")
        if len(bgra)!=self.width*self.height*4:raise ValueError("Expected complete BGRA frame.")
        if self.last is not None and t==self.last:return [o for o in self.items if o.time==t]
        previous=self.last
        self.last=t
        raw=(c_ubyte*len(bgra)).from_buffer(bgra)
        n=self.extract(raw,len(bgra),self.width,self.height,self.buf,len(self.buf),self.contrast)
        if n<0:raise RuntimeError("Visual analysis failed.")
        data=[tuple(self.buf[i]) for i in range(n)]
        grid=defaultdict(list)
        cell=self.cell
        for j,d in enumerate(data):
            grid[int(d[0])//cell,int(d[1])//cell].append(j)
        # A tentative track needs adjacent observations. Otherwise separate
        # blinking indicators can appear to travel through missing frames.
        # Established trajectories still bridge brief occlusion.
        active=[o for o in self.items if (t-o.time<.24 if o.seen>=3
                                         else o.time==previous and t-o.time<.11)]
        pairs=[]
        for i,o in enumerate(active):
            px,py=o.at(t)
            ix,iy=int(px)//cell,int(py)//cell
            age=t-o.time
            # First observations have unknown velocity. Established trajectories
            # use a smaller association radius, widening after brief occlusion.
            gate=min(cell*1.65,4+o.scale*.18+self.diagonal*age*(.52 if o.seen<=2 else .16))
            reach=2 if gate>cell else 1
            for dx in range(ix-reach,ix+reach+1):
                for dy in range(iy-reach,iy+reach+1):
                    for j in grid.get((dx,dy),()):
                        d=data[j]
                        q=(px-d[0])**2+(py-d[1])**2
                        if q>gate*gate:continue
                        scale=hypot(d[2],d[3])/o.scale
                        if scale<.52 or scale>1.92:continue
                        dr=abs(o.color[0]-d[4])+abs(o.color[1]-d[5])+abs(o.color[2]-d[6])
                        cost=q+((scale-1)*min(50,o.scale)*.65)**2+(.044*dr)**2
                        cost+=age*55-min(8,o.seen)*.65
                        pairs.append((cost,i,j))
        used=set();taken=set()
        for _,i,j in sorted(pairs):
            if i in used or j in taken:continue
            active[i].measure(t,data[j])
            used.add(i);taken.add(j)
        for j,d in enumerate(data):
            if j in taken:continue
            self.number+=1
            active.append(Track(self.number,t,d))
        self.items=active
        return [o for o in active if o.time==t]
