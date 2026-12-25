"""Original bounded harmony and motif actors; no DSP or transport ownership.

Upper-list positions are persistent voice IDs, not pitch-sort positions.  The
graph can therefore retain a common tone in its original voice through a crossing.
Only the engine advances ``current_node`` after committing a previewed edge.
"""
from __future__ import annotations

from functools import lru_cache
from itertools import permutations, product
import math

from .contract import MOTIF_OPS, VOICING_INTENTS


SCALES = {
    'major': (0, 2, 4, 5, 7, 9, 11),
    'lydian': (0, 2, 4, 6, 7, 9, 11),
    'minor': (0, 2, 3, 5, 7, 8, 10),
    'dorian': (0, 2, 3, 5, 7, 9, 10),
    'phrygian': (0, 1, 3, 5, 7, 8, 10),
    'mixolydian': (0, 2, 4, 5, 7, 9, 10),
}

# (bass/root offset, four upper intervals from the piece tonic, exact label).
# Extensions and omissions are explicit in the pitches, independent of labels.
_MAJOR = (
    (0, (4, 7, 11, 2), 'maj9'),
    (9, (0, 4, 7, 11), 'relative m9'),
    (5, (9, 0, 4, 11), 'IV maj7 #11'),
    (2, (5, 9, 0, 4), 'ii m9'),
    (7, (0, 2, 5, 9), 'V 9sus'),
    (7, (11, 5, 9, 4), 'V 13 (no fifth)'),
    (4, (7, 11, 2, 6), 'iii m9'),
    (0, (3, 7, 10, 2), 'borrowed i m9'),
)
_MINOR = (
    (0, (3, 7, 10, 2), 'minor 9'),
    (3, (7, 10, 2, 5), 'relative maj9'),
    (8, (0, 3, 7, 2), 'VI maj7 #11'),
    (5, (8, 0, 3, 7), 'iv m9'),
    (7, (0, 2, 5, 9), 'V 9sus'),
    (7, (11, 5, 8, 3), 'V b9 b13'),
    (10, (2, 5, 9, 0), 'VII maj9'),
    (0, (4, 7, 11, 2), 'parallel maj9'),
)
_DORIAN = (
    (0, (3, 7, 10, 2), 'dorian m9'),
    (3, (7, 10, 2, 5), 'relative maj9'),
    (5, (9, 0, 4, 7), 'IV 9'),
    (2, (5, 9, 0, 4), 'ii m9'),
    (7, (0, 2, 5, 9), 'V 9sus'),
    (7, (10, 2, 5, 9), 'v m9'),
    (10, (2, 5, 9, 4), 'VII maj7 #11'),
    (0, (3, 7, 11, 2), 'minor major 9'),
)
_PHRYGIAN = (
    (0, (3, 7, 10, 1), 'phrygian minor b9'),
    (1, (5, 8, 0, 3), 'bII maj9'),
    (8, (0, 3, 7, 1), 'VI maj7 add11'),
    (5, (8, 0, 3, 7), 'iv m9'),
    (7, (0, 1, 5, 8), 'V sus b9 b13'),
    (1, (5, 8, 10, 3), 'bII 6/9'),
    (10, (1, 5, 8, 3), 'vii m7 add11'),
    (0, (3, 7, 10, 2), 'minor natural 9'),
)
_MIXOLYDIAN = (
    (0, (4, 7, 10, 2), 'mixolydian 9'),
    (9, (0, 4, 7, 10), 'vi m7 b9'),
    (5, (9, 0, 4, 7), 'IV maj9'),
    (2, (5, 9, 0, 4), 'ii m9'),
    (7, (0, 2, 5, 9), 'V 9sus'),
    (10, (2, 5, 9, 0), 'bVII maj9'),
    (4, (7, 10, 2, 5), 'iii half-diminished b9'),
    (0, (3, 7, 10, 2), 'parallel m9'),
)
_NODE_IDS = ('home', 'relative', 'lift', 'preparation', 'suspension',
             'arrival', 'orbit', 'shadow')
# Exactly the 21 directed musical neighbors in the researched small grammar.
_NEIGHBORS = {
    'home': ('relative', 'lift', 'orbit', 'shadow'),
    'relative': ('home', 'lift', 'preparation'),
    'lift': ('home', 'preparation', 'relative'),
    'preparation': ('suspension', 'arrival', 'relative'),
    'suspension': ('arrival', 'preparation', 'home'),
    'arrival': ('home', 'relative'),
    'orbit': ('relative', 'home'),
    'shadow': ('home',),
}


def _valid_previous(previous):
    if previous is None:
        return None
    if (not isinstance(previous, (tuple, list)) or len(previous) != 4
            or any(type(p) not in (int, float) or not math.isfinite(p) for p in previous)):
        raise ValueError('previousVoices must contain four finite MIDI pitches')
    return tuple(float(p) for p in previous)


@lru_cache(maxsize=256)
def _placements(pcs, low, high):
    """Pitch sets only; voice assignment is solved separately against memory."""
    choices = [tuple(p for p in range(low, high + 1) if p % 12 == pc) for pc in pcs]
    result = []
    for pitches in product(*choices):
        ordered = tuple(sorted(pitches))
        if ordered[-1] - ordered[0] <= 27:
            result.append(ordered)
    if not result:
        raise ValueError('upperRange cannot realize four distinct chord tones')
    return tuple(sorted(set(result)))


def _motion_cost(pitches, previous):
    moves = [abs(p - old) for p, old in zip(pitches, previous)]
    return sum(moves) + 3 * sum(max(0, move - 5) ** 2 for move in moves)


@lru_cache(maxsize=8192)
def _voice(pcs, low, high, previous, intent):
    center = (low + high) / 2
    if previous is None:
        # Start with one spread upper chord, not four close notes at the top.
        old = tuple(center + offset for offset in (-10, -3, 2, 7))
    else:
        old = previous
    best = None
    for ordered in _placements(pcs, low, high):
        spacing = sum((3 - (b - a)) ** 2 for a, b in zip(ordered, ordered[1:])
                      if a < 48 and b - a < 3)
        available_common = {p for p in old if low <= p <= high and p % 12 in pcs}
        # Keep exact common tones attached to their old IDs, even at a crossing.
        assignments = permutations(ordered) if previous is not None else (ordered,)
        for pitches in assignments:
            held = sum(p == prior for p, prior in zip(pitches, old))
            lost = len(available_common) - held
            movement = _motion_cost(pitches, old)
            span = ordered[-1] - ordered[0]
            mean = sum(pitches) / 4
            if intent == 'keep':
                intent_cost = 0.
            elif intent == 'open':
                intent_cost = abs(span - 23) * 2.5
            elif intent == 'close':
                intent_cost = abs(span - 11) * 2.5
            elif intent == 'rise':
                intent_cost = abs(mean - min(high - 6, sum(old) / 4 + 5)) * 5
            elif intent == 'fall':
                intent_cost = abs(mean - max(low + 6, sum(old) / 4 - 5)) * 5
            else:  # orbit: fan inner voices outward around the remembered center.
                targets = tuple(p + d for p, d in zip(old, (-3, 3, -3, 3)))
                intent_cost = sum(abs(p - t) for p, t in zip(pitches, targets)) * 2
            # All exact common pitches are preferable to relocating a sustained
            # voice. Non-keep intents may deliberately request a register change.
            key = ((lost if intent == 'keep' else 0),
                   movement + spacing + intent_cost + (.0 if previous else abs(mean - center)),
                   -held, sum(abs(p - center) for p in pitches), pitches)
            if best is None or key < best[0]:
                best = (key, pitches, movement + spacing)
    return best[1], float(best[2])


class HarmonyGraph:
    """Small connected modal graph with deterministic minimum-motion voicing."""

    def __init__(self, piece):
        self.piece = piece
        self.tonic = int(piece['tonicMidi']) % 12
        self.upper_range = tuple(piece['upperRange'])
        self.bass_range = tuple(piece['bassRange'])
        if piece['mode'] not in SCALES:
            raise ValueError('unsupported harmonic mode')
        grammar = {'minor': _MINOR, 'dorian': _DORIAN, 'phrygian': _PHRYGIAN,
                   'mixolydian': _MIXOLYDIAN}.get(piece['mode'], _MAJOR)
        self.nodes = {}
        for identity, (root, upper, label) in zip(_NODE_IDS, grammar):
            self.nodes[identity] = dict(root=(root + self.tonic) % 12,
                                        bass=(root + self.tonic) % 12,
                                        pcs=[(p + self.tonic) % 12 for p in upper], label=label)
        self.current_node = piece['initialNode']
        if self.current_node not in self.nodes:
            raise ValueError('unknown initialNode')
        # Reject an unplayable piece immediately, not halfway into a render.
        for node in self.nodes.values():
            _placements(tuple(node['pcs']), *self.upper_range)
            self._bass(node['bass'])

    def node_pitches(self, node):
        if node not in self.nodes:
            raise ValueError('unknown harmonic node')
        value = self.nodes[node]
        return {**value, 'pcs': list(value['pcs'])}

    def _bass(self, pc):
        low, high = self.bass_range
        choices = [p for p in range(low, high + 1) if p % 12 == pc]
        if not choices:
            raise ValueError('bassRange cannot realize root')
        center = (low + high) / 2
        return float(min(choices, key=lambda p: (abs(p - center), p)))

    def _realize_node(self, identity, node, previous, intent):
        definition = self.nodes[node]
        pitches, cost = _voice(tuple(definition['pcs']), *self.upper_range, previous, intent)
        return dict(edgeId=identity, node=node, upperMidi=list(pitches),
                    bassMidi=self._bass(definition['bass']), cost=cost)

    def initial(self):
        return self._realize_node('hold', self.current_node, None, 'keep')

    def candidates(self, node, previousVoices):
        if node not in self.nodes:
            raise ValueError('unknown harmonic node')
        previous = _valid_previous(previousVoices)
        result = []
        for target in _NEIGHBORS[node]:
            identity = f'{node}->{target}'
            value = self._realize_node(identity, target, previous, 'keep')
            result.append(dict(value, id=identity, to=target, label=self.nodes[target]['label']))
        return result

    def realize(self, edgeId, previousVoices, voicingIntent='keep'):
        if voicingIntent not in VOICING_INTENTS:
            raise ValueError('unknown voicing intent')
        if self.current_node not in self.nodes:
            raise ValueError('unknown current harmonic node')
        previous = _valid_previous(previousVoices)
        if edgeId == 'hold':
            target = self.current_node
        else:
            allowed = {f'{self.current_node}->{n}': n for n in _NEIGHBORS[self.current_node]}
            if edgeId not in allowed:
                raise ValueError('edge is unavailable from current harmonic node')
            target = allowed[edgeId]
        return self._realize_node(edgeId, target, previous, voicingIntent)


def _body_mean(summary, field):
    value = (summary or {}).get('values', {}).get(field, {}).get('mean')
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


class MotifWalker:
    """Two authored cells with deterministic, remembered boundary development.

    ``operation`` is the commissioned intent. Transformations commit at a cell
    boundary, so a new instruction cannot splice unrelated notes into a cell.
    Event history declares any passing note's next-event resolution target.
    """

    def __init__(self, piece):
        self.piece = piece
        self.graph = HarmonyGraph(piece)
        self.scale = SCALES[piece['mode']]
        self.cursor = 0
        self.operation = 'continue'
        self.cell_id = 'A'
        self.history = []
        self._cell = None
        self._active_cell = 'A'
        self._rotation = 0
        self._sequence = 0
        self._sequence_direction = 0
        self._repeat_debt = 0
        self._branch_count = 0
        self._last_branch = None
        self._last_energy = None
        self._duration_scale = 1.
        self._resolution = None
        self._last_midi = None
        self._branch = 'continue'

    def set_operation(self, op):
        if op not in MOTIF_OPS:
            raise ValueError('unknown motif operation')
        self.operation = op

    def _begin_cell(self, summary, objective):
        energy = _body_mean(summary, 'energy')
        trend = 0. if energy is None or self._last_energy is None else energy - self._last_energy
        if energy is not None:
            self._last_energy = energy
        op = self.operation
        tension = objective.get('tension', .4)
        if type(tension) not in (int, float) or not math.isfinite(tension):
            tension = .4
        # Symbolic continuation uses recent bodily development and repetition
        # debt at boundaries, never independent per-note random draws.
        if op == 'continue':
            if energy is not None and energy < .08:
                branch = 'stretch'
            elif trend > .10:
                branch = 'answer' if self._active_cell == 'A' else 'sequence'
            elif trend < -.10 and self._active_cell == 'B':
                branch = 'return'
            elif tension > .7 and self._repeat_debt >= 1:
                branch = 'invert_tail' if self._last_branch != 'invert_tail' else 'sequence'
            elif self._repeat_debt >= 2:
                cycle = ('rotate', 'sequence', 'invert_tail', 'return')
                branch = cycle[(self._branch_count + int(self.piece['seed'])) % len(cycle)]
            else:
                branch = 'continue'
        else:
            branch = op
        # Do not automatically undo the last branch on the next boundary.
        # A named return is the deliberate exception.
        if branch == 'answer':
            self._active_cell = 'B'
        elif branch == 'return':
            self._active_cell = 'A'
            self._rotation = self._sequence = 0
            self._sequence_direction = 0
        if branch == 'sequence':
            direction = -1 if trend < -.10 else 1
            if self._last_branch == 'sequence' and self._sequence_direction:
                # A body fluctuation cannot immediately undo the last sequence.
                # A named return remains available at every boundary.
                direction = self._sequence_direction
            self._sequence = max(-2, min(2, self._sequence + direction))
            self._sequence_direction = direction
        source = self.piece['motif' + self._active_cell]
        cell = [dict(step) for step in source]
        if branch == 'rotate':
            self._rotation = (self._rotation + 1) % len(cell)
        if self._rotation:
            cell = cell[self._rotation:] + cell[:self._rotation]
        if self._sequence:
            for step in cell:
                step['degree'] += self._sequence
        if branch == 'invert_tail':
            pivot = cell[1]['degree']
            for step in cell[2:]:
                step['degree'] = 2 * pivot - step['degree']
        self._duration_scale = 2. if branch == 'stretch' else 1.
        if branch != 'stretch' and energy is not None and energy > .65 and trend > .1:
            self._duration_scale = .8
        self._repeat_debt = self._repeat_debt + 1 if branch == 'continue' else 0
        self._cell = cell
        self._branch = branch
        self.cell_id = self._active_cell
        self._branch_count += 1
        self._last_branch = branch

    def _degree_pitch(self, degree, upper):
        octave, index = divmod(degree, len(self.scale))
        nominal = int(self.piece['tonicMidi']) + 12 * octave + self.scale[index]
        center = sum(upper) / len(upper) + 5
        nominal += 12 * round((center - int(self.piece['tonicMidi'])) / 12)
        low = max(48, self.piece['upperRange'][0])
        high = min(96, self.piece['upperRange'][1] + 12)
        while nominal < low:
            nominal += 12
        while nominal > high:
            nominal -= 12
        return int(nominal)

    def _chord_pitch(self, nominal, pcs):
        low = max(48, self.piece['upperRange'][0])
        high = min(96, self.piece['upperRange'][1] + 12)
        options = [p for p in range(low, high + 1) if p % 12 in pcs]
        return min(options, key=lambda p: (abs(p - nominal),
                                         0 if self._last_midi is None else abs(p - self._last_midi), p))

    def next_event(self, node, upperMidi, bodySummary, objective):
        upper = _valid_previous(upperMidi)
        if upper is None:
            raise ValueError('motif requires current upper voices')
        definition = self.graph.node_pitches(node)
        pcs = [definition['root'], *definition['pcs']]
        objective = objective or {}
        if 'op' in objective:
            self.set_operation(objective['op'])
        if self.cursor == 0 or self._cell is None:
            self._begin_cell(bodySummary, objective)
        index = self.cursor
        step = self._cell[index]
        nominal = self._degree_pitch(step['degree'], upper)
        resolved = self._resolution is not None
        if resolved:
            midi = self._chord_pitch(self._resolution, pcs)
            self._resolution = None
        elif step['accent']:
            midi = self._chord_pitch(nominal, pcs)
        else:
            midi = nominal
        if midi % 12 not in pcs:
            next_step = self._cell[(index + 1) % len(self._cell)]
            target = self._degree_pitch(next_step['degree'], upper)
            self._resolution = self._chord_pitch(target, pcs)
        activation = objective.get('activation', .4)
        if type(activation) not in (int, float) or not math.isfinite(activation):
            activation = .4
        activation = max(0., min(1., activation))
        beats = float(step['beats']) * self._duration_scale
        velocity = min(.95, (.72 if step['accent'] else .52) + activation * .18)
        event = dict(midi=int(midi), beats=beats, velocity=velocity, accent=bool(step['accent']),
                     legato=bool(beats >= .75 or resolved), cellId=self.cell_id, cursor=index)
        self.history.append(dict(event, operation=self._branch, commissionedOp=self.operation,
                                 node=node, resolutionMidi=self._resolution, resolved=resolved,
                                 branch=self._branch_count))
        del self.history[:-64]
        self._last_midi = midi
        self.cursor = (index + 1) % len(self._cell)
        return event
