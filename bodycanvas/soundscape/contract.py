"""Shared, model-independent soundscape wire types and bounded musical vocabulary."""
from __future__ import annotations
import hashlib
import json
import math
from copy import deepcopy
from pathlib import Path

SR = 48000
BLOCK = 1024
TICK = 480
GRAPH_REVISION = 'soundscape-graph/2'
NAMES = ('energy','opening','height','spread','pan','lean','mouth','face_pan')
NEUTRAL = (.25,.5,.5,.5,0.,0.,0.,0.)
TEXTURE_AXES = ('activation','brightness','space','grain','tension','motion')
MOTIF_OPS = ('continue','rotate','sequence','answer','invert_tail','stretch','return')
VOICING_INTENTS = ('keep','open','close','rise','fall','orbit')
BEAT_MODES = ('off','ghost','pulse','broken')
OVERLAYS = ('echo_throw','shimmer','swirl')
STEMS = ('harmony','focus','bass','material','drums','space','overlay')
PALETTES = ('warm','glass','reed','metal','choir','plucked','bowed','electric')
DETECTORS = {
    'movement_build': dict(field='energy',direction='high',on=.35,off=.22,dwell=.35,cooldown=2.),
    'movement_peak': dict(field='energy',direction='high',on=.65,off=.45,dwell=.12,cooldown=1.),
    'opening_held': dict(field='opening',direction='high',on=.72,off=.60,dwell=.20,cooldown=1.5),
    'measured_stillness': dict(field='energy',direction='low',on=.08,off=.14,dwell=1.25,cooldown=2.),
}
TARGETS = {
    'pad.brightness': (0.,1.), 'pad.detuneCents': (2.,12.),
    'lead.cutoffHz': (250.,6000.), 'arp.rateHz': (.4,10.),
    'fx.spaceSend': (0.,.35), 'fx.wobbleDepth': (0.,.4),
    'stereo.pan': (-.75,.75),
    'motion.rippleHz': (.4,24.), 'motion.rippleDepth': (0.,1.),
    'lead.pressure': (0.,1.), 'material.morph': (0.,1.),
    'fx.delaySeconds': (.06,1.5), 'fx.delayFeedback': (0.,.78),
    'fx.returnCutoffHz': (200.,12000.), 'fx.reverbDamping': (.1,.85),
    'seq.rate': (.25,4.), 'seq.density': (0.,1.), 'seq.swing': (0.,.6),
    'seq.register': (-12.,12.), 'seq.travel': (0.,1.), 'seq.gate': (.08,1.4),
}
ACTION_FIELDS = {
    'harmony.edge': {'edgeId','durationBeats'}, 'motif.op': {'op'},
    'texture.to': {'sixCoordinates','durationBeats'}, 'beat.set': {'mode','holdBeats'},
    'promise.arm': {'condition','ttlSeconds','then'},
    'binding.set': {'source','target','weight','lifetimeBeats'},
    'overlay.fire': {'effect','episodeId'},
}

def sha256(value):
    if isinstance(value,Path): value=value.read_bytes()
    if not isinstance(value,bytes): value=json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    return hashlib.sha256(value).hexdigest()

def finite(value):
    if isinstance(value,dict): return all(finite(v) for v in value.values())
    if isinstance(value,(tuple,list)): return all(finite(v) for v in value)
    return not isinstance(value,float) or math.isfinite(value)

def number(value,lo=-math.inf,hi=math.inf):
    return type(value) in (int,float) and math.isfinite(value) and lo<=value<=hi

def closed(value,fields,label='object'):
    if not isinstance(value,dict) or set(value)!=set(fields):
        raise ValueError(f'{label}: wrong fields: expected {sorted(fields)}')
    if not finite(value): raise ValueError(f'{label}: nonfinite value')
    return value

def sample_for_time(seconds):
    if not number(seconds,0): raise ValueError('negative/nonfinite source time')
    return math.ceil(seconds*SR-1e-7)

def tick_at_or_after(sample): return ((int(sample)+TICK-1)//TICK)*TICK

def beat_at(sample,bpm): return sample*bpm/(60*SR)

def sample_at_beat(beat,bpm): return math.ceil(beat*60*SR/bpm-1e-7)

def quantize_sample(sample,bpm,beats_per_bar,kind):
    if kind=='now':return int(sample)
    grid={'subdivision':.25,'beat':1.,'bar':float(beats_per_bar)}[kind]
    step=math.ceil(beat_at(sample,bpm)/grid-1e-10)
    result=sample_at_beat(step*grid,bpm)
    if result<sample: result=sample_at_beat((step+1)*grid,bpm)
    return result

def action(identity,owner,kind,payload,sample,context=0,harmony=None,quantize='now'):
    closed(payload,ACTION_FIELDS[kind],kind)
    return dict(id=identity,owner=owner,kind=kind,payload=payload,earliestSample=int(sample),
                quantize=quantize,contextRevision=int(context),expectedHarmonyRevision=harmony)

def receipt(identity,kind,status,sample,reason='',*,parent=None,applied=None,evidence=(),before=None,after=None):
    return dict(id=identity,parentId=parent,kind=kind,status=status,observedSample=int(sample),
                appliedSample=applied,sourceEvidence=list(evidence),reason=reason,
                before=before or {},after=after or {})

def decision_schema(snapshot=None):
    if snapshot and snapshot.get('schema')=='bodycanvas.livecoding-snapshot/1':
        from ..livecoding.contract import schema
        return schema(snapshot)
    if snapshot and snapshot.get('schema')=='bodycanvas.instrument-snapshot/1':
        from ..instrument190.patch import schema
        return schema(snapshot)
    if snapshot and snapshot.get('schema')=='bodycanvas.soundscape-snapshot/3':
        from .delta import decision_schema as sparse_schema
        return sparse_schema(snapshot)
    from .phrase import phrase_schema
    from .instrument import map_schema
    string=lambda maximum=100:dict(type='string',maxLength=maximum)
    enum=lambda values:dict(type='string',enum=list(values))
    num=lambda lo,hi:dict(type='number',minimum=lo,maximum=hi)
    integer=dict(type='integer',minimum=0)
    props={'schema':enum(['bodycanvas.soundscape-decision/2']),
           'sessionId':string(),'requestId':string(),'cutoffSample':integer,
           'contextRevision':integer,'epoch':integer,'harmonyRevision':integer,
           'graphRevision':enum([GRAPH_REVISION]),
           'edgeId':enum(['hold']+[e['id'] for e in snapshot['allowedEdges']]) if snapshot else string(),
           'voicingIntent':enum(VOICING_INTENTS),'motifOp':enum(MOTIF_OPS),
           'textureTarget':dict(type='array',items=num(0,1),minItems=6,maxItems=6),
           'transitionBeats':num(1,16),'beatIntent':enum(['keep','arm','on','off']),
           'beatCondition':enum(['none',*DETECTORS]),'beatMode':enum(['none','ghost','pulse','broken']),
           'beatHoldBeats':num(2,16),'overlay':enum(['none',*OVERLAYS]),
           'phrase':phrase_schema(),'bodyMap':map_schema(),
           'orchestration':dict(type='object',properties={
               'paletteWeights':dict(type='array',items=num(0,1),minItems=len(PALETTES),maxItems=len(PALETTES)),
               'roleGains':dict(type='array',items=num(.15,1.8),minItems=len(STEMS),maxItems=len(STEMS))},
               required=['paletteWeights','roleGains'],additionalProperties=False),
           'rationale':string(600),'nextMemory':string(600),'bodyMemory':string(500)}
    props['beatIntent']['description']='keep=preserve current arrangement, off=explicit veto, on=immediate quantized entry, arm=commission a future fresh body condition.'
    props['beatMode']['description']="Exactly 'none' for beatIntent keep OR off. Select ghost/pulse/broken ONLY for on OR arm. Never restate the current pattern when keeping it."
    props['beatCondition']['description']="Exactly 'none' unless beatIntent is arm. Arm requires one registered condition."
    props['phrase']['description']='Choose expressive phrase material and a development role; the actor realizes notes, rests, ties, articulation and remembered departures at phrase boundaries.'
    props['bodyMap']['description']='A complete prepared body instrument, applied next control tick. Preserve direct fast-motion ripple and supported-stillness pressure; choose meaningful routes, curves, physical excursions and lifetimes.'
    props['orchestration']['description']='Destination weights in the supplied palette/role order. Travel between material environments and foreground roles; these are causal gain/weight goals, not future-track normalization.'
    return dict(type='object',properties=props,required=list(props),additionalProperties=False)

def _validate_rule(value,rules,path):
    if 'anyOf' in rules or 'oneOf' in rules:
        for option in rules.get('anyOf',rules.get('oneOf')):
            try:_validate_rule(value,option,path);return
            except ValueError:pass
        raise ValueError('invalid alternative '+path)
    kind=rules['type']
    if kind=='object':
        if not isinstance(value,dict) or set(value)-set(rules['properties']) or not set(rules.get('required',rules['properties']))<=set(value):raise ValueError('invalid fields '+path)
        if not finite(value):raise ValueError('nonfinite '+path)
        for key,val in value.items():_validate_rule(val,rules['properties'][key],path+'.'+key)
    elif kind=='array':
        if not isinstance(value,list)or not rules.get('minItems',0)<=len(value)<=rules.get('maxItems',10000):raise ValueError('invalid array '+path)
        for i,item in enumerate(value):_validate_rule(item,rules['items'],path+'.'+str(i))
    elif kind=='integer':
        if type(value)is not int or not number(value,rules.get('minimum',-math.inf),rules.get('maximum',math.inf)):raise ValueError('invalid integer '+path)
    elif kind=='number':
        if not number(value,rules.get('minimum',-math.inf),rules.get('maximum',math.inf)):raise ValueError('invalid number '+path)
    elif kind=='string':
        if not isinstance(value,str)or len(value)>rules.get('maxLength',10000):raise ValueError('invalid string '+path)
    elif kind=='boolean':
        if type(value)is not bool:raise ValueError('invalid boolean '+path)
    elif kind=='null':
        if value is not None:raise ValueError('invalid null '+path)
    else:raise ValueError('unsupported schema type '+path)
    if 'enum'in rules and value not in rules['enum']:raise ValueError('invalid choice '+path)

def validate_decision(value,snapshot):
    if snapshot.get('schema')=='bodycanvas.livecoding-snapshot/1':
        from ..livecoding.contract import validate
        return validate(value,snapshot)
    if snapshot.get('schema')=='bodycanvas.instrument-snapshot/1':
        from ..instrument190.patch import validate
        return validate(value,snapshot)
    if snapshot.get('schema')=='bodycanvas.soundscape-snapshot/3':
        from .delta import validate_decision as validate_sparse
        validate_sparse(value,snapshot)
        # Transport remains the strict wire representation. The native
        # admission gate validates it again and normalizes optional nulls once
        # for execution; sending that normalized form would fail its wire gate.
        return deepcopy(value)
    from .phrase import validate_phrase
    from .instrument import validate_map
    schema=decision_schema(snapshot)
    _validate_rule(value,schema,'decision')
    for key in ('sessionId','requestId','cutoffSample','contextRevision','epoch','harmonyRevision','graphRevision'):
        if value[key]!=snapshot[key]:raise ValueError(key+'_mismatch')
    intent=value['beatIntent']
    if intent=='arm':
        if value['beatCondition']=='none' or value['beatMode']=='none':raise ValueError('arm_requires_condition_and_mode')
    elif value['beatCondition']!='none':raise ValueError('unexpected_beat_condition')
    if intent=='on' and value['beatMode']=='none':raise ValueError('on_requires_mode')
    if intent in ('keep','off') and value['beatMode']!='none':raise ValueError('unexpected_beat_mode')
    validate_phrase(value['phrase']);validate_map(value['bodyMap'])
    if sum(value['orchestration']['paletteWeights'])<=0:raise ValueError('empty palette destination')
    return value

TRANSPORT_RECEIPT_FIELDS = ('requestId', 'elapsedSeconds', 'exitCode', 'usage',
                          'requestSha256', 'responseSha256')

def transport_receipt(result):
    """Select the closed wire receipt from a richer archived model result."""
    return {key: result[key] for key in TRANSPORT_RECEIPT_FIELDS}

def validate_envelope(message,session,last_seq):
    closed(message,('schema','type','sessionId','seq','payload'),'bridge')
    if message['schema']!='bodycanvas.music-bridge/1' or message['sessionId']!=session:raise ValueError('bridge_session')
    if type(message['seq'])is not int or message['seq']<=last_seq:raise ValueError('bridge_sequence')
    fields={
      'hello':('role','identity','supervisorIdentity','codeManifestSha256','sourceManifestSha256'),
      'ready':('workerIdentity','supervisorIdentity','verified'),
      'grant':('jobId','codeManifestSha256','sourceManifestSha256'),
      'heartbeat':('monotonicSeconds',),'snapshot':('snapshot',),
      'proposal':('decision','transportReceipt'),'cancel_request':('requestId','reason'),
      'applied':('receipts',),'progress':('caseId','sample','framesTotal'),
      'stop':('reason',),'failure':('code','message','caseId','requestId','fatal'),
      'finished':('caseId','resultPath','sample'),
      'native_exit':('workerIdentity','signaled','exitCode','launcherExitCode','reason'),
    }
    if message['type']not in fields:raise ValueError('bridge_type')
    closed(message['payload'],fields[message['type']],'bridge_payload')
    return message

def envelope(kind,payload,session,seq):
    value=dict(schema='bodycanvas.music-bridge/1',type=kind,sessionId=session,seq=seq,payload=payload)
    validate_envelope(value,session,seq-1)
    return value
