"""One aspect-preserving camera/landmark/mask transform to the fixed TRT canvas."""
from dataclasses import dataclass


@dataclass(frozen=True)
class FrameGeometry:
    source_width: int
    source_height: int
    output_width: int = 896
    output_height: int = 512

    @property
    def content(self):
        scale = min(self.output_width / self.source_width,
                    self.output_height / self.source_height)
        w, h = round(self.source_width * scale), round(self.source_height * scale)
        return w, h, (self.output_width - w) // 2, (self.output_height - h) // 2

    def project_normalized(self, x, y):
        w, h, left, top = self.content
        return left + x * w, top + y * h

    def adapt(self, image, *, mask=False):
        import cv2
        if image.shape[:2] != (self.source_height, self.source_width):
            raise ValueError("camera/mask geometry does not match decoded JPEG")
        w, h, left, top = self.content
        resized = cv2.resize(image, (w, h), interpolation=cv2.INTER_AREA)
        return cv2.copyMakeBorder(resized, top, self.output_height - h - top,
                                 left, self.output_width - w - left,
                                 cv2.BORDER_CONSTANT if mask else cv2.BORDER_REPLICATE)
