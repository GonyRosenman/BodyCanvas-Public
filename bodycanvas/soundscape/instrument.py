"""Fresh original-motion features and one agent-owned continuous route map.

CORE8 remains the old measured geometry. Fast features never differentiate its
smoothed render ticks. Stillness pressure consumes the discrete detector's
readback; this module contains no second stillness classifier.
"""
from __future__ import annotations
from copy import deepcopy
import math
import statistics
from . import contract as C

POINT_IDS = ('11','12','13','14','15','16','23','24')
MOTION_FIELDS = ('id','originalFrame','capturedSample','receivedSample','epoch','points')
FAST_NAMES = ('speed','impulse','opening_velocity','stillness_pressure')
GAP = round(.30*C.SR)
SOURCE_SPECS = {n:dict(range=[-1.,1.] if n in ('pan','lean','face_pan') else [0.,1.],
    description='Existing availability-aware CORE8 geometry; not inferred emotion.') for n in C.NAMES}
SOURCE_SPECS.update(
    speed=dict(range=[0.,1.],description='Median of the three fastest raw joint speeds rejects a single-joint spike; v/(v+.75), at least four supported points and two fresh observations.'),
    impulse=dict(range=[0.,1.],description='Positive raw-speed acceleration a/(a+4); three fresh supported observations, one evidence identity.'),
    opening_velocity=dict(range=[-1.,1.],description='Signed common-arm raw extension velocity, tanh(v/4); positive opens, negative closes.'),
    stillness_pressure=dict(range=[0.,1.],description='Existing qualified-stillness support only: .25 entry then .9s growth; missing never charges.'))
TARGET_SPECS = {n:dict(range=list(bounds),description='Bounded continuing sound target.') for n,bounds in C.TARGETS.items()}
for n,bounds in {'motion.rippleHz':(.4,24.),'motion.rippleDepth':(0.,1.),'lead.pressure':(0.,1.),'material.morph':(0.,1.)}.items():
    TARGET_SPECS[n]=dict(range=list(bounds),description='Body instrument actuator; retained phase/state, no psychological meaning.')
for n,bounds in {
    'fx.delaySeconds':(.06,1.5),'fx.delayFeedback':(0.,.78),
    'fx.returnCutoffHz':(200.,12000.),'fx.reverbDamping':(.1,.85),
    'seq.rate':(.25,4.),'seq.density':(0.,1.),'seq.swing':(0.,.6),
    'seq.register':(-12.,12.),'seq.travel':(0.,1.),'seq.gate':(.08,1.4),
}.items():
    TARGET_SPECS[n]=dict(range=list(bounds),description='Continuous physical FX or pattern actuator; downstream owns effect/sequence state.')
for name,units,description in (
    ('fx.delaySeconds','seconds','Fractional stereo echo delay time. Persistent delay buffer glides to this time; changing it can bend the retained echo pitch.'),
    ('fx.delayFeedback','ratio','Fraction of the filtered delayed return written back into the continuing echo buffer. Higher values sustain more repeats; bounded below unity.'),
    ('fx.returnCutoffHz','Hz','Lowpass cutoff on the wet input and delay return/feedback. Higher values retain brighter return spectra; dry sound is not filtered by this target.'),
    ('fx.reverbDamping','ratio','Persistent room high-frequency damping. Higher damping reduces high-frequency reverberation; the running room tail is retained.'),
    ('seq.rate','quarter-beat clock multiplier','Multiplies the continuing musical clock in phrase, sequence and arpeggio modes. It changes note/gate timing without resetting cursor or pending ratchets.'),
    ('seq.density','fraction','Deterministic occupancy of new sequence/arpeggio steps; lower values produce more rests. Already admitted ratchets remain. Prepared but inactive in phrase mode.'),
    ('seq.swing','fraction','Offsets alternating sequence/arpeggio step durations while retaining their pair sum. The admitted second half remains unchanged by later control edits. Inactive in phrase mode.'),
    ('seq.register','semitones','Shifts sequence/arpeggio register, rounded then resolved through its scale/current chord pitch rules. Inactive in phrase mode.'),
    ('seq.travel','mutation credit per pattern cycle','Adds to pattern.mutation credit at sequence/arpeggio cycle boundaries. One earned credit moves one remembered non-anchor slot by one scale degree. Works with pattern.mutation=0; inactive in phrase mode.'),
    ('seq.gate','step-duration ratio','Sequence/arpeggio note gate duration relative to its step. Ratchets cap it at .9; singleton values >=1 permit legato/ties when the authored step agrees. Inactive in phrase mode.'),
):
    TARGET_SPECS[name].update(units=units,description=description)
CURVES = ('linear','smoothstep','square')
MODULATORS = {
    'lfo': dict(rateHz=(0.,40.),depth=(0.,1.),phase=(0.,1.)),
    'envelope': dict(attackSeconds=(0.,math.inf),releaseSeconds=(0.,math.inf)),
    'sampleHold': dict(periodSeconds=(0.,math.inf)),
}


def _int(x): return type(x) is int and x>=0

def validate_motion_frame(frame):
    C.closed(frame,MOTION_FIELDS,'MotionFrame')
    if not isinstance(frame['id'],str) or not frame['id'] or not all(_int(frame[k])for k in ('originalFrame','capturedSample','receivedSample','epoch')):
        raise ValueError('motion identity/clock')
    C.closed(frame['points'],POINT_IDS,'motion points')
    for point in frame['points'].values():
        if point is not None and (not isinstance(point,(tuple,list))or len(point)!=2 or not C.number(point[0],0,8)or not C.number(point[1],0,1)):
            raise ValueError('motion point must be original aspect-scaled x/y or null')
    return deepcopy(frame)


def _lifetime(value):
    if value is not None and (not C.number(value,0)or value==0):
        raise ValueError('binding lifetime must be positive beats or null for ongoing')
    return value


def validate_route(route):
    fields={'source','target','low','high','curve','slewSeconds'}
    if isinstance(route,dict)and'modulators'in route:fields.add('modulators')
    C.closed(route,fields,'body route')
    if not all(isinstance(route[key],str)for key in ('source','target','curve'))or route['source'] not in SOURCE_SPECS or route['target'] not in TARGET_SPECS or route['curve'] not in CURVES:
        raise ValueError('unregistered body source/target/curve')
    low,high=TARGET_SPECS[route['target']]['range']
    if not C.number(route['low'],low,high)or not C.number(route['high'],low,high)or not C.number(route['slewSeconds'],0):
        raise ValueError('body route bounds/slew')
    if 'modulators'in route:
        if not isinstance(route['modulators'],list):raise ValueError('route modulators must be a list')
        for stage in route['modulators']:
            if not isinstance(stage,dict)or stage.get('kind')not in MODULATORS:raise ValueError('unknown route modulator')
            bounds=MODULATORS[stage['kind']]
            C.closed(stage,{'kind',*bounds},'route modulator')
            if any(not C.number(stage[key],*limits)for key,limits in bounds.items()):raise ValueError('route modulator bounds')
            if stage['kind']=='sampleHold'and stage['periodSeconds']==0:raise ValueError('sample hold period must be positive')
    return deepcopy(route)


def validate_map(value):
    """Legacy full replacement; silence, one route, or any bounded subset is legal."""
    C.closed(value,('routes','lifetimeBeats'),'body map')
    _lifetime(value['lifetimeBeats'])
    if not isinstance(value['routes'],list):raise ValueError('body map routes must be a list')
    targets=set()
    for route in value['routes']:
        validate_route(route)
        if route['target']in targets:raise ValueError('duplicate body target owner')
        targets.add(route['target'])
    return deepcopy(value)


def route_schema():
    stages=[]
    for kind,bounds in MODULATORS.items():
        properties={'kind':dict(type='string',enum=[kind])}
        for key,(low,high)in bounds.items():
            properties[key]=dict(type='number',minimum=low)
            if math.isfinite(high):properties[key]['maximum']=high
            if kind=='sampleHold':properties[key]=dict(type='number',exclusiveMinimum=0)
        stages.append(dict(type='object',properties=properties,required=list(properties),additionalProperties=False))
    return dict(type='object',properties=dict(source=dict(type='string',enum=list(SOURCE_SPECS)),target=dict(type='string',enum=list(TARGET_SPECS)),
        low=dict(type='number',minimum=min(s['range'][0]for s in TARGET_SPECS.values()),maximum=max(s['range'][1]for s in TARGET_SPECS.values())),
        high=dict(type='number',minimum=min(s['range'][0]for s in TARGET_SPECS.values()),maximum=max(s['range'][1]for s in TARGET_SPECS.values())),
        curve=dict(type='string',enum=list(CURVES)),slewSeconds=dict(type='number',minimum=0),
        modulators=dict(type='array',items=dict(oneOf=stages))),
        required=['source','target','low','high','curve','slewSeconds'],additionalProperties=False)


def map_schema():
    return dict(type='object',properties=dict(routes=dict(type='array',items=route_schema(),maxItems=len(TARGET_SPECS)),
        lifetimeBeats=dict(anyOf=[dict(type='number',exclusiveMinimum=0),dict(type='null')])),
        required=['routes','lifetimeBeats'],additionalProperties=False,
        description='Full replacement for legacy jobs. Any bounded route subset, including empty, is valid. Unique physical targets; null lifetime is ongoing.')


def validate_edits(edits):
    if not isinstance(edits,list):raise ValueError('binding edits must be a list')
    for edit in edits:
        if not isinstance(edit,dict)or edit.get('op')not in ('add','replace','remove'):raise ValueError('binding edit operation')
        if not isinstance(edit.get('bindingId'),str)or not edit['bindingId']:raise ValueError('binding logical identity')
        if edit['op']=='remove':
            C.closed(edit,('op','bindingId','target'),'binding remove')
            if not isinstance(edit['target'],str)or edit['target']not in TARGET_SPECS:raise ValueError('unregistered binding target')
        else:
            C.closed(edit,('op','bindingId','route','lifetimeBeats'),'binding edit')
            validate_route(edit['route']);_lifetime(edit['lifetimeBeats'])
    return deepcopy(edits)


def validate_base(values):
    if not isinstance(values,dict):raise ValueError('target base values must be an object')
    for target,value in values.items():
        if target not in TARGET_SPECS or not C.number(value,*TARGET_SPECS[target]['range']):
            raise ValueError('target base bounds/identity')
    return deepcopy(values)


def edits_schema():
    identity=dict(type='string',minLength=1)
    edit=dict(type='object',properties=dict(op=dict(type='string',enum=['add','replace']),bindingId=identity,
        route=route_schema(),lifetimeBeats=dict(anyOf=[dict(type='number',exclusiveMinimum=0),dict(type='null')])),
        required=['op','bindingId','route','lifetimeBeats'],additionalProperties=False)
    remove=dict(type='object',properties=dict(op=dict(type='string',enum=['remove']),bindingId=identity,
        target=dict(type='string',enum=list(TARGET_SPECS))),required=['op','bindingId','target'],additionalProperties=False)
    return dict(type='array',items=dict(oneOf=[edit,remove]),description='Atomic sparse edits. [] preserves every route, owner, position and lifetime. Replace/remove require the active logical bindingId for that target.')


def menus():
    return dict(sources=deepcopy(SOURCE_SPECS),targets=deepcopy(TARGET_SPECS),curves=list(CURVES),
                modulators=dict(lfo='Available measured source scales a unipolar sample-clock sine; rateHz<=40, depth/phase in0..1.',
                    envelope='Ordered attack/release follower of the available measured source; zero seconds is immediate.',
                    sampleHold='Ordered sample-clock hold of the available measured source. Losing support disables all generators.'),
                editOperations=['add','replace','remove'],ownership='One logical bindingId per physical target; prepared unsupported sources remain unavailable. No mandatory musical routes.')


def _base(piece):
    t=piece.get('initialTexture',[.4,.5,.4,.3,.3,.4])
    return {'pad.brightness':.25+.45*t[1],'pad.detuneCents':4.+3.*t[4],
        'lead.cutoffHz':700.*4.**t[1],'arp.rateHz':.9+1.3*t[0],
        'fx.spaceSend':.10+.12*t[2],'fx.wobbleDepth':.04+.09*t[5],'stereo.pan':0.,
        'motion.rippleHz':.4,'motion.rippleDepth':0.,'lead.pressure':0.,'material.morph':1.,
        'fx.delaySeconds':max(.06,min(1.5,.75*60/piece.get('bpm',120.))),
        'fx.delayFeedback':.34,'fx.returnCutoffHz':9000.,'fx.reverbDamping':.48,
        'seq.rate':1.,'seq.density':1.,'seq.swing':0.,'seq.register':0.,'seq.travel':0.,'seq.gate':.7}


def default_map(piece):
    if piece.get('initialInstrument') is not None:
        return validate_map(deepcopy(piece['initialInstrument']))
    base=_base(piece)
    def route(source,target,low,high,slew=.025,curve='linear'):
        return dict(source=source,target=target,low=low,high=high,curve=curve,slewSeconds=slew)
    return validate_map(dict(lifetimeBeats=32.,routes=[
        route('speed','motion.rippleHz',.6,22.,.02),
        route('speed','motion.rippleDepth',0.,.95,.02,'smoothstep'),
        route('stillness_pressure','lead.pressure',0.,1.,.025),
        route('opening','pad.brightness',max(0.,base['pad.brightness']-.3),min(1.,base['pad.brightness']+.3),.035),
        route('energy','arp.rateHz',.5,9.,.035,'square'),
        route('pan','stereo.pan',-.65,.65,.025)]))


def _opening(points,ids):
    a,b,c=(points[str(i)]for i in ids)
    if a is None or b is None or c is None:return None
    u=(a[0]-b[0],a[1]-b[1]);v=(c[0]-b[0],c[1]-b[1]);norm=math.hypot(*u)*math.hypot(*v)
    if norm<1e-8:return None
    return math.acos(max(-1.,min(1.,(u[0]*v[0]+u[1]*v[1])/norm)))/math.pi


class MotionFeatures:
    def __init__(self):
        self._seen=set();self._previous=None;self._speed_previous=None;self._epoch=0
        self._targets={n:0. for n in FAST_NAMES};self._current=dict(self._targets)
        self._available={n:False for n in FAST_NAMES};self._provenance={n:dict(lastMeasuredSample=None,evidenceIds=[],support=0,reason='no_original_motion')for n in FAST_NAMES}
        self._last_tick=None;self._last_frame=None;self._core_latest=None;self.rejected=[]

    def ingest(self,frame):
        frame=validate_motion_frame(frame)
        key=frame['originalFrame']
        if key in self._seen:return False
        if self._last_frame is not None and frame['capturedSample']<=self._last_frame['capturedSample']:
            self.rejected.append(dict(id=frame['id'],reason='non_increasing_capture'));return False
        self._seen.add(key)
        if self._last_frame is not None and frame['epoch']!=self._epoch:
            self._previous=None;self._speed_previous=None
            for n in FAST_NAMES:self._available[n]=False;self._current[n]=0.;self._targets[n]=0.
        self._epoch=frame['epoch'];self._last_frame=frame
        previous=self._previous;self._previous=frame
        for n in ('speed','impulse','opening_velocity'):
            self._available[n]=False;self._provenance[n]=dict(lastMeasuredSample=None,evidenceIds=[frame['id']],support=0,reason='needs_consecutive_support')
        if previous is None:return True
        dt=(frame['capturedSample']-previous['capturedSample'])/C.SR
        if previous['epoch']!=frame['epoch']or dt>.30:
            self._speed_previous=None;return True
        speeds=[]
        for identity in POINT_IDS:
            a,b=previous['points'][identity],frame['points'][identity]
            if a is not None and b is not None:speeds.append(math.hypot(b[0]-a[0],b[1]-a[1])/dt)
        if len(speeds)>=4:
            robust=sorted(speeds)[-3:]
            speed=statistics.median(robust)
            self._targets['speed']=speed/(speed+.75)
            self._available['speed']=True
            evidence=[previous['id'],frame['id']]
            self._provenance['speed']=dict(lastMeasuredSample=frame['capturedSample'],evidenceIds=evidence,support=len(speeds),retainedPoints=len(robust),reason='measured')
            if self._speed_previous is not None:
                old,old_sample,old_ids=self._speed_previous
                acceleration=max(0.,(speed-old)/((frame['capturedSample']-old_sample)/C.SR))
                self._targets['impulse']=acceleration/(acceleration+4.)
                self._available['impulse']=True
                self._provenance['impulse']=dict(lastMeasuredSample=frame['capturedSample'],evidenceIds=list(dict.fromkeys(old_ids+evidence)),support=len(speeds),retainedPoints=len(robust),reason='measured')
            self._speed_previous=(speed,frame['capturedSample'],evidence)
        else:self._speed_previous=None
        velocities=[]
        for arm in ((11,13,15),(12,14,16)):
            a,b=_opening(previous['points'],arm),_opening(frame['points'],arm)
            if a is not None and b is not None:velocities.append((b-a)/dt)
        if velocities and len(speeds)>=4:
            self._targets['opening_velocity']=math.tanh((sum(velocities)/len(velocities))/4.)
            self._available['opening_velocity']=True
            self._provenance['opening_velocity']=dict(lastMeasuredSample=frame['capturedSample'],evidenceIds=[previous['id'],frame['id']],support=len(velocities),reason='measured_common_arms')
        return True

    def tick(self,sample,control,stillness_support=None):
        if not _int(sample)or(self._last_tick is not None and sample<self._last_tick):raise ValueError('feature clock')
        dt=C.TICK/C.SR if self._last_tick is None else(sample-self._last_tick)/C.SR
        for frame in control.get('fresh',[]):
            if max(frame['capturedSample'],frame['receivedSample'])>sample:raise ValueError('future core feature evidence')
            if self._core_latest is None or frame['capturedSample']>self._core_latest['capturedSample']:
                self._core_latest=frame
        stale=self._last_frame is None or sample-self._last_frame['capturedSample']>GAP
        eligible=self._last_frame is not None and max(self._last_frame['capturedSample'],self._last_frame['receivedSample'])<=sample
        for n in ('speed','impulse','opening_velocity'):
            good=self._available[n]and eligible and not stale and not control.get('stale',False)and control['epoch']==self._epoch
            target=self._targets[n]if good else 0.
            if dt:
                tau=.02 if abs(target)>abs(self._current[n])else .08
                self._current[n]+=-math.expm1(-dt/tau)*(target-self._current[n])
        if stillness_support is not None:
            support=stillness_support;good=bool(support['available']and support['epoch']==control['epoch']and not control.get('stale',False))
            pressure=0.
            if good and support['qualified']:
                elapsed=max(0,support['lastMeasuredSample']-support['qualifiedMeasuredSample'])/C.SR
                pressure=.25+.75*(-math.expm1(-elapsed/.9))
            self._current['stillness_pressure']=pressure
            self._available['stillness_pressure']=good
            self._provenance['stillness_pressure']=dict(lastMeasuredSample=support['lastMeasuredSample']if good else None,
                evidenceIds=list(support.get('evidenceIds',[])),support=support.get('support',0),reason='qualified_stillness'if pressure else('measured_not_qualified'if good else'unsupported'))
        self._last_tick=sample
        values={};available={};provenance={}
        for i,n in enumerate(C.NAMES):
            available[n]=bool(control['available'][i]and not control.get('stale',False))
            values[n]=control['renderValues'][i]if available[n]else None
            measured=self._core_latest['measuredSample'][n] if self._core_latest is not None else None
            provenance[n]=dict(lastMeasuredSample=measured,evidenceIds=[self._core_latest['id']] if measured is not None else [],
                ageSamples=None if measured is None else sample-measured,
                support=self._core_latest['support']['movingPose'] if self._core_latest is not None and n in ('energy','opening') else None,
                reason='core_render_control'if available[n]else'unsupported')
        for n in FAST_NAMES:
            good=self._available[n]and(n=='stillness_pressure'or(eligible and not stale))and not control.get('stale',False)
            available[n]=bool(good);values[n]=self._current[n]if good else None
            provenance[n]=deepcopy(self._provenance[n]);measured=provenance[n]['lastMeasuredSample']
            provenance[n]['ageSamples']=None if measured is None else sample-measured
        return dict(values=values,available=available,provenance=provenance)


class InstrumentRouter:
    def __init__(self,piece):
        self.piece=deepcopy(piece);self.base=_base(piece);self.active_map=default_map(piece)
        self.current=dict(self.base);self._sample=None;self._origin=dict(self.current);self._dt=0.;self._expires=None
        self._serial=0;self.map_id='authored-default';self.owner='authored-default';self.epoch=None;self._legacy=False
        self._bindings={r['target']:self._binding(r['target'],'authored-default:'+r['target'],'authored-default',0,None,False)
                        for r in self.active_map['routes']}
        self._full_map_expiry=None
        self._mod_state={};self._mod_origin={};self._mod_started={};self._mod_missing=set();self._mod_missing_origin=set()

    @staticmethod
    def _binding(target,identity,owner,sample,expires,restore):
        return dict(target=target,bindingId=identity,owner=owner,startedSample=sample,
                    expiresSample=expires,restoreDefault=restore)

    def _check_state(self,state):
        if not _int(state['sample'])or(self._sample is not None and state['sample']<self._sample):raise ValueError('binding edit clock')
        if not C.number(state['bpm'],0)or not state['bpm']:raise ValueError('binding tempo')

    def _expiry(self,lifetime,state):
        return None if lifetime is None else state['sample']+C.sample_for_time(lifetime*60/state['bpm'])

    def _refresh_expiry(self):
        expires=[b['expiresSample']for b in self._bindings.values()if b['expiresSample']is not None]
        self._expires=min(expires)if expires else None

    def set_map(self,value,state):
        value=validate_map(value);self._check_state(state);self._serial+=1
        before=deepcopy(self.active_map);self.active_map=value
        self.map_id=state.get('mapId',f'body-map:{self._serial}');self.owner=state.get('requestId','agent')
        self._expires=self._expiry(value['lifetimeBeats'],state);self._full_map_expiry=self._expires
        self._bindings={r['target']:self._binding(r['target'],self.map_id+':'+r['target'],self.owner,
                        state['sample'],self._expires,True)for r in value['routes']}
        self._mod_state={};self._mod_origin={};self._mod_started={r['target']:state['sample']for r in value['routes']}
        self._mod_missing=set();self._mod_missing_origin=set()
        self._legacy=False
        return C.receipt(self.map_id,'body.map','applied',state['sample'],parent=state.get('requestId'),applied=state['sample'],before=before,after=deepcopy(value))

    def cancel_context(self,state):
        self.active_map=default_map(self.piece);self._expires=None;self.map_id='authored-default';self.owner='authored-default';self._legacy=False
        self._full_map_expiry=None
        self._mod_state={};self._mod_origin={};self._mod_started={};self._mod_missing=set();self._mod_missing_origin=set()
        self._bindings={r['target']:self._binding(r['target'],'authored-default:'+r['target'],'authored-default',state['sample'],None,False)
                        for r in self.active_map['routes']}

    def apply_edits(self,edits,state):
        """Atomically change named routes, preserving unrelated owners and position.

        The logical bindingId is a compare-and-swap guard, not a model request
        identity: a later request can deliberately edit an earlier binding.
        [] does not renew a lease or reset any route or modulation clock.
        """
        edits=validate_edits(edits);self._check_state(state)
        if not edits:
            return C.receipt(state.get('requestId','agent')+':bindings','body.bindings','applied',state['sample'],reason='no_changes',applied=state['sample'])
        routes=deepcopy(self.active_map['routes']);bindings=deepcopy(self._bindings)
        mod_state=deepcopy(self._mod_state);mod_origin=deepcopy(self._mod_origin)
        mod_started=dict(self._mod_started);mod_missing=set(self._mod_missing);mod_missing_origin=set(self._mod_missing_origin)
        before=dict(routes=deepcopy(routes),bindings=deepcopy(list(bindings.values())))
        for edit in edits:
            target=edit['target']if edit['op']=='remove'else edit['route']['target']
            index=next((i for i,r in enumerate(routes)if r['target']==target),None)
            if edit['op']=='add':
                if index is not None:raise ValueError('physical target already has a binding owner')
            elif index is None or bindings[target]['bindingId']!=edit['bindingId']:
                raise ValueError('binding ownership mismatch')
            if edit['op']=='remove':
                routes.pop(index);bindings.pop(target)
                mod_state.pop(target,None);mod_origin.pop(target,None)
                mod_started.pop(target,None);mod_missing.discard(target);mod_missing_origin.discard(target)
            else:
                old_route=None if index is None else routes[index]
                started=state['sample']if index is None else bindings[target]['startedSample']
                if old_route is None or(old_route['source'],old_route.get('modulators',[]))!=(edit['route']['source'],edit['route'].get('modulators',[])):
                    mod_state.pop(target,None);mod_origin.pop(target,None)
                    mod_started[target]=state['sample'];mod_missing.discard(target);mod_missing_origin.discard(target)
                if index is None:routes.append(deepcopy(edit['route']))
                else:routes[index]=deepcopy(edit['route'])
                bindings[target]=self._binding(target,edit['bindingId'],state.get('requestId','agent'),
                    started,self._expiry(edit['lifetimeBeats'],state),False)
        self._serial+=1;self.active_map['routes']=routes;self._bindings=bindings
        self._mod_state=mod_state;self._mod_origin=mod_origin
        self._mod_started=mod_started;self._mod_missing=mod_missing;self._mod_missing_origin=mod_missing_origin
        self._full_map_expiry=None;self._refresh_expiry()
        self.map_id=state.get('mapId',f'body-edits:{self._serial}');self.owner=state.get('requestId','agent');self._legacy=False
        return C.receipt(self.map_id,'body.bindings','applied',state['sample'],parent=state.get('requestId'),applied=state['sample'],
                         before=before,after=dict(routes=deepcopy(routes),bindings=deepcopy(list(bindings.values()))))

    def set_base(self,values,state):
        """Set unbound physical targets; the continuing output pole retains position."""
        values=validate_base(values);self._check_state(state)
        if any(target in self._bindings for target in values):raise ValueError('target base is owned by an active binding; remove it explicitly first')
        before={target:self.base[target]for target in values}
        self.base.update(values)
        return C.receipt(state.get('requestId','agent')+':targets','body.targets','applied',state['sample'],
                         applied=state['sample'],before=before,after=deepcopy(values))

    def _expire_bindings(self,state):
        sample=state['sample']
        if self._full_map_expiry is not None and sample>=self._full_map_expiry:
            self.cancel_context(state);return
        defaults={r['target']:r for r in default_map(self.piece)['routes']}
        for target,binding in list(self._bindings.items()):
            expires=binding['expiresSample']
            if expires is None or sample<expires:continue
            self._mod_state.pop(target,None);self._mod_origin.pop(target,None)
            self._mod_started.pop(target,None);self._mod_missing.discard(target);self._mod_missing_origin.discard(target)
            index=next(i for i,r in enumerate(self.active_map['routes'])if r['target']==target)
            if binding['restoreDefault']and target in defaults:
                self.active_map['routes'][index]=defaults[target]
                self._bindings[target]=self._binding(target,'authored-default:'+target,'authored-default',sample,None,False)
            else:
                self.active_map['routes'].pop(index);self._bindings.pop(target)
        self._refresh_expiry()

    def _modulate(self,route,x,sample):
        """Transforms of supported source values, never new body observations.

        Every same-sample call starts from the preceding tick's state. LFO and
        hold positions use absolute source samples, not call counts or wall time.
        """
        target=route['target'];states=[]
        origin=self._mod_origin.get(target,[])
        start=self._mod_started.get(target,self._bindings[target]['startedSample'])
        elapsed=max(0,sample-start)/C.SR
        for i,stage in enumerate(route.get('modulators',[])):
            old=origin[i]if i<len(origin)else {}
            kind=stage['kind']
            if kind=='lfo':
                carrier=.5+.5*math.sin(2*math.pi*(stage['phase']+elapsed*stage['rateHz']))
                x*=1-stage['depth']+stage['depth']*carrier
                states.append({})
            elif kind=='sampleHold':
                period=max(1,C.sample_for_time(stage['periodSeconds']))
                bucket=max(0,sample-start)//period
                held=x if old.get('bucket')!=bucket else old['value']
                x=held;states.append(dict(bucket=bucket,value=held))
            else:
                if target in self._mod_missing_origin:old={}
                previous=old.get('value',0.)
                tau=stage['attackSeconds']if x>previous else stage['releaseSeconds']
                stage_start=sample if target in self._mod_missing_origin else start
                stage_dt=max(0,sample-old.get('sample',stage_start))/C.SR
                x=x if tau==0 else previous+(-math.expm1(-stage_dt/tau))*(x-previous)
                states.append(dict(value=x,sample=sample))
        self._mod_state[target]=states
        self._mod_missing.discard(target)
        return max(0.,min(1.,x))

    def set_legacy_binding(self,payload,state):
        value=deepcopy(self.active_map);target=payload['target'];lo,hi=TARGET_SPECS[target]['range'];weight=payload['weight']
        existing=next((r for r in value['routes']if r['target']==target),None)
        neutral=C.NEUTRAL[C.NAMES.index(payload['source'])]
        if SOURCE_SPECS[payload['source']]['range'][0]<0:neutral=(neutral+1)/2
        if target in ('lead.cutoffHz','arp.rateHz'):
            low=self.base[target]*math.exp(-neutral*weight*math.log(hi/lo));high=self.base[target]*math.exp((1-neutral)*weight*math.log(hi/lo))
        else:
            low=(existing['low']if existing else self.base[target])-neutral*weight*(hi-lo)
            high=(existing['high']if existing else self.base[target])+(1-neutral)*weight*(hi-lo)
        route=dict(source=payload['source'],target=target,low=max(lo,min(hi,low)),high=max(lo,min(hi,high)),curve='linear',slewSeconds=.025)
        if existing:value['routes'].remove(existing)
        value['routes'].append(route);value['lifetimeBeats']=payload['lifetimeBeats']
        receipt=self.set_map(value,state);self._legacy=True;return receipt

    def tick(self,features,control,state):
        sample=state['sample']
        if not _int(sample)or(self._sample is not None and sample<self._sample):raise ValueError('router clock')
        if self._sample!=sample:
            self._origin=dict(self.current);self._mod_origin=deepcopy(self._mod_state)
            self._mod_missing_origin=set(self._mod_missing)
            self._dt=0. if self._sample is None else(sample-self._sample)/C.SR;self._sample=sample
        if self.epoch is not None and state['epoch']!=self.epoch:self.cancel_context(state)
        self.epoch=state['epoch']
        self._expire_bindings(state)
        desired=dict(self.base);routes=[];slews={}
        for route in self.active_map['routes']:
            source,target=route['source'],route['target'];good=bool(features and features['available'].get(source,False)and not control.get('stale',False))
            value=features['values'].get(source)if good else None
            good=bool(good and C.number(value,*SOURCE_SPECS[source]['range']))
            if not good:value=None
            modulated=None
            if good:
                lo,hi=SOURCE_SPECS[source]['range'];x=max(0.,min(1.,(value-lo)/(hi-lo)))
                if route['curve']=='square':x*=x
                elif route['curve']=='smoothstep':x=x*x*(3-2*x)
                x=self._modulate(route,x,sample);modulated=x
                desired[target]=route['low']+(route['high']-route['low'])*x
            else:
                self._mod_state.pop(target,None);self._mod_missing.add(target)
            slews[target]=route['slewSeconds']
            routes.append(dict(**route,available=good,sourceValue=value,modulatedValue=modulated,desired=desired[target]))
        for target,value in desired.items():
            tau=slews.get(target,.025)
            current=value if tau==0 else self._origin[target]+(-math.expm1(-self._dt/tau))*(value-self._origin[target])
            self.current[target]=value if abs(value-current)<1e-8 else current
        return dict(targets=dict(self.current),readback=dict(mapId=self.map_id,owner=self.owner,map=deepcopy(self.active_map),
            bindings=deepcopy(list(self._bindings.values())),base=dict(self.base),
            expiresSample=self._expires,routes=routes,legacyTranslated=self._legacy,epoch=self.epoch,sample=sample))
