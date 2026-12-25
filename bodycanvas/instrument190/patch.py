"""An executable, bounded modular patch; menus and executor share registries."""
from copy import deepcopy
from math import isfinite

SCALES={'major':[0,2,4,5,7,9,11],'dorian':[0,2,3,5,7,9,10],'minor':[0,2,3,5,7,8,10],
        'lydian':[0,2,4,6,7,9,11],'phrygian':[0,1,3,5,7,8,10]}
from .motion import SOURCE_RANGES, SOURCE_MEANINGS

SOURCES=dict(SOURCE_RANGES)
TARGETS={'cutoff':(300.,9000.,2200.),'rate':(.6,16.,3.),'register':(-12.,12.,0.),
         'fm':(0.,5.,.45),'detune':(0.,18.,4.),'feedback':(.05,.68,.25),
         'resonance':(.05,.8,.22),'pan':(-.8,.8,0.),'pulse_rate':(.5,24.,2.),'pulse_depth':(0.,.8,.05)}
EVENTS={'hands_together':['gather','bell','bloom'],'head_turn':['ratchet','pluck','echo'],
        'hand_motion':['pluck','echo','spark']}
DEFAULT=dict(tonic=50,scale='dorian',tempo=84.,division=.5,density=.8,swing=.12,
    motif=[0,2,4,6,4,1,3,5],space=.24,warmth=.65,
    routes=[dict(source='left_height',target='cutoff',low=650.,high=7500.,curve='square'),
            dict(source='right_height',target='register',low=-7.,high=12.,curve='linear'),
            dict(source='hand_speed',target='rate',low=1.2,high=13.,curve='sqrt'),
            dict(source='hand_nearness',target='resonance',low=.12,high=.72,curve='linear'),
            dict(source='head_motion',target='fm',low=.15,high=3.6,curve='sqrt'),
            dict(source='head_roll',target='pan',low=-.75,high=.75,curve='linear'),
            dict(source='head_speed',target='pulse_rate',low=1.,high=20.,curve='linear'),
            dict(source='head_motion',target='pulse_depth',low=.0,high=.65,curve='linear'),
            dict(source='stillness',target='feedback',low=.20,high=.58,curve='linear')],
    eventVoices={k:dict(effect=v[0],strength=.8)for k,v in EVENTS.items()})


def obj(p):return dict(type='object',properties=p,required=list(p),additionalProperties=False)
def num(a,b):return dict(type='number',minimum=a,maximum=b)
def choice(values):return dict(type='string',enum=list(values))


def patch_schema():
    route=obj(dict(source=choice(SOURCES),target=choice(TARGETS),low=num(-12,9000),high=num(-12,9000),curve=choice(['linear','square','sqrt'])))
    return obj(dict(tonic=dict(type='integer',minimum=42,maximum=66),scale=choice(SCALES),tempo=num(52,132),
        division=num(.25,2),density=num(.25,1),swing=num(0,.4),
        motif=dict(type='array',items=dict(type='integer',minimum=-7,maximum=14),minItems=4,maxItems=16),
        space=num(.08,.45),warmth=num(.2,.9),routes=dict(type='array',items=route,minItems=4,maxItems=10),
        eventVoices=obj({k:obj(dict(effect=choice(v),strength=num(.3,1)))for k,v in EVENTS.items()})))


def schema(snapshot):
    full=patch_schema();props=full['properties']
    route=props['routes']['items']
    event=dict(anyOf=[obj(dict(gesture=choice([g]),effect=choice(effects),strength=num(.3,1)))for g,effects in EVENTS.items()])
    patch=dict(anyOf=[full,obj({}),*[obj({k:v})for k,v in props.items()],obj(dict(route=route)),obj(dict(eventVoice=event))])
    return obj(dict(schema=choice(['bodycanvas.instrument-decision/1']),sessionId=dict(type='string'),requestId=dict(type='string'),
        cutoffSample=dict(type='integer',minimum=0),sceneRevision=dict(type='string'),patch=patch,
        rationale=dict(type='string',maxLength=600),nextMemory=dict(type='string',maxLength=600)))


def compile_patch(update,current):
    p=deepcopy(current)
    if 'route'in update:
        r=deepcopy(update['route']);p['routes']=[old for old in p['routes']if old['target']!=r['target']]+[r]
    elif 'eventVoice'in update:
        e=update['eventVoice'];p['eventVoices'][e['gesture']]={k:e[k]for k in('effect','strength')}
    else:p.update(deepcopy(update))
    from ..soundscape.delta import check
    check(p,patch_schema())
    return p


def validate(value,snapshot):
    from ..soundscape.delta import check
    check(value,schema(snapshot))
    for key in('sessionId','requestId','cutoffSample','sceneRevision'):
        if value[key]!=snapshot[key]:raise ValueError(key+'_mismatch')
    p=compile_patch(value['patch'],snapshot['music']['patch']);targets=set()
    for r in p['routes']:
        lo,hi,_=TARGETS[r['target']]
        if r['target']in targets or not(lo<=r['low']<=hi and lo<=r['high']<=hi):raise ValueError('route_target_range_or_owner')
        targets.add(r['target'])
    return deepcopy(value)


def resolve(patch,values):
    out={k:v[2]for k,v in TARGETS.items()}
    for r in patch['routes']:
        if r['source']not in values:continue
        a,b=SOURCES[r['source']];u=max(0.,min(1.,(values[r['source']]-a)/(b-a)))
        if r['curve']=='square':u=u*u
        elif r['curve']=='sqrt':u=u**.5
        out[r['target']]=r['low']+(r['high']-r['low'])*u
    return out


def note(degree,patch,octave=0):
    scale=SCALES[patch['scale']];n,idx=divmod(round(degree),len(scale))
    return patch['tonic']+12*n+scale[idx]+12*octave
