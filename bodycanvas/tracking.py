"""Source-clock adaptive filtering, anonymous hand tracks and physical proxies.

The speed-adaptive cutoff follows the One Euro principle. The one-pole update
uses the exact exponential for a held input; it is not the reference algorithm's
backward-Euler discretization. No frame-rate-dependent EMA coefficients.
"""
from dataclasses import dataclass
from itertools import permutations
import math

from .protocol import bounded, number

TIPS = (4, 8, 12, 16, 20)
POSE_BONES = ((11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
              (11, 23), (12, 24), (23, 24), (23, 25), (25, 27), (24, 26), (26, 28))
HAND_BONES = tuple((a, b) for chain in ((0, 1, 2, 3, 4), (0, 5, 6, 7, 8),
                                      (5, 9, 10, 11, 12), (9, 13, 14, 15, 16),
                                      (13, 17, 18, 19, 20), (0, 17))
                   for a, b in zip(chain, chain[1:]))
FACE_LINES = ((33, 133), (362, 263), (61, 13), (13, 291), (291, 14),
              (14, 61), (1, 152), (10, 33), (10, 263))


def alpha(cutoff, dt):
    return -math.expm1(-2 * math.pi * cutoff * dt)


@dataclass(frozen=True)
class Point:
    x: float
    y: float
    z: float | None
    vx: float = 0.0
    vy: float = 0.0
    reset: bool = False


class AdaptivePoint:
    def __init__(self, cutoff=3.0, beta=10.0, gap=.35):
        self.cutoff, self.beta, self.gap = cutoff, beta, gap
        self.t = None
        self.xy = self.raw = self.derivative = self.z = None

    def update(self, point, t, aspect):
        xy = (point.x, point.y)
        dt = None if self.t is None else t - self.t
        reset = dt is None or dt > self.gap or dt < 0
        if reset:
            self.xy, self.raw, self.derivative = xy, xy, (0.0, 0.0)
            self.z = point.z
        elif dt > 1e-5:
            derivative = tuple((b - a) / dt for a, b in zip(self.raw, xy))
            k = alpha(1.0, dt)
            self.derivative = tuple(a + k * (b - a) for a, b in zip(self.derivative, derivative))
            speed = math.hypot(self.derivative[0] * aspect, self.derivative[1])
            k = alpha(self.cutoff + self.beta * speed, dt)
            self.xy = tuple(a + k * (b - a) for a, b in zip(self.xy, xy))
            # z remains a source-relative coordinate, never metric scene depth.
            if point.z is not None:
                # Convex interpolation written this way avoids overflow in b-a.
                self.z = point.z if self.z is None else (1 - k) * self.z + k * point.z
            self.raw = xy
        self.t = t
        return Point(*self.xy, self.z, *self.derivative, reset)


def at(points, index):
    return points[index] if index < len(points) else None


def distance(a, b, aspect=1.0):
    return math.hypot((a.x - b.x) * aspect, a.y - b.y)


def midpoint(a, b):
    return Point((a.x + b.x) / 2, (a.y + b.y) / 2, None)


def ratio(numerator, denominator):
    return None if denominator < 1e-5 else numerator / denominator


def angle(a, b, c, aspect):
    u = ((a.x - b.x) * aspect, a.y - b.y)
    v = ((c.x - b.x) * aspect, c.y - b.y)
    d = math.hypot(*u) * math.hypot(*v)
    return None if d < 1e-8 else math.acos(bounded(sum(x*y for x, y in zip(u, v)) / d, -1, 1))


@dataclass(frozen=True)
class Hand:
    track: int
    points: tuple
    raw: tuple
    trajectory_reset: bool


@dataclass(frozen=True)
class Signals:
    observation: object
    epoch: int
    pose: tuple
    face: tuple
    hands: tuple
    world: tuple
    features: dict
    availability: dict

    def witness(self):
        def points(value):
            return [None if p is None else {"x": p.x, "y": p.y, "z": p.z,
                    "vx": p.vx, "vy": p.vy, "reset": p.reset} for p in value]
        return {"source": self.observation.source, "sourceFrame": self.observation.frame,
                "sourceTime": self.observation.time, "epoch": self.epoch,
                "sourceSize": [self.observation.width, self.observation.height],
                "declaredPersonPresent": self.observation.declared_person_present,
                "availability": self.availability, "features": self.features,
                "pose": points(self.pose), "face": points(self.face), "worldPose": points(self.world),
                "hands": [{"track": h.track, "reset": h.trajectory_reset,
                           "points": points(h.points)} for h in self.hands],
                "raw": {"pose": [p.diagnostic() for p in self.observation.pose],
                        "face": [p.diagnostic() for p in self.observation.face],
                        "worldPose": [p.diagnostic() for p in self.observation.world],
                        "hands": [[p.diagnostic() for p in h] for h in self.observation.hands]}}


class Tracker:
    def __init__(self):
        self.epoch = 0
        self.reset()

    def reset(self):
        self.filters, self.slots = {}, {}
        self.last_source = self.last_time = self.last_geometry = None
        self.next_track = 0

    def _filter(self, raw, key, t, aspect):
        out = []
        for i, p in enumerate(raw):
            if not p.available:
                out.append(None)
                continue
            f = self.filters.setdefault((key, i), AdaptivePoint(cutoff=4 if key == "face" else 3))
            out.append(f.update(p, t, aspect))
        return tuple(out)

    def update(self, observation):
        o = observation
        boundary = self.last_source is not None and (o.source != self.last_source or
                   o.time < self.last_time or (o.width, o.height) != self.last_geometry)
        if boundary:
            self.reset()
            self.epoch += 1
        self.last_source, self.last_time, self.last_geometry = o.source, o.time, (o.width, o.height)
        pose = self._filter(o.pose, "pose", o.time, o.aspect)
        face = self._filter(o.face, "face", o.time, o.aspect)
        world = self._filter(o.world, "world", o.time, 1.)
        candidates = []
        for hand in o.hands:
            usable = [hand[i] for i in (0, 5, 9, 13, 17) if i < len(hand) and hand[i].available]
            if usable:
                center = Point(sum(p.x for p in usable)/len(usable), sum(p.y for p in usable)/len(usable), None)
                candidates.append((hand, center))
        # Expire before assignment. Tracks are anonymous spatial continuities.
        self.slots = {k: v for k, v in self.slots.items() if o.time-v["time"] <= .35}
        old = list(self.slots)
        assignments = {}
        if candidates and old:
            # At most two hands: exhaustive assignment is clearer than a dependency.
            options = []
            for slots in permutations(old + [None] * len(candidates), len(candidates)):
                concrete = [s for s in slots if s is not None]
                if len(set(concrete)) != len(concrete):
                    continue
                costs = [(.25 if s is None else distance(c[1], self.slots[s]["center"], o.aspect))
                         for c, s in zip(candidates, slots)]
                options.append((sum(costs), slots))
            options.sort(key=lambda x: x[0])
            best = options[0]
            # Near-identical competing assignments cannot justify an identity streak.
            ambiguous = any(slots != best[1] and cost-best[0] < .025 for cost, slots in options[1:])
            if not ambiguous:
                assignments = {i: s for i, s in enumerate(best[1]) if s is not None and
                               distance(candidates[i][1], self.slots[s]["center"], o.aspect) <= .25}
        hands = []
        for i, (raw, center) in enumerate(candidates):
            track = assignments.get(i)
            fresh = track is None
            if fresh:
                track, self.next_track = self.next_track, self.next_track + 1
            filtered = self._filter(raw, ("hand", track), o.time, o.aspect)
            self.slots[track] = {"center": center, "time": o.time}
            hands.append(Hand(track, filtered, raw, fresh))
        active_tracks = {h.track for h in hands} | set(self.slots)
        self.filters = {k: v for k, v in self.filters.items()
                        if not isinstance(k[0], tuple) or k[0][1] in active_tracks}
        features = self._features(o, pose, face, hands, world)
        availability = {"pose": sum(p is not None for p in pose),
                        "face": sum(p is not None for p in face),
                        "hands": len(hands), "fingertips": sum(at(h.points, i) is not None for h in hands for i in TIPS),
                        "worldPose": sum(p.available for p in o.world),
                        "handFaceConfidence": "not_recorded; legacy visibility defaults are not confidence"}
        return Signals(o, self.epoch, pose, face, tuple(hands), world, features, availability)

    def _features(self, o, pose, face, hands, world):
        result = {}
        def put(name, value, unit, support):
            result[name] = {"value": value if value is None or number(value) else None,
                            "unit": unit, "support": support, "kind": "geometric_proxy"}
        a, b = at(pose, 11), at(pose, 12)
        shoulder_span = distance(a, b, o.aspect) if a and b else None
        put("shoulder_span", shoulder_span, "image_height", "pose11,12")
        left, right = sorted((a, b), key=lambda p: p.x) if a and b else (None, None)
        put("shoulder_roll", math.atan2(right.y-left.y, (right.x-left.x)*o.aspect) if left and shoulder_span > 1e-5 else None, "radians_camera_axis", "pose11,12; screen-ordered")
        hip_a, hip_b = at(pose, 23), at(pose, 24)
        center = midpoint(a, b) if a and b else None
        hips = midpoint(hip_a, hip_b) if hip_a and hip_b else None
        put("torso_lean", math.atan2((center.x-hips.x)*o.aspect, hips.y-center.y) if center and hips else None, "radians", "shoulder/hip_midpoints")
        for side, ids in (("left", (11, 13, 15)), ("right", (12, 14, 16))):
            pts = [at(pose, i) for i in ids]
            bend = angle(*pts, o.aspect) if all(pts) else None
            put(side+"_arm_extension", bend/math.pi if bend is not None else None, "fraction_straight", str(ids))
        wa, wb = (at(world, i) for i in (11, 12))
        metric_span = math.dist((wa.x, wa.y, wa.z), (wb.x, wb.y, wb.z)) if wa and wb else None
        put("world_shoulder_width", metric_span if metric_span is not None and .1 <= metric_span <= 1.5 else None,
            "hip_relative_metres", "pose_world11,12; no image-z fallback")
        put("world_shoulder_twist", (wb.z-wa.z)/metric_span if wa and wb and metric_span and .1<=metric_span<=1.5 else None,
            "shoulder_widths_relative_z", "pose_world11,12")
        for side,indices in (("left",(11,13,15)),("right",(12,14,16))):
            points=[at(world,i)for i in indices];extension=None
            if all(p is not None and p.z is not None for p in points):
                a,b,c=points;u=(a.x-b.x,a.y-b.y,a.z-b.z);v=(c.x-b.x,c.y-b.y,c.z-b.z)
                norm=math.hypot(*u)*math.hypot(*v)
                if norm>1e-8:extension=math.acos(bounded(sum(x*y for x,y in zip(u,v))/norm,-1,1))/math.pi
            put("world_"+side+"_arm_extension",extension,"fraction_straight_3D",str(indices))
        mouth = [at(face, i) for i in (13, 14, 78, 308)]
        put("mouth_aperture", ratio(distance(mouth[0], mouth[1], o.aspect), distance(mouth[2], mouth[3], o.aspect)) if all(mouth) else None,
            "aspect_ratio", "face13,14,78,308")
        for name, indices in (("left_eye_aperture", (33, 160, 158, 133, 153, 144)),
                              ("right_eye_aperture", (362, 385, 387, 263, 373, 380))):
            p = [at(face, i) for i in indices]
            value = ratio(distance(p[1], p[5], o.aspect)+distance(p[2], p[4], o.aspect), 2*distance(p[0], p[3], o.aspect)) if all(p) else None
            put(name, value, "aspect_ratio", str(indices))
        eye_a, eye_b, nose = (at(face, i) for i in (33, 263, 1))
        yaw = None
        if eye_a and eye_b and nose:
            mid = midpoint(eye_a, eye_b)
            yaw = ratio((nose.x-mid.x)*o.aspect, distance(eye_a, eye_b, o.aspect))
        put("head_lateral_offset", yaw, "inter_eye_spans; not physical_yaw_degrees", "face1,33,263")
        for h in hands:
            p = [at(h.points, i) for i in (0, 9, 5, 17, 8, 12, 16, 20)]
            spread = None
            if all(p):
                length, width = distance(p[0], p[1], o.aspect), distance(p[2], p[3], o.aspect)
                if length > 1e-5 and width/length >= .25:
                    spread = sum(distance(x, y, o.aspect) for x, y in zip(p[4:], p[5:]))/(3*width)
            put(f"hand_{h.track}_spread", spread, "palm_widths", "edge-on palms unavailable; four adjacent fingertips")
        return result
