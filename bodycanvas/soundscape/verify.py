"""Verify saved soundscape PCM, causal receipts and actual model lineage."""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
import sys

from ..recording import native_path
from .contract import SR,STEMS,sha256

def jsonl(path):return [json.loads(line)for line in path.read_text(encoding='utf-8').splitlines()if line.strip()]

def db(value):return float(20*math.log10(max(value,1e-15)))

def pcm(path):
    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    info=sf.info(str(path));maximum=0.;true_peak=0.;squares=0.;count=0;tail=np.empty((0,2))
    with sf.SoundFile(str(path))as source:
        while True:
            block=source.read(65536,dtype='float64',always_2d=True)
            if not len(block):break
            if not np.isfinite(block).all():raise ValueError('nonfinite_pcm:'+str(path))
            maximum=max(maximum,float(np.max(np.abs(block))));squares+=float(np.sum(block*block));count+=block.size
            joined=np.concatenate([tail,block]);up=resample_poly(joined,4,1,axis=0)
            true_peak=max(true_peak,float(np.max(np.abs(up))));tail=joined[-128:]
    return dict(frames=info.frames,channels=info.channels,sampleRate=info.samplerate,subtype=info.subtype,
        samplePeakDbfs=db(maximum),truePeakDbtp=db(true_peak),rmsDbfs=db(math.sqrt(squares/max(1,count))),sha256=sha256(path))

def compare_pcm(a,b):
    import numpy as np
    import soundfile as sf
    left,right=sf.info(str(a)),sf.info(str(b))
    if (left.frames,left.samplerate,left.channels)!=(right.frames,right.samplerate,right.channels):raise ValueError('comparison_format_mismatch')
    sum_diff=sum_left=sum_right=0.;maximum=0.;different=0;first=None;offset=0
    with sf.SoundFile(str(a))as fa,sf.SoundFile(str(b))as fb:
        while True:
            x=fa.read(65536,dtype='float64',always_2d=True)
            if not len(x):break
            y=fb.read(len(x),dtype='float64',always_2d=True);delta=x-y
            maximum=max(maximum,float(np.max(np.abs(delta))));sum_diff+=float(np.sum(delta*delta));sum_left+=float(np.sum(x*x));sum_right+=float(np.sum(y*y))
            changed=np.any(np.abs(delta)>2e-7,axis=1);different+=int(changed.sum())
            if first is None and changed.any():first=offset+int(np.flatnonzero(changed)[0])
            offset+=len(x)
    return dict(frames=left.frames,maxAbsoluteDifference=maximum,differingFrames=different,firstDifferentSample=first,
        differenceRmsDbfs=db(math.sqrt(sum_diff/max(1,left.frames*left.channels))),
        relativeDifferenceDb=db(math.sqrt(sum_diff/max(1e-30,sum_left))),leftRmsDbfs=db(math.sqrt(sum_left/max(1,left.frames*2))),rightRmsDbfs=db(math.sqrt(sum_right/max(1,left.frames*2))))

def snapshot_problems(snapshot):
    problems=[];cutoff=snapshot['cutoffSample']
    for window in snapshot['body']['windows']:
        for field in window['values'].values():
            if field['lastMeasuredSample']is not None and field['lastMeasuredSample']>cutoff:problems.append('future_snapshot_measurement')
    features=snapshot['body'].get('instrumentFeatures')or{}
    for source in features.get('provenance',{}).values():
        if source.get('lastMeasuredSample')is not None and source['lastMeasuredSample']>cutoff:problems.append('future_instrument_measurement')
    for tick in snapshot['body'].get('recentInstrumentTicks',[]):
        if tick['sample']>cutoff:problems.append('future_instrument_tick')
    for r in snapshot['executedReceipts']:
        if r['appliedSample']is not None and r['appliedSample']>cutoff:problems.append('future_execution_receipt')
    return problems

def verify_case(path,require_agency=True):
    import numpy as np
    import soundfile as sf
    path=path.resolve()
    origin=path
    if (path/'SELECTION-LINEAGE.json').exists():
        link=json.loads((path/'SELECTION-LINEAGE.json').read_text())
        origin=native_path(link['originalDirectory']).resolve()
        if sha256(origin/'result.json')!=link['sourceResultSha256']or sha256(path/'result.json')!=link['sourceResultSha256']:
            raise ValueError('selection_source_result_changed')
    result=json.loads((path/'result.json').read_text(encoding='utf-8'));problems=[];meters={}
    for name in ('mix',*STEMS):
        m=pcm(path/(name+'.wav'));meters[name]=m
        if (m['frames'],m['channels'],m['sampleRate'])!=(90*SR,2,SR):problems.append(name+':wrong_shape')
        if m['samplePeakDbfs']>=0:problems.append(name+':clipped')
    if meters['mix']['truePeakDbtp']>=-.5:problems.append('mix:true_peak_headroom')
    # The actual source stem sum is a sample-level production witness.
    files={k:sf.SoundFile(str(path/(k+'.wav')))for k in ('mix',*STEMS)};sum_error=0.
    try:
        while True:
            mix=files['mix'].read(65536,dtype='float64',always_2d=True)
            if not len(mix):break
            total=sum(files[k].read(len(mix),dtype='float64',always_2d=True)for k in STEMS)
            sum_error=max(sum_error,float(np.max(np.abs(mix-total))))
    finally:
        for f in files.values():f.close()
    if sum_error>2e-7:problems.append('mix_not_stem_sum')
    receipts=jsonl(path/'receipts.jsonl');snapshots=jsonl(path/'snapshots.jsonl');timeline=jsonl(path/'replay.jsonl')
    responses=[r['payload']for r in timeline if r['kind']=='proposal']
    by_request={r['snapshot']['requestId']:r['snapshot']for r in [e['payload']for e in timeline if e['kind']=='request']}
    applied=[r for r in receipts if r['kind']=='director'and r['status']=='applied'and by_request.get(r['id'],{}).get('cutoffSample',0)>SR]
    times=[r['appliedSample']/SR for r in applied]
    structural=[r for r in applied if r['reason']=='structural_change']
    if require_agency:
        if len(applied)<4:problems.append('fewer_than_four_actual_applied_decisions')
        if max(times,default=0)<=60 or max(times,default=0)-min(times,default=0)<45:problems.append('director_span_incomplete')
        if len(structural)<2:problems.append('fewer_than_two_structural_changes')
    for snapshot in snapshots:problems.extend(snapshot_problems(snapshot))
    model_lineage=[]
    run=origin.parent
    for proposal in responses:
        d=proposal['decision'];evidence=proposal['transportReceipt'];folder=run/'director'/d['requestId']
        if result['directorMode']=='model':
            if not folder.exists():problems.append('missing_actual_model_transport:'+d['requestId']);continue
            actual=json.loads((folder/'transport-result.json').read_text());invocation=json.loads((folder/'invocation.json').read_text())
            if actual['issues']or actual['exitCode']!=0 or not actual['ownedProcessSettled']:problems.append('invalid_model_transport:'+d['requestId'])
            if sha256(folder/'snapshot.json')!=evidence['requestSha256']or sha256(folder/'decision.raw.json')!=evidence['responseSha256']:problems.append('model_lineage_hash:'+d['requestId'])
            model_lineage.append(dict(requestId=d['requestId'],elapsedSeconds=actual['elapsedSeconds'],usage=actual['usage'],requestedModel=invocation['requestedModel']))
    body=[r for r in receipts if r['status']=='applied'and r['parentId']and(r['parentId'].startswith('body-commission')or ':promise'in r['parentId'])]
    if result['intervention']=='none'and len(body)<2:problems.append('fewer_than_two_commissioned_body_consequences')
    music=jsonl(path/'music-trace.jsonl');phrases=[r for r in music if r['kind']=='phrase.begin']
    body_maps=[r for r in receipts if r['kind']=='body.map'and r['status']=='applied']
    development=dict(realizedPhrases=len(phrases),rests=sum(r['kind']=='motif'and r.get('rest',False)for r in music),
        phrasePlans=[dict(sample=r['sample'],plan=r['plan'])for r in phrases],agentMapSeconds=[r['appliedSample']/SR for r in body_maps],
        meaning='Performed material and applied instrument plans; diagnostics, not musical taste or perceived emotion acceptance')
    pitches=jsonl(path/'pitch.jsonl')
    for filename,digest in result['sha256'].items():
        if sha256(path/filename)!=digest:problems.append('saved_hash_mismatch:'+filename)
    return dict(caseId=result['caseId'],passed=not problems,problems=sorted(set(problems)),meters=meters,
        stemSumMaxError=sum_error,appliedDirectorSeconds=times,structuralChanges=len(structural),commissionedBodyActions=len(body),
        visitedHarmonicNodes=sorted({p['node']for p in pitches}),modelLineage=model_lineage,development=development)

def verify_run(run,require_agency=True):
    run=native_path(run);root=json.loads((run/'result.json').read_text(encoding='utf-8'))
    cases=[verify_case(run/c['caseId'],require_agency and c['intervention']=='none')for c in root['cases']]
    return dict(schema='bodycanvas.soundscape-verification/1',run=str(run),passed=all(c['passed']for c in cases),cases=cases,
        limits='Recorded-body PCM and source/model evidence; no human taste, device latency or physical-phone acceptance claim')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',required=True);p.add_argument('--out',required=True);p.add_argument('--allow-symbolic',action='store_true');a=p.parse_args()
    out=native_path(a.out)
    if out.exists():raise FileExistsError(out)
    result=verify_run(a.run,not a.allow_symbolic);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    print(json.dumps({'passed':result['passed'],'cases':len(result['cases']),'problems':{c['caseId']:c['problems']for c in result['cases']if c['problems']}}))
    if not result['passed']:sys.exit(1)

if __name__=='__main__':main()
