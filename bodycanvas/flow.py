"""Small source-clock fluid: body momentum and material, never scene memory.

Velocity is in grid cells/second. All advection samples stay inside the grid.
The same state stirs sampler noise and refracts the latest neural image.
"""
import math
import numpy as np


class BodyFlow:
    def __init__(self, width=128, height=72):
        self.width, self.height = width, height
        self.y, self.x = np.mgrid[:height, :width].astype(np.float32)
        self.velocity = np.zeros((height, width, 2), np.float32)
        self.density = np.zeros((height, width), np.float32)
        self.phase = np.zeros_like(self.velocity)
        self.time = self.epoch = None
        self.active = {}
        self.steps = 0

    def clear(self):
        self.velocity.fill(0); self.density.fill(0); self.phase.fill(0)
        self.time = self.epoch = None
        self.active = {}; self.steps = 0

    def _advect(self, value, dt):
        import cv2
        x = np.clip(self.x-dt*self.velocity[..., 0], 0, self.width-1)
        y = np.clip(self.y-dt*self.velocity[..., 1], 0, self.height-1)
        return cv2.remap(value, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)

    def _project(self):
        u, v = self.velocity[..., 0], self.velocity[..., 1]
        divergence = .5*(np.gradient(u, axis=1)+np.gradient(v, axis=0))
        pressure = np.zeros_like(divergence)
        for _ in range(24):
            p = np.pad(pressure, 1, mode='edge')
            pressure = .25*(p[1:-1, 2:]+p[1:-1, :-2]+p[2:, 1:-1]+p[:-2, 1:-1]-divergence)
        u -= .5*np.gradient(pressure, axis=1)
        v -= .5*np.gradient(pressure, axis=0)
        u[:, (0, -1)] = 0; v[(0, -1), :] = 0

    def advance(self, time, field, controls):
        """Advance BEFORE observing a future capture; held observations fade."""
        if not math.isfinite(time):
            raise ValueError('Finite source time required')
        if self.time is not None and (time < self.time or field.epoch != self.epoch):
            self.clear()
        if self.time is None:
            self.time, self.epoch = time, field.epoch
            return
        # Long observation gaps retire momentum instead of integrating a stale
        # gesture over minutes. The narrative/noise walk continues independently.
        if time-self.time > .5:
            self.velocity.fill(0); self.density.fill(0); self.phase.fill(0)
            self.time = time
            return
        while time-self.time > 1e-8:
            dt = min(1/30, time-self.time)
            self._step(dt, field, controls)
            self.time += dt; self.steps += 1

    def _step(self, dt, field, controls):
        self.velocity = self._advect(self.velocity, dt)
        self.velocity *= math.exp(-dt/.85)
        self.density = self._advect(self.density, dt)*math.exp(-math.log(2)*dt/controls.get('traceSeconds', 2.8))
        self.phase = self._advect(self.phase, dt)
        self.phase *= math.exp(-dt/8)
        force = np.zeros_like(self.velocity); emission = np.zeros_like(self.density)
        self.active = {}
        features = field.signals.features if field.signals else {}
        for anchor in field.anchors.values():
            if anchor.time > self.time+1e-8:
                continue
            age = max(0, self.time-anchor.time)
            if age > .5:
                continue
            fade = math.exp(-age/.12)
            dx = self.x-anchor.x*(self.width-1); dy = self.y-anchor.y*(self.height-1)
            radius = max(1.2, anchor.radius*self.height*.5)
            g = np.exp(-(dx*dx+dy*dy)/(2*radius*radius))*anchor.gain*fade
            vx, vy = anchor.vx*self.width, anchor.vy*self.height
            speed = math.hypot(vx, vy)
            curl = 0.
            if anchor.region == 'face':
                mouth = features.get('mouth_aperture', {}).get('value')
                head = features.get('head_lateral_offset', {}).get('value')
                curl = (0 if mouth is None else 5*math.tanh(mouth*20))+(0 if head is None else 3*math.tanh(head))
                left=features.get('left_eye_aperture',{}).get('value')
                right=features.get('right_eye_aperture',{}).get('value')
                if left is not None and right is not None:
                    curl += 2*math.tanh(12*(right-left))
            force[..., 0] += g*(2.5*vx-curl*dy/radius)
            force[..., 1] += g*(2.5*vy+curl*dx/radius)
            # Presence emits softly; motion and mouth geometry intensify it.
            emission += g*(.12+min(1.5, speed/18)+abs(curl)*.08)
            self.active[anchor.region] = self.active.get(anchor.region, 0)+1
        self.velocity += dt*force
        u, v = self.velocity[..., 0], self.velocity[..., 1]
        curl = np.gradient(v, axis=1)-np.gradient(u, axis=0)
        ny, nx = np.gradient(np.abs(curl)); length = np.hypot(nx, ny)+1e-6
        confinement = controls.get('curl', 1.)
        self.velocity[..., 0] += dt*confinement*(ny/length)*curl
        self.velocity[..., 1] -= dt*confinement*(nx/length)*curl
        self._project()
        # Smooth speed saturation bounds transport under unusually fast tracks.
        speed = np.linalg.norm(self.velocity, axis=-1)
        self.velocity *= (36*np.tanh(speed/36)/np.maximum(speed, 1e-6))[..., None]
        self.density = np.clip(self.density+dt*emission, 0, 1)
        self.phase += dt*self.velocity*.14
        self.phase = (self.phase+math.pi)%(2*math.pi)-math.pi

    def stir(self, noise, gain=1.):
        """Four disjoint-neighbour rotation layers; no noise resampling/feedback."""
        import cv2
        import torch
        if gain == 0 or not np.any(self.phase):
            return noise
        h, w = noise.shape[-2:]
        angles = cv2.resize(self.phase, (w, h), interpolation=cv2.INTER_LINEAR)*gain
        value = noise.float().clone()
        for axis, component in ((-1, 0), (-2, 1)):
            for offset in (0, 1):
                size = value.shape[axis]; stop = size-((size-offset)%2)
                a = [slice(None)]*value.ndim; b = a.copy()
                a[axis] = slice(offset, stop, 2); b[axis] = slice(offset+1, stop, 2)
                a, b = tuple(a), tuple(b)
                theta = angles[:, offset:stop:2, component] if axis == -1 else angles[offset:stop:2, :, component]
                theta = torch.as_tensor(theta, device=value.device)
                c, s = theta.cos(), theta.sin()
                x, y = value[a].clone(), value[b].clone()
                value[a] = c*x-s*y; value[b] = s*x+c*y
        return value.to(noise.dtype)

    def present(self, neural, age=0., gain=1.):
        """Refract the latest world without drawing material or density contours."""
        import cv2
        if gain == 0 or not np.any(self.velocity):
            return neural
        h, w = neural.shape[:2]
        velocity = cv2.resize(self.velocity, (w, h))
        yy, xx = np.mgrid[:h, :w].astype(np.float32)
        displacement = gain*(.16+min(.125, max(0, age)))
        mx = np.clip(xx-displacement*velocity[..., 0]*w/self.width, 0, w-1)
        my = np.clip(yy-displacement*velocity[..., 1]*h/self.height, 0, h-1)
        return cv2.remap(neural, mx, my, cv2.INTER_LINEAR)

    def condition(self, base, previous, gain=1.):
        """Body material BEFORE VAE encoding; palette is not scene geometry."""
        import cv2
        if gain == 0:
            return base
        h, w = base.shape[:2]
        material_grid=self.material()
        density = cv2.resize(material_grid, (w, h))
        # Broad flow and fine emitted edges both survive the VAE reduction.
        ridge = np.abs(cv2.Laplacian(material_grid, cv2.CV_32F, ksize=3))
        ridge = cv2.resize(ridge, (w, h))
        mask = np.clip(gain*(1.8*density+1.2*ridge), 0, .9)[..., None]
        if previous is None:
            palette = np.full_like(base, 192, dtype=np.float32)
        else:
            # Deliberately discard previous composition, retaining only colour.
            palette = cv2.resize(cv2.resize(previous, (4, 2), interpolation=cv2.INTER_AREA), (w, h))
            palette = 60+.9*palette.astype(np.float32)
        return np.clip(base.astype(np.float32)*(1-.6*mask)+palette*mask, 0, 255).astype(np.uint8)

    def material(self):
        return self.density

    def witness(self):
        return {'kind': 'body_driven_2d_fluid', 'sourceTime': self.time,
            'activeAnchors': dict(self.active), 'grid': [self.width, self.height],
            'maximumSpeedCellsPerSecond': float(np.linalg.norm(self.velocity, axis=-1).max()),
            'densityMass': float(self.density.sum()), 'steps': self.steps,
            'noiseCoupling': 'orthogonal_neighbour_rotations; not trained video motion',
            'appearanceReference': 'latest_neural_image; no recursive display feedback'}


def make_flow(kind='flow'):
    if kind == 'flow':return BodyFlow()
    if kind == 'growth':
        from .growth import GrowthFlow
        return GrowthFlow()
    raise ValueError('Unknown body material: '+str(kind))
