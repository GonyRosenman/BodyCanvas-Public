"""Actual PCM intervention witnesses; numeric effects are not a taste score."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from ..recording import native_path
from .contract import STEMS,sha256
from .verify import compare_pcm,jsonl

def prefix_error(a,b,frames):
    import numpy as np
    import soundfile as sf
    maximum=0.;remaining=frames
    with sf.SoundFile(str(a))as left,sf.SoundFile(str(b))as right:
        while remaining:
            n=min(65536,remaining);x=left.read(n,dtype='float64',always_2d=True);y=right.read(n,dtype='float64',always_2d=True)
            if len(x)!=n or len(y)!=n:raise ValueError('short comparison prefix')
            maximum=max(maximum,float(np.max(abs(x-y))));remaining-=n
    return maximum

def analyze(reference,comparisons):
    reference=native_path(reference);comparisons=native_path(comparisons)
    refs=json.loads((reference/'result.json').read_text())['cases'];variants=json.loads((comparisons/'result.json').read_text())['cases']
    by_piece={r['piece']['id']:r for r in refs};checks=[]
    for other in variants:
        original=by_piece[other['piece']['id']];a=reference/original['caseId'];b=comparisons/other['caseId'];kind=other['intervention']
        problems=[]
        if original['intervention']!='none':problems.append('reference_is_intervention')
        if other['directorMode']!='replay':problems.append('comparison_is_not_recorded_replay')
        if other['piece']!=original['piece']:problems.append('piece_spec_mismatch')
        if kind=='wrong_body':
            if other['source']['id']!=original['source']['id']%6+1:problems.append('wrong_body_source_mismatch')
        elif other['source']!=original['source']:problems.append('source_spec_mismatch')
        lineage_path=b/'REPLAY-LINEAGE.json'
        lineage=json.loads(lineage_path.read_text())if lineage_path.exists()else{}
        if lineage.get('sha256')!=sha256(a/'replay.jsonl'):problems.append('recorded_replay_source_mismatch')
        roles={name:compare_pcm(a/(name+'.wav'),b/(name+'.wav'))for name in ('mix',*STEMS)}
        passed=roles['mix']['relativeDifferenceDb']>-80 and roles['mix']['differingFrames']>0
        prefix=None;event=None
        receipts=jsonl(a/'receipts.jsonl')
        if kind=='director_held':
            applied=[r for r in receipts if r['kind']in('director','body.map')and r['status']=='applied']
            event=min((r['appliedSample']for r in applied),default=None)
        elif kind=='events_disabled':
            applied=[r for r in receipts if r['status']=='applied'and r['parentId']and(r['parentId'].startswith('body-commission')or ':promise'in r['parentId'])]
            event=min((r['appliedSample']for r in applied),default=None)
        if kind in ('director_held','events_disabled')and event is None:
            problems.append('no_relevant_applied_reference_event')
        if event is not None:
            prefix=prefix_error(a/'mix.wav',b/'mix.wav',event)
            passed=passed and prefix<=2e-7 and roles['mix']['firstDifferentSample']>=event
        checks.append(dict(caseId=original['caseId'],comparisonCaseId=other['caseId'],pieceId=original['piece']['id'],
            intervention=kind,passed=bool(passed and not problems),problems=problems,firstRelevantApplicationSample=event,prefixMaxError=prefix,
            roles=roles,referenceSha256=sha256(a/'mix.wav'),comparisonSha256=sha256(b/'mix.wav'),
            definition={'director_held':'Actual recorded proposals withheld; body and symbolic continuation active.',
                'held_expression':'Render geometry and its same-world mapped controls held at declared neutral; measured episode and actor context retained.',
                'events_disabled':'Commissioned body consequences disabled; measured expression and recorded proposals retained.',
                'wrong_body':'Another original90second body tape drives the engine; recorded proposals retain their musical/body revision checks.'}[kind]))
    coverage={r['caseId']:any(c['caseId']==r['caseId']and c['intervention']=='director_held'and c['passed']for c in checks)for r in refs}
    return dict(schema='bodycanvas.soundscape-comparisons/1',passed=all(c['passed']for c in checks)and all(coverage.values()),
        reference=str(reference),comparisons=str(comparisons),directorAcousticCoverage=coverage,checks=checks,
        limits='Measured causal contribution, not subjective beauty, acoustic realism or human control perception')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--reference',required=True);p.add_argument('--comparisons',required=True);p.add_argument('--out',required=True);a=p.parse_args();out=native_path(a.out)
    if out.exists():raise FileExistsError(out)
    report=analyze(a.reference,a.comparisons);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'missingDirectorWitnesses':[k for k,v in report['directorAcousticCoverage'].items()if not v],'failures':[r['comparisonCaseId']for r in report['checks']if not r['passed']]}))
    if not report['passed']:sys.exit(1)
