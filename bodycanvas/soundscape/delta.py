"""Sparse musical edits: unchanged components keep their running state."""
from copy import deepcopy
import math
from . import contract as C


IDENTITY = ('sessionId', 'requestId', 'cutoffSample', 'contextRevision', 'epoch',
            'harmonyRevision', 'graphRevision', 'encounterRevision')


def obj(properties):
    return dict(type='object', properties=properties, required=list(properties), additionalProperties=False)


def enum(values):
    return dict(type='string', enum=list(values))


def _strict(schema):
    """Express optional executor fields as nullable for strict structured output."""
    schema = deepcopy(schema)
    if 'oneOf' in schema:
        schema['anyOf'] = schema.pop('oneOf')
    if 'anyOf' in schema:
        schema['anyOf'] = [_strict(s) for s in schema['anyOf']]
    if isinstance(schema.get('type'), list):
        types = schema.pop('type')
        return dict(anyOf=[_strict({**schema, 'type': t}) for t in types])
    if schema.get('type') == 'object':
        required = set(schema.get('required', []))
        for key, value in schema.get('properties', {}).items():
            value = _strict(value)
            schema['properties'][key] = value if key in required else dict(anyOf=[value, dict(type='null')])
        schema['required'] = list(schema.get('properties', {}))
        schema['additionalProperties'] = False
    if schema.get('type') == 'array':
        schema['items'] = _strict(schema['items'])
    return schema


def _clean(value):
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if v is not None or k == 'lifetimeBeats'}
    return value


def decision_schema(snapshot):
    from .phrase import phrase_schema
    from .instrument import edits_schema, TARGET_SPECS
    from .sequencer import pattern_schema
    number = lambda lo, hi: dict(type='number', minimum=lo, maximum=hi)
    text = lambda n: dict(type='string', maxLength=n)
    pattern = pattern_schema()['properties']
    # A sequence edit can change one pattern field or just its mode. Multiple
    # ordered edits remain possible without resending the other pattern fields.
    pattern_patch = dict(anyOf=[obj({})] + [obj({k: v}) for k, v in pattern.items()])
    beat = obj(dict(kind=enum(['beat']), mode=enum(C.BEAT_MODES), holdBeats=number(2, 16)))
    overlay = obj(dict(kind=enum(['overlay']), effect=enum(C.OVERLAYS)))
    harmony = obj(dict(kind=enum(['harmony']), edgeId=enum(['hold']+[e['id'] for e in snapshot['allowedEdges']]),
                       voicingIntent=enum(C.VOICING_INTENTS), transitionBeats=number(1, 16)))
    motif = obj(dict(kind=enum(['motif']), operation=enum(C.MOTIF_OPS)))
    variants = [beat, overlay, harmony, motif,
        obj(dict(kind=enum(['phrase']), plan=phrase_schema())),
        obj(dict(kind=enum(['sequence']), mode=enum(['phrase','sequence','arpeggio']), pattern=pattern_patch)),
        obj(dict(kind=enum(['bindings']), edits=edits_schema())),
        obj(dict(kind=enum(['targets']), values=dict(type='array', minItems=1, maxItems=8,
            items=obj(dict(target=enum(TARGET_SPECS), value=number(-12, 12000)))))),
        obj(dict(kind=enum(['texture']), values=dict(type='array',items=number(0,1),minItems=6,maxItems=6), transitionBeats=number(1,16))),
        obj(dict(kind=enum(['orchestration']), paletteWeights=dict(type='array',items=number(0,1),minItems=len(C.PALETTES),maxItems=len(C.PALETTES)),
                 roleGains=dict(type='array',items=number(.15,1.8),minItems=len(C.STEMS),maxItems=len(C.STEMS)))),
        obj(dict(kind=enum(['event']), condition=enum(C.DETECTORS), ttlSeconds=number(2,45),
                 consequence=dict(anyOf=[beat, overlay, motif])))]
    fields = {key: (text(140) if key in ('sessionId','requestId','graphRevision','encounterRevision') else
                    dict(type='integer',minimum=0)) for key in IDENTITY}
    fields.update(schema=enum(['bodycanvas.soundscape-decision/3']),
        edits=dict(type='array',minItems=0,maxItems=6,items=obj(dict(
            boundary=enum(['tick','beat','bar']), afterBeats=number(0,8), change=dict(anyOf=variants)))),
        rationale=text(700),nextMemory=text(800))
    return _strict(obj(fields))


def check(value, schema, path='decision'):
    if 'anyOf' in schema:
        failures=[]
        for option in schema['anyOf']:
            try:
                check(value, option, path)
                return
            except ValueError as exc:
                failures.append(str(exc))
        raise ValueError('invalid alternative at '+path+': '+failures[0])
    kind=schema['type']
    if kind=='object':
        if not isinstance(value,dict) or set(value)!=set(schema['properties']):
            raise ValueError('fields at '+path)
        for key,v in value.items(): check(v,schema['properties'][key],path+'.'+key)
    elif kind=='array':
        if not isinstance(value,list) or not schema.get('minItems',0)<=len(value)<=schema.get('maxItems',1000):
            raise ValueError('array at '+path)
        for i,v in enumerate(value): check(v,schema['items'],f'{path}[{i}]')
    elif kind=='null':
        if value is not None: raise ValueError('null at '+path)
    elif kind=='string':
        if not isinstance(value,str) or len(value)>schema.get('maxLength',10000): raise ValueError('string at '+path)
    elif kind=='boolean':
        if type(value)is not bool: raise ValueError('boolean at '+path)
    elif kind in ('number','integer'):
        if type(value) not in ((int,) if kind=='integer' else (int,float)) or not math.isfinite(value) or not schema.get('minimum',-math.inf)<=value<=schema.get('maximum',math.inf):
            raise ValueError('number at '+path)
    else: raise ValueError('unsupported schema '+kind)
    if 'enum' in schema and value not in schema['enum']: raise ValueError('choice at '+path)


def validate_decision(value, snapshot):
    check(value, decision_schema(snapshot))
    for key in IDENTITY:
        if value[key]!=snapshot[key]: raise ValueError(key+'_mismatch')
    cleaned=_clean(value)
    from .instrument import validate_edits, TARGET_SPECS
    from .sequencer import _validate, pattern_schema
    for edit in cleaned['edits']:
        change=edit['change'];kind=change['kind']
        if kind=='bindings': validate_edits(change['edits'])
        elif kind=='sequence': _validate(change['pattern'],pattern_schema())
        elif kind=='targets':
            names=set()
            for row in change['values']:
                if row['target']in names: raise ValueError('duplicate base target')
                names.add(row['target']);lo,hi=TARGET_SPECS[row['target']]['range']
                if not lo<=row['value']<=hi: raise ValueError('target bounds')
        elif kind=='orchestration' and sum(change['paletteWeights'])<=0:
            raise ValueError('empty orchestration')
    return cleaned
