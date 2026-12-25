"""Lossless, request-local sharing for a Director input; no runtime wiring.

Only exact JSON subtrees are shared. This changes representation, never musical
policy, capability constraints, clocks, receipts or the decision output schema.
Validation/admission must continue to use the ORIGINAL snapshot. The returned
audit metadata is separate from the model input. No files or input are mutated.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from typing import Any

FORMAT = 'bodycanvas.livecoding-context/1'
LEGEND = (
    'snapshot retains every original JSON field and value. A single-key object '
    'whose key is referenceKey names an exact value in shared; substitute that '
    'definition recursively. All definitions are inside this request and acyclic. '
    'References share data only: distinct source fields, clocks, proposed/compiled/'
    'pending/actual states and receipt claims retain their original meanings. '
    'This encoding adds no execution or audible-onset confirmation.'
)


def _bytes(value: Any) -> bytes:
    # Same JSON number/string semantics as the existing transport; whitespace is
    # omitted and object keys sorted. 1, 1.0, -0.0 and 0.0 stay distinct.
    return json.dumps(value, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _pointer(path: str, part: str | int) -> str:
    return path + '/' + str(part).replace('~', '~0').replace('/', '~1')


@dataclass(frozen=True)
class ContextProjection:
    """Exact model JSON bytes and independently saveable provenance metadata."""

    rendered: bytes
    metadata: dict[str, Any]


def project_snapshot(snapshot: dict[str, Any]) -> ContextProjection:
    """Build a deterministic, decodable model-input envelope.

    JSON roundtrip semantics apply (including tuple -> array, as in the existing
    transport). No value is rounded, dropped, summarized or inferred. Top-level
    snapshot fields remain visible. Small requests can grow by the fixed legend
    overhead; a definition is admitted only if it reduces actual envelope bytes.
    Neither the source snapshot nor any of its nested containers is mutated.
    """
    if not isinstance(snapshot, dict):
        raise ValueError('snapshot_must_be_object')
    # Pin both the existing saved-snapshot serialization and compact JSON meaning.
    original = json.dumps(snapshot, sort_keys=True, allow_nan=False).encode('utf-8')
    source = json.loads(original)
    compact = _bytes(source)
    values: dict[bytes, Any] = {}
    source_keys: set[str] = set()

    def index(value):
        if isinstance(value, (dict, list, str)):
            values[_bytes(value)] = value
        if isinstance(value, dict):
            source_keys.update(value)
            for item in value.values():
                index(item)
        elif isinstance(value, list):
            for item in value:
                index(item)

    index(source)
    ref_key = '$shared'
    while ref_key in source_keys:
        ref_key += '_'
    selected: dict[bytes, str] = {}

    def encode(value, allow_ref=True, top=False):
        key = _bytes(value) if isinstance(value, (dict, list, str)) else None
        if allow_ref and key in selected:
            return {ref_key: selected[key]}
        if isinstance(value, dict):
            return {k: encode(v, allow_ref=not top) for k, v in sorted(value.items())}
        if isinstance(value, list):
            return [encode(v) for v in value]
        return value

    def document():
        return dict(format=FORMAT, legend=LEGEND, referenceKey=ref_key,
                    shared={ident: encode(values[key], allow_ref=False)
                            for key, ident in selected.items()},
                    snapshot=encode(source, allow_ref=False, top=True))

    rendered = _bytes(document())
    while True:
        counts: Counter[bytes] = Counter()

        def count(value, allow_ref=True, top=False):
            key = _bytes(value) if isinstance(value, (dict, list, str)) else None
            if allow_ref and key in selected:
                return
            if allow_ref and key is not None:
                counts[key] += 1
            if isinstance(value, dict):
                for item in value.values():
                    count(item, allow_ref=not top)
            elif isinstance(value, list):
                for item in value:
                    count(item)

        count(source, allow_ref=False, top=True)
        for key in selected:
            count(values[key], allow_ref=False)
        ident = 's' + str(len(selected) + 1)
        ref_size = len(_bytes({ref_key: ident}))
        # New dictionary entry includes a colon and, except for the first, comma.
        entry_overhead = len(_bytes(ident)) + 1 + bool(selected)
        candidates = []
        for key, occurrences in counts.items():
            if occurrences > 1:
                size = len(_bytes(encode(values[key], allow_ref=False)))
                saving = (occurrences - 1) * size - occurrences * ref_size - entry_overhead
                if saving > 0:
                    candidates.append((saving, key))
        if not candidates:
            break
        # Canonical JSON breaks ties independently of source dictionary order.
        _, key = min(candidates, key=lambda item: (-item[0], item[1]))
        selected[key] = ident
        candidate = _bytes(document())
        if len(candidate) >= len(rendered):
            raise AssertionError('non_saving_definition')
        rendered = candidate

    doc = json.loads(rendered)
    paths: dict[str, list[str]] = {ident: [] for ident in selected.values()}

    def audit(value, path=''):
        if isinstance(value, dict):
            if set(value) == {ref_key}:
                ident = value[ref_key]
                paths[ident].append(path)
                audit(doc['shared'][ident], path)
            else:
                for key, item in value.items():
                    audit(item, _pointer(path, key))
        elif isinstance(value, list):
            for i, item in enumerate(value):
                audit(item, _pointer(path, i))

    audit(doc['snapshot'])
    metadata = dict(
        format=FORMAT, sourceSerialization='json.dumps(sort_keys=True,allow_nan=False)',
        sourceSha256=_sha(original), sourceBytes=len(original),
        sourceCompactSha256=_sha(compact), sourceCompactBytes=len(compact),
        renderedPromptSha256=_sha(rendered), renderedBytes=len(rendered),
        referenceKey=ref_key,
        definitions={ident: dict(sourcePaths=paths[ident], valueSha256=_sha(key))
                     for key, ident in selected.items()})
    return ContextProjection(rendered=rendered, metadata=metadata)


def decode_projection(rendered: bytes | str | dict[str, Any]) -> dict[str, Any]:
    """Expand the envelope, rejecting dangling references and cyclic definitions.

    Each occurrence becomes an independent JSON container, just as parsing the
    original request would produce; references introduce no mutable aliasing.
    """
    doc = json.loads(rendered) if isinstance(rendered, (bytes, str)) else rendered
    if not isinstance(doc, dict) or doc.get('format') != FORMAT:
        raise ValueError('unknown_context_format')
    ref_key, shared = doc.get('referenceKey'), doc.get('shared')
    if not isinstance(ref_key, str) or not isinstance(shared, dict):
        raise ValueError('invalid_context_definitions')

    def expand(value, active=frozenset()):
        if isinstance(value, dict):
            if ref_key in value:
                ident = value[ref_key]
                if len(value) != 1 or not isinstance(ident, str) or ident not in shared:
                    raise ValueError('invalid_context_reference')
                if ident in active:
                    raise ValueError('cyclic_context_reference')
                return expand(shared[ident], active | {ident})
            return {key: expand(item, active) for key, item in value.items()}
        if isinstance(value, list):
            return [expand(item, active) for item in value]
        return value

    # Validate even unreachable definitions, so the whole envelope is acyclic.
    for ident in shared:
        expand(shared[ident], frozenset({ident}))
    result = expand(doc.get('snapshot'))
    if not isinstance(result, dict):
        raise ValueError('snapshot_must_be_object')
    return result
