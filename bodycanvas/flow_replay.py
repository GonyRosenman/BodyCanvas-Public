"""CPU-only causal fluid presentation of saved neural images and body captures."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import tempfile
import shutil
import time

from .recording import Recording, native_path
from .tracking import Tracker
from .field import WorldField
from .flow import make_flow
from .story import program_for
from .proof import read_image, compose_flow


def render(run, stem='flow-v1', fps=30):
    import cv2
    from .images import write_image
    cv2.setNumThreads(2)
    job=json.loads((run/'job.json').read_text())
    rows=[json.loads(line)for line in(run/'frames.jsonl').open()]
    if not rows or not job.get('bodyFlow'):
        raise ValueError('Requires actual embodied neural output')
    origin=rows[0]['sourceTime'];end=rows[-1]['sourceTime']+1/job['neuralFps']
    if job.get('inspectionExcerptSeconds'):end=min(end,origin+job['inspectionExcerptSeconds'])
    samples=iter(Recording(job['source'],job['start'],job['end'],job.get('sourceIndex'),job.get('cameraIndex')).samples())
    pending=next(samples,None)
    if pending is None:raise ValueError('Missing recorded source')
    camera=pending.camera();height,width=camera.shape[:2]
    tracker=Tracker();field=WorldField();flow=make_flow(job.get('bodyMaterial','flow'))
    program=program_for(job)
    def controls(t):
        c=program.at(max(0,t-origin));c.update(job.get('controlOverrides',{}))
        if job.get('bodyGainOverride')is not None:c['bodyGain']=job['bodyGainOverride']
        return c
    outputs=[run/(stem+'.mp4'),run/(stem+'-proof.mp4')]
    if any(p.exists()for p in outputs):raise FileExistsError('Preserve previous export; select a new stem')
    stage=Path(tempfile.mkdtemp(prefix='bodycanvas-flow-'))
    native_outputs=[stage/p.name for p in outputs]
    encoders=[];logs=[];index=-1;count=0;read_camera=None;started=time.perf_counter()
    for output,size in zip(native_outputs,('896x512','1920x780')):
        log=output.with_suffix('.ffmpeg.log').open('w');logs.append(log)
        encoders.append(subprocess.Popen(['ffmpeg','-hide_banner','-loglevel','error','-n',
            '-f','rawvideo','-pixel_format','bgr24','-video_size',size,'-framerate',str(fps),'-i','pipe:0',
            '-an','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p',
            '-threads','2','-movflags','+faststart',str(output)],stdin=subprocess.PIPE,stderr=log))
    try:
        with(run/(stem+'.timeline.jsonl')).open('w')as timeline:
            while origin+count/fps<end-1e-8:
                t=origin+count/fps
                while pending is not None and pending.time<=t+1e-8:
                    flow.advance(pending.time,field,controls(pending.time))
                    current=pending
                    signals=tracker.update(current.observation(width,height));field.observe(signals)
                    pending=next(samples,None)
                flow.advance(t,field,controls(t))
                if current.jpeg!=read_camera:
                    camera=current.camera();read_camera=current.jpeg
                while index+1<len(rows)and rows[index+1]['sourceTime']<=t+1e-8:
                    index+=1;receipt=rows[index]
                    neural=read_image(run/'neural'/receipt['file'])
                    depth=read_image(run/'depth'/receipt['file'],cv2.IMREAD_GRAYSCALE)
                if index<0:raise ValueError('No causal neural image')
                c=controls(t);age=t-receipt['sourceTime']
                displayed=flow.present(neural,age,c['bodyGain'])
                joined={**receipt,'signals':signals.witness(),'sourceTime':t,'sourceFrame':current.record['frame'],
                    'cameraSourceTime':current.camera_time if current.camera_time is not None else current.time}
                proof=compose_flow(camera,displayed,depth,joined,c,neural_age=age,display_fps=fps)
                for encoder,image in zip(encoders,(displayed,proof)):encoder.stdin.write(image.tobytes())
                timeline.write(json.dumps({'displayTime':t,'neuralTime':receipt['sourceTime'],
                    'landmarkTime':current.time,'cameraTime':joined['cameraSourceTime'],
                    'neuralFrame':receipt['frame'],'bodyGain':c['bodyGain'],'flow':flow.witness()},allow_nan=False)+'\n')
                if count%round(fps*3)==0:
                    write_image(run/f'{stem}-sample{count:04d}.jpg',proof)
                count+=1
                if count%150==0:print(json.dumps({'displayFrames':count,'time':t}),flush=True)
    finally:
        for encoder in encoders:encoder.stdin.close()
        codes=[encoder.wait()for encoder in encoders]
        for log in logs:log.close()
    if any(codes):raise RuntimeError('CPU movie encoder failed; logs retained')
    from .assets import sha
    for source,target in zip(native_outputs,outputs):
        with source.open('rb')as inp,target.open('xb')as dest:shutil.copyfileobj(inp,dest)
        if sha(source)!=sha(target):raise OSError('Native film copy differs')
    result={'mode':'offline source replay; not live-device latency','presentationFps':fps,'displayFrames':count,
        'neuralFrames':len(rows),'neuralSourceCadence':job['neuralFps'],'seconds':count/fps,
        'wallSeconds':time.perf_counter()-started,'outputs':{p.name:sha(p)for p in outputs},'nativeStageRetained':str(stage),
        'graphics':'fluid refraction only; no drawn contours or material illumination',
        'drawnContours':False,
        'reference':'latest past neural image; no pixel crossfade or recursive display feedback'}
    (run/(stem+'.json')).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,type=Path);parser.add_argument('--stem',default='flow-v1')
    args=parser.parse_args();render(native_path(args.run),args.stem)
