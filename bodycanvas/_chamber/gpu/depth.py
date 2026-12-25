"""Relative inverse-depth conditioning from an explicitly supplied local engine.

Preprocessing follows original Chamber depth.py (392x224/ImageNet/bright-near).
Normalization uses source-clock half-life rather than a per-render EMA coefficient.
No model loading, downloads, GPU work or numeric imports occur on module import.
"""
import math
import hashlib


class DepthWindow:
    def __init__(self, half_life=.5, max_dt=.5):
        if not math.isfinite(half_life) or not math.isfinite(max_dt) or half_life <= 0 or max_dt <= 0:
            raise ValueError('Depth smoothing needs positive finite timing')
        self.half_life, self.max_dt = half_life, max_dt
        self.reset()

    def reset(self):
        self.lower = self.upper = self.source_time = None

    def update(self, lower, upper, source_time, *, reset=False):
        if any(type(v) not in (float, int) or not math.isfinite(v) for v in (lower, upper, source_time)) or upper < lower or source_time < 0:
            raise ValueError('Depth range/time must be finite and ordered')
        initial = reset or self.source_time is None or source_time < self.source_time
        dt = 0 if initial else min(source_time - self.source_time, self.max_dt)
        alpha = 1.0 if initial else 1 - 2 ** (-dt / self.half_life)
        self.lower = lower if initial else self.lower + alpha * (lower - self.lower)
        self.upper = upper if initial else self.upper + alpha * (upper - self.upper)
        self.source_time = source_time
        return {'lower': self.lower, 'upper': self.upper, 'sourceTime': source_time,
                'dtApplied': dt, 'alpha': alpha, 'halfLifeSeconds': self.half_life, 'reset': initial}


class RelativeDepth:
    def __init__(self, engine, *, device='cuda:0'):
        import torch
        self.engine, self.device = engine, torch.device(device)
        if set(engine.input_names) != {'pixel_values'} or set(engine.output_names) != {'depth'}:
            raise RuntimeError('Depth engine binding names differ from the expected estimator')
        if tuple(engine.shapes['pixel_values']) != (1, 3, 224, 392) or tuple(engine.shapes['depth']) != (1, 224, 392):
            raise RuntimeError('Depth engine must use 392x224 input and matching depth output')
        self.dtype = engine.dtypes['pixel_values']
        if self.dtype not in (torch.float16, torch.float32) or engine.dtypes['depth'] not in (torch.float16, torch.float32):
            raise RuntimeError('Depth engine needs floating-point input/output bindings')
        self.mean = torch.tensor((.485, .456, .406), device=self.device, dtype=self.dtype).view(1, 3, 1, 1)
        self.std = torch.tensor((.229, .224, .225), device=self.device, dtype=self.dtype).view(1, 3, 1, 1)
        self.window = DepthWindow()

    def estimate(self, image, source_time, *, reset=False):
        import cv2
        import numpy as np
        import torch
        if image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError('Depth estimator needs a current uint8 BGR camera image')
        small = cv2.resize(image, (392, 224), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
        pixels = torch.from_numpy(rgb).to(self.device).permute(2, 0, 1).unsqueeze(0).to(self.dtype).div_(255)
        pixels = ((pixels - self.mean) / self.std).contiguous()
        with torch.inference_mode(): predicted = self.engine(pixel_values=pixels)['depth']
        if tuple(predicted.shape) != (1, 224, 392) or predicted.device != self.device or not torch.isfinite(predicted).all():
            raise RuntimeError('Depth estimator returned malformed/nonfinite/wrong-device depth')
        raw = predicted[0].float().cpu().numpy().copy()
        bounds = self.window.update(float(raw.min()), float(raw.max()), source_time, reset=reset)
        depth = np.clip((raw - bounds['lower']) / max(bounds['upper'] - bounds['lower'], 1e-6) * 255, 0, 255).astype(np.uint8)
        hint = cv2.resize(depth, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_LINEAR)
        witness = {'kind': 'relative_inverse_depth', 'metricDistance': False, 'workingSize': [392, 224],
                   'device': str(predicted.device), 'inputDtype': str(pixels.dtype), 'outputDtype': str(predicted.dtype),
                   'bindingShapes': {k: list(v) for k, v in self.engine.shapes.items()},
                   'bindingDtypes': {k: str(v) for k, v in self.engine.dtypes.items()},
                   'rawMinimum': float(raw.min()), 'rawMaximum': float(raw.max()), 'normalization': bounds,
                   'hintSha256': hashlib.sha256(hint.tobytes()).hexdigest(), 'hintMinimum': int(hint.min()), 'hintMaximum': int(hint.max())}
        return hint, witness
