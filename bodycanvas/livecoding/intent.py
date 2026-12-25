"""Closed musical intents bound to one immutable originating request.

The model still chooses every edit and every word. The host adds only trusted
correlation fields, then invokes the existing full decision validator/compiler.
The caller must retain this codec alongside its OWNED call and save exact raw
intent bytes separately. This codec never receives a latest/current snapshot,
performs native admission, or converts invalid output into a hold.
"""
from dataclasses import dataclass
import hashlib
import json

from .contract import schema as decision_schema, validate as validate_decision
from ..soundscape.delta import check

CODEC_VERSION = 'bodycanvas.livecoding-intent/1'
ATTACHED_FIELDS = ('schema', 'sessionId', 'requestId', 'cutoffSample', 'sceneRevision')
INTENT_FIELDS = ('edits', 'rationale', 'nextMemory')


def _bytes(value):
    # Match the existing saved snapshot/decision serialization and request hash.
    return json.dumps(value, sort_keys=True, allow_nan=False).encode('utf-8')


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate_intent_field:' + key)
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('nonfinite_intent_number:' + value)


@dataclass(frozen=True, slots=True, init=False)
class BoundIntent:
    """An immutable request binding; schema()/metadata return independent copies.

    Raw intents carry no request IDs. Association of raw output with this owned
    call is the transport's responsibility, not something inferable from prose.
    All identity/scene/age/cancellation/source-end checks remain caller-owned.
    """

    snapshot_bytes: bytes
    full_schema_bytes: bytes
    schema_bytes: bytes
    _attached_bytes: bytes

    def __init__(self, snapshot):
        if not isinstance(snapshot, dict):
            raise ValueError('intent_snapshot_must_be_object')
        frozen = _bytes(snapshot)
        original = json.loads(frozen)
        full = decision_schema(original)
        properties = full['properties']
        # Fail closed if a future full protocol changes its nonmusical fields:
        # an unknown required field must not be silently guessed or omitted.
        if set(properties) != set(ATTACHED_FIELDS + INTENT_FIELDS):
            raise ValueError('unsupported_full_decision_fields')
        attached = {}
        for key in ATTACHED_FIELDS:
            if key == 'schema':
                versions = properties[key].get('enum', [])
                if len(versions) != 1:
                    raise ValueError('ambiguous_full_decision_version')
                value = versions[0]
            else:
                if key not in original:
                    raise ValueError('missing_intent_snapshot_field:' + key)
                value = original[key]
            check(value, properties[key], 'binding.' + key)
            attached[key] = value
        intent_properties = {key: properties[key] for key in INTENT_FIELDS}
        # Derive all edit operations, parameter choices and limits verbatim from
        # the executable full schema; only the two requested prose caps change.
        for key, limit in (('rationale', 96), ('nextMemory', 240)):
            intent_properties[key] = dict(intent_properties[key],
                                          maxLength=min(limit, intent_properties[key].get('maxLength', limit)))
        compact = dict(type='object', properties=intent_properties,
                       required=list(INTENT_FIELDS), additionalProperties=False)
        object.__setattr__(self, 'snapshot_bytes', frozen)
        object.__setattr__(self, 'full_schema_bytes', _bytes(full))
        object.__setattr__(self, 'schema_bytes', _bytes(compact))
        object.__setattr__(self, '_attached_bytes', _bytes(attached))

    def schema(self):
        return json.loads(self.schema_bytes)

    def instructions(self):
        fields=self.schema()['properties']
        return ('\n\nCompact intent format: return edits, rationale and nextMemory only. '
                'The transport supplies correlation headers; musical edit authority is unchanged. '
                'Use a complete short sentence for rationale, preferably40–70 characters, '
                f"within its {fields['rationale']['maxLength']}-character limit. "
                'Use one complete strategic sentence for nextMemory, preferably80–160 characters, '
                f"within its {fields['nextMemory']['maxLength']}-character limit. "
                'Remember the musical direction or next intention; do not repeat the receipt, '
                'cursor, pitch and timestamp inventory already supplied in the snapshot. '
                'Distinguish proposed changes from confirmed execution when relevant. '
                'Finish each sentence; do not fill the available character budget. '
                'A legal empty edits array remains your choice.')

    @property
    def metadata(self):
        return dict(codecVersion=CODEC_VERSION,
                    originalSnapshotSha256=_sha(self.snapshot_bytes),
                    originalSnapshotBytes=len(self.snapshot_bytes),
                    originalFullSchemaSha256=_sha(self.full_schema_bytes),
                    intentSchemaSha256=_sha(self.schema_bytes),
                    attachedFields=json.loads(self._attached_bytes))

    def attach(self, raw):
        """Validate exactly one raw intent, attach frozen headers, fully validate.

        Accept exact JSON bytes/text or an already parsed dict. Bytes/text reject
        duplicate keys, nonfinite constants, trailing documents and malformed
        JSON. Invalid/overlong prose, unknown fields/operations or forbidden
        edits raise; no truncation, repair, action removal or fallback occurs.
        The returned full envelope is a new independent JSON object.
        """
        if isinstance(raw, (bytes, str)):
            intent = json.loads(raw, object_pairs_hook=_unique_object,
                                parse_constant=_invalid_constant)
        elif isinstance(raw, dict):
            intent = raw
        else:
            raise ValueError('intent_must_be_json_object')
        check(intent, self.schema(), 'intent')
        # Freeze parsed content only after its exact raw shape was accepted.
        intent = json.loads(_bytes(intent))
        envelope = dict(json.loads(self._attached_bytes), **intent)
        check(envelope, json.loads(self.full_schema_bytes))
        return validate_decision(envelope, json.loads(self.snapshot_bytes))
