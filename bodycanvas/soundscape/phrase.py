"""Deterministic expressive phrases, remembered material, and boundary intents.

This actor owns musical events only. The engine owns their sample clock, ties,
note releases, and admission receipts; synthesis owns envelopes and actual sound.
Character names are artistic intentions, never classifications of a performer.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import math

from .contract import MOTIF_OPS
from .theory import HarmonyGraph, SCALES
from .sequencer import PatternSequencer


REGISTRIES = {
    'character': {
        'mystery': 'Questioning phrases, space and uncertain emphasis; an artistic goal, not a body-state inference.',
        'fear': 'Uneven emphasis, compressed repetition and exposed tension; combine freely with other phrase dimensions.',
        'joy': 'Buoyant emphasis and an open interval reach; tempo remains independent.',
        'grief': 'Yielding phrase energy and audible breaths; does not require a particular tempo or performer emotion.',
        'tenderness': 'Gentle emphasis and connected, restrained reach.',
        'defiance': 'Firm repeated anchors and strong contrasting accents.',
        'wonder': 'An exploratory reach, a shaped crest and room around its answer.',
    },
    'role': {
        'establish': 'Expose the seed head and develop a recognizable beginning.',
        'depart': 'Leave the literal head while retaining its interval or rhythmic material.',
        'transform': 'Reshape remembered material beyond a literal cell repetition.',
        'reveal': 'Expose a smaller fragment with space around it.',
        'reprise': 'Retrieve the heard anchor and return it within the current expressive plan.',
    },
    'contour': {
        'arch': 'Rise toward an internal crest and descend.',
        'falling': 'A sustained downward pitch trajectory.',
        'rising': 'A sustained upward pitch trajectory.',
        'zigzag': 'Alternating high and low directional gestures.',
        'circling': 'Return around a central pitch with neighboring deviations.',
        'leap_answer': 'A repeated call followed by a wider answering leap.',
    },
    'rhythm': {
        'spacious': 'Unequal long values with clear breathing positions.',
        'sighing': 'Short approach and yielding long answer.',
        'dancing': 'Light short/long groupings with displaced emphasis.',
        'insistent': 'Repeated subdivisions with a longer punctuation.',
        'fragmented': 'Short fragments separated by deliberately empty slots.',
        'suspended': 'Long sustained or tied tones with an unsettled end.',
    },
    'articulation': {
        'legato': 'Connected gates with a small pitch glide.',
        'detached': 'Separated notes with an audible release interval.',
        'staccato': 'Short gates and renewed attacks.',
        'portamento': 'Overlapping connected gates with a longer pitch glide.',
    },
    'color': {
        'diatonic': 'The piece mode, with independently managed cadence tension.',
        'pentatonic': 'A five-tone major or minor field with open intervals.',
        'chromatic_neighbors': 'Purposeful semitone neighbors that need not resolve at the next note.',
        'whole_tone': 'An equal whole-step field with an ambiguous tonal center.',
        'harmonic_minor': 'A minor field with raised seventh and its wider step.',
    },
    'resolution': {
        'settled': 'A deliberate chord-tone cadence at the end of the phrase.',
        'delayed': 'Carry tension across one phrase, then pay it at a later cadence.',
        'open': 'Leave a declared question; old tension ownership expires rather than forcing each next note.',
    },
}
CHARACTERS = tuple(REGISTRIES['character'])
ROLES = tuple(REGISTRIES['role'])
CONTOURS = tuple(REGISTRIES['contour'])
RHYTHMS = tuple(REGISTRIES['rhythm'])
ARTICULATIONS = tuple(REGISTRIES['articulation'])
COLORS = tuple(REGISTRIES['color'])
RESOLUTIONS = tuple(REGISTRIES['resolution'])
_NUMBERS = {
    'registerShift': ('integer', -12, 12, 'Semitones relative to the independent seed register; upper chord spacing cannot move it.'),
    'density': ('number', .2, 1., 'Phrase activity: onset count and deliberate rest occupancy, independent of tempo.'),
    'tension': ('number', 0., 1., 'Interval tension and emphasis within the chosen tonal color.'),
    'spanBeats': ('number', 4., 16., 'Total rhythmic units in this phrase, including rests and ties.'),
}
PHRASE_FIELDS = ('character', 'role', 'contour', 'rhythm', 'articulation',
                 'registerShift', 'density', 'tension', 'color', 'resolution', 'spanBeats')
PLAN_FIELDS = PHRASE_FIELDS


def menus():
    result = deepcopy(REGISTRIES)
    result.update({key: dict(minimum=low, maximum=high, description=description)
                   for key, (_, low, high, description) in _NUMBERS.items()})
    return result


def phrase_schema():
    properties = {key: dict(type='string', enum=list(options),
                            description='; '.join(f'{name}: {text}' for name, text in options.items()))
                  for key, options in REGISTRIES.items()}
    properties.update({key: dict(type=kind, minimum=low, maximum=high, description=description)
                       for key, (kind, low, high, description) in _NUMBERS.items()})
    return dict(type='object', properties={key: properties[key] for key in PHRASE_FIELDS},
                required=list(PHRASE_FIELDS), additionalProperties=False)


def validate_phrase(plan):
    if not isinstance(plan, dict) or set(plan) != set(PHRASE_FIELDS):
        raise ValueError('phrase plan requires exactly the registered fields')
    for key, options in REGISTRIES.items():
        if not isinstance(plan[key], str) or plan[key] not in options:
            raise ValueError('invalid phrase ' + key)
    for key, (kind, low, high, _) in _NUMBERS.items():
        value = plan[key]
        if (type(value) not in ((int,) if kind == 'integer' else (int, float))
                or not math.isfinite(value) or not low <= value <= high):
            raise ValueError('invalid phrase ' + key)
    return deepcopy(plan)


def default_plan(piece):
    return dict(character='wonder', role='establish', contour='arch', rhythm='spacious',
                articulation='legato', registerShift=0, density=.6, tension=.35,
                color='diatonic', resolution='settled', spanBeats=8.)


# These are factorized phrase-shaping quantities, not pitch sequences or pieces.
# Every character uses all contour/rhythm/register/color choices above.
_CHARACTER = {
    'mystery': dict(breath=.10, reach=1.05, weight=.60, slope=.00, uneven=.12),
    'fear': dict(breath=.04, reach=.80, weight=.76, slope=.08, uneven=.22),
    'joy': dict(breath=-.04, reach=1.20, weight=.75, slope=.10, uneven=.08),
    'grief': dict(breath=.14, reach=.85, weight=.58, slope=-.20, uneven=.10),
    'tenderness': dict(breath=.05, reach=.75, weight=.52, slope=-.05, uneven=.04),
    'defiance': dict(breath=-.03, reach=1.10, weight=.85, slope=.02, uneven=.18),
    'wonder': dict(breath=.08, reach=1.25, weight=.64, slope=.04, uneven=.09),
}
_RHYTHM = {
    'spacious': ((1.5, .5, 2., 1., 3.), .12),
    'sighing': ((.5, 1.5, .5, 2., 1.), .12),
    'dancing': ((.5, .25, .25, .75, .25, 1.), .02),
    'insistent': ((.5, .5, .5, .25, .25, 1.), .00),
    'fragmented': ((.25, .25, 1., .5, 1.5, .25, .25, 2.), .25),
    'suspended': ((2., 1., 3., 2.), .08),
}
_ARTICULATION = {'legato': (1.04, .06), 'detached': (.62, .0),
                 'staccato': (.27, .0), 'portamento': (1.14, .28)}


def _mean(summary, name):
    value = (summary or {}).get('values', {}).get(name, {}).get('mean')
    return float(value) if type(value) in (int, float) and math.isfinite(value) else None


def _contour(name, position, index):
    if name == 'arch':
        return 6 * math.sin(math.pi * position)
    if name == 'falling':
        return 6 * (1 - position)
    if name == 'rising':
        return 6 * position
    if name == 'zigzag':
        return (0, 5, 1, 6, 2, 7, 3, 5)[index % 8]
    if name == 'circling':
        return (0, 1, 0, -1, 0, 2, 1, 0)[index % 8]
    return (0, 0, 4, 2, 1, 0, 5, 3)[index % 8]


class PhraseActor:
    """Compile a complete phrase from current past context; emit it causally."""

    def __init__(self, piece):
        self.piece = deepcopy(piece)
        self.graph = HarmonyGraph(piece)
        self.current_plan = validate_phrase(piece.get('phraseInitial', default_plan(piece)))
        self.pending_plan = None
        self.operation = 'continue'
        self.cursor = 0
        self.cell_id = 'A'
        self.history = []
        self._source = {key: deepcopy(piece['motif' + key]) for key in ('A', 'B')}
        self._anchor = dict(sourceCell='A', degrees=[s['degree'] for s in self._source['A'][:2]],
                            beats=[s['beats'] for s in self._source['A'][:2]], relativeMidi=[])
        self._compiled = []
        self._phrase_number = 0
        self._active_cell = 'A'
        self._rotation = self._sequence = 0
        self._debt = None
        self._context = None
        self._last_note = None
        self._last_was_rest = True
        self._phrase_operation = 'continue'
        self._phrase_id = ''
        self.mode = 'phrase'
        self.sequencer = PatternSequencer(piece)

    def set_mode(self, mode):
        if mode not in ('phrase', 'sequence', 'arpeggio'):
            raise ValueError('unknown lead mode')
        if mode != self.mode:
            # Musical position survives a mode change; a tie cannot bridge an
            # intervening different instrument event without gate evidence.
            self.sequencer.break_tie()
            self._last_was_rest = True
        self.mode = mode

    def set_sequence_pattern(self, patch):
        return self.sequencer.set_pattern(patch)

    def set_sequence_controls(self, controls):
        self.sequencer.set_controls(controls)

    def set_plan(self, plan):
        self.pending_plan = validate_phrase(plan)
        return dict(status='pending', applyAt='phrase_boundary', plan=deepcopy(self.pending_plan))

    def set_operation(self, op):
        if op not in MOTIF_OPS:
            raise ValueError('unknown motif operation')
        self.operation = op

    def _scale(self, color):
        minor = self.piece['mode'] in ('minor', 'dorian', 'phrygian')
        if color == 'pentatonic':
            return (0, 3, 5, 7, 10) if minor else (0, 2, 4, 7, 9)
        if color == 'whole_tone':
            return (0, 2, 4, 6, 8, 10)
        if color == 'harmonic_minor':
            return (0, 2, 3, 5, 7, 8, 11)
        return SCALES[self.piece['mode']]

    def _register(self, plan):
        # Intentionally independent of current chord upper voicing/register.
        return int(self.piece['tonicMidi']) + 12 + plan['registerShift']

    def _pitch(self, degree, plan, index):
        scale = self._scale(plan['color'])
        octave, step = divmod(degree, len(scale))
        pitch = self._register(plan) + 12 * octave + scale[step]
        if plan['color'] == 'chromatic_neighbors' and index % 4 in (1, 2):
            pitch += (1 if index % 4 == 1 else -1) * (1 if plan['tension'] >= .25 else 0)
        return int(max(36, min(108, pitch)))

    def _chord_pitch(self, nominal, node):
        definition = self.graph.node_pitches(node)
        pcs = {definition['root'], *definition['pcs']}
        choices = [p for p in range(36, 109) if p % 12 in pcs]
        return min(choices, key=lambda p: (abs(p - nominal), p))

    def _source_steps(self, operation, role, phrase_number):
        active = 'B' if operation == 'answer' else self._active_cell
        rotation, sequence = self._rotation, self._sequence
        if operation == 'return' or role == 'reprise':
            active, rotation, sequence = 'A', 0, 0
        steps = deepcopy(self._source[active])
        if operation == 'rotate':
            rotation = (rotation + 1) % len(steps)
        if operation == 'sequence':
            sequence = min(4, sequence + 1)
        if rotation:
            steps = steps[rotation:] + steps[:rotation]
        for step in steps:
            step['degree'] += sequence
        if operation == 'invert_tail':
            pivot = steps[1]['degree']
            for step in steps[2:]:
                step['degree'] = 2 * pivot - step['degree']
        if role == 'transform' and operation == 'continue':
            pivot = steps[0]['degree']
            for index, step in enumerate(steps[2:], 2):
                step['degree'] = pivot - step['degree'] if (index + phrase_number) % 2 else step['degree'] + 2
        return steps, active, rotation, sequence

    def _compose(self, plan, node, body, operation, phrase_number):
        source, active, rotation, sequence = self._source_steps(operation, plan['role'], phrase_number)
        character = _CHARACTER[plan['character']]
        pattern, breath = _RHYTHM[plan['rhythm']]
        count = max(4, min(32, round(plan['spanBeats'] * (.55 + 1.55 * plan['density']))))
        if operation == 'stretch':
            count = max(4, count // 2)
        if plan['role'] == 'reveal':
            count = max(4, count - 2)
        weights = [pattern[i % len(pattern)] for i in range(count)]
        if plan['role'] == 'reprise' or operation == 'return':
            weights[:2] = self._anchor['beats'][:2]
        total = sum(weights)
        durations = [plan['spanBeats'] * weight / total for weight in weights]
        durations[-1] = plan['spanBeats'] - sum(durations[:-1])
        rest_fraction = min(.60, max(0., (1 - plan['density']) * .4 + breath + character['breath']))
        if plan['role'] == 'reveal':
            rest_fraction = min(.65, rest_fraction + .12)
        rest_count = min(count - 2, round(count * rest_fraction))
        # Spread punctuation deterministically, keeping the heard head available.
        positions = list(range(2, count - 1)) + [count - 1]
        positions.sort(key=lambda i: ((i + phrase_number) % 3 != 2, -weights[i], i))
        rests = set(positions[:rest_count])
        if plan['resolution'] == 'settled':
            rests.discard(count - 1)
        last_note_index = max(i for i in range(count) if i not in rests)
        cadence = plan['resolution'] == 'settled' or (plan['resolution'] == 'delayed' and self._debt is not None and self._debt['agePhrases'] == 1)
        gate, glide = _ARTICULATION[plan['articulation']]
        energy = _mean(body, 'energy')
        # Measured energy has a small causal expressive bias; it does not choose
        # an emotion or overwrite the agent's explicit rhythm/character plan.
        body_gain = 0. if energy is None else .06 * max(0., min(1., energy))
        steps = []
        base_head = source[0]['degree']
        for index in range(count):
            position = index / max(1, count - 1)
            shape = _contour(plan['contour'], position, index)
            reach = character['reach'] * (1.25 if plan['role'] == 'depart' else 1.) * (.75 + .5 * plan['tension'])
            fragment = source[index % len(source)]['degree'] - base_head
            degree = base_head + round(shape * reach + fragment * .25)
            if index < 2 and plan['role'] == 'establish':
                degree = source[index]['degree']
            midi = self._pitch(degree, plan, index)
            if index < 2 and (plan['role'] == 'reprise' or operation == 'return'):
                remembered = self._anchor['relativeMidi']
                midi = self._register(plan) + remembered[index] if len(remembered) > index else self._pitch(self._anchor['degrees'][index], plan, index)
            if index == last_note_index and cadence:
                midi = self._chord_pitch(midi, node)
            elif index == last_note_index and plan['resolution'] in ('delayed', 'open') and plan['tension'] >= .5:
                root = self.graph.node_pitches(node)['root']
                options = [p for p in range(max(36, midi - 2), min(108, midi + 2) + 1)
                           if p % 12 not in {root, *self.graph.nodes[node]['pcs']}]
                if options:
                    midi = min(options, key=lambda p: (abs(p - midi), p))
            midi = int(max(36, min(108, midi)))
            accent = index == 0 or (index + (1 if plan['rhythm'] == 'dancing' else 0)) % 4 == 0
            crest = math.sin(math.pi * position)
            uneven = character['uneven'] * ((1 if index % 3 == 0 else -.45))
            velocity = character['weight'] + .10 * crest + character['slope'] * position + uneven + body_gain
            velocity += .08 if accent else -.05
            velocity = max(.20, min(.98, velocity))
            rest = index in rests
            tie = (not rest and index > 0 and not steps[-1]['rest'] and steps[-1]['midi'] == midi
                   and plan['rhythm'] in ('suspended', 'spacious') and plan['articulation'] in ('legato', 'portamento') and not accent)
            steps.append(dict(midi=None if rest else midi, beats=float(durations[index]),
                              velocity=0. if rest else float(velocity), accent=bool(accent and not rest),
                              legato=bool(not rest and plan['articulation'] in ('legato', 'portamento')),
                              cellId=active, cursor=index, rest=rest, tie=bool(tie),
                              gateRatio=0. if rest else gate, glideSeconds=0. if rest else glide,
                              phraseId=f"{self.piece['id']}:p{phrase_number:04d}",
                              character=plan['character'], role=plan['role'], color=plan['color'],
                              articulation=plan['articulation'], _cadence=index == last_note_index and cadence))
        return steps, active, rotation, sequence

    def _begin(self, node, upper, body):
        if self.pending_plan is not None:
            self.current_plan = self.pending_plan
            self.pending_plan = None
        if self._debt is not None and self._debt['agePhrases'] >= 2:
            self._debt = None  # A deliberately open question's ownership expires.
        self._phrase_number += 1
        self._phrase_operation = self.operation
        self._compiled, self._active_cell, self._rotation, self._sequence = self._compose(
            self.current_plan, node, body, self.operation, self._phrase_number)
        self.cell_id = self._active_cell
        self._phrase_id = self._compiled[0]['phraseId']

    def next_event(self, node, upperMidi, bodySummary, objective):
        if self.mode != 'phrase':
            event = self.sequencer.next_event(node, upperMidi, mode=self.mode)
            self.history.append(dict(event, node=node))
            del self.history[:-64]
            self._last_was_rest = event['rest']
            if not event['rest']:
                self._last_note = event['midi']
            return event
        if (not isinstance(upperMidi, (list, tuple)) or len(upperMidi) != 4
                or any(type(p) not in (int, float) or not math.isfinite(p) for p in upperMidi)):
            raise ValueError('phrase actor requires four finite current upper pitches')
        definition = self.graph.node_pitches(node)
        objective = objective or {}
        if 'op' in objective:
            self.set_operation(objective['op'])
        self._context = (node, list(upperMidi), deepcopy(bodySummary))
        if self.cursor == 0:
            self._begin(node, upperMidi, bodySummary)
        internal = self._compiled[self.cursor]
        event = {key: value for key, value in internal.items() if not key.startswith('_')}
        if internal['_cadence'] and not event['rest']:
            event['midi'] = self._chord_pitch(event['midi'], node)
        if event['tie'] and (self._last_was_rest or self._last_note != event['midi']):
            event['tie'] = False
        if event['rest']:
            self._last_was_rest = True
        else:
            self._last_note, self._last_was_rest = event['midi'], False
            if len(self._anchor['relativeMidi']) < 2 and self._phrase_number == 1:
                self._anchor['relativeMidi'].append(event['midi'] - self._register(self.current_plan))
            pcs = {definition['root'], *definition['pcs']}
            if internal['_cadence']:
                self._debt = None
            elif event['midi'] % 12 not in pcs:
                if self._debt is None:
                    self._debt = dict(sincePhrase=self._phrase_id, agePhrases=0, midi=event['midi'],
                                      resolution=self.current_plan['resolution'])
                else:
                    self._debt['midi'] = event['midi']
        self.history.append(dict(event, operation=self._phrase_operation, node=node))
        del self.history[:-64]
        self.cursor = (self.cursor + 1) % len(self._compiled)
        if self.cursor == 0 and self._debt is not None:
            self._debt['agePhrases'] += 1
        return event

    def snapshot(self):
        recent = deepcopy(self.history[-16:])
        pitched = [event['midi'] for event in recent if not event['rest']]
        summary = dict(noteCount=len(pitched), restCount=sum(event['rest'] for event in recent),
                       tieCount=sum(event['tie'] for event in recent),
                       midiRange=[min(pitched), max(pitched)] if pitched else None,
                       intervals=[b - a for a, b in zip(pitched, pitched[1:])],
                       observedDirection=(pitched[-1] - pitched[0]) if len(pitched) > 1 else 0,
                       rhythmBeats=[event['beats'] for event in recent],
                       gateRatios=[event['gateRatio'] for event in recent],
                       articulation=dict(Counter(event['articulation'] for event in recent)),
                       registerShift=self.current_plan['registerShift'], contour=self.current_plan['contour'])
        preview = [dict(step) for step in self._compiled[self.cursor:self.cursor + 8]] if self.cursor else []
        pending_preview = []
        if self.pending_plan is not None and self._context is not None:
            node, upper, body = self._context
            pending_preview = self._compose(self.pending_plan, node, body, self.operation, self._phrase_number + 1)[0][:8]
        clean = lambda events: [{key: value for key, value in event.items() if not key.startswith('_')} for event in events]
        return dict(currentPlan=deepcopy(self.current_plan), pendingPlan=deepcopy(self.pending_plan),
                    anchor=deepcopy(self._anchor), sourceCellMemory=deepcopy(self._source), recentEvents=recent,
                    summary=summary, materialPreview=dict(current=clean(preview), pending=clean(pending_preview)),
                    currentPhraseId=self._phrase_id if self.mode == 'phrase' else self.piece['id']+':sequence',
                    pendingTension=deepcopy(self._debt), mode=self.mode,
                    sequence=self.sequencer.snapshot())
