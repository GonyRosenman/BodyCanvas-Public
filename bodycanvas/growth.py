"""Body-seeded Gray–Scott material carried by the existing fluid.

Independent implementation of the public equations explained by Karl Sims:
https://www.karlsims.com/rd.html . No random autonomous seed or new model.
"""
import math
import numpy as np
from .flow import BodyFlow


def reaction_step(a, b, feed, kill):
    """One explicit unit of chemical time, separate from source seconds."""
    import cv2
    kernel=np.array([[.05,.2,.05],[.2,-1.,.2],[.05,.2,.05]],np.float32)
    lap_a=cv2.filter2D(a,-1,kernel,borderType=cv2.BORDER_REPLICATE)
    lap_b=cv2.filter2D(b,-1,kernel,borderType=cv2.BORDER_REPLICATE)
    reaction=a*b*b
    return (np.clip(a+lap_a-reaction+feed*(1-a),0,1),
            np.clip(b+.5*lap_b+reaction-(feed+kill)*b,0,1))


class GrowthFlow(BodyFlow):
    def __init__(self,width=128,height=72):
        super().__init__(width,height)
        self.a=np.ones_like(self.density);self.b=np.zeros_like(self.density)
        self.chemical_time=0.;self.chemical_steps=0

    def clear(self):
        super().clear()
        self.a.fill(1);self.b.fill(0)
        self.chemical_time=0.;self.chemical_steps=0

    def advance(self,time,field,controls):
        if self.time is not None and time-self.time>.5:self.clear()
        super().advance(time,field,controls)

    def _step(self,dt,field,controls):
        super()._step(dt,field,controls)
        # Advect departures from ambient A=1, B=0 with the same body current.
        self.a=1-self._advect(1-self.a,dt)
        self.b=self._advect(self.b,dt)
        # Seed along the body's material edges, leaving reagent room to grow
        # into branches instead of continuously filling the whole silhouette.
        dy,dx=np.gradient(self.density)
        target=np.minimum(.8,10*np.hypot(dx,dy))
        self.b+=np.maximum(0,target-self.b)*(-math.expm1(-8*dt))
        self.chemical_time+=dt*controls.get('growthSpeed',48.)
        while self.chemical_time>=1-1e-8:
            self.a,self.b=reaction_step(self.a,self.b,controls.get('feedRate',.055),controls.get('killRate',.062))
            self.chemical_time-=1;self.chemical_steps+=1

    def material(self):
        return np.clip(.25*self.density+2.1*np.maximum(0,self.b-.05),0,1)

    def witness(self):
        return {**super().witness(),'material':'body_seeded_gray_scott',
            'chemicalSteps':self.chemical_steps,'chemicalBMass':float(self.b.sum()),
            'materialMass':float(self.material().sum()),'randomSeeds':False}
