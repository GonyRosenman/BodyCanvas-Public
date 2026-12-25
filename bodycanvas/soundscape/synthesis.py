"""Continuing, source-clock CPU instruments. No score, clock, or model decisions.

All native processors are constructed once and primed to the contract maximum.
The oscillator bank uses finite MIDI glides and integrates frequency into phase;
neither a new plan nor a chord target resets an oscillator or an effect return.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import math
import time
from pathlib import Path

import numpy as np
from numba import njit
from scipy.signal import lfilter

from .contract import BLOCK, NEUTRAL, PALETTES, SR, STEMS, TARGETS, TICK
from .lead_profiles import LeadProfile
from .body_dsp import BodyDSP, BODY_TARGETS
from .effects import EffectsRack

SURGE_PATH = ('C:/Program Files/Common Files/VST3/Surge Synth Team/'
              'Surge XT.vst3/Contents/x86_64-win/Surge XT.vst3')
HEADROOM = .65
MASTER_CEILING = 10 ** (-2. / 20.)


def _stereo(x, pan):
    angle = (np.clip(pan, -1., 1.) + 1.) * (np.pi / 4)
    return np.stack((x * np.cos(angle), x * np.sin(angle)), axis=1)


@njit(cache=False)
def _integrate(frequencies, phases):
    """The scalar accumulation order remains identical across call partitions."""
    result = np.empty_like(frequencies)
    for oscillator in range(frequencies.shape[1]):
        phase = phases[oscillator]
        for sample in range(len(frequencies)):
            phase = (phase + frequencies[sample, oscillator] / SR) % 1.
            result[sample, oscillator] = phase
        phases[oscillator] = phase
    return result


@njit(cache=False)
def _slew(value, target, frames, step):
    result = np.empty(frames)
    for i in range(frames):
        value += min(step, max(-step, target - value))
        result[i] = value
    return result, value


@njit(cache=False)
def _protect_gain(stereo, current):
    """Linked zero-lookahead peak protection; exact state across partitions."""
    gains = np.empty(len(stereo))
    release = 1. - math.exp(-1. / (.08 * SR))
    for i in range(len(stereo)):
        peak = max(abs(stereo[i, 0]), abs(stereo[i, 1]))
        target = MASTER_CEILING / peak if peak > MASTER_CEILING else 1.
        if target < current:
            current = target
        else:
            current += release * (1. - current)
            if current > target:
                current = target
        gains[i] = current
    return gains, current


class _PitchVoice:
    def __init__(self, identity, rng):
        self.identity = identity
        self.current = 48.
        self.origin = self.target = self.current
        self.start = self.duration = 0
        self.curve = 'smoothstep'
        self.gate = False
        self.envelope = 0.
        # Unrelated random companion phases can nearly cancel the fundamental
        # for seconds at small detune. Seed the voice phase, then use small
        # deliberate offsets around its stronger central oscillator.
        self.phases = (float(rng.uniform()) + np.array([-.023, 0., .029])) % 1.
        self.drift_phase = rng.uniform(0, 2 * np.pi, 3)
        self.drift_rate = rng.uniform(.045, .105, 3)

    def midi_at(self, sample):
        if not self.duration:
            return np.asarray(sample) * 0. + self.target
        u = np.clip((np.asarray(sample) - self.start) / self.duration, 0., 1.)
        if self.curve == 'smoothstep':
            u = u * u * (3 - 2 * u)
        return self.origin + (self.target - self.origin) * u

    def set_target(self, event):
        sample = event['sample']
        # An interrupted glide starts at the reached value, not its old goal.
        self.origin = float(self.midi_at(sample))
        self.start = sample
        self.target = float(event['targetMidi'])
        self.duration = int(event['durationSamples'])
        self.curve = event['curve']
        if self.curve not in ('linear', 'smoothstep') or self.duration < 0:
            raise ValueError('Invalid pitch glide')
        if not math.isfinite(self.target) or not 0 <= self.target <= 127:
            raise ValueError('Invalid pitch target')
        self.gate = bool(event['gate'])
        self.current = float(self.midi_at(sample))

    def render(self, start, frames, brightness, detune, motion, pan, bass=False):
        samples = start + np.arange(frames)
        midi = self.midi_at(samples)
        drift = .65 * np.sin(samples[:, None] / SR * 2 * np.pi *
                             self.drift_rate + self.drift_phase)
        cents = np.array([-1., 0., 1.]) * (detune if not bass else .8)
        frequency = 440 * 2 ** ((np.asarray(midi)[:, None] - 69 +
                                 (cents + drift) / 100) / 12)
        phases = _integrate(frequency, self.phases)
        amp, self.envelope = _slew(self.envelope, float(self.gate), frames,
                                   1 / (SR * (.09 if self.gate else .32)))
        result = np.zeros((frames, 2))
        # A centered fundamental plus quieter companions keeps all chord tones
        # present without replacing them with a broad unison cloud.
        for u, weight in enumerate((.48, 1., .48)):
            x = np.zeros(frames)
            for partial in range(1, 5 if bass else 10):
                slope = 2.65 - 1.15 * brightness
                component = np.sin(2 * np.pi * partial * phases[:, u])
                component *= frequency[:, u] * partial < SR * .44
                x += component / partial ** slope
            if bass:
                x *= .105
            else:
                x *= .052 * (1 + .06 * motion *
                               np.sin(samples / SR * 2 * np.pi * .13 + self.identity))
            x *= amp * weight
            voice_pan = .03 * (u - 1) if bass else (self.identity - 1.5) * .32 + (u - 1) * .12
            result += _stereo(x, np.clip(voice_pan + pan * (.18 if bass else .38), -.9, .9))
        self.current = float(self.midi_at(start + frames))
        return result

    def readback(self, sample):
        return dict(voiceId=self.identity, currentMidi=self.current,
                    targetMidi=self.target, phase=self.phases.tolist(), gate=self.gate,
                    amplitude=self.envelope, glide=dict(startSample=self.start,
                    durationSamples=self.duration, originMidi=self.origin,
                    curve=self.curve, complete=sample >= self.start + self.duration))


class _NoteVoice:
    """A finite excitation with continuing phase/filter/noise/release state."""
    def __init__(self, event, seed):
        self.event = dict(event)
        self.off = None
        self.rng = np.random.default_rng(seed)
        self.phase = self.rng.uniform(0, 1, 12)
        self.filter_state = 0.
        self.noise_state = 0.
        self.last_envelope = 0.
        self.weights = None

    def release(self, sample):
        if self.off is None:
            self.off = sample

    def render(self, start, frames, weights, brightness, cutoff, pan, motion):
        event = self.event
        age = (start + np.arange(frames) - event['sample']) / SR
        frequency = 440 * 2 ** ((event['midi'] - 69) / 12)
        role = event['role']
        release = .55 if role == 'material' else .24
        attack = .006
        envelope = np.minimum(1., age / attack)
        if self.off is not None:
            envelope *= np.exp(-np.maximum(0., start + np.arange(frames) - self.off) / (SR * release))
        self.last_envelope = float(envelope[-1])
        x = np.zeros(frames)
        if role in ('kick', 'snare', 'hat'):
            noise = self.rng.standard_normal(frames)
            if role == 'kick':
                freq = 46 + 118 * np.exp(-age / .019)
                phases = _integrate(freq[:, None], self.phase[:1])[:, 0]
                x = (np.sin(2 * np.pi * phases) * np.exp(-age / .13) +
                     .07 * noise * np.exp(-age / .004)) * .55
            else:
                # A retained high-pass state, rather than a fresh filter per call.
                low, zi = lfilter([.12], [1., -.88], noise, zi=[self.noise_state])
                self.noise_state = float(zi[0])
                noise -= low
                if role == 'snare':
                    x = (.29 * noise + .16 * np.sin(2 * np.pi * 183 * age)) * np.exp(-age / .065)
                else:
                    metal = sum(np.sin(2 * np.pi * f * age) for f in (3181, 4367, 5939)) / 3
                    x = (.15 * noise + .06 * metal) * np.exp(-age / .028)
        elif role == 'bass':
            phases = _integrate(np.full((frames, 1), frequency), self.phase[:1])[:, 0]
            x = .12 * (np.sin(2 * np.pi * phases) + .22 * np.sin(4 * np.pi * phases))
        else:
            # Each palette is a distinct excitation/spectral mechanism. Blending
            # weights changes timbre without retriggering any held note.
            for kind, weight in weights.items():
                if not np.any(np.asarray(weight) > 0):
                    continue
                if kind in ('glass', 'metal', 'plucked'):
                    ratios = ((1., 2.756, 5.404, 8.933) if kind == 'glass' else
                              (1., 1.4142, 2.713, 4.823) if kind == 'metal' else (1., 2., 3., 4., 5., 6.))
                    sound = np.zeros(frames)
                    for i, ratio in enumerate(ratios):
                        if frequency * ratio >= SR * .44:
                            continue
                        decay = (1.9 if kind == 'glass' else 1.1 if kind == 'metal' else 1.5) / ratio ** .65
                        sound += np.sin(2 * np.pi * frequency * ratio * age + self.phase[i]) * np.exp(-age / decay) * (.3 + .7 * brightness) ** i / (i + 1) ** 1.3
                    if kind == 'plucked':
                        sound += .09 * self.rng.standard_normal(frames) * np.exp(-age / .012)
                elif kind == 'electric':
                    index = (1 + 3 * brightness) * np.exp(-age / .28)
                    sound = np.sin(2 * np.pi * frequency * age + index * np.sin(2 * np.pi * frequency * 2 * age)) * np.exp(-age / 2.4)
                else:
                    sound = np.zeros(frames)
                    for h in range(1, 13):
                        if frequency * h >= SR * .44:
                            break
                        amplitude = 1 / h ** (2.6 - 1.2 * brightness)
                        if kind == 'reed':
                            amplitude *= 1. if h % 2 else .14
                        elif kind == 'choir':
                            formant = sum(np.exp(-((frequency * h - f) / width) ** 2) for f, width in ((650, 220), (1150, 320), (2700, 480)))
                            amplitude *= .2 + 2.4 * formant
                        elif kind == 'bowed':
                            amplitude *= 1 + .28 * np.sin(age * 2 * np.pi * 4.6 + h * .3)
                        sound += amplitude * np.sin(2 * np.pi * frequency * h * age + self.phase[h - 1] + (.03 if kind == 'bowed' else .005) * np.sin(age * 2 * np.pi * 5.1))
                    if kind == 'bowed':
                        sound *= 1 - np.exp(-age / .16)
                x += weight * .15 * sound
            # Retained lowpass responds to the declared lead cutoff even for the
            # model-free lead route; it never filters a pre-rendered future note.
            coefficient = -math.expm1(-2 * math.pi * cutoff / SR)
            x, zi = lfilter([coefficient], [1., coefficient - 1.], x,
                           zi=[self.filter_state])
            self.filter_state = float(zi[0])
        x *= envelope * event['velocity']
        return _stereo(x, np.clip(event['pan'] + pan * .35, -.95, .95))

    def finished(self, end):
        role = self.event['role']
        # Zero-input natural tails have a fixed, event-local upper bound.
        natural = 1. if role in ('kick', 'snare', 'hat') else None
        return ((natural is not None and end - self.event['sample'] > natural * SR) or
                (self.off is not None and end - self.off > 5 * SR))


class Synth:
    """Execute exactly the supplied BlockPlan, retaining all instrument state."""
    def __init__(self, piece):
        initialized=time.perf_counter()
        import pedalboard as pb
        # Compile on private dummy state before a clocked performance begins.
        # No instrument phase, random stream or future source sample is touched.
        _integrate(np.zeros((1,3)),np.zeros(3))
        _slew(0.,0.,1,.001)
        _protect_gain(np.zeros((1,2)),1.)
        self.piece = dict(piece)
        self.sample = 0
        self.closed = False
        self.preview_stop = None
        self.master_gain = 1.
        self.master_min_gain = 1.
        self.master_reduced_samples = 0
        self.seed = int(piece['seed'])
        self.voices = [_PitchVoice(i, np.random.default_rng(self.seed + 1009 * i)) for i in range(5)]
        self.notes = {}
        self.lead_notes = {}
        self.controls = np.asarray(NEUTRAL, dtype=float)
        self.targets = {}
        self.send = 0.
        self.send_target = 0.
        self.gains = {name: float(piece.get('baseGains', {}).get(name, 1.)) for name in STEMS}
        if any(not math.isfinite(v) or v < 0 for v in self.gains.values()):
            raise ValueError('Invalid stem gain')
        self.palette = list(piece.get('palette', ['warm', 'glass']))
        if not self.palette or any(name not in PALETTES for name in self.palette):
            raise ValueError('Unregistered palette')
        self.texture = np.asarray(piece.get('initialTexture', [.4, .5, .4, .3, .3, .3]), float)
        self.initial_texture = self.texture.copy()
        self.effective_targets = {}
        self.weights = {kind: 1 / len(self.palette) for kind in self.palette}
        self.body_dsp = BodyDSP(self.weights)
        self._body_native_tick = None
        self.surge = pb.load_plugin(SURGE_PATH)
        for scene in ('a', 'b'):
            setattr(self.surge, scene + '_osc_drift', 0.)
            setattr(self.surge, scene + '_noise_mute', True)
            for oscillator in (1, 2, 3):
                setattr(self.surge, f'{scene}_osc_{oscillator}_retrigger', True)
        self.lead_profile = LeadProfile(self.surge, piece)
        self._glide_values = []
        for text in self.lead_profile._parameters['a_portamento'].valid_values:
            amount, unit = text.split()
            if unit not in ('ms', 's'):
                raise ValueError('Unknown qualified Surge portamento unit')
            self._glide_values.append((float(amount) / (1000. if unit == 'ms' else 1.), text))
        self._glide_cache = {}
        self.lead_profile_state = None
        self._last_cutoff = 1800.
        self.surge([], duration=(BLOCK + .25) / SR, sample_rate=SR, num_channels=2,
                   buffer_size=BLOCK, reset=True)
        self.effects = EffectsRack(float(piece['bpm']))
        binary = Path(SURGE_PATH)
        self.plugin_info = dict(pedalboard=importlib.metadata.version('pedalboard'),
                                surgePath=SURGE_PATH,
                                surgeSha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                                primeFrames=BLOCK, resetDuringStream=False,
                                playMode=str(self.surge.a_play_mode),
                                leadProfile=self.lead_profile.readback,
                                initializationSeconds=time.perf_counter()-initialized,
                                filterType=str(self.surge.a_filter_1_type),
                                filterResonancePercent=float(self.surge.a_filter_1_resonance),
                                portamento=str(self.surge.a_portamento),
                                deterministicParameters={key: (float(getattr(self.surge, key))
                                  if 'osc_drift' in key else bool(getattr(self.surge, key)))
                                  for key in self.surge.parameters
                                  if 'retrigger' in key or 'osc_drift' in key or 'noise_mute' in key})

    def _settings(self, scalar):
        if 'totalFrames' in scalar:
            value = scalar['totalFrames']
            if type(value) is not int or value <= 0:
                raise ValueError('Invalid authored preview stop')
            self.preview_stop = value
        if 'textureCurrent' in scalar:
            value = np.asarray(scalar['textureCurrent'], float)
            if value.shape != (6,) or not np.isfinite(value).all():
                raise ValueError('Invalid texture')
            self.texture = np.clip(value, 0, 1)
        if 'paletteWeights' in scalar:
            weights = scalar['paletteWeights']
            if any(k not in PALETTES or not math.isfinite(v) or v < 0 for k, v in weights.items()):
                raise ValueError('Invalid palette weights')
            total = sum(weights.values())
            if total > 0:
                self.weights = {key: value / total for key, value in weights.items()}
        if scalar.get('orchestration') is not None:
            self.body_dsp.set_orchestration(scalar['orchestration'])
        self.targets.update({key: value for key, value in scalar.items() if key in TARGETS})
        self.targets.update(scalar.get('targets', {}))
        self.body_dsp.set_targets(self.targets)

    def _control(self, control):
        value = np.asarray(control['values'], dtype=float)
        if value.shape != (8,) or not np.isfinite(value).all():
            raise ValueError('Invalid synthesis controls')
        self.controls = value
        metadata = {}
        if 'available' in control:
            available = control['available']
            if not isinstance(available, list) or len(available) != 8 or any(type(v) is not bool for v in available):
                raise ValueError('Invalid synthesis availability')
            metadata['available'] = list(available)
        if 'stale' in control:
            if type(control['stale']) is not bool:
                raise ValueError('Invalid synthesis stale flag')
            metadata['stale'] = control['stale']
        if 'epoch' in control:
            if type(control['epoch']) is not int or control['epoch'] < 0:
                raise ValueError('Invalid synthesis epoch')
            metadata['epoch'] = control['epoch']
        if 'instrumentFeatures' in control:
            metadata['instrumentFeatures'] = control['instrumentFeatures']
        for key, value in control.get('targets', {}).items():
            if key not in TARGETS or not math.isfinite(value) or not TARGETS[key][0] <= value <= TARGETS[key][1]:
                raise ValueError('Unregistered synthesis target')
            self.targets[key] = float(value)
        self.body_dsp.set_targets(self.targets, metadata)

    def _note(self, event):
        identity, role = event['id'], event['role']
        if role == 'overlay':
            if event['on']:
                effect = event['owner'].split(':')[-1]
                self.effects.fire(effect, identity, event['sample'],
                    velocity=event['velocity'], duration_samples=event['durationSamples'])
            else:
                self.effects.release(identity, event['sample'])
            return None
        if role == 'lead':
            if event['on']:
                if identity in self.lead_notes:
                    raise ValueError('Repeated active lead ID')
                self.lead_notes[identity] = dict(event)
                if 'glideSeconds' in event:
                    seconds = event['glideSeconds']
                    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or not 0 <= seconds <= 2.:
                        raise ValueError('Invalid lead glide duration')
                    # Select an actual available unit-bearing Surge value;
                    # never interpret its normalized raw parameter as seconds.
                    if seconds not in self._glide_cache:
                        self._glide_cache[seconds] = min(self._glide_values, key=lambda pair: abs(pair[0]-seconds))[1]
                    self.lead_profile._set('a_portamento', self._glide_cache[seconds])
                return bytes([0x90, event['midi'], max(1, round(event['velocity'] * 105))])
            old = self.lead_notes.pop(identity, None)
            # A same-pitch overlap still owns a gate: only the final held ID
            # releases it, otherwise a stale off would truncate the new note.
            if old and not any(note['midi'] == old['midi'] for note in self.lead_notes.values()):
                return bytes([0x80, old['midi'], 0])
        elif event['on']:
            if identity in self.notes:
                raise ValueError('Repeated active note ID')
            if len(self.notes) >= 96:
                raise ValueError('Synthesis voice budget exceeded')
            digest = hashlib.sha256(f'{self.seed}:{identity}:{role}'.encode()).digest()
            self.notes[identity] = _NoteVoice(event, int.from_bytes(digest[:8], 'little'))
        elif identity in self.notes:
            self.notes[identity].release(event['sample'])
        return None

    def _render(self, start, frames, midi):
        stems = {name: np.zeros((frames, 2)) for name in STEMS}
        activation, bright, space, grain, tension, motion = self.texture
        if not self.body_dsp.enabled:
            self.lead_profile_state = self.lead_profile.update(self.controls)
        opening = float(self.controls[1])
        delta = self.texture - self.initial_texture
        brightness = float(np.clip(self.targets.get('pad.brightness', .2 + .45 * bright + .25 * opening) + .6 * delta[1], 0., 1.))
        detune = float(np.clip(self.targets.get('pad.detuneCents', 3 + 4 * opening) + 3. * delta[4], 2., 12.))
        pan = float(self.targets.get('stereo.pan', self.controls[4] * .5))
        cutoff = float(np.clip(self.targets.get('lead.cutoffHz', 500 * 8 ** bright) * math.exp(2. * delta[1]), 250., 6000.))
        excitation_gain = 2 ** (.7 * delta[0])
        material_brightness = float(np.clip(brightness + .3 * delta[3] + .2 * delta[4], 0., 1.))
        lanes, weights, roles = None, self.weights, None
        if self.body_dsp.enabled:
            self.body_dsp.target[4] = cutoff
            if self._body_native_tick != start // TICK:
                # Engine2 orchestration uses the registered router as the sole
                # continuous body instrument. Keep old CORE8 family gestures
                # only for the non-orchestrated legacy synthesis API.
                native_controls = np.asarray(NEUTRAL) if self.body_dsp.orchestrated else self.controls
                self.lead_profile.update(native_controls)
                commands = self.body_dsp.native_commands(self.lead_profile.id, native_controls, start)
                for key, value in commands.items():
                    self.lead_profile._set(key, value)
                self._last_cutoff = commands['a_filter_1_cutoff']
                self._body_native_tick = start // TICK
            self.lead_profile_state = self.lead_profile.summary
            lanes, weights, roles = self.body_dsp.advance(frames, cutoff, self.weights)
        for voice in self.voices[:4]:
            stems['harmony'] += voice.render(start, frames, brightness, detune, motion, pan)
        # PitchTarget bass is authoritative; explicit bass notes can articulate
        # it but never add a second simultaneous low fundamental.
        pitched_bass = self.voices[4].render(start, frames, brightness * .5, 0., motion, pan, True)
        stems['bass'] += pitched_bass
        cutoff = max(250., min(6000., cutoff))
        if not self.body_dsp.enabled and cutoff != self._last_cutoff:
            self.surge.a_filter_1_cutoff = cutoff
            self._last_cutoff = cutoff
        # The native float duration is truncated to integer samples. Quotients
        # at an integer boundary can become n-1 even after a Python-double ULP
        # adjustment (7 and216 are witnessed examples). A quarter-sample guard
        # stays strictly in [n,n+1) through the native float conversion, yielding
        # exactly n samples. No PCM is padded, dropped, or rendered ahead.
        duration = (frames + .25) / SR
        lead = self.surge([(message, 0.) for message in midi], duration=duration,
                          sample_rate=SR, num_channels=2, buffer_size=BLOCK,
                          reset=False).T.astype(np.float64)
        if lead.shape != (frames, 2):
            raise RuntimeError(f'Surge returned {lead.shape} for {frames} frames')
        balance = (np.clip(pan * .55, -.8, .8) + 1.) * np.pi / 4
        # The measured single-note mono patch is much quieter than the earlier
        # five-note poly qualification. This fixed trim puts it alongside the
        # harmonic/material buses; piece.baseGains still owns arrangement gain.
        stems['focus'] += lead * (.95 * self.lead_profile.gain) * np.array([np.cos(balance), np.sin(balance)]) * np.sqrt(2.)
        for identity, note in list(self.notes.items()):
            role = note.event['role']
            if role == 'bass' and (self.voices[4].gate or self.voices[4].envelope > .001):
                if note.finished(start + frames):
                    self.notes.pop(identity)
                continue
            stem = ('drums' if role in ('kick', 'snare', 'hat') else
                    'focus' if role == 'lead' else role)
            sound = note.render(start, frames, weights, material_brightness, cutoff, pan, motion)
            stems[stem] += sound
            if note.finished(start + frames):
                self.notes.pop(identity)
        self.send_target = float(np.clip(self.targets.get('fx.spaceSend', .06 + .22 * space) * math.exp(1.6 * delta[2]), 0., .35))
        ramp, self.send = _slew(self.send, self.send_target, frames, .35 / (.04 * SR))
        for name in ('harmony', 'focus', 'material'):
            if lanes is not None:
                stems[name] = self.body_dsp.process(name, stems[name], lanes)
            stems[name] *= excitation_gain
        if roles is not None:
            for i, name in enumerate(STEMS):
                if name not in ('space', 'overlay'):
                    stems[name] *= roles[:, i, None]
        # The dry stem gains also set their contribution into space. A muted
        # instrument therefore creates neither direct sound nor new wet input.
        direct = sum(stems[name] * self.gains[name] for name in STEMS if name not in ('space', 'overlay'))
        wobble = float(np.clip(self.targets.get('fx.wobbleDepth', .06 + .18 * motion) + .22 * delta[5], 0., .4))
        self.effects.set_targets({**self.targets, 'fx.wobbleDepth': wobble})
        self.effective_targets = {'pad.brightness': brightness, 'pad.detuneCents': detune,
            'lead.cutoffHz': cutoff, 'fx.spaceSend': self.send_target,
            'fx.wobbleDepth': wobble, 'stereo.pan': pan,
            'material.brightness': material_brightness, 'excitationGain': excitation_gain}
        if self.body_dsp.enabled:
            self.effective_targets.update(self.body_dsp.readback['effectiveTargets'])
            self.effective_targets['lead.cutoffHz'] = self._last_cutoff
            self.effective_targets['body.spectralCutoffHz'] = float(lanes[-1, 3])
        returns = self.effects.process(direct, start, ramp)
        stems['space'] += returns['space']
        stems['overlay'] += returns['overlay']
        self.effective_targets.update({key: value for key, value in self.effects.targets.items()
                                       if key != 'fx.wobbleDepth'})
        if roles is not None:
            stems['space'] *= roles[:, STEMS.index('space'), None]
            stems['overlay'] *= roles[:, STEMS.index('overlay'), None]
        # Captured audio has separate return ownership and never changes
        # harmony, dry instruments or the continuing global send.
        startfade = np.minimum(1., (start + np.arange(frames)) / (.012 * SR))
        # This authored finite-preview stop is known before playback. It never
        # depends on future movement or on a full-track audio measurement.
        if self.preview_stop is not None:
            startfade *= np.clip((self.preview_stop - 1 - (start + np.arange(frames))) / (.8 * SR), 0., 1.)
        for name in STEMS:
            stems[name] *= self.gains[name] * HEADROOM * startfade[:, None]
        return stems

    def process(self, plan):
        if self.closed:
            raise RuntimeError('Synth is closed')
        start, frames = plan['startSample'], plan['frames']
        if start != self.sample or type(frames) is not int or not 1 <= frames <= BLOCK:
            raise ValueError('Synthesis requires sequential spans of 1..1024 frames')
        end = start + frames
        self._settings(plan.get('scalarAtStart', {}))
        controls, pitches, notes = {}, {}, {}
        for control in plan['controls']:
            at = start + control['offset']
            if not start <= at < end:
                raise ValueError('Control outside plan')
            controls.setdefault(at, []).append(control)
        for event in plan['pitchTargets']:
            if not start <= event['sample'] < end or not 0 <= event['voiceId'] < 5:
                raise ValueError('Pitch outside plan')
            pitches.setdefault(event['sample'], []).append(event)
        for event in plan['notes']:
            if not start <= event['sample'] < end:
                raise ValueError('Note outside plan')
            if event['role'] not in ('lead', 'bass', 'material', 'kick', 'snare', 'hat', 'overlay'):
                raise ValueError('Invalid note role')
            notes.setdefault(event['sample'], []).append(event)
        boundaries = {start, end, *controls, *pitches, *notes}
        if self.body_dsp.enabled or any(any(key in c.get('targets', {}) for key in BODY_TARGETS)
                                       for c in plan['controls']):
            boundaries.update(range((start // TICK + 1) * TICK, end, TICK))
        boundaries = sorted(boundaries)
        stems = {name: np.zeros((frames, 2)) for name in STEMS}
        for at, stop in zip(boundaries, boundaries[1:]):
            for control in controls.get(at, []):
                self._control(control)
            for pitch in pitches.get(at, []):
                self.voices[pitch['voiceId']].set_target(pitch)
            midi = [message for event in notes.get(at, [])
                    if (message := self._note(event)) is not None]
            part = self._render(at, stop - at, midi)
            for name in STEMS:
                stems[name][at - start:stop - start] = part[name]
        self.sample = end
        mix = sum(stems.values())
        if mix.shape != (frames, 2) or not np.isfinite(mix).all():
            raise RuntimeError('Invalid synthesized PCM')
        drive = np.abs(mix)
        for stem in stems.values():
            drive = np.maximum(drive, np.abs(stem))
        gain, self.master_gain = _protect_gain(drive, self.master_gain)
        self.master_min_gain = min(self.master_min_gain, float(gain.min()))
        self.master_reduced_samples += int(np.count_nonzero(gain < 1. - 1e-12))
        for name in stems:
            stems[name] *= gain[:, None]
        mix = sum(stems.values())
        return dict(mix=mix, stems=stems, readback=self.readback)

    @property
    def readback(self):
        return dict(sample=self.sample, activeVoices=len(self.notes) + len(self.lead_notes) + len(self.effects.active) +
                    sum(voice.gate for voice in self.voices),
                    pitchVoices=[voice.readback(self.sample) for voice in self.voices],
                    heldLeadIds=sorted(self.lead_notes), activeNoteIds=sorted(set(self.notes) | set(self.effects.active)),
                    paletteWeights=(self.body_dsp.readback['orchestration']['effectivePaletteWeights']
                        if self.body_dsp.orchestrated else dict(self.weights)), fixedHeadroom=HEADROOM,
                    bodyInstrument=self.body_dsp.readback,
                    leadProfile=self.lead_profile_state,
                    masterProtection=dict(ceiling=MASTER_CEILING, gain=self.master_gain,
                        minimumGain=self.master_min_gain, reducedSamples=self.master_reduced_samples,
                        lookaheadSamples=0, linkedStereo=True, releaseSeconds=.08,
                        follows='mix and isolated stem peaks'),
                    effectiveTargets=dict(self.effective_targets),
                    fxInfo=dict(sendCurrent=self.send, sendTarget=self.send_target,
                                maxBlock=BLOCK,
                                **self.effects.readback),
                    pluginPins=self.plugin_info)

    def close(self):
        if not self.closed:
            self.notes.clear()
            self.lead_notes.clear()
            self.lead_profile = None
            self.surge = None
            self.effects = None
            self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
