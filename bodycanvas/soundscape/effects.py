"""Continuing send/returns and effects captured from already rendered audio.

No note oscillators, future audio, effect resets, or dry copies enter overlays.
Pedalboard owns the persistent room/chorus; the fractional stereo delay keeps
samplewise control smoothing so arbitrary caller partitions preserve its clock.
"""
from __future__ import annotations

import math
import numpy as np
from numba import njit

from .contract import SR, BLOCK, TICK, TARGETS

EFFECT_TARGETS = {key: TARGETS[key] for key in (
    'fx.delaySeconds', 'fx.delayFeedback', 'fx.returnCutoffHz', 'fx.reverbDamping')}


@njit(cache=False)
def _delay_filter(audio, ring, cursor, state, target):
    output = np.empty_like(audio)
    filtered = np.empty_like(audio)
    # 80ms time glide,40ms feedback/cutoff glide; always sample counted.
    atime = 1. - math.exp(-1. / (.08 * SR))
    acontrol = 1. - math.exp(-1. / (.04 * SR))
    size = len(ring)
    for i in range(len(audio)):
        state[0] += atime * (target[0] - state[0])
        state[1] += acontrol * (target[1] - state[1])
        state[2] += acontrol * (target[2] - state[2])
        coefficient = 1. - math.exp(-2. * math.pi * state[2] / SR)
        position = (cursor - state[0] * SR) % size
        first = int(position)
        frac = position - first
        for channel in range(2):
            delayed = ring[first, channel] * (1. - frac) + ring[(first + 1) % size, channel] * frac
            state[3 + channel] += coefficient * (audio[i, channel] - state[3 + channel])
            # Tone filtering precedes every return and the feedback write;
            # feedback stays below unity and has no fresh-input gain boost.
            filtered[i, channel] = state[3 + channel]
            state[5 + channel] += coefficient * (delayed - state[5 + channel])
            output[i, channel] = state[5 + channel]
            ring[cursor, channel] = filtered[i, channel] + state[1] * output[i, channel]
        cursor = (cursor + 1) % size
    return output, filtered, cursor


class EffectsRack:
    """One sequential source-clock rack. Returns contain wet audio only."""
    def __init__(self, bpm: float):
        import pedalboard as pb
        if not math.isfinite(bpm) or bpm <= 0:
            raise ValueError('Invalid effect base tempo')
        self.sample = 0
        self.targets = {'fx.delaySeconds': float(np.clip(60. / bpm * .75, .06, 1.5)),
                        'fx.delayFeedback': .34, 'fx.returnCutoffHz': 9000.,
                        'fx.reverbDamping': .48, 'fx.wobbleDepth': .1}
        self.state = np.array([self.targets['fx.delaySeconds'], .34, 9000., 0., 0., 0., 0.])
        self.ring = np.zeros((round(1.6 * SR) + 2, 2), np.float64)
        self.cursor = 0
        self.history = np.zeros((round(.25 * SR), 2), np.float64)
        self.history_cursor = 0
        self.history_frames = 0
        self.active = {}
        self.seen_ids = set()
        self.captures = []
        self.damping = .48
        self.chorus_depth = .1
        self.room = pb.Reverb(room_size=.72, damping=.48, wet_level=1., dry_level=0., width=1.)
        self.chorus = pb.Chorus(rate_hz=.23, depth=.1, centre_delay_ms=7.5, feedback=.08, mix=1.)
        self.overlay_delay = pb.Delay(delay_seconds=60. / bpm * .5, feedback=.48, mix=1.)
        self.overlay_room = pb.Reverb(room_size=.86, damping=.22, wet_level=1., dry_level=0., width=1.)
        self.overlay_chorus = pb.Chorus(rate_hz=.71, depth=.4, centre_delay_ms=12., feedback=.18, mix=1.)
        zero = np.zeros((2, BLOCK), np.float32)
        for plugin in (self.room, self.chorus, self.overlay_delay, self.overlay_room, self.overlay_chorus):
            plugin(zero, SR, reset=True)
        _delay_filter(np.zeros((1, 2)), np.zeros((2, 2)), 0,
                      np.array([.1, .1, 9000., 0., 0., 0., 0.]), np.array([.1, .1, 9000.]))

    def set_targets(self, targets):
        for key, bounds in {**EFFECT_TARGETS, 'fx.wobbleDepth': TARGETS['fx.wobbleDepth']}.items():
            if key not in targets:
                continue
            value = float(targets[key])
            if not math.isfinite(value) or not bounds[0] <= value <= bounds[1]:
                raise ValueError(f'Invalid effect target {key}')
            self.targets[key] = value

    def fire(self, effect, identity, sample, *, velocity=.6, duration_samples=None):
        if effect not in ('echo_throw', 'shimmer', 'swirl'):
            raise ValueError('Unknown captured-audio overlay')
        if sample != self.sample or identity in self.seen_ids:
            raise ValueError('Overlay requires current sample and a fresh identity')
        if sum(item['end'] > sample for item in self.active.values()) >= 2 or len(self.active) >= 4:
            raise ValueError('Captured overlay budget exceeded')
        if not math.isfinite(velocity) or not 0 <= velocity <= 1:
            raise ValueError('Invalid overlay velocity')
        duration = round(1.5 * SR) if duration_samples is None else duration_samples
        if type(duration) is not int or not 1 <= duration <= 8 * SR:
            raise ValueError('Invalid captured overlay duration')
        # Snapshot ONLY the past bus, with its real source sample range.
        clip = np.concatenate((self.history[self.history_cursor:], self.history[:self.history_cursor])).copy()
        if self.history_frames < len(clip):
            clip[:len(clip) - self.history_frames] = 0.
        clip *= np.sin(np.linspace(0., np.pi, len(clip)))[:, None] ** 2
        self.active[identity] = dict(effect=effect, clip=clip, start=sample,
            end=sample + duration, velocity=velocity)
        self.seen_ids.add(identity)
        witness = dict(id=identity, effect=effect, firedSample=sample,
            capturedStart=max(0, sample - len(clip)), capturedEnd=sample,
            capturedFrames=min(self.history_frames, len(clip)),
            capturedPeak=float(np.max(np.abs(clip))), source='previous rendered dry bus')
        self.captures.append(witness)
        return witness

    def release(self, identity, sample):
        if sample != self.sample:
            raise ValueError('Overlay release requires current source sample')
        if identity in self.active:
            self.active[identity]['end'] = min(sample, self.active[identity]['end'])

    def process(self, direct, start_sample, send):
        if start_sample != self.sample:
            raise ValueError('Effects require sequential source samples')
        direct = np.asarray(direct, dtype=np.float64)
        if direct.ndim != 2 or direct.shape[1] != 2 or not 1 <= len(direct) <= BLOCK or not np.isfinite(direct).all():
            raise ValueError('Effects require finite stereo audio,1..1024frames')
        amount = np.asarray(send, dtype=float)
        if amount.shape != (len(direct),) or not np.isfinite(amount).all() or np.any((amount < 0) | (amount > .35)):
            raise ValueError('Invalid wet input send')
        # Native parameter glides live on a fixed source-clock control grid,
        # independent of caller/event partitions. Current plugin state is kept.
        parts = {'space': [], 'overlay': []}
        offset = 0
        while offset < len(direct):
            count = min(len(direct) - offset, TICK - self.sample % TICK)
            if self.sample % TICK == 0:
                alpha = -math.expm1(-TICK / (.08 * SR))
                self.damping += alpha * (self.targets['fx.reverbDamping'] - self.damping)
                self.chorus_depth += alpha * (self.targets['fx.wobbleDepth'] - self.chorus_depth)
                self.room.damping = self.damping
                self.chorus.depth = self.chorus_depth
            value = self._process_part(direct[offset:offset + count], amount[offset:offset + count])
            for key in parts:
                parts[key].append(value[key])
            offset += count
        return {key: np.concatenate(value) for key, value in parts.items()}

    def _process_part(self, direct, amount):
        start_sample = self.sample
        target = np.array([self.targets[k] for k in ('fx.delaySeconds', 'fx.delayFeedback', 'fx.returnCutoffHz')])
        delay, filtered, self.cursor = _delay_filter(direct * amount[:, None],
            self.ring, self.cursor, self.state, target)
        wet = filtered.T.astype(np.float32)
        space = .45 * delay + (.20 * self.chorus(wet, SR, reset=False) +
                              .38 * self.room(wet, SR, reset=False)).T
        inputs = {key: np.zeros_like(direct) for key in ('echo_throw', 'shimmer', 'swirl')}
        positions = start_sample + np.arange(len(direct))
        for identity, overlay in list(self.active.items()):
            age = positions - overlay['start']
            envelope = np.minimum(1., age / (.025 * SR))
            envelope *= np.clip(1. - (positions - overlay['end']) / (.25 * SR), 0., 1.)
            loop = overlay['effect'] == 'swirl'
            if not loop:
                envelope *= age < len(overlay['clip'])
            audio = overlay['clip'][age % len(overlay['clip'])] * (envelope * overlay['velocity'])[:, None]
            key = overlay['effect']
            inputs[key] += audio
            if positions[-1] >= overlay['end'] + .25 * SR:
                self.active.pop(identity)
        result = np.zeros_like(direct)
        for key, plugin, gain in (('echo_throw', self.overlay_delay, .65),
                ('shimmer', self.overlay_room, .55), ('swirl', self.overlay_chorus, .55)):
            result += gain * plugin(inputs[key].T.astype(np.float32), SR, reset=False).T
        # Record current dry bus AFTER capture rendering, so firing can never
        # feed its own processed output back into a future capture implicitly.
        for offset in range(0, len(direct), len(self.history)):
            block = direct[offset:offset + len(self.history)]
            indices = (self.history_cursor + np.arange(len(block))) % len(self.history)
            self.history[indices] = block
            self.history_cursor = (self.history_cursor + len(block)) % len(self.history)
            self.history_frames = min(len(self.history), self.history_frames + len(block))
        self.sample += len(direct)
        return {'space': space, 'overlay': result}

    @property
    def readback(self):
        return dict(sample=self.sample, targets=dict(self.targets),
            delaySecondsCurrent=float(self.state[0]), delayFeedbackCurrent=float(self.state[1]),
            cutoffHzCurrent=float(self.state[2]), reverbDampingCurrent=self.damping,
            chorusDepthCurrent=self.chorus_depth, activeCaptureIds=sorted(self.active),
            captures=list(self.captures), historyFrames=self.history_frames,
            zeroInputTails=True, resetDuringStream=False,
            processors=['fractional stereo delay', 'wet lowpass', 'Pedalboard Reverb', 'Pedalboard Chorus'],
            overlays=['echo_throw:captured audio delay', 'shimmer:captured audio reverb',
                      'swirl:looped captured audio chorus'])
