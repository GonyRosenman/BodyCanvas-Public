"""Checked neural operators for the existing single SDXL sampling loop.

No hardware detection, model import or loading occurs on module import. The
explicit eager factory needs local revision paths plus a full file-hash manifest.
Public Diffusers model classes are used, never a Diffusers pipeline/scheduler.
"""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from . import trt_spec as spec


@dataclass
class Operators:
    backend: str
    device: object
    dtype: object
    engines: dict
    base_dir: str
    artifacts: dict | None = None
    depth_loader: object = None
    models_loaded: bool = False

    def depth(self):
        if self.depth_loader is None:
            raise RuntimeError("This operator set has no selected depth loader")
        return self.depth_loader()


def trt_operators():
    import torch
    from .trt_runtime import load_engines
    return Operators("sdxl-turbo-tensorrt", "cuda", torch.float16,
                     load_engines(spec.PIPELINE_ENGINES), spec.base_model_dir())


class TensorOperator:
    """Exact named-tensor adapter; no casts, resize, omitted inputs or fallback."""
    def __init__(self, inputs, outputs, *, device, dtype, call, owner=None):
        self.input_names, self.output_names = list(inputs), list(outputs)
        self.shapes = {**inputs, **outputs}
        self.dtypes = {k: dtype for k in self.shapes}
        self.device, self.call = device, call
        self.owner = owner
        self.outputs = {}

    def __call__(self, **inputs):
        import torch
        if set(inputs) != set(self.input_names):
            raise ValueError("Neural operator input binding names differ")
        def check(name, value):
            if (not isinstance(value, torch.Tensor) or tuple(value.shape) != self.shapes[name]
                    or value.dtype != self.dtypes[name] or value.device != self.device
                    or not torch.isfinite(value).all()):
                raise ValueError("Neural operator tensor contract differs: " + name)
        for name, value in inputs.items():
            check(name, value)
        outputs = self.call(**inputs)
        if not isinstance(outputs, dict) or set(outputs) != set(self.output_names):
            raise ValueError("Neural operator output binding names differ")
        for name, value in outputs.items():
            check(name, value)
        self.outputs = outputs
        return outputs


def snapshot_relative(repo):
    return Path("models--" + repo.replace("/", "--")) / "snapshots" / spec.pinned_revision(repo)


def required_files(repo):
    if repo == spec.BASE_MODEL:
        files = ["unet/config.json", "unet/diffusion_pytorch_model.fp16.safetensors",
                 "scheduler/scheduler_config.json"]
        for folder in ("text_encoder", "text_encoder_2"):
            files += [folder + "/config.json", folder + "/model.fp16.safetensors"]
        for folder in ("tokenizer", "tokenizer_2"):
            files += [folder + "/" + p for p in
                      ("vocab.json", "merges.txt", "tokenizer_config.json", "special_tokens_map.json")]
        return files
    if repo == spec.DEPTH_MODEL:
        return ["config.json", "model.safetensors"]
    return ["config.json", "diffusion_pytorch_model.safetensors"]


def checked_snapshot(cache, manifest, repo):
    """Manifest keys are exact hub-relative pinned file paths; never trust a repo ID alone."""
    root = Path(cache).resolve(strict=True)
    snapshot = root / snapshot_relative(repo)
    if not snapshot.is_dir():
        raise FileNotFoundError("Missing pinned local model snapshot: " + str(snapshot))
    files = manifest.get("files", {})
    names = set(required_files(repo))
    # Optional tokenizer/config metadata can alter conditioning too. Pin it if
    # present; never let a loader discover an unverified auxiliary JSON/text file.
    scopes = {Path(name).parts[0] for name in names} if repo == spec.BASE_MODEL else {"."}
    for scope in scopes:
        for path in (snapshot / scope).rglob("*"):
            if path.is_file() and path.suffix in (".json", ".txt"):
                name = path.relative_to(snapshot).as_posix()
                if name.endswith(".index.json"):
                    raise ValueError("Sharded original weights are not admitted by this fixed file contract")
                names.add(name)
    for name in sorted(names):
        relative = snapshot_relative(repo) / name
        path = root / relative
        pin = files.get(relative.as_posix())
        if (not isinstance(pin, dict) or set(pin) != {"bytes", "sha256"}
                or type(pin["bytes"]) is not int or pin["bytes"] <= 0
                or not isinstance(pin["sha256"], str) or len(pin["sha256"]) != 64
                or any(c not in "0123456789abcdef" for c in pin["sha256"])):
            raise ValueError("Missing/invalid original-weight file pin: " + relative.as_posix())
        if not path.resolve(strict=True).is_relative_to(root):
            raise ValueError("Model file escaped the selected local cache")
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                size += len(chunk); digest.update(chunk)
        if size != pin["bytes"] or digest.hexdigest() != pin["sha256"]:
            raise ValueError("Original-weight file differs from its pin: " + relative.as_posix())
    return str(snapshot)


def residual_shapes(unet):
    """Read standard SDXL down-path module geometry, without running a model."""
    h, w = spec.LATENT_H, spec.LATENT_W
    c = unet.conv_in.out_channels
    shapes = [(1, c, h, w)]
    for block in unet.down_blocks:
        for resnet in block.resnets:
            c = resnet.out_channels
            shapes.append((1, c, h, w))
        down = block.downsamplers
        if down:
            if len(down) != 1 or h % 2 or w % 2:
                raise ValueError("Unsupported SDXL downsample geometry")
            h //= 2; w //= 2
            shapes.append((1, c, h, w))
    return {**{f"down_{i}": shape for i, shape in enumerate(shapes)}, "mid": (1, c, h, w)}


def wrap_models(unet, vae, controls, *, device, dtype):
    """Adapt public model results to the current engine binding names."""
    if (vae.config.scaling_factor != 1.0 or vae.config.latent_channels != spec.LATENT_CHANNELS
            or vae.spatial_scale_factor != spec.LATENT_SCALE
            or set(controls) != set(spec.CONTROLNETS)):
        raise ValueError("TinyVAE or selected ControlNets differ from the fixed graph")
    residuals = residual_shapes(unet)
    common = {"sample": (1, 4, spec.LATENT_H, spec.LATENT_W), "timestep": (1,),
              "encoder_hidden_states": (1, spec.TOKENS, spec.CROSS_ATTENTION_DIM),
              "text_embeds": (1, spec.TEXT_EMBED_DIM), "time_ids": (1, spec.TIME_IDS)}
    image = (1, 3, spec.HEIGHT, spec.WIDTH)
    latent = common["sample"]
    def op(inputs, outputs, call, owner):
        return TensorOperator(inputs, outputs, device=device, dtype=dtype, call=call, owner=owner)
    def model_args(sample, timestep, encoder_hidden_states, text_embeds, time_ids):
        return dict(sample=sample, timestep=timestep, encoder_hidden_states=encoder_hidden_states,
                    added_cond_kwargs={"text_embeds": text_embeds, "time_ids": time_ids})
    def denoise(**values):
        args = model_args(**{k: values[k] for k in common})
        down = tuple(values[k] for k in residuals if k != "mid")
        result = unet(**args, down_block_additional_residuals=down,
                      mid_block_additional_residual=values["mid"], return_dict=False)
        return {"noise_pred": result[0]}
    engines = {
        # Public TinyVAE encode/decode already implement [-1,1] conversion.
        "vae_encoder": op({"image": image}, {"latent": latent},
                          lambda image: {"latent": vae.encode(image, return_dict=False)[0]}, vae),
        "vae_decoder": op({"latent": latent}, {"image": image},
                          lambda latent: {"image": vae.decode(latent, return_dict=False)[0]}, vae),
        "unet": op({**common, **residuals}, {"noise_pred": latent}, denoise, unet),
    }
    for name, model in controls.items():
        if len(model.controlnet_down_blocks) != len(residuals) - 1:
            raise ValueError("ControlNet residual count differs from the shared UNet")
        def controlled(*, controlnet_cond, _model=model, **values):
            down, mid = _model(**model_args(**values), controlnet_cond=controlnet_cond,
                               conditioning_scale=1.0, guess_mode=False, return_dict=False)
            if len(down) != len(residuals) - 1:
                raise ValueError("ControlNet returned a different residual count")
            return {**{f"down_{i}": value for i, value in enumerate(down)}, "mid": mid}
        engines["controlnet_" + name] = op({**common, "controlnet_cond": image}, residuals, controlled, model)
    return engines


def eager_operators(*, device, dtype, cache_root, manifest):
    # Selection comes from a separate host-capability/admission owner, never here.
    if device not in ("cpu", "mps", "cuda:0") or dtype not in ("float16", "float32"):
        raise ValueError("Explicit supported Torch device and dtype are required")
    if device == "cpu" and dtype != "float32":
        raise ValueError("CPU candidate requires an explicit float32 profile")
    if not isinstance(manifest, dict) or set(manifest) != {"schema", "files"} or manifest["schema"] != "chamber.local-model-files/1" or not isinstance(manifest["files"], dict):
        raise ValueError("Explicit local original-weight manifest required")
    repos = (spec.BASE_MODEL, spec.VAE_MODEL, *spec.CONTROLNETS.values())
    paths = {repo: checked_snapshot(cache_root, manifest, repo) for repo in repos}
    # No imports/loading before all requested original files pass local checks.
    import torch
    from diffusers import AutoencoderTiny, ControlNetModel, UNet2DConditionModel
    selected_device, selected_dtype = torch.device("mps:0" if device == "mps" else device), getattr(torch, dtype)
    options = dict(local_files_only=True, use_safetensors=True, torch_dtype=selected_dtype)
    unet = UNet2DConditionModel.from_pretrained(paths[spec.BASE_MODEL], subfolder="unet", variant="fp16", **options).to(selected_device).eval()
    vae = AutoencoderTiny.from_pretrained(paths[spec.VAE_MODEL], **options).to(selected_device).eval()
    controls = {name: ControlNetModel.from_pretrained(paths[repo], **options).to(selected_device).eval()
                for name, repo in spec.CONTROLNETS.items()}
    engines = wrap_models(unet, vae, controls, device=selected_device, dtype=selected_dtype)
    def depth_loader():
        path = checked_snapshot(cache_root, manifest, spec.DEPTH_MODEL)
        from transformers import AutoModelForDepthEstimation
        model = AutoModelForDepthEstimation.from_pretrained(path, **options).to(selected_device).eval()
        operator = TensorOperator({"pixel_values": (1, 3, spec.DEPTH_H, spec.DEPTH_W)},
                                  {"depth": (1, spec.DEPTH_H, spec.DEPTH_W)},
                                  device=selected_device, dtype=selected_dtype,
                                  call=lambda pixel_values: {"depth": model(pixel_values=pixel_values).predicted_depth}, owner=model)
        return operator, {"source_model": spec.DEPTH_MODEL, "source_revision": spec.pinned_revision(spec.DEPTH_MODEL)}
    return Operators("sdxl-turbo-torch", selected_device, selected_dtype, engines,
                     paths[spec.BASE_MODEL], {"manifestSha256": hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()}, depth_loader,
                     models_loaded=True)
