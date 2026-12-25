"""Common recorded encounter input for media-specific planners.

Load once, select the same case for both media, and pass only ``snapshot(t)``
to a planner. A snapshot exposes authored fiction available at elapsed source
time, never evaluator alignment or future scene descriptions/times. It does not
infer participant state or turn annotations into measured body observations.

``verify_assets=False`` explicitly checks definitions and pinned manifest only;
the default additionally checks actual prepared-landmark and video bytes. Camera
join limitations remain part of segment identity. No runner is wired here.
"""
from dataclasses import dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import re


PROXY_PROVENANCE = "authored fictional encounter proxy; not recorded dialogue or inferred participant state"
_ORIGIN = "authored-shared-encounter-proxy"
_CONTEXT_FIELDS = {"situation", "stakes", "encounterIntention", "provenance"}
_ROOT = Path(__file__).resolve().parents[1]


class EncounterValidationError(ValueError):
    """The encounter definition, clock, or pinned source is incoherent."""


def _require(condition, message):
    if not condition:
        raise EncounterValidationError(message)


def _number(value, label):
    _require(type(value) in (int, float) and math.isfinite(value), f"{label}: finite number required")
    return float(value)


def _text(value, label):
    _require(isinstance(value, str) and bool(value.strip()), f"{label}: nonempty text required")
    return value


def _sha(value, label):
    _require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value), f"{label}: SHA256 required")
    return value


def _revision(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _local_path(root, value):
    path = (root / _text(value, "repository path")).resolve()
    _require(path.is_relative_to(root), f"path outside encounter repository: {value}")
    return path


@dataclass(frozen=True)
class StoryContext:
    situation: str
    stakes: str
    encounterIntention: str
    provenance: str = PROXY_PROVENANCE

    def as_dict(self):
        return {key: getattr(self, key) for key in ("situation", "stakes", "encounterIntention", "provenance")}


@dataclass(frozen=True)
class StoryEvent:
    id: str
    at_seconds: float
    context: StoryContext

    def as_dict(self):
        return {"id": self.id, "atSeconds": self.at_seconds, "context": self.context.as_dict()}

    @property
    def revision(self):
        return _revision(self.as_dict())


def _events(values, duration, *, canonical=False):
    _require(isinstance(values, list) and bool(values), "story events required")
    _require(not canonical or len(values) == 4, "canonical case requires four scenes")
    result, ids, previous = [], set(), -1.
    for value in values:
        _require(isinstance(value, dict), "event must be an object")
        fields = {"id", "atSeconds", "context", "alignment"} if canonical else {"id", "atSeconds", "context"}
        _require(set(value) == fields, "event fields must separate context from evaluator alignment")
        identity = _text(value["id"], "event id")
        _require(identity not in ids, "duplicate event id")
        at = _number(value["atSeconds"], "event time")
        _require(previous < at < duration and at >= 0, "scene times must increase within segment")
        _require(bool(result) or at == 0, "first scene must start at elapsed zero")
        context = value["context"]
        _require(isinstance(context, dict) and set(context) == _CONTEXT_FIELDS, "context has unsupported fields")
        for key, content in context.items():
            _text(content, key)
        _require(context["provenance"] == PROXY_PROVENANCE, "context must explicitly retain authored fictional provenance")
        if canonical:
            alignment = value["alignment"]
            _require(isinstance(alignment, dict) and alignment.get("anchorElapsedSeconds") == at,
                     "scene alignment anchor disagrees with scene time")
        result.append(StoryEvent(identity, at, StoryContext(**context)))
        ids.add(identity)
        previous = at
    return tuple(result)


@dataclass(frozen=True)
class SegmentIdentity:
    source_id: int
    video: str
    video_sha256: str
    prepared_landmarks_sha256: str
    original_window_seconds: tuple
    source_clock_origin_seconds: float
    duration_seconds: float
    video_offset_seconds: float
    join: str

    def as_dict(self):
        return {"sourceId": self.source_id, "video": self.video,
                "videoSha256": self.video_sha256,
                "preparedLandmarksSha256": self.prepared_landmarks_sha256,
                "originalWindowSeconds": list(self.original_window_seconds),
                "sourceClockOriginSeconds": self.source_clock_origin_seconds,
                "durationSeconds": self.duration_seconds,
                "videoOffsetSeconds": self.video_offset_seconds, "join": self.join}

    @property
    def id(self):
        return _revision(self.as_dict())


@dataclass(frozen=True)
class EncounterCase:
    id: str
    segment: SegmentIdentity
    definition_sha256: str
    source_manifest_sha256: str
    _events: tuple
    variant_id: str = "canonical"
    authored_by: str = "BodyCanvas shared encounter fixture owner167"
    reason: str = "canonical authored encounter proxy"

    def timeline(self):
        """Immutable authored timeline for a trusted scheduler, never a model payload.

        Consumers describing the present encounter must use snapshot(elapsed).
        """
        return self._events

    @property
    def story_revision(self):
        return _revision({"origin": _ORIGIN, "variantId": self.variant_id,
                          "authoredBy": self.authored_by, "reason": self.reason,
                          "events": [event.as_dict() for event in self._events]})

    def _elapsed(self, value):
        elapsed = _number(value, "elapsed time")
        _require(0 <= elapsed <= self.segment.duration_seconds, "elapsed time outside selected segment")
        return elapsed

    def elapsed_at(self, original_observation_time):
        """Convert the original recording's observation clock; reject another window."""
        return self._elapsed(_number(original_observation_time, "original observation time") -
                             self.segment.source_clock_origin_seconds)

    def snapshot(self, elapsed_seconds):
        """Fresh JSON-ready consumer input; `past` excludes the active `current`.

        At the closed end (duration), the last scene remains active. Hashes identify
        revisions for receipts/cancellation; no future text or update time is sent.
        The per-stage revision changes only when that authored event changes.
        """
        elapsed = self._elapsed(elapsed_seconds)
        available = [event for event in self._events if event.at_seconds <= elapsed]
        current = available[-1]
        return {"caseId": self.id, "sourceId": self.segment.source_id,
                "segmentId": self.segment.id, "segment": self.segment.as_dict(),
                "definitionSha256": self.definition_sha256,
                "sourceManifestSha256": self.source_manifest_sha256,
                "storyRevision": self.story_revision,
                "stageId": current.id, "stageRevision": current.revision,
                "elapsedSeconds": elapsed,
                "originalObservationTime": self.segment.source_clock_origin_seconds + elapsed,
                "cameraPtsSeconds": self.segment.video_offset_seconds + elapsed,
                "proxy": {"origin": _ORIGIN, "variantId": self.variant_id,
                          "authoredBy": self.authored_by},
                "current": current.as_dict(),
                "past": [event.as_dict() for event in available[:-1]]}

    def with_proxy(self, *, variant_id, events, authored_by, reason):
        """Replace only explicitly authored context on this exact same recording.

        Proxy events accept only id/atSeconds/context. Alignment/media/measurement
        fields are rejected. The caller authors fiction; this method supplies no
        participant interpretation and makes no claim of musical effect.
        """
        identity = _text(variant_id, "variant id")
        _require(identity != "canonical", "variant must have an explicit noncanonical id")
        return replace(self, _events=_events(events, self.segment.duration_seconds),
                       variant_id=identity, authored_by=_text(authored_by, "proxy author"),
                       reason=_text(reason, "proxy reason"))


@dataclass(frozen=True)
class EncounterSet:
    cases: tuple

    def case(self, case_id):
        for case in self.cases:
            if case.id == case_id:
                return case
        raise KeyError(case_id)

    def for_source(self, source_id):
        for case in self.cases:
            if type(source_id) is int and case.segment.source_id == source_id:
                return case
        raise KeyError(source_id)

    @classmethod
    def load(cls, *, root=None, fixture_path=None, verify_assets=True):
        """Validate all six source references before exposing any consumer case.

        `root` locates repository-relative references. `fixture_path` permits an
        explicit definition candidate for validation; variants should normally
        use `with_proxy`, which cannot alter a recording's identity.
        """
        root = Path(root or _ROOT).resolve()
        path = Path(fixture_path) if fixture_path is not None else root / "fixtures/encounters/v1.json"
        try:
            raw = path.read_bytes()
            definition = json.loads(raw)
            _require(definition["schema"] == "bodycanvas.shared-encounters/1", "unsupported encounter schema")
            manifest_path = _local_path(root, definition["sourceManifest"])
            manifest_sha = _sha(definition["sourceManifestSha256"], "source manifest hash")
            manifest_bytes = manifest_path.read_bytes()
            _require(hashlib.sha256(manifest_bytes).hexdigest() == manifest_sha, "pinned source manifest changed")
            manifest = json.loads(manifest_bytes)
            _require(isinstance(manifest, list) and len(manifest) == 6, "six pinned sources required")
            _require(all(type(source["id"]) is int for source in manifest), "source ids must be integers")
            sources = {source["id"]: source for source in manifest}
            _require(set(sources) == set(range(1, 7)), "six unique pinned source ids required")
            cases = definition["cases"]
            _require(isinstance(cases, list) and len(cases) == 6, "six encounter cases required")
            result, ids, source_ids = [], set(), set()
            for value in cases:
                case_id = _text(value["id"], "case id")
                source_id = value["sourceId"]
                _require(case_id not in ids, "duplicate case id")
                _require(type(source_id) is int and source_id in sources and source_id not in source_ids,
                         "unknown or repeated encounter source")
                source, segment = sources[source_id], value["segment"]
                pairs = (("video", "video"), ("videoSha256", "videoRecordedSha256"),
                         ("preparedLandmarksSha256", "preparedSha256"),
                         ("sourceClockOriginSeconds", "origin"), ("durationSeconds", "duration"),
                         ("videoOffsetSeconds", "videoOffset"), ("join", "join"))
                for key, source_key in pairs:
                    _require(segment[key] == source[source_key], f"{case_id}: {key} disagrees with pinned source")
                window = [_number(source[key], "source window") for key in ("start", "end")]
                _require(segment["originalWindowSeconds"] == window, f"{case_id}: selected window disagrees")
                duration = _number(segment["durationSeconds"], "duration")
                origin = _number(segment["sourceClockOriginSeconds"], "source origin")
                offset = _number(segment["videoOffsetSeconds"], "video offset")
                _require(duration == 90 and window[1] - window[0] == duration, "90-second source window required")
                _require(window[0] <= origin < window[1] and offset >= 0, "source/video clock outside window")
                video_sha = _sha(segment["videoSha256"], "video hash")
                landmark_sha = _sha(segment["preparedLandmarksSha256"], "landmark hash")
                video = _local_path(root, segment["video"])
                _text(segment["join"], "join limitation")
                if verify_assets:
                    _require(_digest(video) == video_sha, f"{case_id}: video bytes changed")
                    from .recording import native_path
                    prepared = native_path(source["prepared"])
                    if not prepared.is_absolute():
                        prepared = root / prepared
                    _require(_digest(prepared) == landmark_sha, f"{case_id}: prepared landmark bytes changed")
                _require(value["story"]["origin"] == _ORIGIN, "story must be an authored shared proxy")
                events = _events(value["story"]["events"], duration, canonical=True)
                identity = SegmentIdentity(source_id, segment["video"], video_sha, landmark_sha,
                                           tuple(window), origin, duration, offset, segment["join"])
                result.append(EncounterCase(case_id, identity, hashlib.sha256(raw).hexdigest(), manifest_sha, events))
                ids.add(case_id)
                source_ids.add(source_id)
            return cls(tuple(result))
        except EncounterValidationError:
            raise
        except (KeyError, TypeError, OSError, json.JSONDecodeError) as error:
            raise EncounterValidationError(f"invalid encounter input: {error}") from error
