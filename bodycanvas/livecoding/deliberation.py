"""Causal request eligibility, independent of model transport and admission.

Observe only evidence already available on the running source/audio clock. Keep
one dirty aggregate, never a queue of snapshots. The caller builds its latest
full snapshot only when dispatching, and retains every scene/source/deadline/
validation guard. No timer, musical choice, provider call or runtime wiring lives
here. Initial commissioning remains caller-owned.
"""
from collections import Counter
from math import isfinite


class CoalescedDeliberation:
    def __init__(self, scene_revision, *, baseline_cutoff=0.0):
        self.scene_revision = scene_revision
        self.cutoff_seconds = baseline_cutoff
        self._baseline = baseline_cutoff
        self._dispatched_scene = scene_revision
        self._inflight = None
        self._cancellation_requested = set()
        self._events = set()
        self._cycles = set()
        self._counts = Counter()
        self._latest = {}
        self._first_at = None
        self._last_at = None
        self._ignored = Counter()
        self._check_time(baseline_cutoff)

    @staticmethod
    def _check_time(value):
        if type(value) not in (int, float) or not isfinite(value) or value < 0:
            raise ValueError('invalid_deliberation_clock')

    def _accept_time(self, at):
        if type(at) not in (int, float) or not isfinite(at) or at < 0:
            self._ignored['invalid_time'] += 1
            return False
        if at > self.cutoff_seconds:
            # Do not remember or queue this future item. A caller may present it
            # again after its actual time arrives; it is not evidence yet.
            self._ignored['future'] += 1
            return False
        return True

    def _record(self, reason, at, evidence):
        if at <= self._baseline:
            self._ignored['baseline'] += 1
            return
        self._counts[reason] += 1
        self._latest[reason] = evidence
        self._first_at = at if self._first_at is None else min(self._first_at, at)
        self._last_at = at if self._last_at is None else max(self._last_at, at)

    def observe(self, cutoff_seconds, scene_revision, *, physical_events=(), music_receipts=()):
        """Coalesce fresh physical transitions and completed-cycle boundaries.

        Physical identity is (id, phase); onset/release/tracking-loss are all
        evidence. Browser ``cycle > 0`` receipts mark an actually reached boundary
        completing the previous cycle, provided ``at <= cutoff``. Cycle zero is
        startup, not a new review. ``event.fired``/note receipts can describe
        scheduled future attacks, so they are not completion markers here.
        No body-frame/CV jitter or declared program change triggers a request.
        """
        self._check_time(cutoff_seconds)
        if cutoff_seconds < self.cutoff_seconds:
            raise ValueError('deliberation_clock_regressed')
        self.cutoff_seconds = cutoff_seconds
        self.scene_revision = scene_revision
        for event in physical_events:
            ident, phase, kind = event.get('id'), event.get('phase'), event.get('kind')
            if not all(isinstance(v, str) and v for v in (ident, phase, kind)):
                self._ignored['invalid_event'] += 1
                continue
            at = event.get('time')
            if not self._accept_time(at):
                continue
            key = (ident, phase)
            if key in self._events:
                self._ignored['duplicate_event'] += 1
                continue
            self._events.add(key)
            self._record('physical:' + kind + ':' + phase, at,
                         dict(id=ident, kind=kind, phase=phase, at=at))
        for receipt in music_receipts:
            if receipt.get('kind') != 'cycle':
                continue
            cycle = receipt.get('cycle')
            if type(cycle) is not int or cycle <= 0:
                self._ignored['initial_or_invalid_cycle'] += 1
                continue
            at = receipt.get('at')
            if not self._accept_time(at):
                continue
            key = (receipt.get('revision'), cycle)
            if key in self._cycles:
                self._ignored['duplicate_cycle'] += 1
                continue
            self._cycles.add(key)
            self._record('completed_musical_cycle', at,
                         dict(revision=key[0], completedCycle=cycle - 1,
                              boundaryCycle=cycle, at=at))
        return self.audit()

    def audit(self):
        """JSON-saveable aggregate; no snapshot or stale intermediate state."""
        count = sum(self._counts.values())
        return dict(cutoffSeconds=self.cutoff_seconds, sceneRevision=self.scene_revision,
                    inflightRequestId=self._inflight,
                    evidenceCounts=dict(sorted(self._counts.items())),
                    latestEvidence={k: dict(v) for k, v in sorted(self._latest.items())},
                    firstEvidenceAt=self._first_at, lastEvidenceAt=self._last_at,
                    evidenceCount=count, coalescedEvidenceCount=max(0, count - 1),
                    ignoredEvidenceCounts=dict(sorted(self._ignored.items())))

    def evaluate(self, *, pending_request_id=None, admission_open=True):
        """Report eligibility without consuming dirty evidence.

        Caller-owned pending work also blocks dispatch. A scene mismatch asks
        for cancellation even when launching is closed; a replacement becomes
        eligible only after matching settlement. Each cancellation signal is
        emitted once per pending ID/current scene; callers must send it when
        returned. ``admission_open`` must reflect
        the caller's unchanged source-end/launch guard, never a forecast here.
        """
        pending = self._inflight or pending_request_id
        scene_changed = self.scene_revision != self._dispatched_scene
        reasons = (['scene_changed'] if scene_changed else []) + sorted(self._counts)
        cancel = None
        if scene_changed and pending:
            key = (pending, self.scene_revision)
            if key not in self._cancellation_requested:
                cancel = pending
                self._cancellation_requested.add(key)
        return dict(**self.audit(), request=bool(admission_open and not pending and reasons),
                    cancelRequestId=cancel,
                    reasons=reasons, admissionOpen=bool(admission_open),
                    blockedByPendingRequestId=pending)

    def mark_dispatched(self, request_id):
        """Consume evidence only once the caller actually dispatches its snapshot."""
        if self._inflight is not None:
            raise RuntimeError('deliberation_already_inflight')
        if not isinstance(request_id, str) or not request_id:
            raise ValueError('invalid_deliberation_request_id')
        consumed = self.audit()
        self._inflight = request_id
        self._dispatched_scene = self.scene_revision
        self._counts.clear()
        self._latest.clear()
        self._first_at = self._last_at = None
        return dict(requestId=request_id, **consumed)

    def mark_settled(self, request_id):
        """A success, hold, rejection or failure settles only its own request ID."""
        if self._inflight is None or request_id != self._inflight:
            return False
        self._inflight = None
        return True
