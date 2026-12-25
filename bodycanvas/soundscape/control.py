"""Original-observation control, bounded mappings and commissioned body actions.

The render pole runs at 100 Hz; evidence and detector dwell run only on unique
original observations. Nothing here owns musical transport or applies actions.
"""
from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path

from . import contract as C

_GAP = round(.30 * C.SR)
_RETIRE = round(.75 * C.SR)
_BODY_FIELDS = ('id', 'originalFrame', 'capturedSample', 'receivedSample', 'epoch',
                'values', 'available', 'support', 'measuredSample')
_ACTION_FIELDS = ('id', 'owner', 'kind', 'payload', 'earliestSample', 'quantize',
                  'contextRevision', 'expectedHarmonyRevision')
_PROMISE_FIELDS = ('id', 'condition', 'epoch', 'contextRevision', 'armedSample',
                   'expiresSample', 'actions', 'state')
_SOURCE_FIELDS = ('id', 'sourceSize', 'source', 'prepared', 'preparedSha256', 'rows',
                  'start', 'end', 'origin', 'duration', 'video', 'videoOffset',
                  'videoRecordedSha256', 'join', 'sourceFrames')


def _integer(v, minimum=0):
    return type(v) is int and v >= minimum


def _supported(frame, name):
    if not frame['available'][name]:
        return False
    if name in ('energy', 'opening') and frame['support']['movingPose'] < 4:
        return False
    return name != 'opening' or frame['support']['arms'] >= 1


def _validate_frame(frame):
    C.closed(frame, _BODY_FIELDS, 'BodyFrame')
    if not isinstance(frame['id'], str) or not frame['id']:
        raise ValueError('BodyFrame id')
    if not all(_integer(frame[k]) for k in ('originalFrame', 'capturedSample', 'receivedSample', 'epoch')):
        raise ValueError('BodyFrame clock/identity')
    for key in ('values', 'available', 'measuredSample'):
        C.closed(frame[key], C.NAMES, key)
    C.closed(frame['support'], ('movingPose', 'arms', 'wrists'), 'support')
    if not all(_integer(v) for v in frame['support'].values()):
        raise ValueError('support count')
    for name in C.NAMES:
        valid, value, measured = frame['available'][name], frame['values'][name], frame['measuredSample'][name]
        if type(valid) is not bool:
            raise ValueError('availability must be boolean')
        lo = -1 if name in ('pan', 'lean', 'face_pan') else 0
        if valid:
            if not C.number(value, lo, 1) or not _integer(measured) or measured > frame['capturedSample']:
                raise ValueError('invalid measurement')
        elif value is not None or measured is not None:
            raise ValueError('unavailable measurement must be null')
    return deepcopy(frame)


class ControlTape:
    """Validated selected source; observations are exposed only by tick eligibility."""

    def __init__(self, spec):
        C.closed(spec, _SOURCE_FIELDS, 'SourceSpec')
        if not _integer(spec['id'], 1) or spec['id'] > 6 or not _integer(spec['rows'], 1):
            raise ValueError('source id/rows')
        size = spec['sourceSize']
        if not isinstance(size, list) or len(size) != 2 or not all(_integer(v, 1) for v in size):
            raise ValueError('sourceSize')
        if not all(C.number(spec[k], 0) for k in ('start', 'end', 'origin', 'duration')) or spec['duration'] != 90:
            raise ValueError('source times')
        if not spec['start'] <= spec['origin'] < spec['end']:
            raise ValueError('source origin/bounds')
        C.closed(spec['sourceFrames'], ('first', 'last'), 'sourceFrames')
        if not all(_integer(v) for v in spec['sourceFrames'].values()):
            raise ValueError('source frame range')
        from ..recording import native_path
        from ..protocol import Observation
        from ..tracking import Tracker
        from ..audio_motion import quantities
        root = Path(__file__).resolve().parents[2]
        calibration = json.loads((root / 'research/AUDIO100_CALIBRATION.json').read_text(encoding='utf-8'))
        if calibration.get('freeze') is not True or calibration['conditionBank'] != C.DETECTORS:
            raise ValueError('calibration is not frozen for this detector bank')
        calibrated = next(s for s in calibration['sources'] if s['sourceId'] == spec['id'])
        if size != calibrated['sourceSize']:
            raise ValueError('sourceSize differs from frozen calibration')
        path = native_path(spec['prepared'])
        if not path.is_absolute():
            path = root / path
        if C.sha256(path) != spec['preparedSha256']:
            raise ValueError('prepared source hash mismatch')
        tracker, frames, motion_frames, seen = Tracker(), [], [], set()
        count, first_time, previous_time = 0, None, None
        for line in path.read_text(encoding='utf-8').splitlines():
            record = json.loads(line)
            count += 1
            obs = Observation.from_record(record, width=size[0], height=size[1], source=spec['source'])
            if not _integer(obs.frame):
                raise ValueError('invalid original frame id')
            if not spec['start'] <= obs.time < spec['end']:
                raise ValueError('observation outside selected source bounds')
            if obs.frame in seen:
                continue
            if previous_time is not None and obs.time <= previous_time:
                raise ValueError('non-increasing original observation clock')
            seen.add(obs.frame)
            previous_time = obs.time
            if first_time is None:
                first_time = obs.time
            signals = tracker.update(obs)
            q = quantities(signals)
            moving = [signals.pose[i] for i in (11, 12, 13, 14, 15, 16, 23, 24) if i < len(signals.pose)]
            captured = C.sample_for_time(obs.time - spec['origin'])
            frames.append(dict(id=f"s{spec['id']:02d}:f{obs.frame}", originalFrame=obs.frame,
                               capturedSample=captured, receivedSample=captured, epoch=signals.epoch,
                               values=dict(zip(C.NAMES, q)), available=dict(zip(C.NAMES, (v is not None for v in q))),
                               support=dict(movingPose=sum(p is not None and not p.reset for p in moving),
                                            arms=sum(signals.features[k]['value'] is not None for k in ('left_arm_extension', 'right_arm_extension')),
                                            wrists=sum(i < len(signals.pose) and signals.pose[i] is not None for i in (15, 16))),
                               measuredSample={n: captured if v is not None else None for n, v in zip(C.NAMES, q)}))
            motion_frames.append(dict(id=frames[-1]['id'], originalFrame=obs.frame,
                capturedSample=captured, receivedSample=captured, epoch=signals.epoch,
                points={str(i): [obs.pose[i].x*obs.aspect, obs.pose[i].y]
                    if i < len(obs.pose) and obs.pose[i].available else None
                    for i in (11,12,13,14,15,16,23,24)}))
        if count != spec['rows'] or not frames or first_time != spec['origin']:
            raise ValueError('source rows/origin mismatch')
        if (frames[0]['originalFrame'], frames[-1]['originalFrame']) != (spec['sourceFrames']['first'], spec['sourceFrames']['last']):
            raise ValueError('source frame endpoints mismatch')
        self.spec = deepcopy(spec)
        self._initialize(frames, spec['duration'], motion_frames)

    @classmethod
    def from_frames(cls, frames, duration=90, motion_frames=None):
        """Fixture/live-adapter seam using exact, nullable BodyFrame dictionaries."""
        obj = cls.__new__(cls)
        obj.spec = None
        obj._initialize(frames, duration, motion_frames)
        return obj

    def _initialize(self, frames, duration, motion_frames=None):
        if not C.number(duration, 0) or duration == 0:
            raise ValueError('duration')
        self.duration = duration
        self.frames, seen = [], set()
        for row in frames:
            frame = _validate_frame(row)
            identity = frame['originalFrame']
            if identity in seen:
                continue
            if self.frames and frame['capturedSample'] <= self.frames[-1]['capturedSample']:
                raise ValueError('non-increasing captured clock')
            if frame['capturedSample'] >= C.sample_for_time(duration):
                raise ValueError('observation outside duration')
            seen.add(identity)
            self.frames.append(frame)
        from .instrument import MotionFeatures, validate_motion_frame, POINT_IDS
        self.motion_features = MotionFeatures()
        self.motion_frames = []
        self._motion_by_frame = {}
        original = {f['originalFrame']: f for f in self.frames}
        for raw in motion_frames or []:
            motion = validate_motion_frame(raw)
            body = original.get(motion['originalFrame'])
            if body is None or any(motion[k] != body[k] for k in ('id','capturedSample','receivedSample','epoch')):
                raise ValueError('MotionFrame does not match its original BodyFrame')
            if motion['originalFrame'] in self._motion_by_frame:
                continue
            self._motion_by_frame[motion['originalFrame']] = motion
            self.motion_frames.append(motion)
        self._release_order = sorted(self.frames, key=lambda f: (max(f['capturedSample'], f['receivedSample']), f['capturedSample']))
        self.history = []
        self.latest_frame = None
        self._cursor, self._next_sample = 0, 0
        self._current = list(C.NEUTRAL)
        self._epoch = 0

    def tick(self, sample):
        if not _integer(sample) or sample != self._next_sample:
            raise ValueError('tick requires the next global 100Hz sample')
        self._next_sample += C.TICK
        fresh = []
        while self._cursor < len(self._release_order):
            frame = self._release_order[self._cursor]
            if max(frame['capturedSample'], frame['receivedSample']) > sample:
                break
            self._cursor += 1
            fresh.append(deepcopy(frame))
            self.history.append(deepcopy(frame))
            raw = self._motion_by_frame.get(frame['originalFrame'])
            if raw is None:
                raw = {k: frame[k] for k in ('id','originalFrame','capturedSample','receivedSample','epoch')}
                raw['points'] = {str(i): None for i in (11,12,13,14,15,16,23,24)}
            self.motion_features.ingest(raw)
            # A delayed old measurement must never overwrite a newer observation.
            if self.latest_frame is None or frame['capturedSample'] > self.latest_frame['capturedSample']:
                if frame['epoch'] != self._epoch:
                    self._current = list(C.NEUTRAL)
                self.latest_frame = deepcopy(frame)
                self._epoch = frame['epoch']
        stale = self.latest_frame is None or sample - self.latest_frame['capturedSample'] > _GAP
        available = [not stale and self.latest_frame['available'][name] for name in C.NAMES]
        target = [self.latest_frame['values'][n] if good else C.NEUTRAL[i] for i, (n, good) in enumerate(zip(C.NAMES, available))]
        dt = C.TICK / C.SR if sample else 0
        for i, good in enumerate(available):
            self._current[i] += -math.expm1(-dt / (.065 if good else .35)) * (target[i] - self._current[i])
        result = dict(sample=sample, epoch=self._epoch, renderValues=list(self._current), available=available, fresh=fresh, stale=stale)
        result['instrumentFeatures'] = self.motion_features.tick(sample, result)
        return result

    def summary(self, sample, seconds):
        if not _integer(sample) or not C.number(seconds, 0) or seconds == 0:
            raise ValueError('summary needs a consumed past cutoff and positive window')
        start = sample - C.sample_for_time(seconds)
        rows = [f for f in self.history if start <= f['capturedSample'] <= sample and max(f['capturedSample'], f['receivedSample']) <= sample]
        values = {}
        for name in C.NAMES:
            valid = [f for f in rows if _supported(f, name)]
            values[name] = dict(mean=sum(f['values'][name] for f in valid) / len(valid) if valid else None,
                                count=len(valid), supportFraction=len(valid) / len(rows) if rows else 0.,
                                lastMeasuredSample=max(f['measuredSample'][name] for f in valid) if valid else None)
        past = [f for f in self.history if max(f['capturedSample'], f['receivedSample']) <= sample]
        last = max(past, key=lambda f: f['capturedSample']) if past else None
        return dict(seconds=seconds, values=values, lastOriginalFrame=last['originalFrame'] if last else None)


class _Detector:
    def __init__(self, name, episodes):
        self.name, self.c, self.episodes = name, C.DETECTORS[name], episodes
        self.active = None
        self.onset = None
        self.last = None
        self.ready = -1
        self.sequence = 0
        self.qualified_measured = None

    def close(self, sample, reason):
        if self.active is not None:
            self.active['closedSample'], self.active['closeReason'] = sample, reason
            self.active = None
            self.onset = None

    def observe(self, frame, sample):
        if self.last is not None:
            if frame['capturedSample'] <= self.last['capturedSample']:
                return None
            if frame['epoch'] != self.last['epoch']:
                self.close(sample, 'epoch')
                self.ready = -1
            elif frame['capturedSample'] - self.last['capturedSample'] > _GAP:
                self.close((self.last['capturedSample'] + _GAP) // C.TICK * C.TICK + C.TICK, 'lost')
        self.last = frame
        if sample - frame['capturedSample'] > _GAP or not _supported(frame, self.c['field']):
            self.close(sample, 'lost')
            return None
        value = frame['values'][self.c['field']]
        high = self.c['direction'] == 'high'
        starts = value >= self.c['on'] if high else value <= self.c['on']
        releases = value <= self.c['off'] if high else value >= self.c['off']
        if self.active is not None and releases:
            self.close(sample, 'released')
            return None
        if self.active is None:
            if not starts or sample < self.ready:
                return None
            self.sequence += 1
            self.onset = frame['capturedSample']
            self.qualified_measured = None
            self.active = dict(id=f"{frame['id'].split(':')[0]}:{self.name}:e{frame['epoch']}:{self.sequence}",
                               condition=self.name, epoch=frame['epoch'], onsetSample=sample,
                               qualifiedSample=None, lastSupportSample=sample, closedSample=None,
                               closeReason=None, evidenceIds=[])
            self.episodes.append(self.active)
        ep = self.active
        ep['lastSupportSample'] = sample
        ep['evidenceIds'].append(frame['id'])
        if ep['qualifiedSample'] is None and frame['capturedSample'] - self.onset >= C.sample_for_time(self.c['dwell']):
            ep['qualifiedSample'] = sample
            self.qualified_measured = frame['capturedSample']
            self.ready = sample + C.sample_for_time(self.c['cooldown'])
            return ep
        return None

    def advance(self, sample):
        if self.last is not None and sample - self.last['capturedSample'] > _GAP:
            self.close((self.last['capturedSample'] + _GAP) // C.TICK * C.TICK + C.TICK, 'lost')


def _validate_action(action, allow_promise=False):
    C.closed(action, _ACTION_FIELDS, 'Action')
    if not all(isinstance(action[k], str) and action[k] for k in ('id', 'owner')):
        raise ValueError('action identity')
    if action['kind'] not in C.ACTION_FIELDS:
        raise ValueError('action kind')
    C.closed(action['payload'], C.ACTION_FIELDS[action['kind']], action['kind'])
    if action['quantize'] not in ('now', 'subdivision', 'beat', 'bar'):
        raise ValueError('action quantize')
    if not _integer(action['earliestSample']) or not _integer(action['contextRevision']):
        raise ValueError('action clock/context')
    if action['expectedHarmonyRevision'] is not None and not _integer(action['expectedHarmonyRevision']):
        raise ValueError('action harmony revision')
    p, kind = action['payload'], action['kind']
    if kind == 'beat.set' and (p['mode'] not in C.BEAT_MODES or not C.number(p['holdBeats'], 2, 16)):
        raise ValueError('beat payload')
    if kind == 'overlay.fire' and (p['effect'] not in C.OVERLAYS or (p['episodeId'] is not None and not isinstance(p['episodeId'], str))):
        raise ValueError('overlay payload')
    if kind == 'binding.set':
        _validate_binding(p)
    if kind == 'motif.op' and p['op'] not in C.MOTIF_OPS:
        raise ValueError('motif operation')
    if kind == 'harmony.edge' and (not isinstance(p['edgeId'], str) or not C.number(p['durationBeats'], 1, 16)):
        raise ValueError('harmony payload')
    if kind == 'texture.to' and (not isinstance(p['sixCoordinates'], list) or len(p['sixCoordinates']) != 6 or
                                not all(C.number(v, 0, 1) for v in p['sixCoordinates']) or not C.number(p['durationBeats'], 1, 16)):
        raise ValueError('texture payload')
    if kind == 'promise.arm' and not allow_promise:
        raise ValueError('nested promise actions are not event-safe')
    return deepcopy(action)


def _validate_binding(p):
    C.closed(p, C.ACTION_FIELDS['binding.set'], 'binding')
    if p['source'] not in C.NAMES or p['target'] not in ('pad.brightness','pad.detuneCents','lead.cutoffHz','arp.rateHz','fx.spaceSend','fx.wobbleDepth','stereo.pan'):
        raise ValueError('unregistered binding')
    if not C.number(p['weight'], 0, .8) or not C.number(p['lifetimeBeats'], 8, 32):
        raise ValueError('binding weight/lifetime')


class Bindings:
    """Physical episodes and one future promise; musical admission stays in Engine."""
    # These bounds concern proposals. Engine owns actual effect voices/tails.
    OVERLAY_GLOBAL_SECONDS = .35
    OVERLAY_EFFECT_SECONDS = 1.
    OVERLAY_ACTIVE_SECONDS = 1.5
    OVERLAY_CONCURRENCY = 2

    def __init__(self, piece):
        self.piece = deepcopy(piece)
        self.episodes = []
        self._detectors = {name: _Detector(name, self.episodes) for name in C.DETECTORS}
        self.pending_promise = None
        self._promise_detector = None
        self._promise_seen = set()
        self._seen_frames = set()
        self._seen_commands = set()
        self._children = set()
        self._overlay_keys = set()
        self._last_overlay = -10**15
        self._effect_last = {}
        self._overlay_until = []
        self._queued = []
        self._context = None
        self._epoch = None
        self._sample = -1
        self._serial = 0
        from .instrument import InstrumentRouter, MotionFeatures
        self.instrument_router = InstrumentRouter(piece)
        self.router = self.instrument_router
        self._fallback_features = MotionFeatures()

    def _id(self, prefix):
        self._serial += 1
        return f'{prefix}:{self._serial}'

    def _reject(self, identity, kind, state, reason):
        return [C.receipt(identity, kind, 'rejected', state['sample'], reason)]

    def _sync(self, state):
        if self._context is None:
            self._context, self._epoch = state['contextRevision'], state['epoch']
            return []
        if state['contextRevision'] != self._context or state['epoch'] != self._epoch:
            return self.cancel_context(state)
        return []

    def cancel_context(self, state):
        """Cancel only body-owned future work and retire temporary mappings."""
        sample = state['sample']
        receipts = []
        if self.pending_promise is not None and self.pending_promise['state'] == 'armed':
            self.pending_promise['state'] = 'cancelled'
            receipts.append(C.receipt(self.pending_promise['id'], 'promise.arm', 'cancelled', sample, 'context_or_epoch_changed'))
        self._promise_detector = None
        for item in self._queued:
            a = item['action']
            receipts.append(C.receipt(a['id'], a['kind'], 'cancelled', sample, 'context_or_epoch_changed', parent=a['owner']))
        self._queued = []
        preserve=(getattr(self,'preserve_instrument_on_context',False)
                  and self._epoch is not None and state['epoch']==self._epoch)
        if not preserve:self.instrument_router.cancel_context(state)
        if self._epoch is not None and state['epoch'] != self._epoch:
            for detector in self._detectors.values():
                detector.close(sample, 'epoch')
                detector.last, detector.ready = None, -1
        self._context, self._epoch = state['contextRevision'], state['epoch']
        return receipts

    def commission(self, promise, stateView):
        state = stateView
        receipts = self._sync(state)
        identity = promise.get('id', 'invalid') if isinstance(promise, dict) else 'invalid'
        try:
            if promise.get('kind') == 'promise.arm':
                _validate_action(promise, allow_promise=True)
                p = promise['payload']
                C.closed(p, C.ACTION_FIELDS['promise.arm'], 'promise.arm')
                ttl = p['ttlSeconds']
                if not C.number(ttl):
                    raise ValueError('promise TTL')
                prepared = dict(id=identity, condition=p['condition'], epoch=state['epoch'],
                                contextRevision=promise['contextRevision'], armedSample=state['sample'],
                                expiresSample=state['sample']+C.sample_for_time(max(5., min(60., ttl))),
                                actions=p['then'], state='armed')
            else:
                C.closed(promise, _PROMISE_FIELDS, 'Promise')
                prepared = deepcopy(promise)
            C.closed(prepared, _PROMISE_FIELDS, 'Promise')
            if not isinstance(identity, str) or not identity or prepared['condition'] not in C.DETECTORS or prepared['state'] != 'armed':
                raise ValueError('promise identity/condition/state')
            if not all(_integer(prepared[k]) for k in ('epoch', 'contextRevision', 'armedSample', 'expiresSample')):
                raise ValueError('promise clocks/revisions')
            if prepared['epoch'] != state['epoch'] or prepared['contextRevision'] != state['contextRevision']:
                raise ValueError('stale promise context/epoch')
            if prepared['armedSample'] != state['sample'] or not 5*C.SR <= prepared['expiresSample']-prepared['armedSample'] <= 60*C.SR:
                raise ValueError('promise arming clock/TTL')
            if not isinstance(prepared['actions'], list) or not 1 <= len(prepared['actions']) <= 4:
                raise ValueError('promise children')
            children = [_validate_action(a) for a in prepared['actions']]
            for i, child in enumerate(children):
                child.update(id=f'{identity}:{i}', owner=identity, contextRevision=state['contextRevision'])
            prepared['actions'] = children
            if identity in self._promise_seen:
                raise ValueError('duplicate promise id')
        except (ValueError, KeyError, TypeError) as exc:
            return receipts + self._reject(identity, 'promise.arm', state, str(exc))
        old = self.pending_promise
        if old is not None and old['state'] == 'armed':
            old['state'] = 'cancelled'
            receipts.append(C.receipt(old['id'], 'promise.arm', 'cancelled', state['sample'], 'replaced'))
        self._promise_seen.add(identity)
        self.pending_promise = prepared
        self._promise_detector = _Detector(prepared['condition'], [])
        receipts.append(C.receipt(identity, 'promise.arm', 'armed', state['sample']))
        return receipts

    def set_binding(self, binding, stateView):
        state = stateView
        receipts = self._sync(state)
        identity = binding.get('id', self._id('binding')) if isinstance(binding, dict) else 'invalid'
        try:
            if isinstance(binding, dict) and binding.get('kind') == 'binding.set':
                action = _validate_action(binding)
                if action['contextRevision'] != state['contextRevision']:
                    raise ValueError('stale binding context')
            else:
                _validate_binding(binding)
                action = C.action(identity, identity, 'binding.set', deepcopy(binding), state['sample'], state['contextRevision'])
            if action['id'] in self._seen_commands:
                raise ValueError('duplicate binding id')
        except (ValueError, KeyError, TypeError) as exc:
            return receipts + self._reject(identity, 'binding.set', state, str(exc))
        self._seen_commands.add(action['id'])
        self._queued.append(dict(action=action, due=state['sample'] if state['sample'] > self._sample else self._sample+C.TICK, route=True))
        return receipts + [C.receipt(action['id'], 'binding.set', 'scheduled', state['sample'])]

    def oneshot(self, episodeId, action, stateView):
        state = stateView
        receipts = self._sync(state)
        identity = action.get('id', 'invalid') if isinstance(action, dict) else 'invalid'
        try:
            prepared = _validate_action(action)
            if prepared['kind'] != 'overlay.fire' or prepared['payload']['episodeId'] != episodeId:
                raise ValueError('oneshot requires the cited episode overlay')
            if prepared['contextRevision'] != state['contextRevision']:
                raise ValueError('stale oneshot context')
            episode = next((e for e in self.episodes if e['id'] == episodeId), None)
            if episode is None or episode['qualifiedSample'] is None or episode['epoch'] != state['epoch']:
                raise ValueError('unknown/unqualified episode')
            if episode['closedSample'] is None:
                if state['sample']-episode['lastSupportSample'] > _GAP:
                    raise ValueError('stale episode')
            elif episode['closeReason'] != 'released' or not 0 <= state['sample']-episode['closedSample'] <= C.SR//2:
                raise ValueError('episode is not recently naturally released')
            reason = self._reserve_overlay(episodeId, prepared['payload']['effect'], state['sample'], identity)
            if reason is not None:
                raise ValueError(reason)
        except (ValueError, KeyError, TypeError) as exc:
            return receipts + self._reject(identity, 'overlay.fire', state, str(exc))
        sample = state['sample']
        self._queued.append(dict(action=prepared, due=sample if sample > self._sample else self._sample+C.TICK, route=False))
        return receipts + [C.receipt(identity, 'overlay.fire', 'scheduled', sample, evidence=episode['evidenceIds'])]

    def apply_binding(self, binding, stateView):
        """Commit an already-admitted atomic model route at its exact boundary."""
        prepared = _validate_action(binding)
        if prepared['kind'] != 'binding.set' or prepared['contextRevision'] != stateView['contextRevision']:
            raise ValueError('invalid immediate binding')
        if prepared['id'] in self._seen_commands:
            raise ValueError('duplicate immediate binding')
        receipts = self._sync(stateView)
        self._seen_commands.add(prepared['id'])
        self._install_route(prepared, stateView)
        return receipts + [C.receipt(prepared['id'], 'binding.set', 'applied', stateView['sample'],
                                    applied=stateView['sample'])]

    def render_targets(self, control, stateView):
        """Read current route influence without ingesting another observation."""
        return self._targets(control, stateView)

    def _reserve_overlay(self, episode_id, effect, sample, identity):
        key = (episode_id, effect)
        if key in self._overlay_keys or identity in self._seen_commands:
            return 'duplicate episode/effect'
        active = [end for end in self._overlay_until if end > sample]
        if sample-self._last_overlay < C.sample_for_time(self.OVERLAY_GLOBAL_SECONDS) or sample-self._effect_last.get(effect, -10**15) < C.sample_for_time(self.OVERLAY_EFFECT_SECONDS):
            return 'overlay cooldown'
        if len(active) >= self.OVERLAY_CONCURRENCY:
            return 'overlay concurrency'
        self._overlay_keys.add(key)
        self._seen_commands.add(identity)
        self._last_overlay, self._effect_last[effect] = sample, sample
        self._overlay_until = active + [sample+C.sample_for_time(self.OVERLAY_ACTIVE_SECONDS)]
        return None

    def _install_route(self, action, state):
        self.instrument_router.set_legacy_binding(action['payload'], state)

    def stillness_support(self, sample):
        """Read the existing detector; no second qualifier or held-tick dwell."""
        detector = self._detectors['measured_stillness']
        frame, ep = detector.last, detector.active
        available = bool(frame is not None and 0 <= sample-frame['capturedSample'] <= _GAP and _supported(frame,'energy'))
        qualified = bool(available and ep is not None and ep['qualifiedSample'] is not None)
        return dict(available=available, qualified=qualified,
            epoch=frame['epoch'] if frame is not None else (self._epoch or 0),
            episodeId=ep['id'] if ep is not None else None,
            qualifiedMeasuredSample=detector.qualified_measured if qualified else None,
            lastMeasuredSample=frame['capturedSample'] if available else None,
            support=frame['support']['movingPose'] if available else 0,
            evidenceIds=list(ep['evidenceIds']) if qualified else [])

    def _targets(self, control, state):
        features = control.get('instrumentFeatures')
        if features is None:
            features = self._fallback_features.tick(state['sample'], control, self.stillness_support(state['sample']))
        return self.instrument_router.tick(features, control, state)['targets']

    def tick(self, control, stateView):
        state = stateView
        sample = control['sample']
        if not _integer(sample) or sample < self._sample or state['sample'] != sample or state['epoch'] != control['epoch']:
            raise ValueError('binding/control/state clock or epoch mismatch')
        fields = ('sample', 'epoch', 'renderValues', 'available', 'fresh', 'stale')
        C.closed(control, (*fields, 'instrumentFeatures') if 'instrumentFeatures' in control else fields, 'ControlFrame')
        if not _integer(control['epoch']) or type(control['stale']) is not bool or not isinstance(control['fresh'], list):
            raise ValueError('ControlFrame epoch/fresh/stale')
        if not isinstance(control['renderValues'], list) or len(control['renderValues']) != len(C.NAMES):
            raise ValueError('ControlFrame renderValues')
        if not all(C.number(v, -1 if n in ('pan', 'lean', 'face_pan') else 0, 1) for n, v in zip(C.NAMES, control['renderValues'])):
            raise ValueError('ControlFrame measurement range')
        if not isinstance(control['available'], list) or len(control['available']) != len(C.NAMES) or not all(type(v) is bool for v in control['available']):
            raise ValueError('ControlFrame availability')
        receipts = self._sync(state)
        actions = []
        for item in list(self._queued):
            if sample < item['due']:
                continue
            self._queued.remove(item)
            a = item['action']
            a['earliestSample'] = max(a['earliestSample'], sample)
            if item['route']:
                self._install_route(a, state)
            actions.append(a)
        promise = self.pending_promise
        if promise is not None and promise['state'] == 'armed' and sample >= promise['expiresSample']:
            promise['state'] = 'expired'
            self._promise_detector = None
            receipts.append(C.receipt(promise['id'], 'promise.arm', 'expired', sample, 'ttl'))
        for row in control['fresh']:
            frame = _validate_frame(row)
            if max(frame['capturedSample'], frame['receivedSample']) > sample:
                raise ValueError('future fresh observation')
            if frame['originalFrame'] in self._seen_frames:
                continue
            self._seen_frames.add(frame['originalFrame'])
            for detector in self._detectors.values():
                ep = detector.observe(frame, sample)
                if ep is not None:
                    receipts.append(C.receipt(ep['id'], ep['condition'], 'qualified', sample, evidence=ep['evidenceIds']))
            promise = self.pending_promise
            if promise is None or promise['state'] != 'armed' or frame['epoch'] != promise['epoch'] or frame['capturedSample'] < promise['armedSample']:
                continue
            ep = self._promise_detector.observe(frame, sample)
            if ep is None:
                continue
            promise['state'] = 'triggered'  # Claim before preparing any child.
            receipts.append(C.receipt(promise['id'], 'promise.arm', 'qualified', sample, 'promise_triggered', evidence=ep['evidenceIds']))
            for child in promise['actions']:
                if child['id'] in self._children:
                    continue
                self._children.add(child['id'])
                child = deepcopy(child)
                child['earliestSample'] = max(child['earliestSample'], sample)
                if child['kind'] == 'overlay.fire':
                    physical = self._detectors[promise['condition']].active
                    child['payload']['episodeId'] = physical['id'] if physical else f"{promise['id']}:qualification"
                    reason = self._reserve_overlay(child['payload']['episodeId'], child['payload']['effect'], sample, child['id'])
                    if reason is not None:
                        receipts.append(C.receipt(child['id'], child['kind'], 'rejected', sample, reason,
                                                  parent=promise['id'], evidence=ep['evidenceIds']))
                        continue
                actions.append(child)
                receipts.append(C.receipt(child['id'], child['kind'], 'scheduled', sample, 'prepared_promise_child',
                                          parent=promise['id'], evidence=ep['evidenceIds']))
                if child['kind'] == 'binding.set':
                    self._install_route(child, state)
        for detector in self._detectors.values():
            detector.advance(sample)
        if self._promise_detector is not None:
            self._promise_detector.advance(sample)
        self._sample = sample
        return dict(actions=actions, receipts=receipts, targets=self._targets(control, state))
