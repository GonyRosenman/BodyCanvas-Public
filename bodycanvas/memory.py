"""A source-timed scene reference, distinct from immediate frame feedback.

This keeps repeated image-to-image calls from treating every accumulated display
artifact as the new world. It is image memory, not a trained temporal model.
"""
import math


class SceneMemory:
    def __init__(self,half_life=30.):
        if not math.isfinite(half_life)or half_life<0:raise ValueError("Reference half-life must be nonnegative")
        self.half_life=half_life;self.reset()

    def reset(self):
        self.reference=None;self.time=self.first_time=None;self.updates=0;self.last_alpha=0.

    def observe(self,image,time):
        import numpy as np
        if self.reference is None or time<self.time:
            self.reference=image.astype(np.float32).copy();self.first_time=time;self.last_alpha=1.
        elif image.shape!=self.reference.shape:
            raise ValueError("Scene reference geometry changed without an explicit reset")
        elif self.half_life>0:
            dt=min(.5,max(0,time-self.time));self.last_alpha=-math.expm1(-math.log(2)*dt/self.half_life)
            self.reference*=1-self.last_alpha;self.reference+=image*self.last_alpha
        else:self.last_alpha=0.
        self.time=time;self.updates+=1

    def image(self):
        import numpy as np
        return None if self.reference is None else np.clip(self.reference,0,255).astype(np.uint8)

    def witness(self):
        return {"kind":"source_timed_neural_scene_reference","halfLifeSeconds":self.half_life,
            "fixedReference":self.half_life==0,"firstSourceTime":self.first_time,
            "lastSourceTime":self.time,"updates":self.updates,"lastAlpha":self.last_alpha}
