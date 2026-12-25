"""A fresh continuing musical actor; body/event execution never calls a model."""
from copy import deepcopy
import heapq
import math
import random
from .features import Features
from .patch import DEFAULT, SOURCES, TARGETS, EVENTS, SCALES, resolve, note, validate, compile_patch

SR=48000
TICK=480


class Performer:
    def __init__(self, encounter, session, synth, intervention='none'):
        self.encounter=encounter;self.session=session;self.synth=synth;self.intervention=intervention
        self.features=Features();self.patch=deepcopy(DEFAULT);self.sample=0;self.next_tick=0
        self.targets=resolve(self.patch,{});self.rng=random.Random(190);self.motif=self.patch['motif'][:]
        self.step=0;self.cycles=0;self.note_remaining=0.;self.beat=0.;self.harmony_degree=0
        self.next_chord_beat=8.;self.gesture_cursor=0;self.scheduled=[];self.order=0
        self.trace=[];self.receipts=[];self.instrument_trace=[];self.snapshots=[];self.pending=None
        self.last_observation=None;self.memory='';self.scene_revision=encounter.snapshot(0)['stageRevision']

    def observe(self,row,elapsed):self.last_observation=self.features.observe(row,elapsed)

    def _queue(self,e,at=None,gesture=None):
        self.order+=1;e=deepcopy(e);e['voiceId']=f'voice-{self.order}'
        e['provenance']=dict(kind='gesture'if gesture else'algorithmic_note',gesture=deepcopy(gesture),
            queuedSample=self.sample,patchId=self.patch_id(),step=self.step)
        heapq.heappush(self.scheduled,(self.sample if at is None else at,self.order,e))

    def _voice(self,midi,layer='focus',kind='pluck',gain=.14,duration=.75,pan=0.):
        return dict(midi=max(24.,min(96.,float(midi))),layer=layer,kind=kind,gain=gain,duration=duration,pan=pan)

    def chord(self):
        base=self.harmony_degree
        if self.features.snapshot(self.sample/SR)['gates'].get('hands_together')and self.intervention not in('held_expression','events_disabled'):degrees=[0,2,4,6]
        else:degrees=[0,4,8,12]
        return [note(base+d,self.patch)for d in degrees]

    def _gesture(self,e):
        if self.intervention in('events_disabled','held_expression'):return
        kind,phase=e['kind'],e['phase'];now=self.sample
        if kind=='hands_together':
            if phase=='onset':
                setting=self.patch['eventVoices'][kind];effect=setting['effect'];strength=setting['strength']
                notes=self.chord()[:1]if effect=='bell'else self.chord()[:3]
                for i,m in enumerate(notes):
                    self._queue(self._voice(m+12,'overlay','bell'if effect in('gather','bell')else'pluck',.16*strength,2.8,-.45+.45*i),now+i*int((.025 if effect=='gather'else .06)*SR),gesture=e)
                self.note_remaining=0.;self.receipts.append(dict(sample=now,kind='gesture.prepared',gesture=e,consequence=effect,patch=deepcopy(setting)))
            elif phase=='release':
                self._queue(self._voice(note(self.harmony_degree+4,self.patch,1),'overlay','pluck',.12,1.2,.4),gesture=e);self.note_remaining=0.
                self.receipts.append(dict(sample=now,kind='gesture.release',gesture=e))
        elif phase=='onset'and kind in('head_turn','hand_motion'):
            setting=self.patch['eventVoices'][kind];strength=setting['strength']*(.35+.65*e['strength'])
            degree=self.harmony_degree+(self.step%7 if kind=='head_turn'else 4)
            effect=setting['effect'];layer='drums'if kind=='head_turn'else'overlay'
            self._queue(self._voice(note(degree,self.patch,1),layer,'spark'if effect=='spark'else'pluck',.13*strength,.28,self.targets['pan']),gesture=e)
            if effect=='ratchet':self._queue(self._voice(note(degree+2,self.patch,1),layer,'spark',.09*strength,.18,-self.targets['pan']),now+int(.055*SR),gesture=e)
            elif effect=='echo':
                for i in(1,2):self._queue(self._voice(note(degree,self.patch,1),layer,'bell',.075*strength/(i+1),.65,-.5+float(i)*.5),now+int((60/self.patch['tempo']/3)*i*SR),gesture=e)
            self.receipts.append(dict(sample=now,kind='gesture.prepared',gesture=e,consequence=effect,patch=deepcopy(setting)))

    def _control(self):
        view=self.features.snapshot(self.sample/SR)
        values=view['values']if self.intervention!='held_expression'else{}
        self.targets=resolve(self.patch,values)
        for e in self.features.events[self.gesture_cursor:]:self._gesture(e)
        self.gesture_cursor=len(self.features.events)
        scene=self.encounter.snapshot(self.sample/SR)
        self.scene_revision=scene['stageRevision']
        self.instrument_trace.append(dict(sample=self.sample,observationTime=view['lastObservationTime'],
            frame=view['lastFrame'],fresh=view['fresh'],measured=view['values'],rendered=values.copy(),
            gates=view['gates'],targets=self.targets.copy(),effectiveRate=self.rate(),patchId=self.patch_id(),scene=scene['stageId']))
        self.next_tick=self.sample+TICK

    def patch_id(self):
        from ..soundscape.contract import sha256
        return sha256(self.patch)[:16]

    def rate(self):
        held=self.features.snapshot(self.sample/SR)['gates'].get('hands_together',False)and self.intervention not in('held_expression','events_disabled')
        return min(24.,self.targets['rate']*(.5/self.patch['division'])*(self.patch['tempo']/84)*(.48 if held else 1.))

    def _note(self):
        values=self.features.snapshot(self.sample/SR)['values']if self.intervention!='held_expression'else{}
        held=self.features.snapshot(self.sample/SR)['gates'].get('hands_together',False)and self.intervention not in('held_expression','events_disabled')
        index=self.step%len(self.motif);degree=self.motif[index]
        direction=-1 if values.get('hand_balance',0.)<-.2 else 1
        if held:degree=[0,2,4,6][self.step%4]
        else:degree=degree*direction
        register=round(self.targets['register']/2)*2
        midi=note(degree+self.harmony_degree,self.patch,1)+register
        rest=self.rng.random()>self.patch['density']and self.step%4!=0
        if not rest:self._queue(self._voice(midi,pan=self.targets['pan'],gain=.12+.07*values.get('hand_speed',0.),duration=.28+.6*(1-values.get('hand_speed',0.))))
        self.trace.append(dict(sample=self.sample,kind='note',step=self.step,degree=degree,midi=midi,rest=rest,
                               rate=self.rate(),handsTogether=held,patchId=self.patch_id()))
        self.step+=1
        if self.step%len(self.motif)==0:
            self.cycles+=1
            # Remember one bounded change, preserving the first anchor.
            i=1+self.cycles%(len(self.motif)-1)
            self.motif[i]=max(-7,min(14,self.motif[i]+(1 if values.get('right_height',.5)>.5 else -1)))
            self.trace.append(dict(sample=self.sample,kind='motif.development',motif=self.motif[:]))
        self.note_remaining+=1+self.patch['swing']*(1 if self.step%2 else -1)

    def snapshot(self,request_id):
        view=self.features.snapshot(self.sample/SR);scene=self.encounter.snapshot(self.sample/SR)
        snap=dict(schema='bodycanvas.instrument-snapshot/1',sessionId=self.session,requestId=request_id,
            cutoffSample=self.sample,sceneRevision=scene['stageRevision'],encounter=scene,
            body=dict(windows=[],current=view,recent=list(self.features.history)[-8:]),
            music=dict(patch=deepcopy(self.patch),rememberedMotif=self.motif[:],step=self.step,
                chord=self.chord(),beat=self.beat,recentNotes=self.trace[-12:],
                execution=[{k:v for k,v in r.items()if k!='decision'}for r in self.receipts[-12:]],memory=self.memory),
            capabilities=dict(sources=SOURCES,targets=TARGETS,eventVoices=EVENTS,scales=SCALES,
                rateMeaning='rate notes/sec at division0.5/tempo84, tempo/division scale it; hands-together slows clock by0.48'),
            clockMeaning='Body and audio continue in wall time while this asynchronous request runs')
        self.pending=deepcopy(snap);self.snapshots.append(deepcopy(snap));return snap

    def admit(self,value):
        request=value.get('requestId');reason=None
        owns_request=self.pending is not None and request==self.pending['requestId']and value.get('sessionId')==self.pending['sessionId']
        try:
            if self.pending is None:raise ValueError('no_pending_request')
            d=validate(value,self.pending)
            if self.encounter.snapshot(self.sample/SR)['stageRevision']!=d['sceneRevision']:raise ValueError('scene_changed')
            if self.sample-d['cutoffSample']>35*SR:raise ValueError('response_expired')
            if self.intervention=='director_held':raise ValueError('director_held')
            self.patch=compile_patch(d['patch'],self.patch)
            if 'motif'in d['patch']:self.motif=self.patch['motif'][:]
            self.memory=d['nextMemory']
        except ValueError as exc:reason=str(exc)
        self.receipts.append(dict(sample=self.sample,kind='director.patch',requestId=request,status='rejected'if reason else'applied',reason=reason,
                                  patchId=self.patch_id(),decision=deepcopy(value)))
        if owns_request:self.pending=None

    def fail(self,request_id,reason):
        if self.pending and self.pending['requestId']==request_id:self.pending=None
        self.receipts.append(dict(sample=self.sample,kind='director.failed',requestId=request_id,reason=reason))

    def process(self,n):
        if self.sample>=self.next_tick:self._control()
        if self.beat>=self.next_chord_beat:
            options=[0,3,5,4];self.harmony_degree=options[int(self.beat//8)%4];self.next_chord_beat+=8
            self.trace.append(dict(sample=self.sample,kind='harmony',degree=self.harmony_degree,chord=self.chord()))
        if self.note_remaining<=1e-10:self._note()
        rate=self.rate();until_note=max(1,math.ceil(self.note_remaining/rate*SR))
        n=min(n,self.next_tick-self.sample,until_note)
        if self.scheduled and self.scheduled[0][0]>self.sample:n=min(n,self.scheduled[0][0]-self.sample)
        events=[]
        while self.scheduled and self.scheduled[0][0]<=self.sample:events.append(heapq.heappop(self.scheduled)[2])
        hands=self.features.snapshot(self.sample/SR)['gates'].get('hands_together',False)and self.intervention not in('held_expression','events_disabled')
        mix,stems=self.synth.process(n,self.targets,self.patch,self.chord(),hands,events,self.sample)
        self.note_remaining-=n/SR*rate;self.beat+=n/SR*self.patch['tempo']/60;self.sample+=n
        return mix,stems
