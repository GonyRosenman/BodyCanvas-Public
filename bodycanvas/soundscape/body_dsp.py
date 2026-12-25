"""Continuing sample-clock body instrument: no evidence or pressure integration.

InstrumentRouter owns measured features, availability and pressure accumulation.
Here pressure is only a bounded physical command, dezippered like other targets.
Native commands run at Synth's global100Hz boundaries; spectral/AM state advances
at every actual sample, independent of outer process partitions.
"""
from __future__ import annotations

import math
import numpy as np
from numba import njit
from .contract import SR, PALETTES, STEMS

BODY_TARGETS = {'motion.rippleHz': (.4, 24.), 'motion.rippleDepth': (0., 1.),
                'lead.pressure': (0., 1.), 'material.morph': (0., 1.)}
_DEFAULT = (.4, 0., 0., 1., 1800.)


@njit(cache=False)
def _advance(state, targets, frames):
    lanes = np.empty((frames, 6))
    alpha = 1. - math.exp(-1. / (.02 * SR))
    phase = state[0]
    for i in range(frames):
        for j in range(5):
            state[j + 1] += alpha * (targets[j] - state[j + 1])
        phase = (phase + state[1] / SR) % 1.
        wave = math.sin(2. * math.pi * phase)
        cutoff = min(9000., max(180., state[5] * 2. **
                     (1.35 * state[2] * wave + .65 * state[3])))
        lanes[i, 0] = wave
        lanes[i, 1] = state[2]
        lanes[i, 2] = state[3]
        lanes[i, 3] = cutoff
        lanes[i, 4] = state[4]
        lanes[i, 5] = phase
    state[0] = phase
    return lanes


@njit(cache=False)
def _spectral(audio, lanes, memory, strength):
    result = np.empty_like(audio)
    for i in range(len(audio)):
        wave, depth, pressure, cutoff = lanes[i, :4]
        g = math.tan(math.pi * cutoff / SR)
        damping = 2. - 1.2 * pressure
        a1 = 1. / (1. + g * (g + damping))
        blend = strength * min(.85, .65 * depth + .45 * pressure)
        amplitude = 1. - strength * .32 * depth * (.5 + .5 * wave)
        for ch in range(2):
            v1 = a1 * (memory[ch] + g * (audio[i, ch] - memory[2 + ch]))
            v2 = memory[2 + ch] + g * v1
            memory[ch] = 2. * v1 - memory[ch]
            memory[2 + ch] = 2. * v2 - memory[2 + ch]
            result[i, ch] = ((1. - blend) * audio[i, ch] + blend * v2) * amplitude
    return result


@njit(cache=False)
def _orchestration(weights, gains, weight_target, gain_target, legacy, lanes):
    n = len(lanes)
    palettes = np.empty((n, 8))
    roles = np.empty((n, 7))
    alpha = 1. - math.exp(-1. / (.12 * SR))
    for i in range(n):
        for j in range(8):
            weights[j] += alpha * (weight_target[j] - weights[j])
            palettes[i, j] = legacy[j] * (1. - lanes[i, 4]) + weights[j] * lanes[i, 4]
        for j in range(7):
            gains[j] += alpha * (gain_target[j] - gains[j])
            roles[i, j] = gains[j]
    return palettes, roles


class BodyDSP:
    """Target execution with one shared phase and independent retained bus filters."""
    def __init__(self, weights):
        self.state = np.array((0., *_DEFAULT), dtype=float)
        self.target = np.array(_DEFAULT, dtype=float)
        self.weights = np.array([weights.get(k, 0.) for k in PALETTES], dtype=float)
        self.weight_target = self.weights.copy()
        self.effective_weights = dict(weights)
        self.roles = np.ones(7)
        self.role_target = self.roles.copy()
        self.filters = {k: np.zeros(4) for k in ('focus', 'material', 'harmony')}
        self.enabled = False
        self.orchestrated = False
        self.support = None
        self.native = {}
        self.native_sample = None
        # Compile on private dummy state before the caller's performance clock.
        lanes = _advance(self.state.copy(), self.target, 1)
        _spectral(np.zeros((1, 2)), lanes, np.zeros(4), 1.)
        _orchestration(self.weights.copy(), self.roles.copy(), self.weight_target,
                       self.role_target, self.weights, lanes)

    def set_targets(self, targets, metadata=None):
        for i, key in enumerate(BODY_TARGETS):
            if key in targets:
                value = targets[key]
                lo, hi = BODY_TARGETS[key]
                if isinstance(value, bool) or not math.isfinite(value) or not lo <= value <= hi:
                    raise ValueError('Invalid body DSP target ' + key)
                self.target[i] = float(value)
                self.enabled = True
        if metadata is not None:
            self.support = dict(metadata)

    def set_orchestration(self, value):
        if not isinstance(value, dict) or set(value) != {'paletteWeights', 'roleGains'}:
            raise ValueError('Invalid orchestration fields')
        p, g = value['paletteWeights'], value['roleGains']
        for values, length, lo, hi in ((p, 8, 0., 1.), (g, 7, .15, 1.8)):
            if not isinstance(values, (list, tuple)) or len(values) != length or any(
                    isinstance(v, bool) or not isinstance(v, (int, float)) or
                    not math.isfinite(v) or not lo <= v <= hi for v in values):
                raise ValueError('Invalid orchestration values')
        total = sum(p)
        if total <= 0:
            raise ValueError('Empty orchestration palette')
        self.weight_target = np.array(p, dtype=float) / total
        self.role_target = np.array(g, dtype=float)
        self.orchestrated = True
        self.enabled = True

    def advance(self, frames, cutoff, legacy):
        self.target[4] = cutoff
        lanes = _advance(self.state, self.target, frames)
        if self.orchestrated:
            old = np.array([legacy.get(k, 0.) for k in PALETTES])
            palettes, roles = _orchestration(self.weights, self.roles, self.weight_target,
                                              self.role_target, old, lanes)
            self.effective_weights = {k: float(palettes[-1, i]) for i, k in enumerate(PALETTES)}
            return lanes, {k: palettes[:, i] for i, k in enumerate(PALETTES)}, roles
        return lanes, legacy, None

    def process(self, stem, audio, lanes):
        return _spectral(audio, lanes, self.filters[stem], .18 if stem == 'harmony' else 1.)

    def native_commands(self, profile, controls, sample):
        """All keys are actual qualified profile parameters; no type/cache changes."""
        energy, opening = float(controls[0]), float(controls[1])
        depth, pressure = float(self.state[2]), float(self.state[3])
        wave = math.sin(2 * math.pi * float(self.state[0]))
        clip = lambda v, lo, hi: min(hi, max(lo, v))
        if profile == 'pulse_ladder':
            commands = {'a_osc_1_width_1': clip(20 + 55 * opening + 18 * depth * wave + 12 * pressure, 5, 95),
                        'a_filter_1_resonance': 36 + 20 * pressure}
        elif profile == 'feedback_sine':
            # Sine feedback is qualified in the installed -400..400% registry.
            # A18-point pressure excursion proved too weak in actual normalized
            # PCM; reach approximately unity feedback, with a bounded ceiling.
            commands = {'a_osc_1_feedback': clip(30 + 35 * energy + 32 * depth * wave + 70 * pressure, 5, 150),
                        'a_filter_1_resonance': 20 + 20 * pressure}
        elif profile == 'fm2_reed':
            commands = {'a_osc_1_m1_amount': clip(22 + 24 * opening + 28 * depth * wave + 35 * pressure, 0, 95),
                        'a_osc_1_m2_amount': clip(8 + 18 * energy + 14 * depth * wave + 20 * pressure, 0, 70),
                        'a_osc_1_feedback': 8 + 18 * pressure,
                        'a_filter_1_resonance': 24 + 20 * pressure}
        elif profile == 'modern_lantern':
            commands = {'a_osc_1_width': clip(20 + 45 * opening + 18 * depth * wave, 5, 95),
                        'a_osc_1_pulse': clip(45 + 20 * depth * wave + 35 * pressure, 5, 95),
                        'a_osc_1_triangle': clip(50 + 30 * energy - 20 * pressure, 10, 95),
                        'a_filter_1_resonance': 28 + 24 * pressure}
        else:
            raise ValueError('Unknown qualified lead family')
        base = self.target[4]
        commands['a_filter_1_cutoff'] = clip(base * 2 ** (1.35 * depth * wave + .65 * pressure), 250, 6000)
        self.native, self.native_sample = commands, int(sample)
        return commands

    @property
    def readback(self):
        keys = tuple(BODY_TARGETS)
        return dict(enabled=self.enabled, ripplePhase=float(self.state[0]),
                    rippleHz=float(self.state[1]), pressure=float(self.state[3]),
                    effectiveTargets={key: float(self.state[i + 1]) for i, key in enumerate(keys)},
                    commandedTargets={key: float(self.target[i]) for i, key in enumerate(keys)},
                    nativeParameters=dict(self.native), nativeCommandSample=self.native_sample,
                    support=self.support, pressureAccumulationOwner='InstrumentRouter',
                    orchestration=dict(enabled=self.orchestrated,
                        paletteWeights=self.weights.tolist(), roleGains=self.roles.tolist(),
                        effectivePaletteWeights=dict(self.effective_weights)))
