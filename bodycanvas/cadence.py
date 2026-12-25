"""Source-clock admission: keep phase across uneven capture arrivals, skip backlog."""
import math


class Cadence:
    def __init__(self,rate,start):
        self.rate=rate;self.next=start;self.last=None

    def take(self,time,rate=None):
        rate=self.rate if rate is None else rate
        if not math.isfinite(time)or not math.isfinite(rate)or rate<=0:raise ValueError("Finite source time and positive cadence required")
        if rate!=self.rate or self.last is not None and time<self.last:
            self.next=time;self.rate=rate
        self.last=time
        if time+1e-10<self.next:return False
        self.next+=(max(0,math.floor((time-self.next)*rate))+1)/rate
        return True
