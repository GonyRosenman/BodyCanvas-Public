"""A persistent spatial vocabulary shared by neural conditioning and presentation.

Fine fingertip trajectories sit inside broader arm, shoulder and torso influence.
The displayed image is always sampled from the latest neural reference, never
from an indefinitely re-warped display. Depth is a separate camera observation.
"""
from collections import deque
from dataclasses import dataclass
import math

from .tracking import TIPS, at, midpoint
from .themes import THEMES


@dataclass(frozen=True)
class Anchor:
    key: str
    region: str
    x: float
    y: float
    vx: float
    vy: float
    radius: float
    gain: float
    time: float
    z: float | None


class WorldField:
    def __init__(self, width=896, height=512, theme="bloom"):
        import numpy as np
        self.width, self.height = width, height
        self.theme = THEMES[theme]
        self.anchors, self.paths = {}, {}
        self.epoch = self.source_time = self.signals = None
        self.y, self.x = np.mgrid[0:height, 0:width].astype(np.float32)
        self.full_u, self.full_v = self.x/max(1, width-1), self.y/max(1, height-1)
        self.grid_width,self.grid_height=min(160,width),min(96,height)
        gy,gx=np.mgrid[0:self.grid_height,0:self.grid_width].astype(np.float32)
        self.u,self.v=gx/max(1,self.grid_width-1),gy/max(1,self.grid_height-1)
        self.last_witness = {}
        self._map_time = None

    def observe(self, signals):
        from ._chamber.gpu.geometry import FrameGeometry
        s, o = signals, signals.observation
        if self.epoch is not None and (s.epoch != self.epoch or o.time < self.source_time):
            self.anchors.clear(); self.paths.clear()
        self.epoch, self.source_time, self.signals = s.epoch, o.time, s
        geometry = FrameGeometry(o.width, o.height, self.width, self.height)
        cw, ch, _, _ = geometry.content
        def add(key, region, p, radius, gain):
            if p is None:
                return
            x, y = geometry.project_normalized(p.x, p.y)
            # Smoothly saturate expressive speed; preserve the measured value in diagnostics.
            vx, vy = p.vx*cw/self.width, p.vy*ch/self.height
            speed = math.hypot(vx, vy)
            scale = 1 if speed < 1e-8 else 3*math.tanh(speed/3)/speed
            self.anchors[key] = Anchor(key, region, x/self.width, y/self.height,
                vx*scale, vy*scale, radius, gain, o.time, p.z)
        for i, region, radius, gain in ((11,"shoulders",.20,.65),(12,"shoulders",.20,.65),
                (13,"arms",.15,.55),(14,"arms",.15,.55),(15,"arms",.12,.6),(16,"arms",.12,.6),
                (25,"legs",.18,.3),(26,"legs",.18,.3)):
            add(f"pose:{i}",region,at(s.pose,i),radius,gain)
        a,b = at(s.pose,11),at(s.pose,12)
        ha,hb = at(s.pose,23),at(s.pose,24)
        torso = None
        if a and b:
            shoulders=midpoint(a,b)
            torso=midpoint(shoulders,midpoint(ha,hb)) if ha and hb else shoulders
            # Midpoint preserves spatial position; its motion comes from actual shoulders.
            torso=type(a)(torso.x,torso.y,None,(a.vx+b.vx)/2,(a.vy+b.vy)/2,a.reset or b.reset)
        add("torso","torso",torso,.32,.9)
        nose=at(s.face,1)
        add("face" if nose else "head-proxy","face" if nose else "head_proxy",
            nose or at(s.pose,0),.13,.38)
        for hand in s.hands:
            add(f"palm:{hand.track}","hands",at(hand.points,0),.11,.5)
            for index in TIPS:
                p=at(hand.points,index)
                if p is None:
                    continue
                key=f"tip:{hand.track}:{index}"
                add(key,"fingers",p,.065,.42)
                path=self.paths.setdefault(key,deque(maxlen=96))
                anchor=self.anchors[key]
                if hand.trajectory_reset or p.reset:
                    path.clear()
                if not path or math.hypot(anchor.x-path[-1][1],anchor.y-path[-1][2])>.0015:
                    path.append((o.time,anchor.x,anchor.y,index))
        # Bound retained state even when a detector repeatedly creates new tracks.
        self.paths={k:deque((p for p in v if o.time-p[0]<3),maxlen=96) for k,v in self.paths.items()}
        self.paths={k:v for k,v in self.paths.items() if v}
        self.anchors={k:v for k,v in self.anchors.items() if o.time-v.time<3}
        self._map_time=None

    def seed_canvas(self, time):
        """Authored low-frequency color/structure, supplied to the neural model."""
        import numpy as np
        u,v=self.full_u,self.full_v
        phase=.025*time
        f=.5+.22*np.sin(5*u+2*np.cos(3*v)+phase)+.16*np.cos(7*v-2*u-phase*.7)
        f=np.clip(f,0,.999)
        colors=np.asarray(self.theme.colors,dtype=np.float32)
        location=f*(len(colors)-1);lo=location.astype(np.int32);a=(location-lo)[...,None]
        rgb=colors[lo]*(1-a)+colors[np.minimum(lo+1,len(colors)-1)]*a
        # A luminous meandering path supplies readable composition, not a finished dreamscape.
        path=.47+.16*np.sin(4*v+phase)
        glow=np.exp(-((u-path)/.045)**2)*(0.25+.75*v)
        rgb=rgb*(1-.18*glow[...,None])+colors[-1]*.25*glow[...,None]
        return np.clip(rgb[...,::-1],0,255).astype(np.uint8)

    def maps(self, time, *, depth=None, disabled_regions=()):
        import cv2
        import numpy as np
        if time==self._map_time and depth is None and not disabled_regions:
            return self._maps
        self._map_time=None
        du=np.zeros_like(self.u);dv=np.zeros_like(self.v)
        active={};energy=0.
        def feature(name):
            return self.signals.features.get(name,{}).get("value") if self.signals else None
        for anchor in self.anchors.values():
            if anchor.region in disabled_regions:
                continue
            age=max(0,time-anchor.time);fade=math.exp(-age/.4)
            if fade<.001:
                continue
            dx=(self.u-anchor.x)*self.width/self.height;dy=self.v-anchor.y
            g=np.exp(-(dx*dx+dy*dy)/(2*anchor.radius**2))*anchor.gain*fade
            # Local growth + circulation: motion guides a continuous spatial field.
            phase=.16*time+(sum(map(ord,anchor.key))%31)*.2
            turn=.008*math.sin(phase)
            gain=1.
            aperture=feature("mouth_aperture") if anchor.region=="face" else None
            head=feature("head_lateral_offset") if anchor.region=="face" else None
            if head is not None:turn+=.04*math.tanh(head)
            if anchor.region=="arms":
                side="left" if int(anchor.key.split(":")[-1])%2 else "right"
                extension=feature("world_"+side+"_arm_extension")
                if extension is None:extension=feature(side+"_arm_extension")
                if extension is not None:gain*=.7+.6*extension
            if anchor.region=="torso":
                twist=feature("world_shoulder_twist")
                if twist is not None:turn+=.008*math.tanh(twist)
            if depth is not None:
                iy=min(depth.shape[0]-1,max(0,round(anchor.y*(depth.shape[0]-1))))
                ix=min(depth.shape[1]-1,max(0,round(anchor.x*(depth.shape[1]-1))))
                gain*=.65+.7*float(depth[iy,ix])/255
            opening=0 if aperture is None else .15*math.tanh(2*aperture)
            du+=g*gain*(.018*anchor.vx-turn*dy+.003*np.sin(phase)+opening*dx)
            dv+=g*gain*(.018*anchor.vy+turn*dx-.003*np.cos(phase)+opening*dy)
            active[anchor.region]=active.get(anchor.region,0)+1
            energy+=anchor.gain*fade*math.hypot(anchor.vx,anchor.vy)
        # Slow autonomous development continues through complete observation loss.
        du+=.0018*np.sin(2*math.pi*self.v+.09*time)
        dv+=.0018*np.cos(2*math.pi*self.u-.07*time)
        envelope=np.sin(math.pi*self.u)**2*np.sin(math.pi*self.v)**2
        du*=envelope;dv*=envelope
        # Conservative componentwise derivative supremum bounds the displacement
        # Jacobian's Frobenius norm. Amplitude alone would not prevent folding.
        derivatives=[np.max(np.abs(np.diff(a,axis=axis)))*(self.grid_width-1 if axis==1 else self.grid_height-1)
                     for a in (du,dv) for axis in (1,0)]
        gradient=float(math.sqrt(sum(float(d)**2 for d in derivatives)))
        # 3% margin also covers the resize sampler's pixel-centre convention.
        scale=min(1.,.22/max(1.03*gradient,1e-9));du*=scale;dv*=scale
        du=cv2.resize(du,(self.width,self.height),interpolation=cv2.INTER_LINEAR)
        dv=cv2.resize(dv,(self.width,self.height),interpolation=cv2.INTER_LINEAR)
        mapx=(self.full_u+du)*(self.width-1);mapy=(self.full_v+dv)*(self.height-1)
        self.last_witness={"time":time,"activeAnchors":active,"retainedAnchors":len(self.anchors),
            "retainedPaths":len(self.paths),"motionEnergy":energy,
            "displacementGradientBound":1.03*gradient*scale,"reference":"latest_neural_image; not previous_display",
            "depth":"camera_relative_inverse_depth" if depth is not None else "unavailable",
            "autonomousMotion":True,"maximumDisplacementPixels":float(np.max(np.hypot(du*self.width,dv*self.height)))}
        self._maps=(mapx.astype(np.float32),mapy.astype(np.float32))
        if depth is None and not disabled_regions:self._map_time=time
        return self._maps

    def displace(self, image, time, *, depth=None, disabled_regions=()):
        import cv2
        x,y=self.maps(time,depth=depth,disabled_regions=disabled_regions)
        return cv2.remap(image,x,y,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT_101)

    def ribbons(self, time, *, width=2, disabled_regions=()):
        import cv2
        import numpy as np
        layer=np.zeros((self.height,self.width,3),np.uint8)
        if "fingers" in disabled_regions:
            return layer
        colors=self.theme.colors
        for path in self.paths.values():
            points=[p for p in path if 0<=time-p[0]<3]
            for a,b in zip(points,points[1:]):
                age=max(0,time-b[0]);fade=math.exp(-age/1.2)
                rgb=colors[1+(b[3]//4)%3]
                color=tuple(int(c*fade) for c in rgb[::-1])
                p=(round(a[1]*(self.width-1)),round(a[2]*(self.height-1)))
                q=(round(b[1]*(self.width-1)),round(b[2]*(self.height-1)))
                cv2.line(layer,p,q,color,width,cv2.LINE_AA)
        return layer

    def conditioning(self, camera, previous, time, *, reference=None, reference_weight=.82, depth=None, disabled_regions=()):
        import cv2
        import numpy as np
        seed=self.seed_canvas(time)
        if previous is None:
            base=cv2.addWeighted(seed,.75,camera,.25,0)
        else:
            remembered=previous if reference is None else cv2.addWeighted(reference,reference_weight,previous,1-reference_weight,0)
            memory=self.displace(remembered,time,depth=depth,disabled_regions=disabled_regions)
            base=cv2.addWeighted(memory,.90,seed,.10,0)
            # Actual camera is a small structural contributor, not the whole world.
            base=cv2.addWeighted(base,.94,camera,.06,0)
        # An8px conditioning stroke survives the VAE's8x spatial reduction;
        # presentation can use a finer filament without pretending it is neural.
        trails=self.ribbons(time,width=8,disabled_regions=disabled_regions)
        glow=cv2.GaussianBlur(trails,(0,0),6)
        out=np.clip(base.astype(np.float32)+.28*trails+.4*glow,0,255).astype(np.uint8)
        return out

    def present(self, neural, time, *, depth=None):
        import cv2
        warped=self.displace(neural,time,depth=depth)
        # Preserve the full coherent base; this layer is explicitly hybrid.
        return cv2.addWeighted(neural,.25,warped,.75,0)
