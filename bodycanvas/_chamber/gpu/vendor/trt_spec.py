"""The one description of what we build, and what a built engine is allowed to be.

A TensorRT engine is not a portable artifact. It is compiled against an exact GPU
architecture, an exact TensorRT version, and -- because we build with static shapes
for speed -- an exact tensor geometry. An engine that disagrees with the process
loading it does not degrade; it fails to deserialize, or worse, silently produces
garbage. So the identity of an engine has to be checkable, and that means it has to
be DERIVED from one declaration rather than typed into a filename by hand.

Everything downstream imports from here: the ONNX exporter, the engine builder, the
environment doctor, and the runtime loader. Change a value in this file and every
one of them moves together, and every already-built engine on disk is correctly
recognised as stale. That is the whole point of the file.

WHY STATIC SHAPES

TensorRT can build dynamic-shape engines with an optimization profile spanning a
range. They are convenient and they are slower: the kernel selection has to be valid
across the whole range rather than tuned for one point. This is a real-time
installation with ONE canvas size, decided at boot and constant for the run, so the
range is a single point and we spend that flexibility on speed instead.

WHY 896x512 AND NOT THE BENCH'S 896x504

504 is not divisible by 64. An SDXL UNet takes the latent (already 1/8 of the image)
down three further factors of two, so the image side must be a multiple of 64 for
every skip connection to line up. 504/8 = 63, and 63 is odd -- the bench got away
with it because PyTorch pads and crops around the mismatch, and TensorRT with static
shapes will not. 512 is the nearest legal size and is also what comparable real-time
tools standardise on.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Engines are multi-gigabyte build outputs, not source. They live under the project
# (never %TEMP% -- AGENTS.md: virtualized agents and native tools resolve it
# differently) and are gitignored. Overridable so a collaborator with a small system
# drive can point this at another volume.
ENGINE_ROOT = Path(
    os.environ.get("CHAMBER_TRT_ENGINE_ROOT", str(PROJECT_ROOT / ".trt_engines"))
)
ONNX_ROOT = Path(
    os.environ.get("CHAMBER_TRT_ONNX_ROOT", str(PROJECT_ROOT / ".trt_onnx"))
)

# --- what we compile -------------------------------------------------------------
# Named by repo id here and pinned to a snapshot in MODEL_REVISIONS below. An engine
# built from a different snapshot of these weights is a different engine:
# build_engines.py records the pin in the manifest, and check_turbo_readiness refuses
# an engine whose recorded snapshot is not the current pin.
BASE_MODEL = "stabilityai/sdxl-turbo"
VAE_MODEL = "madebyollin/taesdxl"
CONTROLNETS = {
    "pose": "xinsir/controlnet-openpose-sdxl-1.0",
    "depth": "xinsir/controlnet-depth-sdxl-1.0",
}

# The files the uncompiled half of the pipeline reads from BASE_MODEL; everything
# else in the repo is weights the engines already carry.
_BASE_MODEL_PATTERNS = [
    "tokenizer*/*", "text_encoder*/config.json",
    "text_encoder*/model.fp16.safetensors", "scheduler/*",
]


def base_model_dir() -> str:
    """Local snapshot directory of ``BASE_MODEL`` at its pinned revision (C14).

    Every text-encoder, tokenizer and scheduler load is handed this path rather
    than the repo id: a repo id sends each load through ``hf_hub_download``, which
    asks huggingface.co for the latest revision on every boot and downloads it
    when ``main`` has moved. The revision is the pin, not ``refs/main``, so these
    weights are the snapshot the compiled UNet and ControlNets were built from
    even after a later download moves ``main``. A missing snapshot raises with the
    command that fetches it.
    """
    cache = os.environ.get("CHAMBER_GPU_MODEL_CACHE") or os.environ.get("HF_HUB_CACHE")
    if not cache:
        cache = str(Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub")
    snapshot = Path(cache) / "models--stabilityai--sdxl-turbo" / "snapshots" / pinned_revision(BASE_MODEL)
    if not snapshot.is_dir():
        raise FileNotFoundError("Pinned local SDXL-Turbo snapshot is missing: " + str(snapshot))
    return str(snapshot)



# The monocular depth estimator that FEEDS the depth ControlNet. Its geometry is its
# own, not the canvas: a ViT on 14-pixel patches, run small because at this size it
# is overhead-bound rather than compute-bound. See src/.../diffusion/depth.py.
DEPTH_MODEL = "depth-anything/Depth-Anything-V2-Small-hf"
DEPTH_W, DEPTH_H = 392, 224

# --- which snapshot of them --------------------------------------------------------
# The ONE declaration of which weights every local diffusion load reads: the turbo
# lane's compiled and uncompiled halves, and the SD 1.5 lane (its checkpoint and
# ControlNet are config-selected, its LCM-LoRA fixed). Every HF load passes
# ``revision=pinned_revision(repo)``; a load without it resolves ``refs/main``, which
# a re-run download moves, and the text encoders would then come from weights the
# compiled engines never saw. Each hash is the one snapshot this machine's HF cache
# held on 2026-10-09. Moving one makes boot refuse every engine built from that
# repo until it is rebuilt.
MODEL_REVISIONS: dict[str, str] = {
    BASE_MODEL: "71153311d3dbb46851df1931d3ca6e939de83304",
    VAE_MODEL: "b20258aaef75ef61e659c1e0f14f251cf0ad153e",
    CONTROLNETS["pose"]: "23f966cd5cfdd3f7729c903e243d87152162d2b7",
    CONTROLNETS["depth"]: "961552fa2913e3aa82cdfb32cb51bf182d95207c",
    DEPTH_MODEL: "5426e4f0f36572d16453bbda7a8389317b1bef99",
    "stable-diffusion-v1-5/stable-diffusion-v1-5": "451f4fe16113bff5a5d2269ed5ad43b0592e9a14",
    "lllyasviel/control_v11p_sd15_openpose": "9ae9f970358db89e211b87c915f9535c6686d5ba",
    "latent-consistency/lcm-lora-sdv1-5": "cf2fced511dbe7e26c8d1d397e728fbab875db4b",
}


def pinned_revision(repo_id: str) -> str:
    """Return the snapshot hash ``repo_id`` loads at; refuse an unpinned repo."""
    if repo_id not in MODEL_REVISIONS:
        raise RuntimeError(
            f"'{repo_id}' has no pinned snapshot revision. Every local diffusion "
            "model loads at an exact commit: add its installed snapshot hash "
            "(~/.cache/huggingface/hub/models--<org>--<name>/snapshots/) to "
            "MODEL_REVISIONS in src/chamber/engine/diffusion/trt_spec.py.",
        )
    return MODEL_REVISIONS[repo_id]


def download_command(repo_id: str, allow_patterns: list[str] | None = None) -> str:
    """Return the command that fetches ``repo_id`` at its pin into the local cache.

    The only network step for local diffusion weights: every runtime load, the
    preflight and the ONNX export read the cache with ``local_files_only``.
    """
    patterns = f", allow_patterns={allow_patterns}" if allow_patterns else ""
    return (
        'Pre-download with: python -c "from huggingface_hub import '
        f"snapshot_download; snapshot_download('{repo_id}', "
        f"revision='{pinned_revision(repo_id)}'{patterns})\""
    )

TURBO_CANVAS_HEIGHT, TURBO_CANVAS_WIDTH = 512, 896

WIDTH = TURBO_CANVAS_WIDTH
HEIGHT = TURBO_CANVAS_HEIGHT
LATENT_SCALE = 8
LATENT_W = WIDTH // LATENT_SCALE      # 112
LATENT_H = HEIGHT // LATENT_SCALE     # 64

# Batch is 1 because SDXL-Turbo is trained for guidance_scale=0.0. Classifier-free
# guidance is what doubles the batch on a normal SD pipeline; turbo does not use it,
# so the UNet sees one sample per step and the engine is built for exactly that.
BATCH = 1

# SDXL text conditioning geometry. These are properties of the architecture, not
# choices -- named so the exporter's dummy inputs are not magic numbers.
TOKENS = 77
CROSS_ATTENTION_DIM = 2048   # concat of both CLIP encoders
TEXT_EMBED_DIM = 1280        # pooled embed from encoder 2
TIME_IDS = 6                 # (orig_h, orig_w, crop_top, crop_left, target_h, target_w)
LATENT_CHANNELS = 4

# fp16 throughout. SDXL's stock VAE is fp16-unstable, which is why VAE_MODEL is the
# distilled TAESDXL rather than the stock autoencoder -- see local_mirror.py.
DTYPE = "fp16"

# Bumped by hand whenever the export or build logic changes in a way that makes an
# existing engine wrong even though every value above is unchanged. This is the one
# field that cannot be derived, because it describes THIS CODE rather than the model.
BUILD_REVISION = 1


@dataclass(frozen=True)
class EngineSpec:
    """Identity of one engine. Its hash is its directory name."""

    name: str
    source_model: str
    width: int = WIDTH
    height: int = HEIGHT
    batch: int = BATCH
    dtype: str = DTYPE
    revision: int = BUILD_REVISION

    def fingerprint(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:12]


ENGINES: dict[str, EngineSpec] = {
    "unet": EngineSpec("unet", BASE_MODEL),
    "vae_decoder": EngineSpec("vae_decoder", VAE_MODEL),
    "vae_encoder": EngineSpec("vae_encoder", VAE_MODEL),
    "depth": EngineSpec("depth", DEPTH_MODEL, width=DEPTH_W, height=DEPTH_H),
    **{
        f"controlnet_{k}": EngineSpec(f"controlnet_{k}", v)
        for k, v in CONTROLNETS.items()
    },
}


# What TRTStreamPipeline loads, which is every engine except the depth estimator's:
# that one has its own geometry and its own owner (DepthEstimator), and it feeds the
# depth ControlNet rather than being part of the sampling loop.
PIPELINE_ENGINES: tuple[str, ...] = tuple(n for n in ENGINES if n != "depth")


def gpu_arch() -> str:
    """`sm89` for a 4090. Engines are NOT portable across this value."""
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError(
            "no CUDA device visible; TensorRT engines cannot be built or loaded",
        )
    major, minor = torch.cuda.get_device_capability(0)
    return f"sm{major}{minor}"


def trt_version() -> str:
    import tensorrt

    return tensorrt.__version__


def engine_dir(arch: str | None = None, trt: str | None = None) -> Path:
    """Engines are namespaced by every axis that invalidates them.

    Two collaborators on different GPUs, or one collaborator across a TensorRT
    upgrade, therefore keep separate trees instead of overwriting each other with
    artifacts that look interchangeable and are not.
    """
    arch = arch or gpu_arch()
    trt = trt or trt_version()
    return ENGINE_ROOT / arch / f"trt{trt}" / f"{WIDTH}x{HEIGHT}"


def engine_manifest_path(**kw) -> Path:
    """Return the build record of an engine tree; see ``dev_scripts/trt/build_engines.py``."""
    return engine_dir(**kw) / "manifest.json"


def engine_path(name: str, **kw) -> Path:
    spec = ENGINES[name]
    return engine_dir(**kw) / f"{name}.{spec.fingerprint()}.engine"


def onnx_path(name: str) -> Path:
    return ONNX_ROOT / f"{WIDTH}x{HEIGHT}" / name / "model.onnx"
