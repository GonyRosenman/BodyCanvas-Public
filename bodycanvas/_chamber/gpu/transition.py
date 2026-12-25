"""Explicit source-clock interpolation of generation conditioning, not pixels.

The caller owns endpoint encoding, tensor validation and interpolation arithmetic.
This module imports no numerical/GPU package and never mutates endpoint objects.
"""
import hashlib
import json
import math
import uuid

CONTINUOUS=('strength','body_shape','feedback')


class ConditioningTransition:
    def __init__(self):
        self.identity=uuid.uuid4().hex;self.generation=0;self.reset()

    def reset(self):
        self.generation+=1
        self.target=None;self.anchor=None;self.anchor_values=None;self.target_values=None
        self.signature=None;self.target_id=None;self.previous_target_id=None
        self.started=None;self.last_time=None;self.duration=0;self.requested_seconds=0
        self.discrete=None;self.anchor_kind='direct';self.revision=0
        self.anchor_source_time=None

    @property
    def ready(self):return self.target is not None

    def _at(self,now,interpolate):
        progress=1 if self.duration==0 else max(0,min(1,(now-self.started)/self.duration))
        weight=progress*progress*(3-2*progress)
        if weight==0:return self.anchor,dict(self.anchor_values),progress,weight
        if weight==1:return self.target,dict(self.target_values),progress,weight
        pair=tuple(interpolate(a,b,weight) for a,b in zip(self.anchor,self.target))
        values={k:self.anchor_values[k]+(self.target_values[k]-self.anchor_values[k])*weight for k in CONTINUOUS}
        return pair,values,progress,weight

    def advance(self,plan,encoded,source_time,seconds,discrete,*,interpolate,reset_reason=None):
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in (source_time,seconds)) or source_time<0 or not 0<=seconds<=6:
            raise ValueError('Conditioning transition needs finite source time and 0..6 seconds')
        if not isinstance(encoded,tuple) or len(encoded)!=2:
            raise ValueError('Conditioning needs both hidden and pooled endpoint tensors')
        values={k:plan[k] for k in CONTINUOUS}
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in values.values()):
            raise ValueError('Transition scalar endpoints must be finite numbers')
        content={'prompt':plan['prompt'],**values,'discrete':discrete}
        signature=hashlib.sha256(json.dumps(content,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        reason=reset_reason
        if self.last_time is not None and source_time<self.last_time:reason='source_rewind'
        if self.ready and discrete!=self.discrete:reason='discrete_control_change'
        if not self.ready:reason=reason or 'initial'
        if seconds==0:reason='disabled'
        if reason:
            previous=self.target_id
            self.anchor=self.target=encoded;self.anchor_values=self.target_values=values
            self.signature=signature;self.target_id=plan['id'];self.previous_target_id=previous
            self.started=source_time;self.duration=0;self.anchor_kind='direct';self.revision+=1
            self.anchor_source_time=source_time
        elif signature!=self.signature:
            pair,current,_,old_weight=self._at(source_time,interpolate)
            self.anchor=pair;self.anchor_values=current;self.target=encoded;self.target_values=values
            self.previous_target_id=self.target_id;self.target_id=plan['id'];self.signature=signature
            self.started=source_time;self.duration=seconds;self.anchor_kind='rebased_mixture' if old_weight<1 else 'previous_target'
            self.revision+=1
            self.anchor_source_time=source_time
        else:
            # A repeated identical proposal may carry a new receipt identity, but
            # neither it nor a new render request restarts the source-clock ramp.
            self.target_id=plan['id']
            if seconds!=self.requested_seconds:
                pair,current,progress,_=self._at(source_time,interpolate)
                if progress<1:
                    self.anchor=pair;self.anchor_values=current;self.started=source_time
                    self.duration=seconds;self.anchor_kind='retimed_mixture';self.revision+=1
                    self.anchor_source_time=source_time
        self.last_time=source_time;self.requested_seconds=seconds;self.discrete=discrete
        pair,actual,progress,weight=self._at(source_time,interpolate)
        receipt={'enabled':seconds>0,'requestedSeconds':seconds,'activeDurationSeconds':self.duration,
                 'sourceTime':source_time,'progress':progress,'weight':weight,'settled':progress==1,
                 'targetId':self.target_id,'targetContentSha256':self.signature,
                 'previousTargetId':self.previous_target_id,'anchorKind':self.anchor_kind,
                 'anchorSnapshotId':f'{self.identity}:{self.generation}:{self.revision}',
                 'anchorSourceTime':self.anchor_source_time,
                 'revision':self.revision,'resetReason':reason,'effective':actual,
                 'kind':'hidden_and_pooled_conditioning','pixelCrossfade':False}
        return pair,actual,receipt
