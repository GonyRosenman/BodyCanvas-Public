"""Paced original observations and continuous audio, with asynchronous AI patches."""
from copy import deepcopy
import json
import math
from pathlib import Path
import shutil
import tempfile
import time
import numpy as np
import soundfile as sf
from ..recording import native_path
from ..encounter import EncounterSet
from ..soundscape.contract import sha256
from .dsp import Synth,SR,LAYERS
from .performer import Performer


def write(path,data):path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def jsonl(path,rows):path.write_text(''.join(json.dumps(r,allow_nan=False)+'\n'for r in rows),encoding='utf-8')


def run_case(job,case,spec,out,bridge):
    if case['sourceId']!=1 or job['mode']!='clocked_recording':raise ValueError('instrument190_requires_one_paced_tidal_source')
    if case['proxyVariant']is not None or case.get('sequence')is not None or case.get('instrument')is not None:
        raise ValueError('old_instrument_options_not_used')
    root=native_path(job['projectRoot']);prepared=native_path(spec['prepared'])
    if sha256(prepared)!=spec['preparedSha256']:raise ValueError('original_body_hash')
    if sha256(root/spec['video'])!=spec['videoRecordedSha256']:raise ValueError('original_camera_hash')
    encounter=EncounterSet.load(root=root,verify_assets=False).case(case['encounterId'])
    if encounter.segment.source_id!=spec['id']or encounter.segment.prepared_landmarks_sha256!=spec['preparedSha256']:
        raise ValueError('shared_segment_identity')
    rows=[json.loads(l)for l in prepared.read_text().splitlines()if l.strip()]
    row_samples=[math.ceil((r['t_perf']-spec['origin'])*SR)for r in rows]
    if any(b<=a for a,b in zip(row_samples,row_samples[1:])):raise ValueError('body_clock')
    out.mkdir();spool=Path(tempfile.mkdtemp(prefix='bodycanvas-instrument190-'))
    synth=Synth();engine=Performer(encounter,job['id']+':'+case['id'],synth,case['intervention'])
    total=round(job['durationSeconds']*SR);row_cursor=0;requests=0;next_request=round(.5*SR);last_progress=0
    actual=[];replay=[];pending=None;arrivals=[];reads=[];compute=[];late=[];control=[];hashes={};last_request_scene=None
    peak={n:0. for n in('mix',*LAYERS)};square={n:0. for n in peak}
    replay_rows=[];replay_cursor=0;lineage=[]
    if case['replayDecisions']:
        replay_path=native_path(case['replayDecisions'])
        if not replay_path.is_absolute():replay_path=root/replay_path
        replay_rows=[json.loads(l)for l in replay_path.read_text().splitlines()if l.strip()]
        if any(b['sample']<a['sample']for a,b in zip(replay_rows,replay_rows[1:])):raise ValueError('replay_clock')
        write(out/'REPLAY-LINEAGE.json',dict(path=str(replay_path),sha256=sha256(replay_path),rule='session namespace remap only'))
    handles={name:sf.SoundFile(str(spool/(name+'.wav')),mode='w',samplerate=SR,channels=2,format='WAV',subtype='FLOAT')for name in peak}
    wall=time.perf_counter();clock_start=wall
    def event(kind,payload):replay.append(dict(schema='bodycanvas.instrument-replay/1',kind=kind,sample=engine.sample,payload=deepcopy(payload)))
    try:
        while engine.sample<total:
            if bridge and bridge.stopped.is_set():raise RuntimeError('owned_bridge_stopped')
            delay=clock_start+engine.sample/SR-time.perf_counter()
            if delay>0:time.sleep(delay)
            while row_cursor<len(rows)and row_samples[row_cursor]<=engine.sample:
                engine.observe(rows[row_cursor],(rows[row_cursor]['t_perf']-spec['origin']));row_cursor+=1
            for message in([]if bridge is None else bridge.poll(0)):
                kind,p=message['type'],message['payload']
                if kind=='proposal':
                    snapshot=deepcopy(engine.pending);engine.admit(p['decision']);event('proposal',p)
                    actual.append(dict(snapshot=snapshot,decision=p['decision'],arrivalSample=engine.sample,transportReceipt=p['transportReceipt']))
                    pending=None
                elif kind in('cancel_request','failure'):
                    engine.fail(p.get('requestId'),p.get('reason',p.get('message','transport failure')));event('failure',p);pending=None
                    # Request/provider failure leaves the current instrument
                    # playing. Owner/source/audio cancellation uses stopped or
                    # an actual source/DSP exception, not a patch reply.
            while replay_cursor<len(replay_rows)and replay_rows[replay_cursor]['sample']<=engine.sample:
                r=replay_rows[replay_cursor];replay_cursor+=1;p=r['payload']
                if r['kind']=='request':
                    snapshot=engine.snapshot(p['snapshot']['requestId']);event('request',dict(snapshot=snapshot));requests+=1
                elif r['kind']=='proposal':
                    d=deepcopy(p['decision']);d['sessionId']=engine.session;engine.admit(d);event('proposal',dict(decision=d,transportReceipt=p['transportReceipt']))
                    actual.append(dict(decision=d,arrivalSample=engine.sample,transportReceipt=p['transportReceipt'],replay=True))
                else:engine.fail(p.get('requestId'),p.get('reason','recorded failure'));event('failure',p)
            scene=encounter.snapshot(engine.sample/SR)['stageRevision']
            if job['director']['mode']=='model'and engine.pending and engine.pending['sceneRevision']!=scene:
                identity=engine.pending['requestId'];engine.fail(identity,'scene_changed')
                bridge.send('cancel_request',dict(requestId=identity,reason='scene_changed'))
                event('failure',dict(requestId=identity,reason='scene_changed'));next_request=engine.sample
            if job['director']['mode']=='model'and (engine.sample>=next_request or last_request_scene is not None and last_request_scene!=scene)and engine.pending is None and engine.sample<total-8*SR:
                requests+=1;snapshot=engine.snapshot(f'instrument-r{requests:02d}');event('request',dict(snapshot=snapshot))
                bridge.send('snapshot',dict(snapshot=snapshot));pending=snapshot['requestId'];next_request=engine.sample+18*SR;last_request_scene=scene
            count=min(512,total-engine.sample)
            if row_cursor<len(rows)and row_samples[row_cursor]>engine.sample:count=min(count,row_samples[row_cursor]-engine.sample)
            if replay_cursor<len(replay_rows)and replay_rows[replay_cursor]['sample']>engine.sample:count=min(count,replay_rows[replay_cursor]['sample']-engine.sample)
            begin=time.perf_counter();start=engine.sample;mix,stems=engine.process(count);compute.append(time.perf_counter()-begin)
            for name,h in handles.items():
                block=mix if name=='mix'else stems[name];h.write(block)
                peak[name]=max(peak[name],float(np.max(np.abs(block))));square[name]+=float(np.sum(block*block))
            lag=time.perf_counter()-(clock_start+engine.sample/SR)
            if lag>512/SR:late.append(dict(sample=engine.sample,seconds=lag))
            if engine.sample-last_progress>=SR:
                last_progress=engine.sample
                view=engine.features.snapshot(engine.sample/SR)
                reads.append(dict(sample=engine.sample,readback=dict(effectiveTargets=engine.targets.copy(),bodyInstrument=view,
                    fxInfo=dict(delaySeconds=float(synth.delay_state[0]),feedback=float(synth.delay_state[1]),processors=['fresh FM/string-like oscillator bank','stereo feedback delay','Pedalboard Reverb']),
                    patch=deepcopy(engine.patch),activeVoices=len(synth.voices))))
                if bridge:bridge.send('progress',dict(caseId=case['id'],sample=engine.sample,framesTotal=total))
        if engine.pending:
            request_id=engine.pending['requestId'];engine.fail(request_id,'source_ended');event('failure',dict(requestId=request_id,reason='source_ended'))
            if bridge:bridge.send('cancel_request',dict(requestId=request_id,reason='source_ended'))
    finally:
        for h in handles.values():h.close()
        synth.close()
    for name in peak:
        a,b=spool/(name+'.wav'),out/(name+'.wav');shutil.copyfile(a,b)
        if sha256(a)!=sha256(b):raise ValueError('native_PCM_copy')
    jsonl(out/'music-trace.jsonl',engine.trace);jsonl(out/'instrument-trace.jsonl',engine.instrument_trace)
    jsonl(out/'receipts.jsonl',engine.receipts);jsonl(out/'responses.jsonl',actual);jsonl(out/'snapshots.jsonl',engine.snapshots)
    jsonl(out/'replay.jsonl',replay);jsonl(out/'readback.jsonl',reads);jsonl(out/'gesture-events.jsonl',engine.features.events)
    jsonl(out/'notes.jsonl',synth.note_events);jsonl(out/'features.jsonl',list(engine.features.history))
    write(out/'PCM-STAGING.json',dict(directory=str(spool),retained=True,copiesVerified=True))
    write(out/'ENCOUNTER.json',dict(initial=encounter.snapshot(0),final=encounter.snapshot(job['durationSeconds'])))
    piece=dict(id='tidal-body-instrument',title='Tidal Glass · Body Instrument',duration=job['durationSeconds'],bpm=84.,
        narrative=[dict(atSeconds=e.at_seconds,cueId=e.id,text=e.context.situation,stageGoal=e.context.encounterIntention)for e in encounter.timeline()])
    applied=[r for r in engine.receipts if r['kind']=='director.patch'and r['status']=='applied']
    result=dict(caseId=case['id'],piece=piece,source=spec,frames=total,sampleRate=SR,mode='clocked_recording',directorMode=job['director']['mode'],
        intervention=case['intervention'],wallSeconds=time.perf_counter()-wall,
        meter={k:dict(peak=peak[k],rms=math.sqrt(square[k]/(2*total)))for k in peak},
        director=dict(requests=requests,received=len(actual),applied=len(applied)),
        body=dict(observations=row_cursor,events=len(engine.features.events),preparedConsequences=sum(r['kind']=='gesture.prepared'for r in engine.receipts),
            voicedGestureEvents=len({r['provenance']['gesture']['id']for r in synth.note_events if r['firstVoiceNonzeroSample']is not None and r['provenance']['gesture']is not None})),
        timing=dict(blocks=len(compute),computeSeconds=dict(median=float(np.median(compute)),p95=float(np.percentile(compute,95)),max=max(compute)),
            lateBlocks=len(late),worstBehindSeconds=max((r['seconds']for r in late),default=0.),
            meaning='Real-time paced source to file; asynchronous real AI; source/audio never pause for a reply. Not physical audio-device latency.'),
        sha256={p.name:sha256(p)for p in out.iterdir()if p.is_file()})
    write(out/'result.json',result);return result
