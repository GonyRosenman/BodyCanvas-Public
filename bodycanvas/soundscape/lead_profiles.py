"""Qualified fixed Surge lead families; source-clock controls, no music choices.

Configuration and modulation are promoted from the actual native OWNER100
eight-second fixtures. Synth owns the plugin, cutoff target, final1024-frame
prime, MIDI, sample clock and lifetime. This helper owns neither clock nor MIDI.
"""
from __future__ import annotations

import importlib.metadata
import math

from .contract import BLOCK, SR

TARGET_FIXTURE_RMS_DBFS = -25.45787572323263
PALETTE_PROFILES = {
    'warm': 'pulse_ladder', 'bowed': 'pulse_ladder',
    'glass': 'feedback_sine', 'choir': 'feedback_sine',
    'metal': 'fm2_reed', 'electric': 'fm2_reed',
    'plucked': 'modern_lantern', 'reed': 'modern_lantern',
}
PROFILES = {
    'pulse_ladder': dict(
        oscillator='Classic', filter='LP Vintage Ladder', resonance=36.,
        parameters={'a_osc_1_shape': -100., 'a_osc_1_width_1': 28.,
                    'a_osc_1_width_2': 50., 'a_osc_1_sub_mix': 0.,
                    'a_osc_1_sync': '0.00 semitones',
                    'a_osc_1_unison_voices': '1 voice'},
        attack=.009, decay=.26, sustain=78., release=.19,
        fixtureRmsDbfs=-32.6220443228079,
        fixturePcmSha256='b07571c96e27dcb0f5c60a5a5683960cc60e4a4a4fb840a22784985afedad73a'),
    'feedback_sine': dict(
        oscillator='Sine', filter='LP 12 dB', resonance=20.,
        parameters={'a_osc_1_shape': 'Wave 1 (TX 1)',
                    'a_osc_1_feedback': 45.,
                    'a_osc_1_behavior': 'Same as FM2/3',
                    'a_osc_1_low_cut': 30., 'a_osc_1_high_cut': 12000.,
                    'a_osc_1_unison_voices': '1 voice'},
        attack=.012, decay=.35, sustain=82., release=.22,
        fixtureRmsDbfs=-19.27759948319929,
        fixturePcmSha256='96857ae0e73dc24054c5efa7f16166f497479cce8c2b68cc03463bb993588346'),
    'fm2_reed': dict(
        oscillator='FM2', filter='LP 12 dB', resonance=24.,
        parameters={'a_osc_1_m1_amount': 28., 'a_osc_1_m1_ratio': 'C : 2',
                    'a_osc_1_m2_amount': 12., 'a_osc_1_m2_ratio': 'C : 3',
                    'a_osc_1_m1_2_offset': 0., 'a_osc_1_m1_2_phase': 0.,
                    'a_osc_1_feedback': 8.},
        attack=.008, decay=.28, sustain=74., release=.19,
        fixtureRmsDbfs=-18.93392227321486,
        fixturePcmSha256='88cd117dd9bd16ad43e0889057d492c292d17f52de33acbd7f24a9569128cc43'),
    'modern_lantern': dict(
        oscillator='Modern', filter='BP 12 dB', resonance=28.,
        parameters={'a_osc_1_sawtooth': 25., 'a_osc_1_pulse': 45.,
                    'a_osc_1_triangle': 80., 'a_osc_1_width': 35.,
                    'a_osc_1_sync': '0.00 semitones',
                    'a_osc_1_unison_voices': '1 voice'},
        attack=.018, decay=.32, sustain=84., release=.3,
        fixtureRmsDbfs=-33.89887483683076,
        fixturePcmSha256='b32af989c3e6811606631f49150218182423b366306f9b2948fbbfac1fe6060f'),
}


def _stable(plugin):
    for scene in ('a', 'b'):
        setattr(plugin, scene + '_osc_drift', 0.)
        setattr(plugin, scene + '_noise_mute', True)
        for oscillator in (1, 2, 3):
            setattr(plugin, f'{scene}_osc_{oscillator}_retrigger', True)


def _time_value(plugin, key, target):
    def seconds(value):
        amount, unit = value.split()
        return float(amount) / (1000 if unit == 'ms' else 1)
    return min(plugin.parameters[key].valid_values,
               key=lambda value: abs(seconds(value) - target))


class LeadProfile:
    def __init__(self, plugin, piece):
        self.plugin = plugin
        self.id = PALETTE_PROFILES[piece['palette'][0]]
        profile = PROFILES[self.id]
        self.gain = 10 ** ((TARGET_FIXTURE_RMS_DBFS - profile['fixtureRmsDbfs']) / 20)
        self._last = {}
        self._keys = set()
        self._body = None
        _stable(plugin)
        plugin.a_osc_1_type = profile['oscillator']
        # Surge applies the type in DSP. Before this owned silent block the
        # live descriptors still describe Classic. All configuration precedes
        # actual MIDI. Synth performs the final1024-frame prime after us.
        plugin([], duration=(BLOCK + .25) / SR, sample_rate=SR,
               num_channels=2, buffer_size=BLOCK, reset=True)
        # Qualified against installed Pedalboard0.9.22 _pedalboard.py. These
        # are only this newly owned Python instance's descriptor caches.
        plugin.__python_parameter_cache__ = {}
        plugin.__python_to_cpp_names__ = {}
        self._parameters = plugin.parameters
        for key, value in profile['parameters'].items():
            self._set(key, value)
        _stable(plugin)
        self._set('a_play_mode', 'Mono (single trigger & fingered portamento)')
        self._set('a_portamento', _time_value(plugin, 'a_portamento', .12))
        self._set('a_filter_1_type', profile['filter'])
        self._set('a_filter_1_resonance', profile['resonance'])
        self._set('a_filter_1_cutoff', 1800.)
        for name in ('attack', 'decay', 'release'):
            key = 'a_amp_eg_' + name
            self._set(key, _time_value(plugin, key, profile[name]))
        self._set('a_amp_eg_sustain', profile['sustain'])
        self._keys.update(('a_osc_1_type', 'a_filter_2_type', 'a_filter_configuration'))
        self._keys.update(f'{scene}_osc_{oscillator}_retrigger'
                          for scene in ('a', 'b') for oscillator in (1, 2, 3))
        self._keys.update(f'{scene}_{key}' for scene in ('a', 'b')
                          for key in ('osc_drift', 'noise_mute'))
        self._versions = dict(pedalboard=importlib.metadata.version('pedalboard'),
                              qualifiedPedalboard='0.9.22', qualifiedSurge='1.3.4',
                              profileRevision='owner100-lead/1')

    def _set(self, key, value):
        if key in self._last and self._last[key] == value:
            return
        if key not in self._parameters:
            raise ValueError('Qualified native lead parameter is unavailable: ' + key)
        setattr(self.plugin, key, value)
        self._last[key] = value
        self._keys.add(key)

    def update(self, controls):
        if len(controls) != 8 or any(isinstance(v, bool) or not math.isfinite(float(v)) for v in controls):
            raise ValueError('LeadProfile requires eight finite body controls')
        movement, opening = float(controls[0]), float(controls[1])
        if not 0 <= movement <= 1 or not 0 <= opening <= 1:
            raise ValueError('Lead movement/opening controls must be in0..1')
        # Exact bounded mappings from the actual8-second native qualification.
        # No source clock, callback time, target choice or new wire is inferred.
        if self.id == 'pulse_ladder':
            self._set('a_osc_1_width_1', 20 + 55 * opening)
        elif self.id == 'feedback_sine':
            self._set('a_osc_1_feedback', 30 + 35 * movement)
        elif self.id == 'fm2_reed':
            self._set('a_osc_1_m1_amount', 22 + 24 * opening)
            self._set('a_osc_1_m2_amount', 8 + 18 * movement)
        elif self.id == 'modern_lantern':
            self._set('a_osc_1_width', 20 + 45 * opening)
            self._set('a_osc_1_triangle', 50 + 30 * movement)
        self._body = [float(value) for value in controls]
        return self.summary

    @property
    def summary(self):
        """Cached commands only: safe for each span; actual reads use readback."""
        return dict(id=self.id, gain=self.gain,
                    bodyValues=None if self._body is None else list(self._body),
                    commandedParameters=dict(self._last))

    @property
    def readback(self):
        parameters = self._parameters
        actual = {key: dict(stringValue=str(parameters[key].string_value),
                            rawValue=float(parameters[key].raw_value))
                  for key in sorted(self._keys)}
        profile = PROFILES[self.id]
        return dict(id=self.id, gain=self.gain, versions=dict(self._versions),
                    bodyValues=self._body, configuredParameters=actual,
                    filterType=str(parameters['a_filter_1_type'].string_value),
                    resonancePercent=float(self.plugin.a_filter_1_resonance),
                    calibration=dict(fixtureRmsDbfs=profile['fixtureRmsDbfs'],
                      targetRmsDbfs=TARGET_FIXTURE_RMS_DBFS,
                      fixturePcmSha256=profile['fixturePcmSha256'],
                      meaning='Fixed calibration from the prior synthetic qualification fixture; never recomputed from a performance'),
                    typeApplyPrimeFrames=BLOCK, finalPrimeOwner='Synth',
                    parameterUpdates='Only changed values; supplied source-clock controls; no owned clock')
