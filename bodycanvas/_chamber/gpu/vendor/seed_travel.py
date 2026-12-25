# Source: original Chamber b3b14a25b, SeedTravel numeric core; SeedState/old IPC intentionally excluded.
"""Move between diffusion noise tensors without replacing the seed each frame.

Seed travel interpolates between deterministic seed draws at a rate in legs per
minute. Spherical interpolation avoids the noise-norm dip of a straight-line mix;
linear interpolation remains available when that change is wanted. Neither
method guarantees continuity of the generated scene or its depicted identities.

Per-frame variation adds a fresh random tensor from the ambient torch RNG. It is
off by default because it can change the image even when its other inputs repeat.
Explicit variation and seed travel remain available; locking suppresses both.
Holding the noise still leaves the renderer responsive to its other inputs.
"""
from __future__ import annotations

import torch



def slerp(a: torch.Tensor, b: torch.Tensor, t: float) -> torch.Tensor:
    """Spherical interpolation between two noise tensors.

    Falls back to a plain mix when the two are nearly parallel or either is
    degenerate: the angle is then numerically meaningless and dividing by its sine
    produces inf rather than a picture.
    """
    if t <= 0.0:
        return a
    if t >= 1.0:
        return b

    a32, b32 = a.float(), b.float()
    na, nb = a32.norm(), b32.norm()
    if na < 1e-8 or nb < 1e-8:
        return torch.lerp(a, b, t)

    cos = ((a32 / na) * (b32 / nb)).sum().clamp(-1.0, 1.0)
    omega = torch.acos(cos)
    sin_omega = torch.sin(omega)
    if sin_omega.abs() < 1e-6:
        return torch.lerp(a, b, t)

    wa = torch.sin((1.0 - t) * omega) / sin_omega
    wb = torch.sin(t * omega) / sin_omega
    return (wa * a32 + wb * b32).to(a.dtype)


class SeedTravel:
    """Produces all of this frame's noise, and remembers where the walk is.

    "All" is whatever shape the sampler asks for: the compiled pipeline takes one
    latent-sized draw per denoising pass (its ancestral sampler re-noises between
    passes), so a held seed holds every draw rather than only the first.

    Owns its own RNG rather than the ambient one: the walk must be reproducible from
    its seeds alone, and sharing a global generator would make it depend on how many
    other random draws happened in between.
    """

    LINEAR = "linear"
    SPHERICAL = "spherical"

    def __init__(self, seed: int = 42):
        """Start a walk at ``seed``, heading for its deterministic successor."""
        self.seed = int(seed)
        self._leg_from = self.seed
        self._leg_to = self._next_seed(self.seed)
        self._t = 0.0
        self._a: torch.Tensor | None = None
        self._b: torch.Tensor | None = None
        self._shape: tuple[int, ...] | None = None

    @staticmethod
    def _next_seed(seed: int) -> int:
        # A cheap deterministic step, so a journey is reproducible from its first
        # seed rather than depending on wall-clock or process entropy.
        return (seed * 7919 + 13) % 2_147_483_647

    def _draw(self, seed: int, shape, device, dtype) -> torch.Tensor:
        gen = torch.Generator(device=device).manual_seed(int(seed))
        return torch.randn(shape, generator=gen, device=device, dtype=dtype)

    def reseed(self, seed: int) -> None:
        """Jump to a new seed and start a fresh leg from it."""
        self.seed = int(seed)
        self._leg_from = self.seed
        self._leg_to = self._next_seed(self.seed)
        self._t = 0.0
        self._a = self._b = None

    def noise(
        self,
        shape,
        *,
        device,
        dtype,
        dt: float,
        enabled: bool = False,
        locked: bool = False,
        speed: float = 1.0,
        variation: float = 0.0,
        interpolation: str = SPHERICAL,
    ) -> torch.Tensor:
        """Return this frame's noise, advancing the walk by ``dt`` seconds.

        ``speed`` is legs per MINUTE: at 1.0 the walk reaches the next seed a minute
        after leaving the last. Run dde6019da929 had it per second -- a whole new
        noise field every second, which at two passes rewrote the room's layout
        once a second for ninety seconds.

        ``locked`` freezes the walk where it is -- the seed stops moving but the rest
        of the pipeline keeps running, which is how you hold a look still while
        continuing to change prompt, guidance or feedback. ``enabled`` off is the
        same stop: the noise stays at the point the walk reached rather than cutting
        back to the leg's origin, so switching travel off never jumps the image.
        """
        if self._shape != tuple(shape) or self._a is None:
            # Latent geometry changed (or first call): the cached endpoints belong to
            # the old shape and cannot be reused.
            self._shape = tuple(shape)
            self._a = self._draw(self._leg_from, shape, device, dtype)
            self._b = self._draw(self._leg_to, shape, device, dtype)

        if enabled and not locked and speed > 0.0:
            self._t += speed / 60.0 * max(0.0, dt)
            while self._t >= 1.0:
                # Arrived: the destination becomes the origin and a new destination is
                # drawn, so travel continues instead of stopping at the second seed.
                self._t -= 1.0
                self._leg_from, self._leg_to = (
                    self._leg_to, self._next_seed(self._leg_to),
                )
                self._a = self._b
                self._b = self._draw(self._leg_to, shape, device, dtype)
                self.seed = self._leg_from

        if interpolation == self.LINEAR:
            base = torch.lerp(self._a, self._b, self._t)
        else:
            base = slerp(self._a, self._b, self._t)

        # `locked` suppresses variation as well as the walk. They are separate
        # controls, but a lock that leaves the frame jittering is not a lock in any
        # sense an operator can use -- the point of holding a seed is to hold the
        # look still while prompt, guidance and feedback keep moving.
        if variation > 1e-4 and not locked:
            jitter = torch.randn(shape, device=device, dtype=dtype)
            base = slerp(base, jitter, min(float(variation), 1.0))
        return base

    @property
    def progress(self) -> float:
        """How far along the current leg, 0..1. For display."""
        return self._t

    def position(self) -> dict[str, int | float]:
        """Where the walk is: the leg's two seeds and the progress between them.

        The frame's noise is between two seeds, so no single seed names it; this
        is what an honest display shows while travel is on.
        """
        return {
            "travel_from": self._leg_from,
            "travel_to": self._leg_to,
            "travel_progress": round(self._t, 4),
        }


