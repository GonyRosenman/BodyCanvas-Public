"""Independent generation clock over latest-value captured camera observations."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Tick:
    time: float
    sample: object
    observations: tuple


def ticks(samples,rate,end):
    if rate<=0:raise ValueError('Positive neural cadence required')
    source=iter(samples);pending=next(source,None)
    if pending is None:return
    origin=pending.time;current=None;n=0
    while origin+n/rate<end:
        time=origin+n/rate;arrivals=[]
        while pending is not None and pending.time<=time+1e-9:
            current=pending;arrivals.append(pending);pending=next(source,None)
        if pending is None and time>current.time+1/rate:break
        yield Tick(time,current,tuple(arrivals));n+=1
