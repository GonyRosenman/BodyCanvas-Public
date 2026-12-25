"""Inspect saved audio/score evidence, using the existing model-free Earshot meters."""
import argparse
import hashlib
import importlib
import json
from pathlib import Path
import sys

import numpy as np
import soundfile as sf

from .recording import native_path
from .audio_worlds import BY_ID
from .audio_score import Note
from .audio_dsp import SR,render_electronic
from .audio_render import expanded_controls
from .audio_motion import load_motion


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root,earshot):
    root=native_path(root);earshot=native_path(earshot)
    sys.path.insert(0,str(earshot))
    features=importlib.import_module('earshot.features')
    job=json.loads((root/'job.json').read_text())
    if job.get('duration')!=45.:raise ValueError('This inspection contract requires full45second performances')
    cases=json.loads((root/'result.json').read_text())['cases'];rows=[];violations=[]
    for case in cases:
        folder=root/case['case'];r=json.loads((folder/'result.json').read_text())
        score=json.loads((folder/'score.json').read_text());x,sr=sf.read(folder/'sound.wav',always_2d=True,dtype='float32')
        checks={'sampleRate':sr==48000,'frames':len(x)==2160000,
            'stereo':x.shape[1]==2,'finite':bool(np.isfinite(x).all()),
            'savedHash':sha(folder/'sound.wav')==r['wavSha256'],
            'scoreHash':sha(folder/'score.json')==r['scoreSha256']}
        for n in score['notes']:Note(**n).validate()
        beat=0.;t=0.;valid_clock=True
        for b in score['bars']:
            valid_clock &= abs(b['beatStart']-beat)<1e-8 and abs(b['start']-t)<1e-8
            beat+=b['beats'];t+=60/b['bpm']*b['beats']
            if not b['percussion']:
                checks['noNewDrumsInAir']=not any(n['role']=='percussion' and n['bar']==b['bar']for n in score['notes'])
                if not checks['noNewDrumsInAir']:break
        checks['persistentClock']=bool(valid_clock)
        m=features.measure(x,light=True)
        checks.update({'noClippedSamples':m['clipped_samples']==0,'truePeakHeadroom':m['true_peak_dbtp']<-.5,
            'audibleEnergy':m['rms_dbfs']>-48,'smallDC':abs(m['dc'])<.002})
        failed=[k for k,v in checks.items()if not v]
        if failed:violations.append({'case':case['case'],'failed':failed})
        rows.append({'case':case['case'],'world':r['world']['id'],'sourceIndex':r['source']['index'],
            'checks':checks,'measurements':m,'notes':len(score['notes']),
            'percussionOnBars':sum(b['percussion']for b in score['bars']),
            'percussionOffBars':sum(not b['percussion']for b in score['bars']),
            'harmonyStates':len({tuple(b['harmony'])for b in score['bars']}),
            'motifStates':len({tuple(b['motif'])for b in score['bars']})})
        print(json.dumps({'event':'audio_measured','case':case['case'],'lufs':m.get('lufs'),
            'truePeak':m['true_peak_dbtp'],'failed':failed}),flush=True)
    return {'schema':'bodycanvas.audio-measurements/1','cases':rows,'violations':violations,
        'earshot':{'root':str(earshot),'featuresSha256':sha(Path(features.__file__)),
            'mode':'light=True; numerical PCM measurements, no model calls'},
        'hearingVerified':False,'ceiling':'Meters and score witnesses do not establish musical taste, realism or live interaction.'}


def compare(base,ablations):
    base=native_path(base);ablations=native_path(ablations);rows=[]
    for case in json.loads((ablations/'job.json').read_text())['cases']:
        folder=ablations/case['name'];x,sr=sf.read(folder/'sound.wav',always_2d=True)
        # Every ablation explicitly names its captured baseline, independent of folder order.
        original=base/case['baseline'];y,_=sf.read(original/'sound.wav',always_2d=True)
        a=json.loads((folder/'score.json').read_text());b=json.loads((original/'score.json').read_text())
        delta=float(np.sqrt(np.mean((x-y)**2)));ref=float(np.sqrt(np.mean(y*y)))
        rows.append({'case':case['name'],'baseline':case['baseline'],'pcmDifferenceRms':delta,
            'relativeDifference':delta/max(1e-12,ref),'sameNotes':a['notes']==b['notes'],
            'body':case.get('body',True),'director':case.get('director',True),
            'sameLivePlan':case.get('sameLivePlan',False),'differentPcm':delta>1e-5})
        if case.get('sameLivePlan')and a['notes']!=b['notes']:
            raise ValueError('Expression comparison changed the committed notes')
        if delta<=1e-5:raise ValueError('Inert rendered comparison: '+case['name'])
    autonomy=[]
    for case in json.loads((ablations/'job.json').read_text())['cases']:
        if not case['name'].endswith('--body-held'):continue
        other=case['name'].replace('--body-held','--both-held')
        a=ablations/case['name'];b=ablations/other
        x,_=sf.read(a/'sound.wav',always_2d=True);y,_=sf.read(b/'sound.wav',always_2d=True)
        sa=json.loads((a/'score.json').read_text());sb=json.loads((b/'score.json').read_text())
        delta=float(np.sqrt(np.mean((x-y)**2)))
        changed=sa['notes']!=sb['notes']
        if delta<=1e-5 or not changed:raise ValueError('Director failed to develop music with held body')
        autonomy.append({'world':case['world'],'bodyIdentical':True,'differentNotes':changed,'pcmDifferenceRms':delta})
    return {'comparisons':rows,'autonomousDirector':autonomy,'hearingVerified':False}


def percussion_witness(root,case):
    root=native_path(root);folder=root/case;r=json.loads((folder/'result.json').read_text())
    score=json.loads((folder/'score.json').read_text());motion=load_motion(r['source']['run'],r['duration'])
    n=round(r['duration']*SR);body,_=expanded_controls(motion,n)
    drums=[q for q in score['notes']if q['role']=='percussion']
    pcm=render_electronic(drums,body,n,72)
    witness=[]
    for b in score['bars']:
        # Tail guard distinguishes no new drum attacks from earlier decays.
        start=round((b['start']+1.)*SR);stop=min(n,round(b['end']*SR))
        if start>=stop:continue
        rms=float(np.sqrt(np.mean(pcm[start:stop]**2)))
        if not b['percussion']and rms>1e-10:raise ValueError('Drum PCM leaked into guarded air bar')
        witness.append({'bar':b['bar'],'percussion':b['percussion'],'guardedStemRms':rms,
            'beatStart':b['beatStart'],'bpm':b['bpm']})
    sf.write(folder/'percussion-witness.wav',pcm,SR,subtype='PCM_24')
    return {'case':case,'bars':witness,'pcmSha256':sha(folder/'percussion-witness.wav'),
        'meaning':'Actual production percussion stem; one-second guard excludes prior tails, clock remains in saved score.'}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True)
    p.add_argument('--earshot',required=True);p.add_argument('--out',required=True)
    p.add_argument('--ablations');p.add_argument('--percussion',action='append',default=[]);a=p.parse_args()
    result=verify(a.root,a.earshot)
    if a.ablations:result['ablations']=compare(a.root,a.ablations)
    result['percussionStems']=[percussion_witness(a.root,c)for c in a.percussion]
    native_path(a.out).write_text(json.dumps(result,indent=2)+'\n')
    if result['violations']:raise SystemExit('Audio engineering checks failed; inspect saved report')
    print(json.dumps({'status':'verified','cases':len(result['cases']),'hearingVerified':False}),flush=True)


if __name__=='__main__':main()
