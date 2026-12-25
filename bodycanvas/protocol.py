"""The model-independent observation contract. Coordinates retain their provenance.

Malformed landmarks become unavailable measurements. They never become plausible
edge positions, and they cannot stop the rest of the body or the imagined world.
"""
from dataclasses import dataclass
import math


def number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def bounded(value, low=0.0, high=1.0):
    return max(low, min(high, value))


def json_number(value):
    if number(value) or value is None:
        return value
    return str(value)  # Retain a diagnostic for NaN/inf without emitting invalid JSON.


@dataclass(frozen=True)
class Landmark:
    x: float | None
    y: float | None
    z: float | None
    confidence: float | None
    confidence_source: str
    available: bool
    reason: str
    raw: dict

    def diagnostic(self):
        return {"raw": {k: json_number(self.raw.get(k)) for k in ("x", "y", "z", "visibility")},
                "available": self.available, "reason": self.reason,
                "confidence": self.confidence, "confidenceSource": self.confidence_source}


def landmark(raw, region):
    raw = raw if isinstance(raw, dict) else {}
    x, y, z = (raw.get(k) for k in ("x", "y", "z"))
    visibility = raw.get("visibility")
    # Legacy captures substituted 1 for absent hand/face visibility. Do not turn
    # that serialization default into a calibrated detector confidence.
    confidence = visibility if region in ("pose", "world") and number(visibility) and 0 <= visibility <= 1 else None
    provenance = "mediapipe_pose_visibility" if confidence is not None else "not_recorded"
    reason = "observed"
    if not (number(x) and number(y)):
        reason = "nonfinite_or_missing_xy"
    elif region == "world":
        if not number(z) or max(abs(x), abs(y), abs(z)) > 10:
            reason = "invalid_hip_relative_metres"
    elif not (0 <= x <= 1 and 0 <= y <= 1):
        reason = "outside_camera"
    if reason == "observed" and confidence is not None and confidence < .5:
        reason = "low_visibility"
    return Landmark(x if number(x) else None, y if number(y) else None,
                    z if number(z) else None, confidence, provenance,
                    reason == "observed", reason, raw)


def groups(value, region, maximum):
    if not isinstance(value, (list, tuple)):
        return ()
    # Accept a single Tasks landmark list as well as recorded per-person lists.
    if value and isinstance(value[0], dict):
        value = [value]
    return tuple(tuple(landmark(p, region) for p in group[:maximum])
                 for group in value if isinstance(group, (list, tuple)))


@dataclass(frozen=True)
class Observation:
    source: str
    frame: int
    time: float
    width: int
    height: int
    pose: tuple
    face: tuple
    hands: tuple
    world: tuple
    declared_person_present: bool | None

    @classmethod
    def from_record(cls, record, *, width, height, source="recording"):
        t = record.get("t_perf", record.get("sourceTime"))
        if not number(t) or not 0 <= t <= 1e12:
            raise ValueError("An observation requires a finite nonnegative source time")
        if type(width) is not int or type(height) is not int or min(width, height) <= 0:
            raise ValueError("An observation requires positive source pixel dimensions")
        pose = groups(record.get("pose"), "pose", 33)
        face = groups(record.get("face"), "face", 478)
        world = groups(record.get("pose_world"), "world", 33)
        return cls(source, record.get("frame", 0), float(t), width, height,
                   pose[0] if pose else (), face[0] if face else (),
                   groups(record.get("hands"), "hand", 21)[:2],
                   world[0] if world else (), record.get("person_present"))

    @property
    def aspect(self):
        return self.width / self.height

