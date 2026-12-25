"""Real Strudel patterns/SuperDough audio in a private, muted headless browser.

Only the prepared source observation whose timestamp has arrived is delivered.
The browser's audio graph and pattern scheduler continue during model inference.
"""
from copy import deepcopy
import base64
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
import time
import numpy as np
import soundfile as sf
from playwright.sync_api import sync_playwright
from ..encounter import EncounterSet
from ..recording import native_path
from ..instrument190.features import Features
from ..soundscape.contract import sha256
from .contract import SOURCES,TARGETS,TRAJECTORY_TARGETS,capabilities,compile_edits,empty,validate
from .deliberation import CoalescedDeliberation

SR=48000
LIBRARY_SHA='265cae9cf769a7dc2c1ac253784fce80fef5062db9a1aac5be7fa5f205af5e86'
def write(path,value):path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def jsonl(path,rows):path.write_text(''.join(json.dumps(x,allow_nan=False)+'\n'for x in rows),encoding='utf-8')

def run_case(job,case,spec,out,bridge):
 if job['mode']!='clocked_recording':raise ValueError('livecoding_requires_clocked_recording')
 if case.get('instrument')is not None or case['proxyVariant']is not None or case['sequence']is not None:raise ValueError('unsupported_legacy_option')
 root=native_path(job['projectRoot']);prepared=native_path(spec['prepared'])
 library=root/'.local/owner204/sources/strudel-web.js'
 if sha256(library)!=LIBRARY_SHA:raise ValueError('strudel_library_pin')
 if sha256(prepared)!=spec['preparedSha256']or sha256(root/spec['video'])!=spec['videoRecordedSha256']:raise ValueError('source_identity')
 rows=[json.loads(s)for s in prepared.read_text().splitlines()if s.strip()]
 times=[r['t_perf']-spec['origin']for r in rows]
 if not times or times[0]<0 or any(b<=a for a,b in zip(times,times[1:])):raise ValueError('observation_clock')
 encounter=EncounterSet.load(root=root,verify_assets=False).case(case['encounterId'])
 if encounter.segment.prepared_landmarks_sha256!=spec['preparedSha256']:raise ValueError('shared_segment_identity')
 out.mkdir();spool=Path(tempfile.mkdtemp(prefix='bodycanvas-livecoding-'))
 features=Features();cursor=0
 while cursor<len(rows)and times[cursor]<=0:
  features.observe(rows[cursor],times[cursor]);cursor+=1
 program=empty();session=job['id']+':'+case['id'];memory='';snapshots=[];responses=[];receipts=[];failed=[];pending=None;serial=0
 trace=[];source_updates=[];feature_views=[];chunks=0;frames=0;next_drain=0.;initial_request_wall=None
 deliberation=None;deliberation_log=[]
 total=round(job['durationSeconds']*SR);s=0;last_scene=None;next_request=0.;last_progress=0.;console=[]
 mode=job['director']['mode'];replay=[];replay_cursor=0
 if mode=='replay':
  p=native_path(case['replayDecisions']);replay=[json.loads(l)for l in p.read_text().splitlines()if l.strip()]
  write(out/'REPLAY-LINEAGE.json',dict(path=str(p),sha256=sha256(p),meaning='Recorded actual director proposals at their recorded audio-clock arrivals; no new model decisions.'))
 def reconcile():
  nonlocal program
  if not started:return None
  state=page.evaluate('BodyCanvasLive.state()');program=deepcopy(state['program'])
  if state['pendingScore']is not None:program['score']=deepcopy(state['pendingScore']['score'])
  return state
 def snapshot(now):
  nonlocal serial,pending,initial_request_wall
  serial+=1;scene=encounter.snapshot(now);state=reconcile()
  request_prefix='live'if case['id']=='tidal-livecoding' else 'case-'+case['id']
  snap=dict(schema='bodycanvas.livecoding-snapshot/1',sessionId=session,requestId=f'{request_prefix}-r{serial:02d}',cutoffSample=round(now*SR),sceneRevision=scene['stageRevision'],encounter=scene,
   body=dict(windows=[],current=features.snapshot(now),recent=list(features.history)[-6:]),
   performance=dict(durationSeconds=job['durationSeconds'],remainingSeconds=max(0,job['durationSeconds']-now),meaning='Known recorded test boundary; no future story disclosed.'),
   music=dict(program=deepcopy(program),actual=state,memory=memory,execution=receipts[-8:]),capabilities=capabilities(),
   clockMeaning='Initialization precedes the performance. During performance body/pattern/audio clocks continue throughout inference. Runtime audio clock is authoritative.')
  pending=deepcopy(snap);snapshots.append(deepcopy(snap));bridge.send('snapshot',dict(snapshot=snap));initial_request_wall=time.perf_counter();return snap
 def admit(decision,now,transport,replaying=False):
  nonlocal pending,program,memory
  original=deepcopy(decision)
  reconcile()
  if replaying:
   decision=deepcopy(decision);decision['sessionId']=session
   expected=dict(schema='bodycanvas.livecoding-snapshot/1',sessionId=session,requestId=decision['requestId'],cutoffSample=decision['cutoffSample'],sceneRevision=decision['sceneRevision'],performance=dict(durationSeconds=job['durationSeconds'],remainingSeconds=max(0,job['durationSeconds']-now),meaning='Known recorded test boundary; no future story disclosed.'),
   music=dict(program=deepcopy(program)))
  else:expected=pending
  try:
   if expected is None:raise ValueError('no_pending_request')
   d=validate(decision,expected)
   if encounter.snapshot(now)['stageRevision']!=d['sceneRevision']:raise ValueError('scene_changed')
   if now-d['cutoffSample']/SR>30:raise ValueError('expired')
   nxt=compile_edits(d['edits'],program)
   if nxt['score']is None:raise ValueError('initial_score_not_established')
   expires=min((e.at_seconds for e in encounter.timeline()if e.at_seconds>now),default=job['durationSeconds'])
   compiled=page.evaluate('x=>BodyCanvasLive.prepare(x.program,x.id,x.initial,x.expiresAt)',dict(program=nxt,id=d['requestId'],initial=program['score']is None,expiresAt=expires))
   program=nxt;memory=d['nextMemory'];r=dict(kind='director.compiled',at=now,requestId=d['requestId'],status='applied',edits=d['edits'],compiled=compiled)
  except (ValueError,RuntimeError,Exception) as exc:
   r=dict(kind='director.compiled',at=now,requestId=decision.get('requestId'),status='rejected',reason=str(exc)[:1500])
  receipts.append(r);responses.append(dict(arrivalSeconds=now,snapshot=expected,decision=original,transportReceipt=transport,admission=r))
  if pending and decision.get('requestId')==pending['requestId']:pending=None
  return r
 def messages(now):
  nonlocal pending
  for msg in bridge.poll(0):
   kind,p=msg['type'],msg['payload']
   if kind=='proposal':
    admit(p['decision'],now,p['transportReceipt'])
    if deliberation is not None and deliberation.mark_settled(p['decision']['requestId']):deliberation_log.append(dict(kind='settled',at=now,requestId=p['decision']['requestId']))
   elif kind in('cancel_request','failure'):
    failed.append(dict(at=now,kind=kind,payload=p))
    if deliberation is not None and deliberation.mark_settled(p.get('requestId')):deliberation_log.append(dict(kind='settled',at=now,requestId=p.get('requestId'),reason=p.get('reason')))
    if pending and p.get('requestId')==pending['requestId']:pending=None
 def drain(handle):
  nonlocal chunks,frames
  data=page.evaluate('BodyCanvasLive.drain()')
  for channels in data:
   arrays=[np.frombuffer(base64.b64decode(c),dtype='<f4')for c in channels]
   block=np.stack(arrays,axis=1)
   if block.shape[1]!=2 or not np.isfinite(block).all():raise ValueError('invalid_browser_pcm')
   handle.write(block);frames+=len(block);chunks+=1
 started=False;started_wall=None;final=None;initialized=None
 with sync_playwright()as pw:
  browser=pw.chromium.launch(headless=True,args=['--mute-audio','--autoplay-policy=no-user-gesture-required'])
  try:
   page=browser.new_page();page.route(re.compile('^https?://'),lambda route:route.abort())
   page.on('console',lambda message:console.append(dict(type=message.type,text=message.text)))
   page.on('pageerror',lambda error:console.append(dict(type='pageerror',text=str(error))))
   html=spool/'private.html';html.write_text('<!doctype html><meta charset=utf-8><title>BodyCanvas private sound research</title>')
   page.goto(html.as_uri());page.add_script_tag(content=library.read_text(encoding='utf-8'))
   here=Path(__file__).parent
   page.add_script_tag(content=(here/'instrument.js').read_text(encoding='utf-8'))
   page.add_script_tag(content=(here/'trajectory.js').read_text(encoding='utf-8'))
   page.add_script_tag(content=(here/'browser.js').read_text(encoding='utf-8'))
   page.evaluate('strudel.miniAllStrings()')
   page.evaluate('x=>BodyCanvasLive.configureTrajectory(x)',dict(targetBounds=TARGETS,trajectoryTargets=TRAJECTORY_TARGETS))
   if mode=='model':
    # Two existing initialization attempts must each fit the configured owned
    # request deadline. A fixed65s outer timer truncated longer legal settings.
    snapshot(0.);deadline=time.perf_counter()+2*job['director']['timeoutSeconds']+5
    while program['score']is None:
     if bridge.stopped.is_set():raise RuntimeError('bridge_stopped_initializing')
     messages(0.)
     if time.perf_counter()>deadline:raise TimeoutError('initial_director_score')
     if pending is None and program['score']is None:
      if serial>=2:raise RuntimeError('initial_director_did_not_establish_legal_score')
      snapshot(0.)
     time.sleep(.01)
   elif mode=='replay':
    if not replay or replay[0]['arrivalSeconds']!=0:raise ValueError('replay_initialization_missing')
    admit(replay[0]['decision'],0.,replay[0]['transportReceipt'],True);replay_cursor=1
   else:
    fixture=json.loads((root/'.local/owner204/fixture.json').read_text());program=fixture
    page.evaluate('x=>BodyCanvasLive.prepare(x,"authored-dsp-fixture",true)',program)
   if program['score']is None:raise RuntimeError('no_score')
   recorder=(here/'recorder.js').read_text(encoding='utf-8')
   recurl='data:application/javascript;base64,'+base64.b64encode(recorder.encode('utf-8')).decode('ascii')
   initialized=page.evaluate('x=>BodyCanvasLive.initialize(x)',dict(frames=total,recorderUrl=recurl,intervention=case['intervention'],targetBounds=TARGETS,trajectoryTargets=TRAJECTORY_TARGETS))
   page.evaluate('x=>BodyCanvasLive.update(x.view,[])',dict(view=features.snapshot(0.)))
   page.evaluate('x=>BodyCanvasLive.start(x)',SOURCES);started=True;started_wall=time.perf_counter();last_scene=encounter.snapshot(0)['stageRevision']
   if mode=='model':deliberation=CoalescedDeliberation(last_scene)
   with sf.SoundFile(str(spool/'mix.wav'),mode='w',samplerate=SR,channels=2,format='WAV',subtype='FLOAT')as handle:
    while True:
     if bridge and bridge.stopped.is_set():raise RuntimeError('owned_bridge_stopped')
     state=page.evaluate('BodyCanvasLive.state()');now=state['at'];s=round(now*SR)
     if time.perf_counter()-started_wall>job['durationSeconds']+15:raise TimeoutError('browser_audio_clock_or_recorder')
     if now>=job['durationSeconds'] and state['recordDone']:break
     physical=[];observed=False
     while cursor<len(rows)and times[cursor]<=min(now,job['durationSeconds']):
      rec=features.observe(rows[cursor],times[cursor]);physical.extend(rec['events']);cursor+=1;observed=True
     if observed:
      view=features.snapshot(now)
      applied=page.evaluate('x=>BodyCanvasLive.update(x.view,x.events)',dict(view=view,events=physical))
      feature_views.append(dict(audioAt=now,sourceAt=features.last_time,frame=features.last_frame,view=deepcopy(view)))
      source_updates.append(dict(audioAt=now,controlAt=applied['at'],sourceAt=features.last_time,frame=features.last_frame,events=deepcopy(physical)))
     if mode=='model':
      messages(now);scene=encounter.snapshot(min(now,job['durationSeconds']))['stageRevision']
      deliberation.observe(now,scene,physical_events=physical,music_receipts=state['execution'])
      choice=deliberation.evaluate(pending_request_id=None if pending is None else pending['requestId'],admission_open=now<job['durationSeconds']-10)
      if choice['cancelRequestId'] is not None:
       request=choice['cancelRequestId'];bridge.send('cancel_request',dict(requestId=request,reason='scene_changed'))
       deliberation_log.append(dict(kind='cancel_requested',at=now,requestId=request,eligibility=choice))
       if pending and pending['requestId']==request:pending=None
      if choice['request']:
       snapshot(now);consumed=deliberation.mark_dispatched(pending['requestId'])
       deliberation_log.append(dict(kind='dispatched',at=now,requestId=pending['requestId'],eligibility=choice,consumed=consumed))
     elif mode=='replay':
      while replay_cursor<len(replay)and replay[replay_cursor]['arrivalSeconds']<=now:
       r=replay[replay_cursor];replay_cursor+=1;admit(r['decision'],now,r['transportReceipt'],True)
     if now>=next_drain:drain(handle);next_drain=now+.4
     if now>=last_progress+1:
      trace.append(dict(at=now,observations=cursor,state=state));last_progress=now
      if bridge:bridge.send('progress',dict(caseId=case['id'],sample=min(total,s),framesTotal=total))
     time.sleep(.012)
    final=page.evaluate('BodyCanvasLive.finish()');drain(handle)
   if frames!=total:raise ValueError('browser_recording_frame_count:'+str(frames))
   if final['errors']:raise RuntimeError('browser_scheduler_or_synth_errors:'+json.dumps(final['errors'][:8]))
   program=deepcopy(final['state']['program'])
  finally:
   if pending and bridge:
    bridge.send('cancel_request',dict(requestId=pending['requestId'],reason='source_ended'));pending=None
   if started:
    try:page.evaluate('BodyCanvasLive.close()')
    except Exception:pass
   if final is not None:write(out/'BROWSER-FINAL.json',final)
   write(out/'BROWSER-CONSOLE.json',console)
   browser.close()
 shutil.copyfile(spool/'mix.wav',out/'mix.wav')
 if sha256(spool/'mix.wav')!=sha256(out/'mix.wav'):raise ValueError('pcm_copy')
 for name,rows_out in [('snapshots',snapshots),('responses',responses),('receipts',receipts),('failures',failed),('source-updates',source_updates),('features',feature_views),('state',trace),('notes',final['notes']),('controls',final['controls']),('gesture-events',final['events']),('browser-receipts',final['receipts']),('timing-diagnostics',final['diagnostics']),('deliberation',deliberation_log)]:jsonl(out/(name+'.jsonl'),rows_out)
 write(out/'BROWSER.json',dict(version=browser.version,console=console,initialization=initialized,librarySha256=LIBRARY_SHA,libraryVersion='@strudel/web1.3.0; core/tonal1.2.6; superdough1.3.0',spool=str(spool),recordedChunks=chunks))
 write(out/'program.json',program)
 with sf.SoundFile(str(out/'mix.wav'))as f:
  pcm=f.read(dtype='float32');peak=float(np.max(np.abs(pcm)));rms=float(np.sqrt(np.mean(pcm.astype('float64')**2)))
 result=dict(caseId=case['id'],piece=dict(id=case['id'],title=encounter.id+' · Live patterns',duration=job['durationSeconds'],bpm=program['score']['tempo'],narrative=[dict(atSeconds=e.at_seconds,cueId=e.id,text=e.context.situation,stageGoal=e.context.encounterIntention)for e in encounter.timeline()]),
  source=spec,frames=frames,sampleRate=SR,mode='clocked_browser_recording',directorMode=mode,intervention=case['intervention'],meter=dict(mix=dict(peak=peak,rms=rms)),
  director=dict(requests=len(snapshots),received=len(responses),applied=sum(r['status']=='applied'for r in receipts)),body=dict(observations=cursor,events=len(final['events']),preparedConsequences=sum(r['kind']=='event.fired'for r in final['receipts'])),
  timing=dict(wallSeconds=time.perf_counter()-started_wall,lateNoteRequests=len(final['diagnostics']),worstLateSeconds=max((r['lateSeconds']for r in final['diagnostics']),default=0.),meaning='Original observations paced by actual running WebAudio clock; independent browser pattern/audio processing continues during actual asynchronous model requests. Recovered late requests are retained diagnostics, not zero-jitter evidence. Internal file recording; no physical device/hearing claim.'),
  sha256={p.name:sha256(p)for p in out.iterdir()if p.is_file()})
 write(out/'result.json',result);return result
