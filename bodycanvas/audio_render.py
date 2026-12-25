"""Render recorded-body sound worlds on CPU, retaining score/control/PCM evidence."""
import argparse
from dataclasses import asdict
import hashlib
import importlib.metadata
import json
from pathlib import Path
import shutil
import time

import numpy as np
from scipy import signal
import soundfile as sf

from .recording import native_path
from .audio_motion import load_motion,NAMES
from .audio_score import make_score
from .audio_worlds import BY_ID,WORLDS
from .audio_dsp import SR,render_electronic,finish
from .audio_faust import PHYSICAL,physical
from .audio_samples import Samples


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def expanded_controls(motion,n,body_enabled=True):
    used=motion if body_enabled else motion.held()
    body=used.audio(n,SR)
    # One additional 4ms audio-control pole, initialized at the declared value.
    a=-np.expm1(-1/(SR*.004))
    body=signal.lfilter([a],[1,-(1-a)],body,axis=0,zi=((1-a)*body[0])[None,:])[0]
    return body,used


def render(world,motion,samples,duration=45.,body_enabled=True,director=True,score_override=None):
    n=round(duration*SR);body,used=expanded_controls(motion,n,body_enabled)
    score=score_override or make_score(world,used,duration,SR,director=director)
    main=[q for q in score['notes']if q['role']in('melody','ornament')]
    rest=[q for q in score['notes']if q['role']not in('melody','ornament')]
    background=render_electronic(rest,body,n,72)
    receipt=None
    if world.voice in PHYSICAL:
        foreground,receipt=physical(world.voice,main,body,n)
        gain={'guitar':12.,'flute':8.,'violin':.8,'djembe':10.,'marimba':12.,'choir':3.}[world.voice]
    elif world.voice in('piano','chamber'):
        foreground=samples.render('piano'if world.voice=='piano'else'cello',main,body,n)
        gain=1.1 if world.voice=='piano'else 1.5
        if world.voice=='chamber':
            answer=[{**q,'voice':'clarinet','velocity':q['velocity']*.45,'midi':min(81,q['midi']+12)}for q in main if q['bar']%2==1]
            if answer:
                reed,receipt=physical('clarinet',answer,body,n);foreground+=reed*.5
    else:
        foreground=render_electronic(main,body,n,72);gain=world.gain
    mixed=background+gain*foreground
    pcm=finish(mixed,world.room,world.bpm)
    return pcm,score,{'instrument':receipt,'foregroundGain':gain,
        'foregroundRms':float(np.sqrt(np.mean((gain*foreground)**2))),
        'backgroundRms':float(np.sqrt(np.mean(background**2))),
        'pcmRms':float(np.sqrt(np.mean(pcm.astype(np.float64)**2))),
        'pcmPeak':float(abs(pcm).max()),'controls':{k:{'min':float(body[:,i].min()),'max':float(body[:,i].max())}for i,k in enumerate(NAMES)},
        'bodyEnabled':body_enabled,'directorEnabled':director,
        'finishing':'causal highpass, fixed reflections/echoes, memoryless knee; no track normalization',
        'mode':'offline causal recorded-body composition and CPU synthesis; not measured live latency',
        'neuralModelsUsed':[]}


def execute(job):
    root=native_path(job['out']);root.mkdir(parents=True,exist_ok=False)
    (root/'job.json').write_text(json.dumps(job,indent=2)+'\n')
    code=Path(__file__).parent
    pins={p.name:digest(p)for p in code.glob('*.py')}
    versions={k:importlib.metadata.version(k)for k in('numpy','scipy','numba','soundfile','dawdreamer')}
    (root/'code-pins.json').write_text(json.dumps({'sha256':pins,'versions':versions,
        'scope':'fresh renders; reused cases retain explicit original code-pin hashes'},indent=2)+'\n')
    samples=Samples(job['assets'])
    (root/'sample-audit.json').write_text(json.dumps(samples.audit,indent=2)+'\n')
    duration=job.get('duration',45.);motions={};results=[];started=time.perf_counter()
    for case in job['cases']:
        name=case['name']
        if not name.replace('-','').replace('_','').isalnum():raise ValueError('Simple case ID required')
        world=BY_ID[case['world']];run=case['run']
        if case.get('reuse'):
            src=native_path(case['reuse']);record=json.loads((src/'result.json').read_text())
            oldjob=json.loads((src.parent/'job.json').read_text())
            oldcase=next(c for c in oldjob['cases']if c['name']==src.name)
            if oldjob.get('duration',45.)!=duration or any(case.get(k,d)!=oldcase.get(k,d)
                for k,d in(('world',None),('run',None),('body',True),('director',True),('sameLivePlan',False))):
                raise ValueError('Reused performance has a different render contract')
            if digest(src/'sound.wav')!=record['wavSha256'] or digest(src/'score.json')!=record['scoreSha256']:
                raise ValueError('Reused performance changed')
            if (src.parent/'sample-audit.json').read_text()!=json.dumps(samples.audit,indent=2)+'\n':
                raise ValueError('Reused sample lineage differs')
            out=root/name;shutil.copytree(src,out)
            record={**record,'reusedFrom':str(src),'originalResultSha256':digest(src/'result.json'),
                'originalCodePinsSha256':digest(src.parent/'code-pins.json')}
            (out/'result.json').write_text(json.dumps(record,indent=2)+'\n');results.append(record)
            print(json.dumps({'event':'audio_case_reused','name':name,'wavSha256':record['wavSha256']}),flush=True)
            continue
        if run not in motions:motions[run]=load_motion(run,duration)
        motion=motions[run];out=root/name;out.mkdir()
        begin=time.perf_counter();print(json.dumps({'event':'audio_case_start','name':name,'world':world.id}),flush=True)
        override=make_score(world,motion,duration,SR,director=True)if case.get('sameLivePlan')else None
        pcm,score,receipt=render(world,motion,samples,duration,case.get('body',True),case.get('director',True),score_override=override)
        wav=out/'sound.wav'
        with wav.open('xb')as f:sf.write(f,pcm,SR,format='WAV',subtype='PCM_24')
        (out/'score.json').write_text(json.dumps(score,indent=2)+'\n')
        controls={'times':motion.times.tolist(),'names':NAMES,'values':motion.values.tolist(),
            'available':motion.available.tolist(),'source':motion.source}
        (out/'movement.json').write_text(json.dumps(controls,separators=(',',':'))+'\n')
        record={**receipt,'case':name,'world':asdict(world),'source':motion.source,'frames':len(pcm),'sampleRate':SR,
            'channels':2,'duration':len(pcm)/SR,'wavSha256':digest(wav),'scoreSha256':digest(out/'score.json'),
            'wallSeconds':time.perf_counter()-begin,'notes':len(score['notes']),
            'percussionStates':[b['percussion']for b in score['bars']]}
        (out/'result.json').write_text(json.dumps(record,indent=2)+'\n');results.append(record)
        print(json.dumps({'event':'audio_case_complete','name':name,'seconds':record['wallSeconds'],
            'notes':record['notes'],'peak':record['pcmPeak'],'rms':record['pcmRms']}),flush=True)
    result={'status':'complete','cases':[{'case':r['case'],'world':r['world']['id'],'wavSha256':r['wavSha256']}for r in results],
        'wallSeconds':time.perf_counter()-started,'neuralModelsUsed':[],'versions':versions}
    (root/'result.json').write_text(json.dumps(result,indent=2)+'\n');return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--job',required=True,type=Path);args=p.parse_args()
    print(json.dumps(execute(json.loads(native_path(args.job).read_text()))),flush=True)


if __name__=='__main__':main()
