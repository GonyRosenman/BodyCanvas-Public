"""Causal geometry/CV and independently rearming gesture gates.

No source-time landmarks or story cues enter the detector. Hand proximity is
image geometry, not a claim of palm contact or participant intention.
"""
from collections import deque
from copy import deepcopy
from math import atan2, exp, hypot, isfinite, pi
from .motion import Motion


def clip(x, lo=0., hi=1.):return max(lo,min(hi,x))

# The sensor bank declares exactly the phases its executor can emit. Musical
# commissioning code can expose a subset (e.g. excluding tracking loss).
EVENT_PHASES={name:('onset','release','lost')for name in ('hands_together','head_motion','hand_motion')}
EVENT_PHASES['head_turn']=('onset',)
EVENT_PHASES['finger_motion']=('onset','release','lost')
EVENT_MEANINGS={
 'hands_together':'Shoulder-normalized pose-wrist proximity enters/leaves a held compact gate; not measured palm contact or inferred prayer intent.',
 'head_motion':'Hysteretic gate on shoulder-relative head translation speed or image-plane ear-roll speed. Release requires supported low motion; lost means unavailable tracking.',
 'hand_motion':'Hysteretic gate on supported shoulder-relative pose-wrist speed. Release is supported low motion; lost is unavailable tracking.',
 'head_turn':'Historical name: a reversal of vertical shoulder-relative head velocity above threshold, with a120ms refractory interval. This is a nod-direction accent, NOT measured left/right yaw or face orientation.',
 'finger_motion':'Gate on guarded intrinsic21-point hand-shape velocity; fragmented tracks reset derivatives. Not ground-truth intentional finger flicker; lost is not release.'}


class Features:
    def __init__(self, aspect=1920/1080):
        self.aspect=aspect;self.last_time=None;self.previous={};self.cv={}
        self.gates={};self.candidates={};self.events=[];self.history=deque(maxlen=160)
        self.last_frame=None;self.head_direction=0;self.turn_time=-99.
        self.still_since=None;self.serial=0
        self.motion=Motion(aspect)

    def _event(self, kind, phase, t, strength, frame):
        if phase not in EVENT_PHASES[kind]:raise ValueError('unknown_sensor_event_phase')
        self.serial+=1
        event=dict(id=f'gesture-{self.serial}',kind=kind,phase=phase,time=t,
                   strength=clip(strength),frame=frame)
        self.events.append(event);return event

    def _gate(self, name, value, t, frame, on, off, dwell):
        active=self.gates.get(name,False)
        if value is None:
            self.candidates.pop(name,None)
            if active:self._event(name,'lost',t,0.,frame)
            self.gates[name]=False;return
        if active and value<off:
            self.gates[name]=False;self.candidates.pop(name,None)
            self._event(name,'release',t,value,frame)
        elif not active:
            if value>=on:
                since=self.candidates.setdefault(name,t)
                if t-since>=dwell:
                    self.gates[name]=True;self._event(name,'onset',t,value,frame)
            else:self.candidates.pop(name,None)

    def observe(self, row, elapsed):
        if self.last_time is not None and elapsed<=self.last_time:raise ValueError('observation_clock')
        before=len(self.events);frame=row['frame'];self.last_frame=frame
        dt=None if self.last_time is None else elapsed-self.last_time
        fresh=dt is not None and 0<dt<=.22
        if not fresh:
            self.previous.clear();self.candidates.clear()
            for name,active in self.gates.items():
                if active:self._event(name,'lost',elapsed,0.,frame)
            self.gates.clear()
        groups=row.get('pose')or[];pose=groups[0]if groups and isinstance(groups[0],list)else groups
        def point(i):
            if i>=len(pose):return None
            p=pose[i]
            if not isinstance(p,dict):return None
            x,y=p.get('x'),p.get('y');v=p.get('visibility',0.)
            if not all(type(z)in(int,float)and isfinite(z)for z in(x,y,v)):return None
            return (x*self.aspect,y)if 0<=x<=1 and 0<=y<=1 and v>=.5 else None
        shoulder_l,shoulder_r=point(11),point(12)
        origin=None;scale=None
        if shoulder_l and shoulder_r:
            origin=tuple((a+b)/2 for a,b in zip(shoulder_l,shoulder_r));scale=hypot(shoulder_l[0]-shoulder_r[0],shoulder_l[1]-shoulder_r[1])
            if scale<.055:scale=None
        raw={};geometry={}
        if scale:
            for name,i in(('left',15),('right',16),('head',0)):
                p=point(i)
                if p:
                    q=((p[0]-origin[0])/scale,(p[1]-origin[1])/scale);geometry[name]=q
                    raw[name+'_height']=clip(.5-q[1]/3.)
                    raw[name+'_x']=clip(q[0]/2.5,-1.,1.)
                    previous=self.previous.get(name)
                    if fresh and previous:
                        dx,dy=(q[0]-previous[0])/dt,(q[1]-previous[1])/dt
                        raw[name+'_speed']=clip(hypot(dx,dy)/7.)
                        raw[name+'_vx']=clip(dx/6.,-1.,1.);raw[name+'_vy']=clip(dy/6.,-1.,1.)
                    self.previous[name]=q
                else:self.previous.pop(name,None)
            # The shoulder line itself: image-plane, shoulder-width normalized.
            raw['shoulder_tilt']=clip((shoulder_l[1]-shoulder_r[1])/scale/.5,-1.,1.)
            before_origin=self.previous.get('shoulder')
            if fresh and before_origin:
                raw['shoulder_speed']=clip(hypot(origin[0]-before_origin[0],origin[1]-before_origin[1])/scale/dt/2.)
            self.previous['shoulder']=origin
            if 'left'in geometry and 'right'in geometry:
                a,b=geometry['left'],geometry['right'];distance=hypot(a[0]-b[0],a[1]-b[1])
                raw['hand_gap']=clip(distance/3.);raw['hand_nearness']=clip(1-distance/.9)
                raw['hand_balance']=clip((a[1]-b[1])/2.,-1.,1.)
            ear_l,ear_r=point(7),point(8)
            if ear_l and ear_r:
                raw['shoulder_lift']=clip((.6-(origin[1]-(ear_l[1]+ear_r[1])/2)/scale)/.4)
                roll=atan2(ear_r[1]-ear_l[1],ear_r[0]-ear_l[0])
                # Landmark left/right order reverses the baseline in image space.
                if roll>pi/2:roll-=pi
                if roll<-pi/2:roll+=pi
                raw['head_roll']=clip(roll/(pi/3),-1.,1.)
                old=self.previous.get('head_roll')
                if fresh and old is not None:raw['head_turn_speed']=clip(abs(raw['head_roll']-old)/dt/3.)
                self.previous['head_roll']=raw['head_roll']
            else:self.previous.pop('head_roll',None)
        else:self.previous.clear()
        raw['hand_speed']=max((raw[k]for k in('left_speed','right_speed')if k in raw),default=None)
        head_values=[raw[k]for k in('head_speed','head_turn_speed')if k in raw]
        raw['head_motion']=max(head_values)if head_values else None
        raw.update(self.motion.observe(row,elapsed,raw))
        # One causal20ms pole; no interpolation from a later capture frame.
        alpha=1. if not fresh else -__import__('math').expm1(-dt/.02)
        for k in list(self.cv):
            if raw.get(k)is None:self.cv.pop(k)
        for k,v in raw.items():
            if v is not None:self.cv[k]=v if k not in self.cv else self.cv[k]+alpha*(v-self.cv[k])
        proximity=raw.get('hand_nearness')
        self._gate('hands_together',proximity,elapsed,frame,.48,.28,.12)
        self._gate('head_motion',raw.get('head_motion'),elapsed,frame,.30,.13,.055)
        self._gate('hand_motion',raw.get('hand_speed'),elapsed,frame,.40,.16,.055)
        self._gate('finger_motion',raw.get('finger_flicker'),elapsed,frame,.22,.08,.055)
        # Direction changes are fresh physical accents; no free-running event LFO.
        velocity=raw.get('head_vy');direction=0 if velocity is None or abs(velocity)<.16 else 1 if velocity>0 else -1
        if direction and self.head_direction and direction!=self.head_direction and elapsed-self.turn_time>.12:
            self._event('head_turn','onset',elapsed,abs(velocity),frame);self.turn_time=elapsed
        if direction:self.head_direction=direction
        if velocity is None:self.head_direction=0
        support_keys=('left_speed','right_speed','head_motion')
        supported=[raw.get(k)for k in support_keys]
        if all(v is not None for v in supported)and max(supported)<.06:
            if self.still_since is None:self.still_since=elapsed
            self.cv['stillness']=clip((elapsed-self.still_since-1.)/4.)
        else:self.still_since=None;self.cv.pop('stillness',None)
        self.last_time=elapsed
        record=dict(time=elapsed,frame=frame,values=self.cv.copy(),available=list(self.cv),gates=self.gates.copy(),
                    events=self.events[before:],geometry=geometry,motion=deepcopy(self.motion.metadata),source='fresh original pose; image-plane shoulder-normalized geometry')
        self.history.append(record);return record

    def snapshot(self, now):
        fresh=self.last_time is not None and 0<=now-self.last_time<=.22
        return dict(time=now,lastObservationTime=self.last_time,lastFrame=self.last_frame,
                    fresh=fresh,values=self.cv.copy()if fresh else{},gates=self.gates.copy()if fresh else{},
                    recentEvents=[e for e in self.events if now-8<=e['time']<=now],
                    motion=deepcopy(self.motion.metadata)if fresh else dict(status='stale'))
