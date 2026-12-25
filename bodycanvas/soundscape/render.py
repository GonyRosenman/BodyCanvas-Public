"""Stream recorded-body performances to fresh WAVs; native CPU only."""
from __future__ import annotations
import argparse
import copy
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from ..recording import native_path
from .contract import SR,BLOCK,STEMS,closed,sha256
from .control import ControlTape
from .engine import Engine
from .pieces import get_piece

def resolve(path,root):
    value=native_path(path)
    return value if value.is_absolute()else root/value

def load_job(path):
    path=native_path(path);job=json.loads(path.read_text(encoding='utf-8'))
    closed(job,('schema','id','projectRoot','out','sourceManifest','durationSeconds','mode','director','cases'),'job')
    if job['schema'] not in ('bodycanvas.soundscape-job/1','bodycanvas.soundscape-job/2','bodycanvas.soundscape-job/3','bodycanvas.soundscape-job/4'):raise ValueError('job_schema')
    sparse=job['schema']!='bodycanvas.soundscape-job/1'
    if not isinstance(job['durationSeconds'],(int,float)) or not 0<job['durationSeconds']<=90 or (not sparse and job['durationSeconds']!=90):raise ValueError('job_duration')
    if job['mode']not in ('causal_offline','clocked_recording'):raise ValueError('job_mode')
    director_fields=('mode','executable','model','effort','timeoutSeconds')
    if 'feedbackView' in job['director']:
        if job['schema']!='bodycanvas.soundscape-job/4' or type(job['director']['feedbackView'])is not bool:raise ValueError('feedback_view_job')
        director_fields+=('feedbackView',)
    closed(job['director'],director_fields,'director_job')
    if job['director']['mode']not in ('model','replay','held'):raise ValueError('director_mode')
    project=native_path(job['projectRoot']).resolve();destination=native_path(job['out']).resolve()
    if not project.is_absolute()or not destination.is_relative_to(project)or destination==project:raise ValueError('job_output_outside_project')
    if resolve(job['sourceManifest'],project).resolve()!=project/'research/AUDIO100_SOURCES.json':raise ValueError('job_source_manifest')
    if not isinstance(job['cases'],list)or not job['cases']:raise ValueError('job_cases')
    seen=set()
    for case in job['cases']:
        fields=('id','pieceId','sourceId','intervention','replayDecisions')
        if sparse:fields+=('encounterId','proxyVariant','sequence')
        if sparse and 'instrument' in case:fields+=('instrument',)
        closed(case,fields,'case')
        if not isinstance(case['id'],str)or not case['id']or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_'for c in case['id']):raise ValueError('case_id')
        if case['id']in seen:raise ValueError('duplicate_case')
        seen.add(case['id'])
        interventions=('none','held_expression','events_disabled','director_held','wrong_body')
        if job['schema']=='bodycanvas.soundscape-job/4':interventions+=('phrase_restart','legacy_pitch','legacy_pad','legacy_voicing','coupling_disabled','coupling_depth_held','legacy_instrument','instrument_expression_held','trajectories_disabled')
        if case['intervention']not in interventions:raise ValueError('case_intervention')
        if type(case['sourceId'])is not int or not 1<=case['sourceId']<=6:raise ValueError('case_source')
        get_piece(case['pieceId'])
        if sparse:
            from ..encounter import EncounterSet
            encounter=EncounterSet.load(root=project,verify_assets=False).case(case['encounterId'])
            if encounter.segment.source_id!=case['sourceId']:raise ValueError('encounter_wrong_segment')
            if case['proxyVariant'] is not None:encounter.with_proxy(**case['proxyVariant'])
            if case['sequence'] is not None:
                from .sequencer import PatternSequencer
                closed(case['sequence'],('mode','pattern'),'initial_sequence')
                if case['sequence']['mode'] not in ('phrase','sequence','arpeggio'):raise ValueError('sequence_mode')
                PatternSequencer(get_piece(case['pieceId'])).set_pattern(case['sequence']['pattern'])
            if case.get('instrument') is not None:
                from .instrument import validate_map
                validate_map(case['instrument'])
    return job

def reserve_output(job):
    out=resolve(job['out'],native_path(job['projectRoot']))
    reservation=out/'RUN-RESERVATION.json'
    if out.exists():
        if not reservation.exists()or json.loads(reservation.read_text())!={'jobId':job['id'],'jobSha256':sha256(job)}:raise FileExistsError(out)
        if (out/'result.json').exists():raise FileExistsError('completed run '+str(out))
        if (out/'CPU-SOURCE.json').exists()or(out/'CODE-PINS.json').exists():raise FileExistsError('previously started run '+str(out))
    else:
        out.mkdir(parents=True)
        reservation.write_text(json.dumps({'jobId':job['id'],'jobSha256':sha256(job)},indent=2)+'\n')
    (out/'job.json').write_text(json.dumps(job,indent=2)+'\n')
    return out

def _write_json(path,value):path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n',encoding='utf-8')

def run_case(job,case,spec,out,bridge=None):
    if job['schema']=='bodycanvas.soundscape-job/4':
        from ..livecoding.render import run_case as perform_livecoding
        return perform_livecoding(job,case,spec,out,bridge)
    if job['schema']=='bodycanvas.soundscape-job/3':
        from ..instrument190.render import run_case as perform_instrument
        return perform_instrument(job,case,spec,out,bridge)
    import numpy as np
    import soundfile as sf
    out.mkdir()
    piece=get_piece(case['pieceId']);piece['sourceId']=case['sourceId'];piece['duration']=job['durationSeconds']
    tape=ControlTape(spec)
    encounter=None
    if job['schema']=='bodycanvas.soundscape-job/2':
        from ..encounter import EncounterSet
        from .engine3 import EncounterEngine
        encounter=EncounterSet.load(root=native_path(job['projectRoot']),verify_assets=True).case(case['encounterId'])
        if encounter.segment.source_id!=case['sourceId']:raise ValueError('encounter_wrong_segment')
        if case['proxyVariant'] is not None:encounter=encounter.with_proxy(**case['proxyVariant'])
        engine=EncounterEngine(piece,tape,encounter,session_id=job['id']+':'+case['id'],intervention=case['intervention'],sequence=case['sequence'],initial_instrument=case.get('instrument'))
        piece=engine.piece
    else:engine=Engine(piece,tape,session_id=job['id']+':'+case['id'],intervention=case['intervention'])
    total=round(piece['duration']*SR);model=job['director']['mode']=='model'
    if model and bridge is None:raise ValueError('model_job_requires_owned_WSL_bridge')
    replay=[];replay_lineage=[];replay_path=None
    if case['replayDecisions']:
        replay_path=resolve(case['replayDecisions'],native_path(job['projectRoot']))
        replay=[json.loads(line)for line in replay_path.read_text().splitlines()if line.strip()]
        for record in replay:
            closed(record,('schema','kind','sample','payload'),'replay_event')
            if record['schema']!='bodycanvas.soundscape-replay/1' or record['kind']not in ('request','proposal','cancel_request'):raise ValueError('replay_schema_kind')
            if type(record['sample'])is not int or record['sample']<0:raise ValueError('replay_sample')
        if any(b['sample']<a['sample']for a,b in zip(replay,replay[1:])):raise ValueError('replay_clock_reverse')
    replay_cursor=0;request_count=0;last_request=-12*SR;last_context=-1;receipt_cursor=0
    # Keep simultaneous streaming handles on native storage. Both libsndfile
    # filename opens and Python handles have failed intermittently on WSL UNC.
    # Closed WAVs are copied sequentially and hash-checked; retain the spool.
    spool=Path(tempfile.mkdtemp(prefix='bodycanvas-wav-'))
    _write_json(out/'PCM-STAGING.json',dict(directory=str(spool),status='streaming',retained=True))
    files={};streams=ExitStack()
    peaks={};squares={};timings=[];late=0;next_progress=SR
    actual=[];snapshots=[];controls=[];readbacks=[];timeline=[];clock_start=time.perf_counter();wall_start=clock_start
    def record_event(kind,payload):
        timeline.append(dict(schema='bodycanvas.soundscape-replay/1',kind=kind,sample=engine.sample,payload=copy.deepcopy(payload)))
    try:
        for name in ('mix',*STEMS):
            raw=streams.enter_context((spool/(name+'.wav')).open('x+b'))
            files[name]=streams.enter_context(sf.SoundFile(raw,mode='w',format='WAV',samplerate=SR,channels=2,subtype='FLOAT',closefd=False))
        peaks={k:0. for k in files};squares={k:0. for k in files}
        while engine.sample<total:
            if bridge is not None and bridge.stopped.is_set():raise RuntimeError('native_bridge_revoked')
            for message in ([]if bridge is None else bridge.poll(0)):
                kind,payload=message['type'],message['payload']
                if kind=='proposal':
                    d=payload['decision'];pending=engine.pending
                    snap=None if pending is None else copy.deepcopy(pending['snapshot'])
                    engine.admit(d,engine.sample)
                    actual.append(dict(snapshot=snap,decision=d,arrivalSample=engine.sample,transportReceipt=payload['transportReceipt']))
                    record_event('proposal',payload)
                elif kind=='cancel_request':
                    engine.fail_request(payload['requestId'],payload['reason']);record_event('cancel_request',payload)
                elif kind=='failure':
                    engine.fail_request(payload['requestId'],payload['message'])
                    if payload['fatal']:raise RuntimeError(payload['code']+':'+payload['message'])
                else:raise ValueError('unexpected_worker_message:'+kind)
            for request_id,reason in engine.cancelled_requests:
                if bridge is not None:bridge.send('cancel_request',dict(requestId=request_id,reason=reason))
                record_event('cancel_request',dict(requestId=request_id,reason=reason))
            engine.cancelled_requests.clear()
            while replay_cursor<len(replay)and engine.sample>=replay[replay_cursor]['sample']:
                event=replay[replay_cursor];replay_cursor+=1;p=event['payload'];kind=event['kind']
                if kind=='request':
                    if engine.pending:raise ValueError('replay_request_overlaps_live_lease')
                    recorded=p['snapshot'];snap=engine.snapshot(recorded['requestId']);snapshots.append(copy.deepcopy(snap))
                    replay_lineage.append(dict(requestId=recorded['requestId'],recordedSessionId=recorded['sessionId'],effectiveSessionId=snap['sessionId']))
                    record_event('request',dict(snapshot=snap));request_count+=1
                    last_request=engine.sample;last_context=engine.context_revision
                    engine.pending['replayed']=True
                elif kind=='proposal':
                    # Only the explicit session namespace changes. Musical/body
                    # revisions remain recorded and can be rejected honestly in
                    # an intervention; live admission remains fully strict.
                    d=copy.deepcopy(p['decision']);d['sessionId']=engine.session_id
                    engine.admit(d,engine.sample);actual.append(dict(decision=d,arrivalSample=engine.sample,transportReceipt=p['transportReceipt'],replay=True))
                    record_event('proposal',dict(decision=d,transportReceipt=p['transportReceipt']))
                else:
                    engine.fail_request(p['requestId'],p['reason']);record_event('cancel_request',p)
            if model and replay_cursor>=len(replay) and engine.sample>0 and engine.pending is None and request_count<12 and (
                engine.sample-last_request>=12*SR or(engine.context_revision!=last_context and engine.sample-last_request>=6*SR)):
                request_count+=1;request_id=f"{case['id']}-r{request_count:02d}"
                snap=engine.snapshot(request_id);snapshots.append(copy.deepcopy(snap));last_request=engine.sample;last_context=engine.context_revision
                record_event('request',dict(snapshot=snap))
                bridge.send('snapshot',dict(snapshot=snap))
            if model and job['mode']=='causal_offline' and engine.pending and engine.pending['decision']is None and not engine.pending.get('replayed',False):
                # Only the recording clock pauses; native control reader and WSL
                # heartbeat/cancellation remain alive while actual inference runs.
                time.sleep(.005);continue
            count=min(BLOCK,total-engine.sample)
            # Replay arrivals/cutoffs are logical boundaries, never moved earlier.
            boundaries=[r['sample']for r in replay[replay_cursor:]if r['sample']>engine.sample]
            if boundaries:count=min(count,min(boundaries)-engine.sample)
            if job['mode']=='clocked_recording':
                release=clock_start+(engine.sample+count)/SR
                remaining=release-time.perf_counter()
                if remaining>0:time.sleep(remaining)
            compute=time.perf_counter();rendered=engine.process_block(count);elapsed=time.perf_counter()-compute
            timings.append(elapsed)
            if job['mode']=='clocked_recording'and time.perf_counter()>clock_start+(engine.sample+BLOCK)/SR:late+=1
            for name,handle in files.items():
                array=rendered['mix']if name=='mix'else rendered['stems'][name]
                if array.shape!=(count,2)or not np.isfinite(array).all():raise ValueError('invalid_pcm_'+name)
                handle.write(array);peaks[name]=max(peaks[name],float(np.max(np.abs(array))));squares[name]+=float(np.sum(array*array))
            if engine.sample>=next_progress:
                controls.append(copy.deepcopy(engine.control));readbacks.append(dict(sample=engine.sample,readback=rendered['readback']))
                if bridge is not None:bridge.send('progress',dict(caseId=case['id'],sample=engine.sample,framesTotal=total))
                next_progress+=SR
            new_receipts=engine.receipts[receipt_cursor:];receipt_cursor=len(engine.receipts)
            if new_receipts and bridge is not None:bridge.send('applied',dict(receipts=new_receipts))
        if engine.pending:
            identity=engine.pending['snapshot']['requestId'];engine.fail_request(identity,'source_ended')
            record_event('cancel_request',dict(requestId=identity,reason='source_ended'))
    finally:
        try:streams.close()
        finally:engine.close()
    copies={}
    for name in ('mix',*STEMS):
        source=spool/(name+'.wav');destination=out/source.name
        if destination.exists():raise FileExistsError(destination)
        with source.open('rb')as reader,destination.open('wb')as writer:
            shutil.copyfileobj(reader,writer,1024*1024)
        digest=sha256(source)
        if sha256(destination)!=digest:raise OSError('PCM staging copy differs: '+name)
        copies[source.name]=digest
    _write_json(out/'PCM-STAGING.json',dict(directory=str(spool),status='copied_and_hash_verified',retained=True,sha256=copies))
    for filename,rows in (('receipts.jsonl',engine.receipts),('pitch.jsonl',engine.pitch_trace),('notes.jsonl',engine.note_trace),
        ('music-trace.jsonl',engine.trace),('instrument-trace.jsonl',engine.instrument_trace),('snapshots.jsonl',snapshots),('responses.jsonl',actual),('replay.jsonl',timeline),('controls.jsonl',controls),('readback.jsonl',readbacks)):
        (out/filename).write_text(''.join(json.dumps(r,allow_nan=False)+'\n'for r in rows),encoding='utf-8')
    # Full original observations are retained as provenance; the director never
    # receives this future-containing file, only its past-only snapshot windows.
    (out/'observations.jsonl').write_text(''.join(json.dumps(r,allow_nan=False)+'\n'for r in tape.frames),encoding='utf-8')
    if replay_path is not None:_write_json(out/'REPLAY-LINEAGE.json',dict(path=str(replay_path),sha256=sha256(replay_path),identityMap=replay_lineage,rule='session namespace only; request and musical/body revisions retained'))
    applied=[r for r in engine.applied_decisions if r['decision']['cutoffSample']>SR]
    application_times=[r['sample']/SR for r in applied]
    structural=sum(r['structural']for r in applied)
    agency=(len(applied)>=4 and max(application_times,default=0)>60 and max(application_times,default=0)-min(application_times,default=0)>=45 and structural>=2)
    event_applied=[r for r in engine.receipts if r['status']=='applied'and r['parentId']and(r['parentId'].startswith('body-commission')or ':promise'in r['parentId'])]
    result=dict(caseId=case['id'],piece=piece,source=spec,frames=total,sampleRate=SR,mode=job['mode'],directorMode=job['director']['mode'],
        intervention=case['intervention'],wallSeconds=time.perf_counter()-wall_start,
        meter={k:dict(peak=v,rms=math_sqrt(squares[k]/(total*2)))for k,v in peaks.items()},
        director=dict(attempted=request_count,received=len(actual),appliedAfterInitialization=len(applied),applicationSeconds=application_times,
            structuralChanges=structural,agencyCoverage=agency,acousticContribution='pending intervention witness'),
        body=dict(commissionedApplied=len(event_applied),freshRows=len(tape.frames),agentMapsApplied=sum(r['kind']=='body.map'and r['status']=='applied'for r in engine.receipts)),
        development=dict(realizedPhrases=sum(r['kind']=='phrase.begin'for r in engine.trace),restEvents=sum(r['kind']=='motif'and r['rest']for r in engine.trace),
            realizedPlans=[r['plan']for r in engine.trace if r['kind']=='phrase.begin']),
        timing=dict(blockCount=len(timings),computeSeconds=dict(min=min(timings),median=float(np.median(timings)),p95=float(np.percentile(timings,95)),max=max(timings)),lateBlocks=late,
            meaning='clocked recording to file; not device latency'if job['mode']=='clocked_recording'else'causal offline; source clock paused between blocks for real model results'),
        pluginPins=engine.last_readback.get('pluginPins',{}),sha256={p.name:sha256(p)for p in out.iterdir()if p.is_file()})
    if encounter is not None:
        # A settled empty proposal is not a musical intervention. Preserve the
        # historical counters only on job/1; sparse records name what occurred.
        result['director']['settledAfterInitialization']=result['director'].pop('appliedAfterInitialization')
        result['director']['settlementSeconds']=result['director'].pop('applicationSeconds')
        result['director']['decisionsWithAppliedEdits']=result['director'].pop('structuralChanges')
        result['director']['agencyCoverage']=None
        result['director']['coverageMeaning']='Sparse contextual edits may legitimately leave components unchanged; old periodic structural-change thresholds do not apply.'
        result['director']['replayedRequests']=len(replay_lineage)
        result['director']['liveRequests']=request_count-len(replay_lineage) if model else 0
        result['director']['unchangedDecisions']=sum(not r['decision']['edits'] for r in actual)
        result['director']['appliedEditsByKind']={kind:sum(r['kind']=='director.edit' and r['status']=='applied' and r['reason']==kind for r in engine.receipts)
            for kind in sorted({e['change']['kind'] for r in actual for e in r['decision']['edits']})}
        result['body']['bindingEditsApplied']=sum(r['kind']=='body.bindings' and r['status']=='applied' and r['reason']!='no_changes' for r in engine.receipts)
        result['development'].update(sequenceEvents=sum(r.get('noteOrigin') in ('sequence','arpeggio') for r in engine.trace),
                                     realizedSequenceStarts=sum(r['kind']=='sequence.begin' for r in engine.trace))
    _write_json(out/'result.json',result)
    if encounter is not None:
        _write_json(out/'ENCOUNTER.json',dict(initial=encounter.snapshot(0),final=encounter.snapshot(piece['duration']),
             meaning='same pinned camera segment and causal shared scene context; alignment annotations withheld from director'))
    return result

def math_sqrt(value):return float(value**.5)

def run_job(job,bridge=None):
    root=native_path(job['projectRoot']);out=reserve_output(job)
    staged_manifest=Path(__file__).resolve().parents[3]/'CPU-SOURCE.json'
    if staged_manifest.exists():
        (out/'CPU-SOURCE.json').write_bytes(staged_manifest.read_bytes())
    code_pins={p.name:sha256(p)for p in Path(__file__).parent.iterdir()if p.is_file()and p.suffix in ('.py','.txt')}
    if job['schema']=='bodycanvas.soundscape-job/4':
        code_pins.update({'livecoding/'+p.name:sha256(p)for p in Path(__file__).parents[1].joinpath('livecoding').iterdir()if p.is_file()})
    if job['schema']=='bodycanvas.soundscape-job/3':
        code_pins.update({'instrument190/'+p.name:sha256(p)for p in Path(__file__).parents[1].joinpath('instrument190').iterdir()if p.is_file()and p.suffix in('.py','.txt')})
    _write_json(out/'CODE-PINS.json',code_pins)
    specs=json.loads(resolve(job['sourceManifest'],root).read_text(encoding='utf-8'))
    results=[]
    for case in job['cases']:
        spec=next(s for s in specs if s['id']==case['sourceId'])
        if case['intervention']=='wrong_body':spec=next(s for s in specs if s['id']==case['sourceId']%6+1)
        result=run_case(job,case,spec,out/case['id'],bridge)
        results.append(result)
        _write_json(out/'progress.json',dict(completed=[r['caseId']for r in results],total=len(job['cases'])))
        if bridge is not None:bridge.send('finished',dict(caseId=case['id'],resultPath=str(out/case['id']/'result.json'),sample=result['frames']))
    result=dict(schema='bodycanvas.soundscape-result/1',jobId=job['id'],cases=results,modelsRun=job['director']['mode']=='model')
    _write_json(out/'result.json',result)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--job',required=True);args=p.parse_args()
    job=load_job(args.job)
    if job['director']['mode']=='model':raise ValueError('Use music_run.py for model jobs')
    result=run_job(job);print(json.dumps({'jobId':result['jobId'],'cases':len(result['cases']),'modelsRun':False}))

if __name__=='__main__':main()
