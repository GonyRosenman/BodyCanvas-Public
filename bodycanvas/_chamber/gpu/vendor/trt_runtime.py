"""Loading and running the TensorRT engines the build stage produced.

This is the runtime half. `dev_scripts/trt/` builds engines; this module is what the
diffusion lane uses to execute one. It deliberately knows nothing about diffusion --
it is a thin, checked wrapper over "hand TensorRT some tensors, get tensors back" --
so the pipeline logic stays in one place and this stays testable on its own.

WHY THE SHAPE AND DTYPE CHECKS ARE NOT OPTIONAL

A TensorRT engine built with static shapes will happily accept a pointer to a buffer
of the wrong size. It does not bounds-check; it reads what the plan says is there.
The failure mode is therefore not an exception, it is a plausible-looking wrong
image, or a silent read past the end of an allocation. Every input is checked against
the engine's own declared binding before its address is handed over, because the
alternative is a class of bug that cannot be debugged from the output.

WHY OUTPUT BUFFERS ARE ALLOCATED ONCE

At 15-30 fps, allocating output tensors per frame puts steady pressure on the CUDA
caching allocator for no benefit -- the shapes never change, that being the entire
premise of a static engine. They are allocated at load and reused. The consequence is
a real constraint on the caller and is stated in `__call__`: the returned tensors are
views on engine-owned memory and are overwritten by the next call. Clone if you need
to keep one.

OFFLINE-FIRST (C14)

Nothing here fetches anything. Engines are local files produced by an explicit build
step and loaded by path. A missing engine raises with the exact command that builds
it, rather than falling back to downloading or to a slower path -- a silent fallback
to eager PyTorch would turn "the engine did not load" into "the room is mysteriously
slow tonight", which is precisely the diagnosis we do not want to be making live.
"""
from __future__ import annotations

import logging
from pathlib import Path

import torch

logger = logging.getLogger(__name__)


class TRTModule:
    """One deserialized engine, callable like a function.

    Not a `torch.nn.Module`: it holds no parameters, cannot be moved between devices,
    and must not be swept up by anything that walks a module tree expecting to find
    trainable state. Making it look like a Module would invite exactly that.
    """

    def __init__(self, engine_path: Path | str):
        """Deserialize *engine_path* and bind its output buffers."""
        self.path = Path(engine_path)
        if not self.path.exists():
            raise FileNotFoundError(
                f"TensorRT engine missing: {self.path}\n"
                f"  build it:  python dev_scripts/trt/build_engines.py "
                f"{self.path.name.split('.')[0]}",
            )

        # Importing CPU pipeline arithmetic must not require the optional SDK.
        # An actual engine request still fails before deserialization if absent.
        try:
            import tensorrt as trt
        except ImportError as exc:
            raise RuntimeError(
                f"TensorRT is not installed; cannot load engine {self.path}. "
                "Check the local TensorRT installation with "
                "python dev_scripts/trt/doctor.py",
            ) from exc

        # Only our engine binding types are supported; a new dtype must be
        # deliberately added rather than silently accommodated.
        trt_to_torch = {
            trt.DataType.FLOAT: torch.float32,
            trt.DataType.HALF: torch.float16,
            trt.DataType.INT32: torch.int32,
            trt.DataType.INT64: torch.int64,
            trt.DataType.BOOL: torch.bool,
            trt.DataType.INT8: torch.int8,
        }
        class _Logger(trt.ILogger):
            """Route TensorRT's runtime diagnostics into Chamber's logging, not stdout."""

            def log(self, severity, msg):
                if severity <= trt.ILogger.ERROR:
                    logger.error("tensorrt: %s", msg)
                elif severity == trt.ILogger.WARNING:
                    logger.warning("tensorrt: %s", msg)
        # TensorRT can log throughout the engine lifetime, after this local
        # Runtime object is released; keep its logger alive with the engine.
        self._trt_logger = _Logger()
        runtime = trt.Runtime(self._trt_logger)
        self.engine = runtime.deserialize_cuda_engine(self.path.read_bytes())
        if self.engine is None:
            raise RuntimeError(
                f"could not deserialize {self.path.name}. An engine is bound to the "
                "GPU architecture and TensorRT version it was built with -- if either "
                "changed, rebuild rather than reusing this file.",
            )
        self.context = self.engine.create_execution_context()

        self.input_names: list[str] = []
        self.output_names: list[str] = []
        self.shapes: dict[str, tuple[int, ...]] = {}
        self.dtypes: dict[str, torch.dtype] = {}
        for i in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(i)
            trt_dtype = self.engine.get_tensor_dtype(name)
            if trt_dtype not in trt_to_torch:
                raise RuntimeError(
                    f"{self.path.name}: binding {name!r} has unsupported dtype "
                    f"{trt_dtype}; add it to trt_to_torch deliberately",
                )
            self.shapes[name] = tuple(self.engine.get_tensor_shape(name))
            self.dtypes[name] = trt_to_torch[trt_dtype]
            if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT:
                self.input_names.append(name)
            else:
                self.output_names.append(name)

        # Allocated once; see module docstring on the reuse contract.
        self.outputs = {
            n: torch.empty(self.shapes[n], dtype=self.dtypes[n], device="cuda")
            for n in self.output_names
        }
        for n, buf in self.outputs.items():
            self.context.set_tensor_address(n, buf.data_ptr())
        # Enqueued on the default stream, TensorRT adds a cudaStreamSynchronize to
        # every launch. `__call__` orders this stream against the caller's.
        self.stream = torch.cuda.Stream()

        logger.info(
            "loaded %s (%d in / %d out)",
            self.path.name, len(self.input_names), len(self.output_names),
        )

    def __call__(self, **inputs: torch.Tensor) -> dict[str, torch.Tensor]:
        """Run the engine.

        Returns engine-owned buffers that the NEXT call overwrites. Clone anything
        you intend to keep across calls.
        """
        missing = set(self.input_names) - set(inputs)
        if missing:
            raise ValueError(
                f"{self.path.name}: missing input(s) {sorted(missing)}; "
                f"engine expects {self.input_names}",
            )

        # Every tensor whose pointer is bound stays referenced until the launch is
        # enqueued: a released contiguous copy's block goes straight back to the CUDA
        # caching allocator, and the next input's copy would be placed on top of it.
        # Releasing after enqueue is safe because of the wait-back below.
        bound: list[torch.Tensor] = []
        for name in self.input_names:
            t = inputs[name]
            want_shape, want_dtype = self.shapes[name], self.dtypes[name]
            if tuple(t.shape) != want_shape:
                raise ValueError(
                    f"{self.path.name}: input {name!r} has shape {tuple(t.shape)}, "
                    f"engine was built for {want_shape}. A static engine cannot "
                    "reshape -- rebuild it for the geometry you want.",
                )
            if t.dtype != want_dtype:
                raise ValueError(
                    f"{self.path.name}: input {name!r} is {t.dtype}, "
                    f"engine binding is {want_dtype}",
                )
            # Contiguity is not cosmetic here: we pass a raw pointer, so a strided
            # view would be read as if it were densely packed.
            if not t.is_contiguous():
                t = t.contiguous()
            bound.append(t)
            self.context.set_tensor_address(name, t.data_ptr())

        # The engine starts after everything already queued on the caller's stream,
        # which is where its inputs were written; the caller's later work -- reading
        # `self.outputs`, reusing the blocks of inputs released on return -- starts
        # after the engine. Both waits are GPU-side events. They cover block reuse
        # only because every tensor bound here was allocated on the caller's stream.
        caller = torch.cuda.current_stream()
        self.stream.wait_stream(caller)
        if not self.context.execute_async_v3(self.stream.cuda_stream):
            raise RuntimeError(f"{self.path.name}: execute_async_v3 failed")
        caller.wait_stream(self.stream)
        return self.outputs


def load_engines(names: list[str]) -> dict[str, TRTModule]:
    """Load several engines, reporting ALL that are missing rather than the first.

    A collaborator who has built nothing should be told the whole build command in
    one go, not discover the next missing engine each time they re-run.
    """
    from . import trt_spec as spec  # noqa: PLC0415

    paths = {n: spec.engine_path(n) for n in names}
    absent = [n for n, p in paths.items() if not p.exists()]
    if absent:
        raise FileNotFoundError(
            "missing TensorRT engine(s): " + ", ".join(absent) + "\n"
            "  build them:  python dev_scripts/trt/export_onnx.py "
            + " ".join(absent) + "\n"
            "               python dev_scripts/trt/build_engines.py "
            + " ".join(absent),
        )
    return {n: TRTModule(p) for n, p in paths.items()}
