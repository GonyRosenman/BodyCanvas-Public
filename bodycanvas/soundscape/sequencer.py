"""Persistent scale sequencer and chord arpeggiator on the engine's beat clock.

The engine alone advances time and owns note IDs/releases. Returned ``beats``
are quarter-note units; ``seq.rate`` multiplies that clock in the engine, never
rescales a gate twice. Pattern edits preserve phase and already admitted ratchets.
"""
from __future__ import annotations

from copy import deepcopy
import math

from .theory import SCALES


CONTROL_RANGES = {
    'seq.rate': (.25, 4., 1.), 'seq.density': (0., 1., 1.),
    'seq.swing': (0., .6, 0.), 'seq.register': (-12., 12., 0.),
    'seq.travel': (0., 1., 0.), 'seq.gate': (.08, 1.4, .7),
}
_STEP_SCHEMA = dict(type='object', properties={
    'degree': dict(type='integer', minimum=-14, maximum=21),
    'rest': dict(type='boolean'), 'accent': dict(type='boolean'),
    'ratchets': dict(type='integer', minimum=1, maximum=4),
    'tie': dict(type='boolean')},
    required=['degree', 'rest', 'accent', 'ratchets', 'tie'], additionalProperties=False)
_PATTERN_FIELDS = {
    'steps': dict(type='array', minItems=2, maxItems=32, items=_STEP_SCHEMA),
    'stepBeats': dict(type='number', minimum=.125, maximum=2.),
    'direction': dict(type='string', enum=['forward', 'reverse', 'pendulum']),
    'octaves': dict(type='integer', minimum=1, maximum=3),
    'mutation': dict(type='number', minimum=0., maximum=1.),
}


def pattern_schema():
    """Sparse atomic edits; executor and agent menu share this definition."""
    return dict(type='object', properties=deepcopy(_PATTERN_FIELDS),
                required=[], additionalProperties=False)


def menus():
    return dict(pattern=pattern_schema(), controls={
        name: dict(minimum=lo, maximum=hi, neutral=neutral)
        for name, (lo, hi, neutral) in CONTROL_RANGES.items()},
        modes=dict(sequence='Remembered scale-degree pattern; one-slot melodic mutation.',
                   arpeggio='Pattern indices traverse the current actual chord tones.'))


def _validate(value, schema):
    kind = schema['type']
    if kind == 'object':
        if not isinstance(value, dict) or set(value)-set(schema['properties']) or not set(schema['required']) <= set(value):
            raise ValueError('unknown or missing sequence field')
        for key, val in value.items():
            _validate(val, schema['properties'][key])
    elif kind == 'array':
        if not isinstance(value, list) or not schema['minItems'] <= len(value) <= schema['maxItems']:
            raise ValueError('sequence step count')
        for val in value:
            _validate(val, schema['items'])
    elif kind == 'boolean':
        if type(value) is not bool:
            raise ValueError('sequence boolean')
    elif kind == 'string':
        if value not in schema['enum']:
            raise ValueError('sequence direction')
    elif (type(value) not in ((int,) if kind == 'integer' else (int, float))
          or not math.isfinite(value) or not schema['minimum'] <= value <= schema['maximum']):
        raise ValueError('sequence numeric bound')


class PatternSequencer:
    def __init__(self, piece):
        self.piece = deepcopy(piece)
        seed = piece['motifA']
        self.pattern = dict(steps=[dict(degree=s['degree'], rest=False,
            accent=bool(s.get('accent')), ratchets=1, tie=False) for s in seed],
            stepBeats=.5, direction='forward', octaves=1, mutation=0.)
        self._controls = {k: v[2] for k, v in CONTROL_RANGES.items()}
        self._degrees = [s['degree'] for s in self.pattern['steps']]
        self._step_number = self._event_number = self._cycle_number = 0
        self._revision = self._mutation_number = 0
        self._credit = 0.
        self._beat = 0.
        self._pending = []
        self._pair_second = None
        self._last_midi = None
        self._last_rest = True
        self.history = []

    def set_pattern(self, patch):
        _validate(patch, pattern_schema())
        candidate = {**deepcopy(self.pattern), **deepcopy(patch)}
        if any(s['tie'] and (s['rest'] or s['ratchets'] != 1) for s in candidate['steps']):
            raise ValueError('ties require a nonrest singleton step')
        if candidate == self.pattern:
            return dict(status='unchanged', revision=self._revision)
        if 'steps' in patch:
            # Unedited source degrees retain their accumulated melodic memory.
            old = self.pattern['steps']
            self._degrees = [self._degrees[i] if i < len(old) and s['degree'] == old[i]['degree']
                             else s['degree'] for i, s in enumerate(candidate['steps'])]
        self.pattern = candidate
        self._revision += 1
        return dict(status='applied', revision=self._revision, cursor=self._step_number,
                    pendingRatchets=len(self._pending))

    def set_controls(self, controls):
        candidate = self._controls.copy()
        for key, value in (controls or {}).items():
            if key not in CONTROL_RANGES:
                raise ValueError('unknown sequence control: ' + key)
            lo, hi, _ = CONTROL_RANGES[key]
            if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
                raise ValueError('sequence control out of range: ' + key)
            candidate[key] = float(value)
        self._controls = candidate

    @property
    def rate_multiplier(self):
        return self._controls['seq.rate']

    def break_tie(self):
        """Keep clock/pattern position while ending cross-mode gate continuity."""
        self._last_rest = True

    def _path(self):
        path = list(range(len(self.pattern['steps'])))
        if self.pattern['direction'] == 'reverse':
            path.reverse()
        elif self.pattern['direction'] == 'pendulum':
            path += path[-2:0:-1]
        return path

    def _mutate(self):
        self._credit += min(1., self._controls['seq.travel'] + self.pattern['mutation'])
        if self._credit < 1.:
            return
        self._credit -= 1.
        # Anchor slot never moves. A deterministic bounded walk changes one
        # slot by one scale degree, retaining identity across following cycles.
        count = len(self._degrees)-1
        slot = 1 + (int(self.piece.get('seed', 0)) + self._mutation_number) % count
        direction = 1 if (self._mutation_number // count) % 2 == 0 else -1
        value = self._degrees[slot] + direction
        self._degrees[slot] = value if -14 <= value <= 21 else self._degrees[slot]-direction
        self._mutation_number += 1

    def _pitch(self, degree, upper, mode):
        register = round(self._controls['seq.register'])
        octave = (self._cycle_number % self.pattern['octaves'])*12
        if mode == 'arpeggio':
            pool = sorted(set(int(p) for p in upper))
            q, index = divmod(degree, len(pool))
            nominal = pool[index] + 12*q + octave + register
            pcs = {p % 12 for p in pool}
            choices = [p for p in range(36, 109) if p % 12 in pcs]
            return min(choices, key=lambda p: (abs(p-nominal), p))
        scale = SCALES[self.piece['mode']]
        q, index = divmod(degree, len(scale))
        nominal = int(self.piece['tonicMidi'])+12+scale[index]+12*q+octave+register
        pcs = {(int(self.piece['tonicMidi']) + p) % 12 for p in scale}
        choices = [p for p in range(36, 109) if p % 12 in pcs]
        return min(choices, key=lambda p: (abs(p-nominal), p))

    def _prepare_step(self, upper, mode):
        path = self._path()
        phase = self._step_number % len(path)
        if self._step_number and phase == 0:
            self._cycle_number += 1
            self._mutate()
        index = path[phase]
        step = self.pattern['steps'][index]
        base = self.pattern['stepBeats']
        if self._pair_second is None:
            swing = self._controls['seq.swing']
            duration = base*(1+swing)
            self._pair_second = base*(1-swing)
        else:
            duration, self._pair_second = self._pair_second, None
        density = self._controls['seq.density']
        # Deterministic distributed occupancy; never draws future body input.
        occupancy = ((self._step_number * .6180339887498949) % 1.) < density
        rest = step['rest'] or not occupancy
        midi = None if rest else self._pitch(self._degrees[index], upper, mode)
        ratchets = step['ratchets'] if not rest else 1
        subduration = duration/ratchets
        for ratchet in range(ratchets):
            accent = bool(step['accent'] and ratchet == 0 and not rest)
            gate = self._controls['seq.gate']
            if ratchets > 1:
                gate = min(gate, .9)
            legato = not rest and ratchets == 1 and gate >= 1.
            event = dict(midi=midi, beats=subduration,
                velocity=0. if rest else (.86 if accent else .62)*(1-.1*ratchet),
                accent=accent, rest=rest,
                tie=bool(step['tie'] and legato and not self._last_rest and self._last_midi == midi),
                legato=legato, gateRatio=0. if rest else gate,
                glideSeconds=.04 if legato else 0.,
                articulation='legato' if legato else 'detached',
                cellId='sequence', cursor=self._step_number, stepIndex=index,
                ratchetIndex=ratchet, ratchetCount=ratchets,
                phraseId=self.piece['id']+':sequence', character='pattern', role='sequence',
                color='diatonic', operation=mode, noteOrigin=mode,
                patternRevision=self._revision, cycle=self._cycle_number)
            self._pending.append(event)
        self._step_number += 1

    def next_event(self, node, upperMidi, controls=None, *, mode='sequence'):
        if mode not in ('sequence', 'arpeggio'):
            raise ValueError('sequence mode')
        if (not isinstance(upperMidi, (list, tuple)) or len(upperMidi) != 4
                or any(type(p) not in (int, float) or not math.isfinite(p) for p in upperMidi)):
            raise ValueError('sequencer requires four finite actual chord pitches')
        self.set_controls(controls)
        if not self._pending:
            self._prepare_step(upperMidi, mode)
        event = self._pending.pop(0)
        event['patternBeat'] = self._beat
        self._beat += event['beats']
        self._event_number += 1
        self._last_rest = event['rest']
        if not event['rest']:
            self._last_midi = event['midi']
        self.history.append(deepcopy(event))
        del self.history[:-64]
        return event

    def snapshot(self):
        return dict(pattern=deepcopy(self.pattern), degrees=self._degrees[:],
            controls=self._controls.copy(), stepNumber=self._step_number,
            eventNumber=self._event_number, cycle=self._cycle_number,
            patternBeat=self._beat, revision=self._revision,
            pendingRatchets=len(self._pending), recentEvents=deepcopy(self.history[-16:]))
