"""CPU source-clock proof playback between actual neural updates.

Camera/tracking keep their recorded cadence. A bounded image field and fine
fingertip filaments render at presentation cadence. Raw neural outputs remain
separate and their source age stays visible. No GPU/model is imported or run.
"""
import argparse
import json
import math
from pathlib import Path
import statistics
import subprocess
import time


def hybrid(field,neural,time,depth):
    import cv2
    import numpy as np
    base=field.present(neural,time,depth=depth)
    filaments=field.ribbons(time,width=2)
    light=(.35*filaments+.25*cv2.GaussianBlur(filaments,(0,0),2))/255
    return np.clip(255*(1-(1-base.astype(np.float32)/255)*(1-light)),0,255).astype(np.uint8)


def render(run,out,fps=30,start=None,end=None):
    import cv2
    from .recording import Recording
    from .tracking import Tracker
    from .field import WorldField
    from .presentation import NeuralTransition
    from .proof import compose,read_image
    from .assets import sha
    cv2.setNumThreads(2)
    if out.exists():raise FileExistsError("Preserve the previous proof; choose another output")
    job=json.loads((run/"job.json").read_text());generated=[json.loads(x)for x in(run/"frames.jsonl").open()]
    if not generated:raise ValueError("No actual neural outputs to present")
    if not math.isfinite(fps)or not 1<=fps<=60:raise ValueError("Presentation cadence must be explicit and finite")
    source=iter(Recording(job["source"],job["start"],job["end"],job.get("sourceIndex")).samples());pending=next(source,None)
    if pending is None:raise ValueError("No recorded source frames")
    camera=pending.camera();height,width=camera.shape[:2]
    tracker=Tracker();field=WorldField(theme=job["theme"]);transition=NeuralTransition();signals=None
    origin=max(pending.time,job["start"]if start is None else start)
    end=job["end"]if end is None else min(end,job["end"])
    if origin>=end:raise ValueError("Proof window must overlap the recorded job")
    n=0;rows=0;warmup_rows=0;neural_index=-1;camera_frame=None
    started=time.perf_counter();maximum_age=0.;last_source_time=origin;used_neural=set()
    out.parent.mkdir(parents=True,exist_ok=True)
    command=["ffmpeg","-hide_banner","-loglevel","error","-n","-f","rawvideo","-pixel_format","bgr24",
             "-video_size","1920x552","-framerate",str(fps),"-i","pipe:0","-an","-c:v","libx264",
             "-preset","veryfast","-crf","18","-pix_fmt","yuv420p","-threads","2","-movflags","+faststart",str(out)]
    with out.with_suffix(".ffmpeg.log").open("w")as log,out.with_suffix(".timeline.jsonl").open("w")as timeline:
        encoder=subprocess.Popen(command,stdin=subprocess.PIPE,stderr=log)
        try:
            while origin+n/fps<end:
                t=origin+n/fps
                while pending is not None and pending.time<=t+1e-9:
                    current=pending;signals=tracker.update(current.observation(width,height));field.observe(signals)
                    if current.time<origin:warmup_rows+=1
                    else:rows+=1
                    last_source_time=current.time;pending=next(source,None)
                if signals is None:raise ValueError("No causally available tracking frame")
                if current.record["frame"]!=camera_frame:
                    camera=current.camera();camera_frame=current.record["frame"]
                changed=False
                while neural_index+1<len(generated)and generated[neural_index+1]["sourceTime"]<=t+1e-9:
                    neural_index+=1;changed=True
                    incoming=generated[neural_index]
                    transition.push(read_image(run/"neural"/incoming["file"]),incoming["sourceTime"])
                if neural_index<0:raise ValueError("No causal neural frame at playback origin")
                receipt=generated[neural_index]
                used_neural.add(neural_index)
                if changed:
                    depth=read_image(run/"depth"/receipt["file"],cv2.IMREAD_GRAYSCALE)
                age=t-receipt["sourceTime"];maximum_age=max(maximum_age,age)
                if receipt["sourceTime"]>current.time+1e-8:raise AssertionError("Future neural conditioning leaked into proof")
                displayed=hybrid(field,transition.sample(t),t,depth)
                joined={**receipt,"signals":signals.witness(),"sourceTime":current.time,
                        "sourceFrame":current.record["frame"],"displayTime":t}
                image=compose(camera,displayed,depth,joined,presentation=True,neural_source_time=receipt["sourceTime"])
                encoder.stdin.write(image.tobytes())
                timeline.write(json.dumps({"displayFrame":n,"displayTime":t,"cameraTime":current.time,"cameraFrame":camera_frame,
                    "neuralTime":receipt["sourceTime"],"neuralFrame":receipt["frame"],"neuralSourceAge":age,
                    "fieldGradientBound":field.last_witness["displacementGradientBound"],"neuralTransition":transition.witness(t)})+"\n")
                if n in(0,round((end-origin)*fps/2)):
                    cv2.imwrite(str(out.with_name(out.stem+f"-frame{n}.jpg")),image,[cv2.IMWRITE_JPEG_QUALITY,95])
                n+=1
                if n%150==0:print(json.dumps({"displayFrames":n,"sourceTime":t,"neuralFrame":receipt["frame"]}),flush=True)
        finally:
            encoder.stdin.close();code=encoder.wait()
        if code:raise RuntimeError("CPU proof encoder failed; inspect its retained log")
    subprocess.run(["ffmpeg","-v","error","-i",str(out),"-fps_mode","passthrough","-enc_time_base","1/1000000","-f","null","-"],check=True,capture_output=True)
    probe=json.loads(subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_streams","-show_format","-of","json",str(out)],check=True,text=True,capture_output=True).stdout)
    if int(probe["streams"][0]["nb_frames"])!=n:raise AssertionError("Encoded display frame count differs")
    shown=[generated[i]for i in sorted(used_neural)]
    neural_rate=(len(shown)-1)/(shown[-1]["sourceTime"]-shown[0]["sourceTime"])if len(shown)>1 else 0
    result={"video":str(out),"sha256":sha(out),"mode":"offline causal source replay; not live device latency",
        "presentationFps":fps,"displayFrames":n,"originalSourceRows":rows,"uniqueNeuralFrames":len(shown),"fullSceneNeuralFrames":len(generated),
        "neuralSourceCadenceHz":neural_rate,
        "generationMsMedian":1000*statistics.median(r["generationSeconds"]for r in shown),
        "maximumNeuralSourceAgeSeconds":maximum_age,"sourceOrigin":origin,"sourceEnd":end,"trackingWarmupRows":warmup_rows,
        "representedEnd":origin+n/fps,"observedSourceCadenceHz":(rows-1)/(last_source_time-origin),
        "presentationLayers":["actual_neural_reference","causal_100ms_neural_crossfade","bounded_nonrecursive_image_sampling","observed_fingertip_filaments"],
        "fullDecode":"passed","wallSeconds":time.perf_counter()-started,"command":command,"probe":probe}
    out.with_suffix(".json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items()if k not in("command","probe")}),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--run",type=Path,required=True);parser.add_argument("--out",type=Path,required=True);parser.add_argument("--fps",type=float,default=30);parser.add_argument("--start",type=float);parser.add_argument("--end",type=float);args=parser.parse_args();render(args.run,args.out,args.fps,args.start,args.end)


if __name__=="__main__":main()
