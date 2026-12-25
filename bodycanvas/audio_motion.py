"""Past-only audio controls from the unchanged original observation contract."""
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from .protocol import Observation
from .recording import native_path
from .tracking import Tracker

NAMES=('energy','opening','height','spread','pan','lean','mouth','face_pan')
NEUTRAL=np.array((.25,.5,.5,.5,0.,0.,0.,0.),dtype=np.float64)


def clip(value,lo=0.,hi=1.):
    return max(lo,min(hi,float(value)))


def quantities(signals):
    """Fixed declared geometric ranges; None is unavailable, never stillness."""
    pose=signals.pose;aspect=signals.observation.aspect
    at=lambda i:pose[i]if i<len(pose)else None
    moving=[at(i)for i in (11,12,13,14,15,16,23,24)]
    speeds=[(p.vx*aspect)**2+p.vy**2 for p in moving if p is not None and not p.reset]
    feat=lambda name:signals.features.get(name,{}).get('value')
    arms=[feat(k)for k in ('left_arm_extension','right_arm_extension')];arms=[a for a in arms if a is not None]
    wrists=[at(i)for i in (15,16)if at(i)is not None]
    shoulders=[at(i)for i in (11,12)if at(i)is not None]
    hand_spreads=[v['value']for k,v in signals.features.items()if k.startswith('hand_')and v['value']is not None]
    shoulder_y=sum(p.y for p in shoulders)/len(shoulders)if shoulders else None
    wrist_y=sum(p.y for p in wrists)/len(wrists)if wrists else None
    mouth=feat('mouth_aperture');lean=feat('torso_lean');head=feat('head_lateral_offset')
    return (
        clip(math.sqrt(sum(speeds)/len(speeds))/.75)if speeds else None,
        sum(arms)/len(arms)if arms else None,
        clip(.5+(shoulder_y-wrist_y)/.65)if shoulder_y is not None and wrist_y is not None else None,
        clip((sum(hand_spreads)/len(hand_spreads)-.2)/.9)if hand_spreads else None,
        clip((sum(p.x for p in wrists)/len(wrists)-.5)*2,-1,1)if wrists else None,
        clip(lean/.5,-1,1)if lean is not None else None,
        clip(mouth/.5)if mouth is not None else None,
        clip(head/.5,-1,1)if head is not None else None,
    )


class Motion:
    def __init__(self,times,values,available,source,rate=100):
        self.times,self.values,self.available=times,values,available
        self.source,self.rate=source,rate

    def at(self,t):
        i=max(0,min(len(self.times)-1,int(math.floor(t*self.rate+1e-8))))
        return dict(zip(NAMES,self.values[i]))

    def mean(self,end,seconds=2.):
        last=max(1,min(len(self.values),int(end*self.rate)+1));first=max(0,last-round(seconds*self.rate))
        return dict(zip(NAMES,self.values[first:last].mean(axis=0)))

    def held(self):
        return Motion(self.times,np.tile(NEUTRAL,(len(self.times),1)),self.available,self.source,self.rate)

    def audio(self,n,sr):
        # Hold only the past control tick. No interpolation to a future value.
        index=np.minimum((np.arange(n,dtype=np.int64)*self.rate)//sr,len(self.values)-1)
        return self.values[index]


def from_observations(observations,duration,source=None,rate=100):
    observations=iter(observations);pending=next(observations,None)
    if pending is None:raise ValueError('Empty movement input')
    tracker=Tracker();origin=pending.time;last_source=origin
    current=np.array(NEUTRAL);target=np.array(NEUTRAL);mask=np.zeros(len(NAMES),bool)
    times=np.arange(math.ceil(duration*rate),dtype=np.float64)/rate
    values=np.empty((len(times),len(NAMES)));valid=np.empty_like(values,dtype=bool)
    previous_t=0.;rows=0;latest_epoch=None
    for i,t in enumerate(times):
        while pending is not None and pending.time-origin<=t+1e-9:
            sig=tracker.update(pending);q=quantities(sig)
            if latest_epoch is not None and sig.epoch!=latest_epoch:current=NEUTRAL.copy()
            latest_epoch=sig.epoch
            mask=np.array([x is not None for x in q]);target=np.array([NEUTRAL[j]if x is None else x for j,x in enumerate(q)])
            last_source=pending.time;rows+=1;pending=next(observations,None)
        if origin+t-last_source>.3:
            mask[:]=False;target=NEUTRAL.copy()
        dt=t-previous_t;previous_t=t
        tau=np.where(mask,.065,.35)
        current += -np.expm1(-dt/tau)*(target-current)
        values[i]=current;valid[i]=mask
    if not np.isfinite(values).all():raise ValueError('Nonfinite movement control')
    return Motion(times,values,valid,{**(source or {}),'sourceOrigin':origin,'observationsConsumed':rows,
        'controlRateHz':rate,'meaning':'causal recorded-input replay; not live device latency','ranges':{
        'energy':'RMS observed image-height velocity / .75 per second',
        'opening':'mean measured arm extension fraction','height':'wrist height relative to shoulders / .65 image heights',
        'spread':'observed current hand spread, .2..1.1 palm widths','pan':'screen wrist centroid, -1..1',
        'lean':'torso lean / .5 radians','mouth':'measured aperture / .5; absent is unavailable',
        'face_pan':'head lateral offset / .5 inter-eye spans'}})


def load_motion(run,duration=45.):
    run=native_path(run);job=json.loads((run/'job.json').read_text())
    with(run/'frames.jsonl').open()as f:first=json.loads(next(f))
    width,height=first['signals']['sourceSize']
    raw=job['sourceIndex'].replace('\\','/')
    if '/home/'in raw:raw=raw[raw.index('/home/'):]
    path=native_path(raw);meta=json.loads(path.with_suffix('.json').read_text())
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    if digest!=meta['sha256']:raise ValueError('Original observation index changed')
    def observations():
        with path.open()as f:
            for line in f:
                record=json.loads(line)
                yield Observation.from_record(record,width=width,height=height,source=job['source'])
    motion=from_observations(observations(),duration,{'run':str(run),'index':str(path),'sha256':digest,
        'sourceSize':[width,height]})
    if abs(motion.source['sourceOrigin']-first['sourceTime'])>1e-9:
        raise ValueError('Audio movement origin differs from frozen visual')
    return motion
