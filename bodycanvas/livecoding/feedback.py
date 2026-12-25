"""Declared diagnostic selection for musical decisions; raw snapshots stay intact.

This is deliberately not lossless. The runtime/admission and exact audit archive
keep the original snapshot. Only repetitive diagnostic detail is omitted from
the model's view; values are never rounded, synthesized or moved between clocks.
"""
from copy import deepcopy
import hashlib
import json

VERSION = 'bodycanvas.musical-feedback/1'
SCHEMA_FIELDS = ('score', 'binding', 'eventBinding', 'instrument', 'coupling',
                 'pad', 'trajectory', 'armTrajectory')
DIAGNOSTIC_FIELDS = {'candidates', 'runnerUp', 'oscillatorIds', 'orderedIntervals',
                     'legacyAnchor', 'legacyRegister', 'topLoadings'}


def decision_view(snapshot):
    if snapshot.get('schema') != 'bodycanvas.livecoding-snapshot/1':
        raise ValueError('musical_feedback_requires_livecoding_snapshot')
    view = deepcopy(snapshot)
    omitted = []

    def remove(value, key, path):
        if key in value:
            del value[key]
            omitted.append(path + '/' + key)

    def diagnostics(value, path):
        if isinstance(value, dict):
            for key in list(value):
                if key in DIAGNOSTIC_FIELDS:
                    remove(value, key, path)
                else:
                    diagnostics(value[key], path + '/' + key)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                diagnostics(item, path + '/' + str(i))

    caps = view.get('capabilities', {})
    for key in SCHEMA_FIELDS:
        remove(caps, key, '/capabilities')
    if 'sustainedVoicing' in caps:
        remove(caps['sustainedVoicing'], 'settings', '/capabilities/sustainedVoicing')
    # Keep current physical evidence, availability, calibration state and events.
    # Historical samples retain their numerical values, gates and source clocks.
    for i, item in enumerate(view.get('body', {}).get('recent', [])):
        for key in ('events', 'recentEvents', 'motion'):
            remove(item, key, '/body/recent/' + str(i))
    actual = view.get('music', {}).get('actual')
    if actual is not None:
        diagnostics(actual, '/music/actual')
    for i, receipt in enumerate(view.get('music', {}).get('execution', [])):
        # Current/editable and actually active programs remain separate above.
        # Rejection reasons and compilation/queue/deadline facts remain here.
        remove(receipt, 'edits', '/music/execution/' + str(i))
    view['feedbackView'] = dict(version=VERSION,
        meaning='Selected diagnostic view, not the full raw snapshot. The output '
        'JSON schema still defines all executable fields and parameter limits. '
        'Current program, actual active program, pending commands, body values '
        'and clocks remain distinct. Exhaustive candidate alternatives, node '
        'identifiers and repeated historical metadata are omitted, not evidence '
        'of their absence. Original full input is retained for validation/audit. '
        'Execution requests are not measured audibility.',
        omittedDiagnosticCategories=['capability object schemas duplicated in output schema',
            'historical body event/availability/calibration copies',
            'alternative pitch/voicing candidates and oscillator identifiers',
            'past admission edit copies; current/active/pending programs remain'])
    encode=lambda x: json.dumps(x,sort_keys=True,allow_nan=False,separators=(',',':')).encode()
    original=encode(snapshot);selected=encode(view)
    return view, dict(version=VERSION,originalCompactBytes=len(original),
        selectedCompactBytes=len(selected),originalCompactSha256=hashlib.sha256(original).hexdigest(),
        selectedCompactSha256=hashlib.sha256(selected).hexdigest(),omittedPaths=omitted,
        ceiling='Selection changes model feedback, not the retained raw snapshot, output schema or original admission guards.')
