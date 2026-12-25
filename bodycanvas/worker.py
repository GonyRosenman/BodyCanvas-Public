"""Private batch executor. Only bodycanvas.run admits its GPU process."""
import argparse
import json
import os
from pathlib import Path
import time
import sys
from .admission import Admission,YieldRequested


def execute(job,admission,model=None):
    if job.get('studio'):
        from .studio import serve
        return serve(job,admission,model,fixture=bool(job.get('studioFixture')))
    from .recording import Recording,native_path
    from .tracking import Tracker
    from .field import WorldField
    from .neural import NeuralWorld
    from .cadence import Cadence
    from .stream_replay import ticks,Tick
    from .story import program_for,StreamInput
    from .images import write_image
    import cv2
    out=native_path(job["out"])
    out.mkdir(parents=True,exist_ok=False)
    for name in ("neural","depth","conditioning"): (out/name).mkdir()
    (out/"job.json").write_text(json.dumps(job,indent=2)+"\n")
    from .assets import sha
    project=Path(__file__).resolve().parents[1]
    (out/"code-pins.json").write_text(json.dumps({p.relative_to(project).as_posix():sha(p)
        for p in(project/"bodycanvas").rglob("*.py")},indent=2)+"\n")
    recording=Recording(job["source"],job["start"],job["end"],job.get("sourceIndex"),job.get('cameraIndex'))
    tracker=Tracker();field=WorldField(theme=job.get("theme","bloom"));owns_model=model is None
    if model is not None:model.reset_scene(job["model"])
    started=time.perf_counter();cadence=Cadence(job.get("neuralFps",6),job["start"]);count=0;rows=0
    stream=bool(job.get('stream',False));program=program_for(job)if stream else None
    from .flow import make_flow
    flow=make_flow(job.get('bodyMaterial','flow'))if job.get('bodyFlow')else None
    if program:
        from dataclasses import asdict
        (out/'story.json').write_text(json.dumps({'beatSeconds':program.beat_seconds,'transitionSeconds':program.transition_seconds,
            'keyframes':[asdict(b)for b in program.beats]},indent=2)+'\n')
    samples=recording.samples()
    sequence=ticks(samples,job.get('neuralFps',8),job['end'])if stream else(Tick(s.time,s,(s,))for s in samples)
    encodings=None;origin=None
    try:
        with(out/"frames.jsonl").open("w",encoding="utf-8")as receipts:
            for tick in sequence:
                sample=tick.sample
                admission.assert_owned()
                if rows==0:
                    first=sample.camera();height,width=first.shape[:2]
                    setup=time.perf_counter()
                    if model is None:model=NeuralWorld(job["model"],admission)
                    origin=tick.time
                    if stream:encodings={beat.prompt:model.pipe.encode_prompt(beat.prompt)for beat in program.beats}
                    (out/"prepared.json").write_text(json.dumps({**model.prepared,"loadSeconds":time.perf_counter()-setup,"modelsReused":not owns_model},indent=2)+"\n")
                    (out/"artifacts.json").write_text(json.dumps(model.artifacts,indent=2)+"\n")
                    print(json.dumps({"event":"models_ready",**model.prepared}),flush=True)
                for arrival in tick.observations:
                    if flow is not None:flow.advance(arrival.time,field,program.at(max(0,arrival.time-origin)))
                    signals=tracker.update(arrival.observation(width,height));field.observe(signals);rows+=1
                observed=any(signals.availability[k]for k in("pose","face","hands"))
                rate=job.get("neuralFps",6)if observed else job.get("absenceFps",job.get("neuralFps",6))
                if not stream and not cadence.take(sample.time,rate):continue
                camera=sample.camera()
                if stream:
                    controls=program.at(tick.time-origin)
                    if job.get('bodyGainOverride')is not None:controls['bodyGain']=job['bodyGainOverride']
                    if job.get('controlOverrides'):controls.update(job['controlOverrides'])
                    controls['cameraAppearanceIndependent']=controls['cameraMix']==0 and controls['feedback']==0
                    controls['cameraIndependent']=controls['cameraAppearanceIndependent']and controls.get('bodyGain',0)==0
                    if flow is not None:flow.advance(tick.time,field,controls)
                    a,b=encodings[controls['fromPrompt']],encodings[controls['prompt']]
                    weight=controls['promptWeight']
                    encoding=tuple(model.torch.lerp(x,y,weight)for x,y in zip(a,b))
                    frame,depth,conditioning,witness=model.render(camera,signals,StreamInput(field,controls,flow),
                        generation_time=tick.time,live_controls=controls,prompt=controls['prompt'],prompt_encoding=encoding)
                    witness['story']=controls
                else:
                    frame,depth,conditioning,witness=model.render(camera,signals,field,
                        disabled_regions=tuple(job.get("disabledRegions",())),depth_scale=job.get("depthScaleOverride"))
                file=f"{count:06d}.png"
                for name,image in (("neural",frame),("depth",depth),("conditioning",conditioning)):
                    write_image(out/name/file,image)
                import hashlib
                witness.update(file=file,cameraJpeg=str(sample.jpeg),signals=signals.witness(),
                    rawLandmarksSha256=hashlib.sha256(json.dumps(sample.record,sort_keys=True,separators=(",",":")).encode()).hexdigest())
                if sample.camera_file is not None:
                    witness.update(cameraSourceTime=sample.camera_time,landmarkSourceTime=sample.time,
                        cameraVideoFrame=sample.camera_frame,cameraJoin='latest past video PTS; original exact capture/landmark frame join unavailable')
                receipts.write(json.dumps(witness,allow_nan=False)+"\n");receipts.flush();count+=1
                print(json.dumps({"event":"generated","frame":count,"sourceTime":witness['sourceTime'],"cameraSourceTime":witness['cameraSourceTime'],"landmarkSourceTime":sample.time,"generationSeconds":witness["generationSeconds"],"pastReads":witness["temporal"].get("pastTensorReads",0)}),flush=True)
        result={"status":"complete","frames":count,"inputRows":rows,"wallSeconds":time.perf_counter()-started,"mode":"offline_causal_replay; not_live_motion_to_photon","admission":admission.witness()}
        (out/"result.json").write_text(json.dumps(result,indent=2)+"\n");return 0
    except YieldRequested:
        (out/"result.json").write_text(json.dumps({"status":"yielded","frames":count,"inputRows":rows})+"\n");return 75
    except Exception as error:
        (out/"result.json").write_text(json.dumps({"status":"failed","frames":count,"inputRows":rows,"errorType":type(error).__name__,"message":str(error)})+"\n")
        raise
    finally:
        if owns_model and model is not None:model.close()
        # The supervisor retains the lease until this native process actually exits.


def execute_batch(job,admission):
    from .recording import native_path
    from .neural import NeuralWorld
    import re
    root=native_path(job["out"]);root.mkdir(parents=True,exist_ok=False)
    (root/"job.json").write_text(json.dumps(job,indent=2)+"\n")
    model=None;results=[];started=time.perf_counter();code=0
    try:
        model=NeuralWorld(job["model"],admission)
        (root/"prepared.json").write_text(json.dumps(model.prepared,indent=2)+"\n")
        for case in job["cases"]:
            name=case["name"]
            if not re.fullmatch(r'[a-zA-Z0-9_-]+',name):raise ValueError("Case needs a simple local name")
            effective={k:v for k,v in job.items()if k not in("cases","out")}
            effective.update({k:v for k,v in case.items()if k not in("name","modelOverrides")})
            effective["model"]={**job["model"],**case.get("modelOverrides",{})};effective["out"]=str(root/name)
            print(json.dumps({"event":"case_start","name":name}),flush=True)
            code=execute(effective,admission,model)
            results.append({"case":name,"exitCode":code})
            if code:break
        if code==0 and job.get('studioFixture'):
            from .studio import serve
            serve({**job,'out':str(root/'interactive-check')},admission,model,fixture=True)
        (root/"result.json").write_text(json.dumps({"status":"complete"if code==0 else"yielded","cases":results,"wallSeconds":time.perf_counter()-started,"admission":admission.witness()},indent=2)+"\n")
        return code
    finally:
        if model is not None:model.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--job",type=Path,required=True);parser.add_argument("--owner",required=True);parser.add_argument("--startup",type=Path,required=True);parser.add_argument("--parent-pid",type=int,required=True);parser.add_argument("--parent-birth",required=True);args=parser.parse_args()
    from .native_process import current_identity,ProcessObject
    parent=ProcessObject(args.parent_pid)
    if parent.identity()["creationFileTime100ns"]!=args.parent_birth:raise RuntimeError("Owning supervisor creation identity differs")
    info={"event":"worker_start","owner":args.owner,**current_identity(),"parent":parent.identity(),"startedAt":time.time()}
    args.startup.write_text(json.dumps(info));print(json.dumps(info),flush=True)
    job=json.loads(args.job.read_text());permit=Admission(sys.stdin,args.owner,parent_alive=lambda:not parent.exited())
    try:
        permit.wait_initial();raise SystemExit(execute_batch(job,permit)if job.get("cases")else execute(job,permit))
    finally:parent.close()


if __name__=="__main__":main()
