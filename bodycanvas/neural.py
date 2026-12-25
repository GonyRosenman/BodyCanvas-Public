"""Explicit model owner: separate actual camera/depth from imagined conditioning."""
import hashlib
import json
import os
from pathlib import Path
import time


def image_sha(image):return hashlib.sha256(image.tobytes()).hexdigest()


class NeuralWorld:
    def __init__(self,config,admission):
        startup=time.perf_counter();timings={}
        admission.assert_owned()
        self.admission=admission;self.config=config;self.frame=0;self.previous=None;self.epoch=None;self.bank=None
        self.travel=None;self.last_generation_time=None
        os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",
            CHAMBER_TRT_ENGINE_ROOT=config["engineRoot"],CHAMBER_GPU_MODEL_CACHE=config["modelCache"])
        from ._chamber.gpu.vendor import trt_spec as spec
        # The declaration reads environment variables on import; require this owner
        # to be constructed before any accidental earlier import with other paths.
        if Path(spec.ENGINE_ROOT)!=Path(config["engineRoot"]):
            raise RuntimeError("The numerical core was imported with another engine root")
        from ._chamber.gpu.vendor.trt_pipeline import TRTStreamPipeline
        import torch
        self.torch=torch
        timings['imports']=time.perf_counter()-startup
        backend=config.get("backend","tensorrt")
        if backend=="tensorrt":
            from .assets import verify_engines
            tick=time.perf_counter()
            self.artifacts=verify_engines(spec)
            timings['engineIntegrity']=time.perf_counter()-tick;tick=time.perf_counter()
            self.pipe=TRTStreamPipeline()
            timings['pipelineConstruction']=time.perf_counter()-tick;tick=time.perf_counter()
            from ._chamber.gpu.vendor.trt_runtime import TRTModule
            depth_engine=TRTModule(spec.engine_path("depth"))
            timings['depthConstruction']=time.perf_counter()-tick
        elif backend=="torch":
            from ._chamber.gpu.vendor.eager_ops import eager_operators
            manifest=json.loads(Path(config["weightManifest"]).read_text())
            operators=eager_operators(device="cuda:0",dtype="float16",cache_root=config["modelCache"],manifest=manifest)
            self.pipe=TRTStreamPipeline(operators=operators)
            depth_engine,depth_pin=operators.depth()
            self.artifacts={"weights":operators.artifacts,"depth":depth_pin}
            if config.get("pastAttention",False):
                from .temporal import PastAttention
                self.bank=PastAttention(operators.engines["unet"].owner,max_tokens=config.get("pastTokens",512))
                original=operators.engines["unet"].call
                def sampled(**values):
                    self.bank.step(self._step,float(values["timestep"].item()));self._step+=1
                    return original(**values)
                operators.engines["unet"].call=sampled
        else:raise ValueError("Explicit supported backend required")
        from ._chamber.gpu.depth import RelativeDepth
        # torch.device('cuda') has no explicit index and is not equal to the
        # observed cuda:0 tensor device; the admitted backend always selects GPU0.
        self.depth_estimator=RelativeDepth(depth_engine,device="cuda:0")
        self.generator=torch.Generator(device=self.pipe.device)
        from .memory import SceneMemory
        self.memory=SceneMemory(config.get("sceneReferenceHalfLife",30.))if config.get("sceneReference",False)else None
        self.prepared={"backend":self.pipe.operators.backend,"device":str(self.pipe.device),"dtype":str(self.pipe.dtype),
            "canvas":[self.pipe.width,self.pipe.height],"models":{repo:spec.pinned_revision(repo)for repo in(spec.BASE_MODEL,spec.VAE_MODEL,*spec.CONTROLNETS.values(),spec.DEPTH_MODEL)},
            "actualGpu":torch.cuda.get_device_name(0),"pastAttention":self.bank is not None,"startupTimingsSeconds":timings}

    def reset_scene(self,config):
        """Reuse checked model owners, while starting a genuinely independent scene."""
        for key in("backend","engineRoot","modelCache","weightManifest","pastAttention","pastTokens"):
            if config.get(key)!=self.config.get(key):raise ValueError("A resident scene cannot change its model owners: "+key)
        from .memory import SceneMemory
        self.config=dict(config);self.previous=None;self.epoch=None;self.frame=0
        self.travel=None;self.last_generation_time=None
        self.depth_estimator.window.reset()
        self.memory=SceneMemory(config.get("sceneReferenceHalfLife",30.))if config.get("sceneReference",False)else None
        if self.bank:self.bank.reset()

    def render(self,camera,signals,field,*,disabled_regions=(),depth_scale=None,
               generation_time=None,live_controls=None,prompt=None,prompt_encoding=None):
        self.admission.assert_owned()
        import cv2
        import numpy as np
        from ._chamber.gpu.geometry import FrameGeometry
        from ._chamber.gpu.vendor.hint_builder import _openpose_keypoints,_draw_openpose_body,OpenPoseBodyStyle
        o=signals.observation;reset=self.epoch!=signals.epoch
        settings={**self.config,**(live_controls or {})};render_time=o.time if generation_time is None else generation_time
        if live_controls and 'strength'in live_controls:settings['initialStrength']=live_controls['strength']
        prompt=field.theme.prompt if prompt is None else prompt
        if reset:
            self.previous=None
            self.travel=None;self.last_generation_time=None
            if self.memory:self.memory.reset()
        self.epoch=signals.epoch
        geometry=FrameGeometry(o.width,o.height,self.pipe.width,self.pipe.height)
        base=geometry.adapt(camera)
        start=time.perf_counter()
        # Estimate only actual adapted camera pixels, never feedback or a dream canvas.
        depth,depth_witness=self.depth_estimator.estimate(base,o.time,reset=reset)
        mode=self.config.get("conditioningMode","world")
        reference=self.memory.image()if self.memory else None
        field_depth=depth if self.config.get("fieldDepth",True)else None
        if mode=="world":conditioning=field.conditioning(base,self.previous,render_time,reference=reference,
            reference_weight=self.config.get("sceneReferenceWeight",.82),depth=field_depth,disabled_regions=disabled_regions)
        elif mode=="camera":conditioning=base.copy()
        else:raise ValueError("Explicit supported conditioning mode required")
        controls={};scale=settings.get("depthScale",.25)if depth_scale is None else depth_scale
        if scale>0:controls["depth"]=(cv2.cvtColor(depth,cv2.COLOR_GRAY2BGR),scale)
        pose_scale=settings.get("poseScale",.18)
        if pose_scale>0:
            # Unavailable geometry stays unavailable to OpenPose, not an edge joint.
            pose=[{"x":p.x,"y":p.y,"z":0.,"visibility":1.}if p is not None else
                  {"x":0.,"y":0.,"z":0.,"visibility":0.}for p in signals.pose]
            hint=np.zeros_like(base);points=_openpose_keypoints(pose,geometry)
            if any(p is not None for p in points):
                _draw_openpose_body(hint,points,OpenPoseBodyStyle.XINSIR_SDXL)
                controls["pose"]=(hint,pose_scale)
        passes=settings.get("initialPasses",settings.get("passes",2))if self.previous is None else settings.get("passes",2)
        seed=self.config.get("seed",42)
        if settings.get('streamDynamics',False):
            from ._chamber.gpu.vendor.seed_travel import SeedTravel
            if self.travel is None:self.travel=SeedTravel(seed)
            dt=0 if self.last_generation_time is None else max(0,render_time-self.last_generation_time)
            noise=self.travel.noise(self.pipe.noise_shape(passes),device=self.pipe.device,dtype=self.pipe.dtype,
                dt=dt,enabled=True,locked=False,speed=settings.get('noiseTravel',2.),variation=0.)
        else:
            self.generator.manual_seed(seed)
            noise=self.torch.randn(self.pipe.noise_shape(passes),device=self.pipe.device,dtype=self.pipe.dtype,generator=self.generator)
        self.last_generation_time=render_time
        flow=getattr(field,'flow',None)
        base_noise_sha=None
        if flow is not None:
            base_noise_sha=hashlib.sha256(noise.detach().cpu().numpy().tobytes()).hexdigest()
            noise=flow.stir(noise,settings.get('bodyGain',1.))
        self._step=0
        if self.bank:self.bank.begin(self.frame,o.time,signals.epoch)
        try:
            with self.torch.inference_mode():
                strength=settings.get("initialStrength",settings.get("strength",.58))if self.previous is None else settings.get("strength",.58)
                frame=self.pipe(conditioning,prompt=prompt,controls=controls,
                    strength=strength,passes=passes,noise=noise,
                    ancestral_eta=settings.get("ancestralEta",0.),conditioning=prompt_encoding)
            if self.bank:self.bank.commit()
        except BaseException:
            if self.bank:self.bank.abort()
            raise
        self.torch.cuda.synchronize()
        elapsed=time.perf_counter()-start
        self.previous=frame.copy();self.frame+=1
        if self.memory:self.memory.observe(frame,o.time)
        witness={"frame":self.frame,"source":o.source,"sourceFrame":o.frame,"sourceTime":render_time,"cameraSourceTime":o.time,"sourceEpoch":signals.epoch,
            "generationSeconds":elapsed,"rawCameraSha256":image_sha(camera),"adaptedCameraSha256":image_sha(base),
            "conditioningMode":mode,"noiseDevice":str(noise.device),"noiseDtype":str(noise.dtype),
            "conditioningSha256":image_sha(conditioning),"outputSha256":image_sha(frame),
            "sceneDepth":depth_witness,"depthScale":scale,"poseScaleApplied":controls.get("pose",(None,0))[1],
            "controlHints":{name:{"sha256":image_sha(image),"scale":value}for name,(image,value)in controls.items()},
            "evaluations":self.pipe.last_evaluations,"sampling":self.pipe.last_sampling,
            "seed":seed,"prompt":prompt,"disabledRegions":list(disabled_regions),"field":dict(field.last_witness),
            "noiseTravel":self.travel.position()if self.travel is not None else None,
            "noiseSha256":hashlib.sha256(noise.detach().cpu().numpy().tobytes()).hexdigest()if settings.get('streamDynamics')else None,
            "baseNoiseSha256":base_noise_sha,"bodyFlow":flow.witness()if flow is not None else None,
            "fieldDepthApplied":field.last_witness.get('depthApplied',field_depth is not None),"disabledRegionsScope":"spatial field and fingertip ribbons; pose ControlNet held unchanged",
            "sceneReference":{**self.memory.witness(),"inputSha256":image_sha(reference)if reference is not None else None}if self.memory else None,
            "temporal":self.bank.witness()if self.bank else {"kind":"image_feedback_and_spatial_field; no_temporal_attention"}}
        return frame,depth,conditioning,witness

    def close(self):
        if self.bank:self.bank.close()
        self.previous=None;self.memory=None;self.bank=None;self.depth_estimator=None;self.pipe=None;self.generator=None
        import gc
        gc.collect();self.torch.cuda.empty_cache()
