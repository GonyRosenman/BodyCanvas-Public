"""Convert pose landmarks, raw frames or depth into diffusion conditioning images."""
import enum
import logging
import math

import cv2
import numpy as np

from ..geometry import FrameGeometry as DiffusionFrameGeometry

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Body — OpenPose-18, drawn the way the consuming pose ControlNet was trained
# ---------------------------------------------------------------------------

# OpenPose-18 keypoints in COCO order, as MediaPipe Pose landmark indices. Both use the
# subject's own sides: OpenPose 2-4 (right shoulder/elbow/wrist) are MediaPipe 12/14/16,
# eyes 14/15 are MediaPipe 5/2, ears 16/17 are 8/7. The neck has no MediaPipe landmark.
_OPENPOSE_FROM_MEDIAPIPE = (
    0, None, 12, 14, 16, 11, 13, 15, 24, 26, 28, 23, 25, 27, 5, 2, 8, 7,
)
_NECK, _RIGHT_SHOULDER, _LEFT_SHOULDER = 1, 2, 5

# The 17 limbs both reference drawers draw (their 1-based limbSeq, here 0-based).
_OPENPOSE_LIMBS = (
    (1, 2), (1, 5), (2, 3), (3, 4), (5, 6), (6, 7), (1, 8), (8, 9), (9, 10),
    (1, 11), (11, 12), (12, 13), (1, 0), (0, 14), (14, 16), (0, 15), (15, 17),
)

# The references' palette, RGB, indexed by limb and by keypoint. The hint is BGR and
# every consumer converts it BGR->RGB, so it is stored reversed.
_OPENPOSE_COLORS_BGR = tuple(rgb[::-1] for rgb in (
    (255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0),
    (85, 255, 0), (0, 255, 0), (0, 255, 85), (0, 255, 170), (0, 255, 255),
    (0, 170, 255), (0, 85, 255), (0, 0, 255), (85, 0, 255), (170, 0, 255),
    (255, 0, 255), (255, 0, 170), (255, 0, 85),
))

_OPENPOSE_STICKWIDTH = 4

# MediaPipe landmark confidence gate — landmarks below this are hidden from the hint.
_VISIBILITY_THRESHOLD = 0.5


class OpenPoseBodyStyle(enum.Enum):
    """Which annotator drew the body a pose ControlNet was trained on.

    Topology, palette and compositing are shared: limbs at 0.6 of their colour, then
    full-colour joints over them. Only the stroke scale differs, and each lane's net
    gets its own:

    - ``XINSIR_SDXL``: xinsir/controlnet-openpose-sdxl-1.0's card ``draw_bodypose``
      (rev 23f966cd). Scaled by the canvas's longest side (ratio 2 below 1000 px:
      16 px limbs, r=8).
    - ``CONTROLNET_SD15``: lllyasviel/ControlNet-v1-1-nightly
      ``annotator/openpose/util.py`` (e2b44154), control_v11p_sd15_openpose's
      annotator. Unscaled: 8 px limbs, r=4.
    """

    XINSIR_SDXL = "xinsir_sdxl"
    CONTROLNET_SD15 = "controlnet_sd15"


def _openpose_keypoints(
    pose_landmarks: list[dict], geometry: DiffusionFrameGeometry,
) -> list[tuple[float, float] | None]:
    """OpenPose-18 float pixel keypoints; None where the reference would skip one.

    The neck is the shoulders' midpoint, present only when both shoulders are.
    """
    def project(index: int) -> tuple[float, float] | None:
        if index >= len(pose_landmarks):
            return None
        lm = pose_landmarks[index]
        if lm["visibility"] < _VISIBILITY_THRESHOLD:
            return None
        # Cropped/off-image detector estimates are unavailable joints, not edge
        # coordinates to clamp or huge OpenCV pixel positions to draw.
        if not (0 <= lm["x"] <= 1 and 0 <= lm["y"] <= 1):
            return None
        return geometry.project_normalized(lm["x"], lm["y"])

    points = [None if i is None else project(i) for i in _OPENPOSE_FROM_MEDIAPIPE]
    right, left = points[_RIGHT_SHOULDER], points[_LEFT_SHOULDER]
    if right is not None and left is not None:
        points[_NECK] = ((right[0] + left[0]) / 2, (right[1] + left[1]) / 2)
    return points


def _limb_polygon(
    p1: tuple[float, float], p2: tuple[float, float], half_width: int,
) -> np.ndarray:
    """Build the references' limb ellipse, truncating with int() exactly where they do."""
    (x1, y1), (x2, y2) = p1, p2
    length = ((y1 - y2) ** 2 + (x1 - x2) ** 2) ** 0.5
    angle = math.degrees(math.atan2(y1 - y2, x1 - x2))
    return cv2.ellipse2Poly(
        (int((x1 + x2) / 2), int((y1 + y2) / 2)),
        (int(length / 2), half_width), int(angle), 0, 360, 1,
    )


def _draw_openpose_body(
    canvas: np.ndarray,
    points: list[tuple[float, float] | None],
    style: OpenPoseBodyStyle,
) -> None:
    """Draw the OpenPose body in *style* onto the black *canvas*.

    The v1.1 annotator fills limbs at full colour and then scales the canvas by 0.6;
    on a black canvas that is the same pixels as filling at int(colour * 0.6).
    """
    if style is OpenPoseBodyStyle.XINSIR_SDXL:
        longest = max(canvas.shape[:2])
        ratio = 1 if longest < 500 else min(longest // 1000 + 2, 7)
    elif style is OpenPoseBodyStyle.CONTROLNET_SD15:
        ratio = 1
    else:
        raise ValueError(f"unknown OpenPose body style: {style!r}")
    for (a, b), color in zip(_OPENPOSE_LIMBS, _OPENPOSE_COLORS_BGR):
        if points[a] is not None and points[b] is not None:
            polygon = _limb_polygon(points[a], points[b], _OPENPOSE_STICKWIDTH * ratio)
            cv2.fillConvexPoly(canvas, polygon, [int(c * 0.6) for c in color])
    for p, color in zip(points, _OPENPOSE_COLORS_BGR):
        if p is not None:
            cv2.circle(canvas, (int(p[0]), int(p[1])), 4 * ratio, color, thickness=-1)
