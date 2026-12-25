"""SDXL-Turbo img2img with ControlNet, executed by TensorRT engines.

This replaces `StableDiffusionXLControlNetImg2ImgPipeline` for the local lane. The
diffusers pipeline is a general-purpose object that supports batching, classifier-free
guidance, LoRA, callbacks, and a dozen schedulers; every one of those costs Python
work per frame and none of them is used in the room. What is left when they are
removed is the loop below.

WHAT STAYS IN PYTORCH, AND WHY

The two CLIP text encoders are NOT compiled. They run once per prompt change, not per
frame, so an engine for them would buy microseconds a minute while adding two more
gigabyte artifacts to every collaborator's build. The scheduler stays in PyTorch for
the same reason -- it is elementwise arithmetic on a 4x64x112 latent, microseconds.

Compiled: UNet, ControlNet, VAE encode, VAE decode. Measured on a 4090, those were
96% of generation time, and the UNet and ControlNet alone were 96% of that.

ONE UNET ENGINE, BOTH PATHS

The UNet engine always takes ControlNet residuals as inputs. Running without guidance
means feeding zeros, which costs an addition per skip connection. That is why there is
no separate "plain" UNet engine: it would double the build and the resident VRAM to
save well under a millisecond.

WHICH CONTROLNETS RUN IS EXPLICIT

`controls` names the ControlNets to run and gives each its hint AND its own scale, so
a caller may run one, both, or none. Both is a real option: their residuals sum, which
is what diffusers does when handed a list. The scales are per net because the two do
different jobs at different strengths -- depth on the person's silhouette gives
the subject the body's shape, pose puts a figure in it -- and one shared scale
cannot hold one low while the other is high.

What is NOT possible here is the failure the diffusers path invites -- passing two
nets and setting one's scale to zero. diffusers executes every net in its list and
only then multiplies by the scale, so a "disabled" net still costs a full forward
pass. That was a large share of a 445 ms frame when it was first measured. Here an
unnamed engine is simply never called, so what you pay for is what you asked for.
"""
from __future__ import annotations

from collections import OrderedDict

import logging
import hashlib

import cv2
import numpy as np
import torch

from . import trt_spec
from .eager_ops import trt_operators
from ..sampler import ancestral_step, sampler_values

logger = logging.getLogger(__name__)

class TRTStreamPipeline:
    """A fixed-geometry SDXL-Turbo img2img loop over TensorRT engines.

    Geometry is whatever the engines were built for; it is read back from their
    bindings rather than passed in, so this object cannot disagree with the artifacts
    it loaded.
    """

    def __init__(self, *, operators=None):
        """Use the default TRT operators or an explicitly selected checked set."""
        self.operators = trt_operators() if operators is None else operators
        self.device = self.operators.device
        self.dtype = self.operators.dtype
        self.engines = self.operators.engines

        unet = self.engines["unet"]
        _, _, self.latent_h, self.latent_w = unet.shapes["sample"]
        _, _, self.height, self.width = self.engines["vae_encoder"].shapes["image"]
        # Residual binding names, in the order the engine declares them. Taken from
        # the engine, never from a list here -- the count is an architecture detail
        # and a hand-written copy is exactly what goes stale.
        self.residual_names = [n for n in unet.input_names
                               if n.startswith("down_") or n == "mid"]
        self._zero_residuals = {
            n: torch.zeros(unet.shapes[n], dtype=unet.dtypes[n], device=self.device)
            for n in self.residual_names
        }

        base_dir = self.operators.base_dir
        self._load_text_encoders(base_dir)
        self._load_scheduler(base_dir)
        self._prompt_cache: tuple[str, torch.Tensor, torch.Tensor] | None = None
        self._conditioning_cache = OrderedDict()
        self.prompt_encoding_count = 0
        self.conditioning_cache_hits = 0

        # Constant for the life of the pipeline: SDXL's micro-conditioning tells the
        # model what size image it is making and what crop it represents. Our canvas
        # never changes, so neither does this.
        self.time_ids = torch.tensor(
            [[self.height, self.width, 0, 0, self.height, self.width]],
            dtype=self.dtype, device=self.device,
        )
        logger.info(
            "Pipeline %s ready: %dx%d (latent %dx%d), %d residual bindings",
            self.operators.backend, self.width, self.height, self.latent_w, self.latent_h,
            len(self.residual_names),
        )

    # -- setup ---------------------------------------------------------------

    def _load_text_encoders(self, base_dir: str) -> None:
        from transformers import (
            CLIPTextModel,
            CLIPTextModelWithProjection,
            CLIPTokenizer,
        )

        self.tokenizers = [
            CLIPTokenizer.from_pretrained(base_dir, subfolder=s)
            for s in ("tokenizer", "tokenizer_2")
        ]
        self.text_encoders = [
            CLIPTextModel.from_pretrained(
                base_dir, subfolder="text_encoder",
                torch_dtype=self.dtype, variant="fp16",
            ).to(self.device).eval(),
            CLIPTextModelWithProjection.from_pretrained(
                base_dir, subfolder="text_encoder_2",
                torch_dtype=self.dtype, variant="fp16",
            ).to(self.device).eval(),
        ]

    def _load_scheduler(self, base_dir: str) -> None:
        from diffusers import EulerAncestralDiscreteScheduler

        scheduler = EulerAncestralDiscreteScheduler.from_pretrained(
            base_dir, subfolder="scheduler",
        )
        # Only the noise level at each training timestep is kept; the schedule is
        # built per frame in `_schedule`.
        ac = scheduler.alphas_cumprod.numpy()
        self._train_sigmas = ((1 - ac) / ac) ** 0.5
        self._train_steps = scheduler.config.num_train_timesteps

    def noise_shape(self, passes: int) -> tuple[int, int, int, int]:
        """Shape of the noise a frame of ``passes`` denoising passes consumes.

        One latent-sized draw per pass: the first noises the camera latent, each later
        one is the fresh noise the ancestral sampler injects between passes. All of it
        comes from the caller, so a held seed holds the whole frame.
        """
        _, c, h, w = self.engines["unet"].shapes["sample"]
        return (passes, c, h, w)

    # -- prompt --------------------------------------------------------------

    @torch.no_grad()
    def set_prompt(self, prompt: str) -> None:
        """Encode and cache the prompt.

        Cheap to call every frame; re-encodes only when the text actually changed.
        """
        if self._prompt_cache and self._prompt_cache[0] == prompt:
            return

        embeds = []
        pooled = None
        for tokenizer, encoder in zip(self.tokenizers, self.text_encoders):
            ids = tokenizer(
                prompt, padding="max_length", max_length=tokenizer.model_max_length,
                truncation=True, return_tensors="pt",
            ).input_ids.to(self.device)
            out = encoder(ids, output_hidden_states=True)
            # Penultimate hidden state, which is the layer SDXL was trained against;
            # the last one is the projection head's input and is not what the UNet
            # expects to be conditioned on.
            embeds.append(out.hidden_states[-2])
            pooled = out[0]  # only the second encoder's pooled output is used
        self._prompt_cache = (
            prompt,
            torch.cat(embeds, dim=-1).to(self.dtype),
            pooled.to(self.dtype),
        )
        self.prompt_encoding_count += 1

    @torch.no_grad()
    def encode_prompt(self, prompt: str) -> tuple[torch.Tensor, torch.Tensor]:
        """Read-only endpoints for an explicit conditioning transition, max three.

        Callers must not modify these tensors in place. The legacy set_prompt
        path remains separate; a cache hit avoids both CLIP forward passes.
        """
        if prompt in self._conditioning_cache:
            self.conditioning_cache_hits += 1
            self._conditioning_cache.move_to_end(prompt)
            return self._conditioning_cache[prompt]
        self.set_prompt(prompt)
        pair = self._prompt_cache[1:]
        self._conditioning_cache[prompt] = pair
        while len(self._conditioning_cache) > 3:
            self._conditioning_cache.popitem(last=False)
        return pair

    def current_prompt_encoding(self):
        """Last legacy/encoding-miss tuple; never the effective blended tensors."""
        return self._prompt_cache

    def conditioning_cache_info(self):
        return {'entries': len(self._conditioning_cache), 'capacity': 3,
                'encodings': self.prompt_encoding_count, 'hits': self.conditioning_cache_hits}

    # -- image conversion ----------------------------------------------------

    def _to_latent_input(self, bgr: np.ndarray) -> torch.Tensor:
        """BGR uint8 HWC -> RGB fp16 NCHW in [-1, 1], the diffusers convention.

        The engines' own [-1,1] <-> [0,1] conversion lives inside the exported
        encoder and decoder modules, so nothing extra is applied here.
        """
        if bgr.shape[0] != self.height or bgr.shape[1] != self.width:
            raise ValueError(
                f"frame is {bgr.shape[1]}x{bgr.shape[0]}, engines were built for "
                f"{self.width}x{self.height}. A static engine cannot reshape; "
                "resize upstream or rebuild for this geometry.",
            )
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        t = torch.from_numpy(rgb).to(self.device, non_blocking=True)
        t = t.permute(2, 0, 1).unsqueeze(0).to(self.dtype)
        return t.div_(127.5).sub_(1.0)

    def _to_bgr(self, image: torch.Tensor) -> np.ndarray:
        t = image.float().add_(1.0).mul_(127.5).clamp_(0, 255)
        arr = t.squeeze(0).permute(1, 2, 0).to(torch.uint8).cpu().numpy()
        return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)

    def _to_control(self, bgr: np.ndarray) -> torch.Tensor:
        """Control hints are conditioned in [0, 1], not [-1, 1]."""
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        t = torch.from_numpy(rgb).to(self.device, non_blocking=True)
        return t.permute(2, 0, 1).unsqueeze(0).to(self.dtype).div_(255.0)

    # -- the loop ------------------------------------------------------------

    def _schedule(self, strength: float, passes: int) -> tuple[torch.Tensor, torch.Tensor]:
        """Timesteps and sigmas for ``passes`` passes starting at ``strength``.

        The model's own spacing ("trailing": N steps land on 1000(N-k)/N - 1)
        restricted to a start of 1000 x strength and divided into ``passes``. At
        strength p/N this is exactly the tail of the N-step schedule img2img would
        take; between those points it keeps moving. The img2img way -- the last
        int(N x strength) of an N-step schedule -- can only start where a whole N
        puts a step, so with 2 passes strength 0.50-0.66 all rendered as 0.5 and
        0.67-0.99 all as 0.67.
        """
        span = self._train_steps * strength
        t = np.round(span * (passes - np.arange(passes)) / passes) - 1
        sig = np.interp(t, np.arange(self._train_steps), self._train_sigmas)
        timesteps = torch.from_numpy(t.astype(np.float32)).to(self.device)
        # CPU, like diffusers' own sigmas: they are read one scalar at a time.
        sigmas = torch.from_numpy(np.append(sig, 0.0).astype(np.float32))
        return timesteps, sigmas

    @torch.no_grad()
    def __call__(
        self,
        image: np.ndarray,
        *,
        prompt: str,
        controls: dict[str, tuple[np.ndarray, float]] | None = None,
        strength: float,
        passes: int,
        noise: torch.Tensor,
        ancestral_eta: float = 1.0,
        conditioning: tuple[torch.Tensor, torch.Tensor] | None = None,
        feedback_diagnostic: bool = False,
    ) -> np.ndarray:
        """Generate one frame. See the module docstring for what runs compiled.

        ``controls`` maps ControlNet name -> (hint image, conditioning scale). A net
        the caller does not want is left out rather than passed at scale 0: an
        entry is a forward pass paid for.

        ``passes`` is the number of denoising passes that actually run, whatever the
        strength (see ``_schedule``).

        ``noise`` has ``noise_shape(passes)``: EVERY random draw of the frame. The
        sampler is Euler ancestral, which re-noises between passes, and at strength
        1.0 over two passes that injected draw is 99% of the second pass's input.
        Taken from the scheduler's own RNG, it made identical settings render a
        different image every frame -- a locked seed held only the first draw.
        """
        if tuple(noise.shape) != self.noise_shape(passes):
            raise ValueError(
                f"noise has shape {tuple(noise.shape)}, {passes} passes consume "
                f"{self.noise_shape(passes)}",
            )
        ancestral_eta = sampler_values({'ancestral_eta': ancestral_eta})['ancestral_eta']
        self.last_evaluations = {'unet': 0, 'controlnets': {}, 'vaeEncoder': 0, 'vaeDecoder': 0}
        self.last_sampling = {'requestedEta': ancestral_eta, 'effectiveEta': ancestral_eta if passes > 1 else None,
                              'interpassActive': passes > 1, 'strength': strength, 'passes': passes,
                              'classifierFreeGuidance': False, 'steps': []}
        if conditioning is None:
            self.set_prompt(prompt)
            _, hidden, pooled = self._prompt_cache
        else:
            if not isinstance(conditioning, tuple) or len(conditioning) != 2:
                raise ValueError('Explicit conditioning needs hidden and pooled tensors')
            hidden, pooled = conditioning
            unet = self.engines['unet']
            for value, binding in ((hidden, 'encoder_hidden_states'), (pooled, 'text_embeds')):
                if not isinstance(value, torch.Tensor) or tuple(value.shape) != tuple(unet.shapes[binding]) or value.dtype != self.dtype or value.device != noise.device:
                    raise ValueError(f'Explicit conditioning differs from checked {binding} binding')
            if not (torch.isfinite(hidden).all() & torch.isfinite(pooled).all()):
                raise ValueError('Explicit conditioning must be finite')

        if feedback_diagnostic:
            input_tensor = self._to_latent_input(image)
            init = self.engines["vae_encoder"](image=input_tensor)
        else:
            init = self.engines["vae_encoder"](image=self._to_latent_input(image))
        self.last_evaluations['vaeEncoder'] += 1
        # TAESDXL's scaling_factor is 1.0, so there is no latent rescale here. Cloned
        # because engine output buffers are reused by the next call.
        latents = init["latent"].clone()

        timesteps, sigmas = self._schedule(strength, passes)
        noise = noise.to(self.dtype)
        # Noised at the latent's precision, as diffusers' add_noise does.
        latents = latents + noise[:1] * sigmas[0].to(self.device, self.dtype)

        # Each named net costs a full forward pass per step, which is the honest
        # price of running two: on a 4090 that is ~11 ms each.
        active = [
            (f'controlnet_{name}', self.engines[f"controlnet_{name}"], self._to_control(img), scale)
            for name, (img, scale) in (controls or {}).items()
        ]

        if feedback_diagnostic:
            # Private matched-feedback diagnostic: observation only, adds CPU synchronization.
            def tensor_record(value):
                return {"sha256": hashlib.sha256(value.detach().cpu().contiguous().numpy().tobytes()).hexdigest(),
                        "shape": list(value.shape), "dtype": str(value.dtype)}
            self.feedback_input_witness = {
                "vaeInput": tensor_record(input_tensor), "encodedLatent": tensor_record(init["latent"]),
                "initialNoisedLatent": tensor_record(latents), "noise": tensor_record(noise),
                "hidden": tensor_record(hidden), "pooled": tensor_record(pooled),
                "timeIds": tensor_record(self.time_ids),
                "controls": {name: {"tensor": tensor_record(hint), "scale": scale}
                             for name, _, hint, scale in active},
            }

        for i, t in enumerate(timesteps):
            sigma, sigma_next = sigmas[i], sigmas[i + 1]
            model_in = (latents / ((sigma**2 + 1) ** 0.5)).to(self.dtype)
            t_vec = t.reshape(1).to(self.dtype)
            common = {
                "sample": model_in,
                "timestep": t_vec,
                "encoder_hidden_states": hidden,
                "text_embeds": pooled,
                "time_ids": self.time_ids,
            }

            if active:
                # Scales are applied HERE rather than inside the engine so they stay
                # live per beat; baking one in would make an art-direction parameter
                # require a rebuild to move. Multiple ControlNets SUM their scaled
                # residuals -- what "using both" means, and what diffusers does with
                # a list.
                residuals = None
                for name, engine, cond, scale in active:
                    out = engine(**common, controlnet_cond=cond)
                    self.last_evaluations['controlnets'][name] = self.last_evaluations['controlnets'].get(name, 0) + 1
                    if residuals is None:
                        residuals = {n: out[n] * scale for n in self.residual_names}
                    else:
                        for n in self.residual_names:
                            residuals[n] = residuals[n] + out[n] * scale
            else:
                residuals = self._zero_residuals

            noise_pred = self.engines["unet"](**common, **residuals)["noise_pred"]
            self.last_evaluations['unet'] += 1
            # The Euler ancestral step (diffusers' EulerAncestralDiscreteScheduler),
            # written out because the scheduler draws its injected noise itself.
            sample = latents.float()
            denoised = sample - sigma * noise_pred
            sigma_down, sigma_up = ancestral_step(sigma, sigma_next, ancestral_eta)
            self.last_sampling['steps'].append({'sigma': float(sigma), 'nextSigma': float(sigma_next),
                                                'down': float(sigma_down), 'up': float(sigma_up)})
            latents = sample + (sample - denoised) / sigma * (sigma_down - sigma)
            if i + 1 < passes:
                latents = latents + noise[i + 1 : i + 2] * sigma_up
            latents = latents.to(self.dtype)

        decoded = self.engines["vae_decoder"](latent=latents)["image"]
        self.last_evaluations['vaeDecoder'] += 1
        return self._to_bgr(decoded)
