"""Causal source-clock transitions between actual neural reference images."""
import math


class NeuralTransition:
    def __init__(self,duration=.1):
        if not math.isfinite(duration)or duration<=0:raise ValueError('Positive finite transition duration required')
        self.duration=duration;self.target=self.previous=None;self.time=self.previous_time=None

    def push(self,image,time):
        if not math.isfinite(time):raise ValueError('Finite neural source time required')
        if self.target is None or time<self.time or image.shape!=self.target.shape:
            previous=image.copy();previous_time=time
        else:previous=self.sample(time);previous_time=self.time
        self.previous,self.previous_time=previous,previous_time
        self.target,self.time=image.copy(),time

    def sample(self,time):
        import cv2
        if self.target is None:raise ValueError('No causal neural reference available')
        if not math.isfinite(time)or time<self.time:raise ValueError('Presentation cannot use a future neural image')
        a=min(1.,max(0.,(time-self.time)/self.duration))
        # Zero first/second derivatives at both endpoints avoid a new sharp edge.
        a=a*a*a*(a*(a*6-15)+10)
        return cv2.addWeighted(self.previous,1-a,self.target,a,0)

    def witness(self,time):
        a=min(1.,max(0.,(time-self.time)/self.duration));a=a*a*a*(a*(a*6-15)+10)
        return {'kind':'causal_neural_reference_crossfade','durationSeconds':self.duration,
            'previousNeuralSourceTime':self.previous_time,'latestNeuralSourceTime':self.time,'targetWeight':a}
