/* BodyCanvas's private adapter around unmodified Strudel1.3/SuperDough1.3.
 * The model supplies notation data. It cannot execute JavaScript or access I/O.
 */
window.BodyCanvasLive = (() => {
 function create(){
 const S=strudel, lanes=['pad','keys','bass','arp'];
 let ac,origin=0,total=0,ownsContext=true,live=false,closed=false,initialized=false,recording=false,contextId=null,archiveSink=null,archiveError=null,archiveMode='disabled',acceptedArchiveSequence=null,initializationError=null,dispatching=false,dispatchQueue=[],sequence=0,historyLimit=512,subscribers=new Set(),subscriberSerial=0,subscriberFailures=[],criticalScores=[],droppedThrough={},acceptedEventTimes=new Map(),ownedNodes=[],ownedOrbits=[],laneOrbits={},output=null,recorder=null,components={},scoreIdentity=null,program=null,graphs=null,queued=null,scheduled=0,timer=null,controlTimer=null;
 let routes={},bus={},fx={},body={values:{},fresh:false},events=log('event'),notes=log('note'),controls=log('control'),receipts=log('receipt'),errors=log('error'),diagnostics=log('diagnostic'),chunks=[],recordDone=false;
 let latestBody=-99,revision='none',arpSpeed=1,keysDegree=0,lastDegree=0,lastCycle=-1,started=false,lastTargets={'arp.speed':1};
 let eventMode='none',pendingEvents=[],eventPhrases=new Map(),acceptedEvents=new Set(),pitchVoices=new Map();
 let padMode=null,padModes=[],padKey=null,padVoices=[],padRetiring=[],padEpoch=null,padEpochs=[],padSerial=0,epochSerial=100,padWave=null,padDetune=null;
 const padDefault={mode:'block',glide:.3,detune:0};
 let couplingEpochs=[],instrument=null,trajectories=null,trajectoryRegistry=null;
 const voicingRegisters={low:[36,72],middle:[43,79],high:[48,84]},voicingCache=new Map();
 const voicingWeights={retain:{movement:1,center:.8,spread:.4,crowding:.6,crossings:6,lostCommon:2},reshape:{movement:.25,center:2,spread:1,crowding:.6,crossings:6,lostCommon:0}};
 const copy=x=>JSON.parse(JSON.stringify(x));
 function log(type){
  const rows=[];Object.defineProperty(rows,'push',{value:(...items)=>{
   for(const item of items){
    const row={...item,sequence:++sequence,emittedAudioContextId:contextId,emittedAudioTime:ac?.currentTime??null,emittedAt:ac&&started?ac.currentTime-origin:0};
    Array.prototype.push.call(rows,row);if(type==='receipt'&&['program.applied','score.cancelled','score.effective_observed'].includes(row.kind)){criticalScores.push(copy(row));if(criticalScores.length>8)criticalScores.shift();}if(live&&rows.length>historyLimit){const removed=rows.splice(0,rows.length-historyLimit);droppedThrough[type]=removed.at(-1).sequence;}
    const envelope={type,sequence:row.sequence,data:copy(row)};
    if(archiveSink&&!archiveError)try{const accepted=archiveSink(copy(envelope));if(accepted===false||accepted?.then)throw Error('archive_sink_must_accept_synchronously');acceptedArchiveSequence=row.sequence;}catch(e){archiveError=String(e);clearInterval(timer);clearInterval(controlTimer);if(output)output.gain.value=0;queueMicrotask(()=>stopOwned());}
    dispatchQueue.push(envelope);if(!dispatching){dispatching=true;try{while(dispatchQueue.length){const next=dispatchQueue.shift();for(const sub of [...subscribers])if(sub.types.has(next.type))deliver(sub,next);}}finally{dispatching=false;}}
   }return rows.length;
  }});return rows;
 }
 function deliver(sub,row,replay=false){if(sub.replaying&&!replay){sub.pending.push(copy(row));return;}try{sub.listener(copy(row));}catch(e){subscribers.delete(sub);sub.failure={kind:'subscriber.failure',subscriptionId:sub.id,at:ac&&started?elapsed():0,message:String(e)};subscriberFailures.push(sub.failure);if(subscriberFailures.length>32)subscriberFailures.shift();errors.push(sub.failure);}}
 function history(){const result=[['receipt',receipts],['note',notes],['control',controls],['event',events],['error',errors],['diagnostic',diagnostics]].flatMap(([type,rows])=>rows.map(data=>({type,sequence:data.sequence,data:copy(data)})));for(const data of criticalScores)result.push({type:'receipt',sequence:data.sequence,data:copy(data)});return [...new Map(result.map(row=>[row.sequence,row])).values()].sort((a,b)=>a.sequence-b.sequence);}
 function subscribe(listener,{afterSequence=0,types=['receipt','note','event']}={}){
  if(typeof listener!=='function'||!Number.isSafeInteger(afterSequence)||afterSequence<0)throw Error('invalid_receipt_subscription');
  const captured=history(),cutoffSequence=sequence,coverage={afterSequence,cutoffSequence,droppedThrough:Object.fromEntries(types.map(type=>[type,droppedThrough[type]??0])),meaning:'Dropped-through above cursor means lost coverage. Replay ends at cutoff; later live facts keep original sequences.'};
  const sub={id:++subscriberSerial,listener,types:new Set(types),failure:null,replaying:true,pending:[]};subscribers.add(sub);
  for(const row of captured)if(!sub.failure&&row.sequence>afterSequence&&sub.types.has(row.type))deliver(sub,row,true);
  while(!sub.failure&&sub.pending.length)deliver(sub,sub.pending.shift(),true);sub.replaying=false;
  const unsubscribe=()=>subscribers.delete(sub);unsubscribe.status=()=>({active:subscribers.has(sub),failure:copy(sub.failure)});unsubscribe.coverage=copy(coverage);return unsubscribe;
 }
 function observeClock(){
  if(!closed&&!initializationError&&scoreIdentity&&scoreIdentity.stage==='prepared'&&started&&ac.currentTime>origin){scoreIdentity={...scoreIdentity,stage:'clock_effective',effectiveObservedAt:elapsed(),effectiveObservedAudioTime:ac.currentTime};receipts.push({kind:'score.effective_observed',at:elapsed(),requestId:scoreIdentity.requestId,origin,audioTime:ac.currentTime,evidence:'Original audio clock crossed origin while this score was active; not PCM or hearing.'});}
 }
 function own(node){ownedNodes.push(node);return node;}
 function allocateOrbit(){
  const controller=S.getSuperdoughAudioController();let id=1;while(controller.nodes[id])id++;
  const orbit=controller.getOrbit(id,[0,1]);orbit.output.disconnect();ownedOrbits.push({id,orbit});return {id,orbit};
 }
 function pruneLive(){
  if(!live)return;
  const allowed=new Set(['pattern:keys','pattern:arp',...(program?.events||[]).map(eventVoice)]);
  for(const [key,rows]of pitchVoices){if(!allowed.has(key)){pitchVoices.delete(key);continue;}const past=rows.filter(r=>r.onset<=elapsed()).at(-1),future=rows.filter(r=>r.onset>elapsed());if(past||future.length)pitchVoices.set(key,[...(past?[past]:[]),...future]);else pitchVoices.delete(key);}
  for(const rows of [padModes,couplingEpochs]){let i=rows.findLastIndex(r=>r.at<=elapsed());if(i>0)rows.splice(0,i);}
  ownedOrbits=ownedOrbits.filter(e=>S.getSuperdoughAudioController().nodes[e.id]===e.orbit);
  for(const [id,t]of acceptedEventTimes)if(t<elapsed()-.22){acceptedEventTimes.delete(id);acceptedEvents.delete(id);}
  padRetiring=padRetiring.filter(v=>v.ended<2);padEpochs=padEpochs.filter(e=>!e.cleaned);
 }
 const normal={cutoff:1800,pan:0,resonance:.6,ripple_rate:2,ripple_depth:0,gain:1};
 // The published dictionary names suspended-second chords "2". Preserve the
 // director's readable symbol, with an explicit upstream-supported alias.
 S.voicingAlias('2','sus2',S.voicingRegistry.ireal.dictionary);
 S.registerVoicings('bodycanvas-bass',{m9:['0 3 7 10 14'],'^7':['0 4 7 11'],add9:['0 4 7 14'],m7:['0 3 7 10'],sus2:['0 2 7']});
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 const elapsed=()=>started?ac.currentTime-origin:0;
 function notation(s){return S.mini(s);}
 const placementIdentity=p=>[p.center,p.low,p.high,p.stream];
 const bindingIdentity=b=>JSON.stringify([b.id,b.condition,b.phase,b.lane,b.pattern,b.duration,b.strength,...(b.placement?[placementIdentity(b.placement)]:[])]);
 const eventVoice=b=>b.placement?'event:'+b.lane+':'+b.placement.stream:'event:'+b.id;
 const cvBindingIdentity=b=>b?JSON.stringify([b.id,b.source,b.target,b.low,b.high,b.curve,b.slew]):null;
 function reconcilePhrases(bindings,id){
  const next=new Map();
  for(const b of bindings){
   const previous=eventPhrases.get(b.id),identity=bindingIdentity(b);
   if(previous?.identity===identity)next.set(b.id,previous);
   else{
    next.set(b.id,{identity,nextCycle:0,commissionRevision:id});
    receipts.push({kind:'event.phrase.reset',binding:b.id,reason:previous?'replaced':'commissioned',previousNextCycle:previous?.nextCycle??null,nextCycle:0,at:elapsed(),revision:id});
   }
  }
  for(const [id,p]of eventPhrases)if(!next.has(id)){pitchVoices.delete('event:'+id);receipts.push({kind:'event.phrase.reset',binding:id,reason:'removed',previousNextCycle:p.nextCycle,nextCycle:null,at:elapsed()});}
  eventPhrases=next;
 }
 function chordPattern(score){return S.chord(notation('<'+score.chords.join(' ')+'>')).slow(score.chordCycles);}
 function inRegister(v,low,high){let n=Number.isFinite(Number(v.note))?Number(v.note):S.noteToMidi(v.note);while(n<low)n+=12;while(n>high)n-=12;return {...v,note:n};}
 // Root-first ascending pitch classes, unlike an ensemble voicing's order.
 // Octaves extend the ordered tones; no individual note is folded back down.
 const foregroundChords={Dm9:[2,[0,2,3,7,10]],'Bb^7':[10,[0,4,7,11]],'F^7':[5,[0,4,7,11]],Cadd9:[0,[0,2,4,7]],Gm9:[7,[0,2,3,7,10]],Am7:[9,[0,3,7,10]],Dsus2:[2,[0,2,7]]};
 const foregroundRegisters={keys:[48,89,69],arp:[53,89,74]};
 function degreeExtent(pattern,transpose=0){const ds=(pattern.match(/[0-6]/g)||['0']).map(Number);return [Math.min(...ds),Math.max(...ds)+transpose];}
 function degreeOffset(tones,degree){return 12*Math.floor(degree/tones.length)+tones[degree%tones.length];}
 function pitchPlacement(meta,previous=null,legacy=false,committedAnchor=null){
  const [pc,tones]=foregroundChords[meta.chord]||[];if(!tones)throw Error('foreground_chord:'+meta.chord);
  const [low,high,initial]=meta.eventPlacement?[meta.eventPlacement.low,meta.eventPlacement.high,meta.eventPlacement.center]:foregroundRegisters[meta.lane],offset=degreeOffset(tones,meta.effectiveDegree),center=meta.eventPlacement?.center??meta.keysCenter,centered=!!meta.eventPlacement||(meta.lane==='keys'&&meta.voice==='pattern:keys'&&Number.isFinite(meta.keysCenter));
  const previousPitch=previous?.placedPitch??null,targetPitch=previousPitch??initial;
  if(legacy){
   const v=S.n(meta.effectiveDegree).chord(meta.chord).anchor(meta.legacyAnchor).voicing().queryArc(0,1)[0]?.value;
   if(!v)throw Error('legacy_silent_degree');
   const placedPitch=inRegister(v,...meta.legacyRegister).note;
   return {...meta,rule:'legacy_voicing_and_fold',previousPitch,previousOnset:previous?.onset??null,previousBasis:'latest_known_scheduled_note_at_or_before_onset',targetPitch,rootAnchor:null,placedPitch,register:meta.legacyRegister,cost:Math.abs(placedPitch-targetPitch)};
  }
  const candidates=[];
  for(let root=pc;root<=high;root+=12)if(root+degreeOffset(tones,meta.extent[0])>=low&&root+degreeOffset(tones,meta.extent[1])<=high){const midpoint=root+(degreeOffset(tones,meta.extent[0])+degreeOffset(tones,meta.extent[1]))/2;candidates.push({root,pitch:root+offset,cost:Math.abs(centered?midpoint-center:root+offset-targetPitch),...(centered?{midpoint,centerDistance:Math.abs(midpoint-center)}:{})});}
  if(!candidates.length)throw Error('foreground_span:'+meta.lane+':'+meta.extent.join(','));
  candidates.sort((a,b)=>a.cost-b.cost||a.root-b.root);
  const anchor=committedAnchor||previous;
  const retained=anchor?.chord===meta.chord&&anchor?.signature===meta.signature&&candidates.find(c=>c.root===anchor.rootAnchor);
  const chosen=retained||candidates[0];
  return {...meta,rule:retained?'retain_phrase_octave':centered?'nearest_legal_phrase_center':'nearest_legal_phrase_octave',previousPitch,previousOnset:previous?.onset??null,previousBasis:'latest_known_scheduled_note_at_or_before_onset',targetPitch,rootAnchor:chosen.root,placedPitch:chosen.pitch,register:[low,high],orderedIntervals:tones,cost:chosen.cost,candidates,...(centered?{placementIntent:{kind:'whole_phrase_center',center,midpoint:chosen.midpoint,cost:chosen.cost,extent:copy(meta.extent)}}:{}),anchorBasis:retained?(anchor.onset>meta.onset?'already_submitted_later_onset_same_phrase':'chronological_same_phrase'):centered?'authored_phrase_center':'nearest_legal_octave',anchorSelectedForOnset:retained?(anchor.anchorSelectedForOnset??anchor.onset??null):(meta.onset??null)};
 }
 function foregroundValue(v,lane,pattern,bodyDegree=0,keysCenter){
  const effectiveDegree=Number(v.n),meta={lane,chord:v.chord,requestedDegree:effectiveDegree-bodyDegree,bodyDegree,effectiveDegree,extent:degreeExtent(pattern,lane==='keys'?3:0),signature:pattern+(Number.isFinite(keysCenter)?':center='+keysCenter:''),voice:'pattern:'+lane,legacyAnchor:lane==='keys'?74:77,legacyRegister:lane==='keys'?[60,79]:[65,84],...(Number.isFinite(keysCenter)?{keysCenter}:{})};
  return {...v,note:pitchPlacement(meta).placedPitch,_bodycanvasPitch:meta};
 }
 function couplingPhase(onset){let epoch=null;for(const e of couplingEpochs){if(e.at>onset)break;epoch=e;}return epoch?{epoch,phase:epoch.fractionalPhase+(onset-epoch.at)*epoch.cps/epoch.settings.stepCycles}:null;}
 function couplingDepth(settings){
  const binding=(program?.bindings||[]).find(b=>b.target==='coupling.depth'),index=controls.length-1,c=controls[index],age=Math.max(0,elapsed())-c?.observationTime;
  const fresh=!!(c?.fresh&&Number.isFinite(c.observationTime)&&age>=0&&age<=.22),evidence={sampledControlIndex:index>=0?index:null,bodyFrame:c?.frame??null,bodyObservationTime:c?.observationTime??null,sourceFresh:fresh,sampleRequestedAt:elapsed()};
  if(binding&&eventMode!=='held_expression'&&eventMode!=='coupling_depth_held'&&fresh&&c.couplingDepthSource==='body'&&c.couplingBindingIdentity===cvBindingIdentity(binding))return {value:c.targets['coupling.depth'],source:'body',...evidence};
  return {value:settings.depth,source:'authored',...evidence};
 }
 function couplingSample(onset){
  const value=couplingPhase(onset);if(!value)return null;const {epoch,phase}=value,s=epoch.settings,cursor=Math.floor(phase+1e-9),cell=cursor%s.degrees.length,depth=couplingDepth(s),bypassed=eventMode==='coupling_disabled';
  const {value:effectiveDepth,source:depthSource,...evidence}=depth;
  return {kind:'coupling.sampled',at:onset,epochAt:epoch.at,commissionRequestId:epoch.requestId,cps:epoch.cps,stepCycles:s.stepCycles,fractionalPhaseAtEpoch:epoch.fractionalPhase,phase,cursor,cell,heldDegree:s.degrees[cell],effectiveDepth,depthSource,...evidence,enabled:s.enabled,lane:s.lane,bypassed,degreeOffset:s.enabled&&!bypassed?Math.round(s.degrees[cell]*effectiveDepth):0,reservedExtra:Math.max(...s.degrees)};
 }
 function validateCoupling(next){
  if(!next.coupling||!next.score)return;const s=next.coupling,lane=s.lane;
  for(const score of [next.score,program?.score,queued?.program.score].filter(Boolean)){const extent=degreeExtent(score[lane==='keys'?'motif':'arp'],lane==='keys'?3:0);extent[1]+=Math.max(...s.degrees);for(const chord of new Set(score.chords))try{pitchPlacement({lane,chord,effectiveDegree:extent[0],extent,signature:'validation'});}catch(e){throw Error('coupling_extent:'+lane+':'+chord+':'+extent.join(','));}}
 }
 function admitCoupling(next,id,initial){
  if(!next.coupling||!next.score)return;const s=next.coupling,prior=couplingEpochs.at(-1);
  const identity=x=>JSON.stringify([x.enabled,x.lane,x.degrees,x.stepCycles,x.depth]);if(prior&&identity(prior.settings)===identity(s))return;
  const at=initial?0:Math.max(scheduled,Math.max(0,elapsed())+.012,prior?.at??0),old=couplingPhase(at);
  const epoch={kind:'coupling.applied',at,fractionalPhase:old?.phase??0,cps:next.score.tempo/240,settings:copy(s),requestId:id,previousEpochAt:old?.epoch.at??null};couplingEpochs.push(epoch);receipts.push(copy(epoch));
 }
 function couplingState(){const current=couplingSample(elapsed()),now=Math.max(0,elapsed()),cps=program?.score?.tempo/240||0,realized=notes.filter(n=>n.at<=now&&n.provenance.coupling),windowed=realized.filter(n=>n.at>=now-(cps?8/cps:0));return {currentAudioClock:current,submittedEpoch:couplingEpochs.length?copy(couplingEpochs.at(-1)):null,epochs:couplingEpochs.length,recentOnsets:realized.slice(-32).map(n=>({at:n.at,lane:n.lane,cell:n.provenance.coupling.cell,heldDegree:n.provenance.coupling.heldDegree,degreeOffset:n.provenance.coupling.degreeOffset,effectiveDegree:n.provenance.pitch.effectiveDegree,note:n.value.note})),last8Cycles:{onsets:windowed.length,distinctCells:[...new Set(windowed.map(n=>n.provenance.coupling.cell))].sort((a,b)=>a-b),distinctOffsets:[...new Set(windowed.map(n=>n.provenance.coupling.degreeOffset))].sort((a,b)=>a-b)},basis:'Pure onset-indexed phase. Coverage counts only accepted note requests whose onset is at/before audio clock, not heard output; rest cells produce no fake onsets. Submitted epoch may lie ahead.'};}
 const midi=v=>Number.isFinite(Number(v))?Number(v):S.noteToMidi(v);
 const hz=n=>440*Math.pow(2,(n-69)/12);
 const padSettings=()=>program?.pad||padDefault;
 function padPitchAt(v,t){let n=v.initialMidi;for(const c of v.curves){if(t<c.start)break;n=c.end>c.start?c.from+(c.to-c.from)*clamp((t-c.start)/(c.end-c.start),0,1):c.to;}return n;}
 function padEnvelopeAt(v,t){const a=t-v.start;return a<=0?0:a<.22?a/.22:a<.82?1-(a-.22)*.3/.6:.7;}
 function releasePadVoice(v,at,release=.75,reason='harmonic_retirement'){
  if(v.releaseAt!==undefined)return;
  const t=origin+at;v.releaseAt=at;v.stopAt=at+release+.01;
  v.env.gain.cancelScheduledValues(t);v.env.gain.setValueAtTime(padEnvelopeAt(v,at),t);v.env.gain.linearRampToValueAtTime(0,t+release);
  for(const o of v.osc)o.stop(origin+v.stopAt);
  v.noteRecord.duration=Math.max(0,at-v.start);v.noteRecord.gateEnd=at;v.noteRecord.stopRequestedAt=v.stopAt;
  padRetiring.push(v);receipts.push({kind:'ensemble.voice_released',at,voiceId:v.id,reason,release,stopRequestedAt:v.stopAt,oscillatorIds:v.oscillatorIds});
 }
 function startPadVoice(note,at,score,id,detune){
  if(!padWave){const re=new Float32Array(6),im=new Float32Array(6);[1,.4,.18,.07,.03].forEach((v,i)=>im[i+1]=-v/(i+1));padWave=ac.createPeriodicWave(re,im);}
  const serial=++padSerial,v={id:'ensemble-'+serial,start:at,initialMidi:note,targetMidi:note,curves:[],ended:0,oscillatorIds:[serial+'a',serial+'b']};
  v.mix=new GainNode(ac,{gain:.5});v.env=new GainNode(ac,{gain:0});v.level=new GainNode(ac,{gain:.3*score.padLevel});
  v.mix.connect(v.env).connect(v.level).connect(bus.pad.filter);
  const t=origin+at;v.env.gain.setValueAtTime(0,t);v.env.gain.linearRampToValueAtTime(1,t+.22);v.env.gain.linearRampToValueAtTime(.7,t+.82);
  v.osc=[-1,1].map((sign,i)=>{const o=ac.createOscillator();o.setPeriodicWave(padWave);o.frequency.setValueAtTime(hz(note),t);o.detune.setValueAtTime(sign*detune,t);o.connect(v.mix);
   o.onended=()=>{o.disconnect();v.ended++;receipts.push({kind:'ensemble.oscillator_ended',at:elapsed(),voiceId:v.id,oscillatorId:v.oscillatorIds[i],stopRequestedAt:v.stopAt});if(v.ended===2){v.mix.disconnect();v.env.disconnect();v.level.disconnect();}};
   o.start(t);return o;});
  v.noteRecord={lane:'pad',at,duration:null,value:{note,s:'bodycanvas-ensemble',gain:score.padLevel,detune},revision:id,provenance:{kind:'ensemble',voiceId:v.id,oscillatorIds:v.oscillatorIds,scoreRevision:id},onsetEvidence:'Owned native oscillator start and gain attack requested; isolated audible onset is not measured here.'};notes.push(v.noteRecord);
  receipts.push({kind:'ensemble.voice_started',at,voiceId:v.id,oscillatorIds:v.oscillatorIds,note,frequency:hz(note),detune,scoreRevision:id,gate:'open',attack:.22});return v;
 }
 function combinations(xs,n){if(n===0)return [[]];if(xs.length<n)return [];const [x,...rest]=xs;return [...combinations(rest,n-1).map(a=>[x,...a]),...combinations(rest,n)];}
 function assignPad(old,targets,at){
  const a=old.slice().sort((x,y)=>padPitchAt(x,at)-padPitchAt(y,at)),b=targets.slice().sort((x,y)=>x-y),n=Math.min(a.length,b.length);let best={cost:Infinity,pairs:[]};
  for(const av of combinations(a,n))for(const bv of combinations(b,n)){const cost=av.reduce((s,v,i)=>s+Math.abs(padPitchAt(v,at)-bv[i]),0);if(cost<best.cost)best={cost,pairs:av.map((v,i)=>[v,bv[i]])};}return best;
 }
 const pitchClasses=notes=>notes.map(n=>((n%12)+12)%12).sort((a,b)=>a-b);
 function voicingGrid(input,register){
  const pcs=pitchClasses(input),bounds=voicingRegisters[register],key=pcs.join(',')+':'+register;
  if(voicingCache.has(key))return voicingCache.get(key);
  const counts=new Map();for(const pc of pcs)counts.set(pc,(counts.get(pc)||0)+1);
  let grid=[[]];for(const [pc,count]of counts){const options=[];for(let n=bounds[0];n<=bounds[1];n++)if(n%12===pc)options.push(n);grid=grid.flatMap(prefix=>combinations(options,count).map(suffix=>[...prefix,...suffix]));}
  grid=grid.map(a=>a.sort((x,y)=>x-y)).sort((a,b)=>{for(let i=0;i<a.length;i++)if(a[i]!==b[i])return a[i]-b[i];return 0;});
  if(!grid.length)throw Error('voicing_register_capacity');voicingCache.set(key,grid);return grid;
 }
 function voicingAssignment(targets,old,at){
  const remaining=targets.slice(),held=[],unmatched=[];
  for(const v of old){const i=remaining.indexOf(v.targetMidi);if(i>=0){remaining.splice(i,1);held.push([v,v.targetMidi]);}else unmatched.push(v);}
  const assigned=assignPad(unmatched,remaining,at),pairs=[...held,...assigned.pairs],used=new Set(pairs.map(p=>p[0])),newNotes=remaining.slice();
  for(const [,n]of assigned.pairs)newNotes.splice(newNotes.indexOf(n),1);
  return {mapping:pairs.map(([v,to])=>({voiceId:v.id,fromMidi:padPitchAt(v,at),toMidi:to,kind:held.some(p=>p[0]===v)?'retain':'move'})),births:newNotes,retire:old.filter(v=>!used.has(v)).map(v=>v.id)};
 }
 function voicingCost(targets,input,old,at,config,center,spread){
  const assignment=voicingAssignment(targets,old,at),mapping=assignment.mapping,bounds=voicingRegisters[config.register];
  let crossings=0,crowding=0;for(let i=0;i<mapping.length;i++)for(let j=i+1;j<mapping.length;j++)if((mapping[i].fromMidi-mapping[j].fromMidi)*(mapping[i].toMidi-mapping[j].toMidi)<0)crossings++;
  for(let i=0;i<targets.length-1;i++)if(targets[i]<60)crowding+=Math.max(0,3-(targets[i+1]-targets[i]));
  const availablePC=new Map();for(const pc of pitchClasses(input))availablePC.set(pc,(availablePC.get(pc)||0)+1);
  let available=0;for(const v of old){const pc=((v.targetMidi%12)+12)%12;if(v.targetMidi>=bounds[0]&&v.targetMidi<=bounds[1]&&(availablePC.get(pc)||0)>0){available++;availablePC.set(pc,availablePC.get(pc)-1);}}
  const achievedCenter=targets.reduce((s,n)=>s+n,0)/targets.length,achievedSpread=targets.at(-1)-targets[0];
  const components={movement:mapping.reduce((s,p)=>s+Math.abs(p.toMidi-p.fromMidi),0),center:Math.abs(achievedCenter-center),spread:Math.abs(achievedSpread-spread),crowding,crossings,lostCommon:Math.max(0,available-mapping.filter(p=>p.kind==='retain').length)};
  const weights=voicingWeights[config.continuity],cost=Object.keys(weights).reduce((s,k)=>s+components[k]*weights[k],0);
  return {targets,cost,components,weights,assignment,achievedCenter,achievedSpread};
 }
 function chooseVoicing(input,old,at,config){
  const start=performance.now(),boundCenter=(program?.bindings||[]).some(b=>b.target==='pad.center'),boundSpread=(program?.bindings||[]).some(b=>b.target==='pad.spread');
  const center=boundCenter&&Number.isFinite(lastTargets['pad.center'])?lastTargets['pad.center']:config.center,spread=boundSpread&&Number.isFinite(lastTargets['pad.spread'])?lastTargets['pad.spread']:config.spread;
  const legacy=eventMode==='legacy_voicing',grid=legacy?[input]:voicingGrid(input,config.register);let best=null,runner=null;
  for(const candidate of grid){const item=voicingCost(candidate,input,old,at,config,center,spread);if(!best||item.cost<best.cost-1e-9){runner=best;best=item;}else if(!runner||item.cost<runner.cost-1e-9)runner=item;}
  return {...best,requested:copy(config),sampledCenter:center,sampledSpread:spread,inputTargets:input,pitchClassMultiset:pitchClasses(input),oldVoices:old.map(v=>({voiceId:v.id,currentMidi:padPitchAt(v,at),targetMidi:v.targetMidi})),registerBounds:voicingRegisters[config.register],boundsApplied:!legacy,effectiveStrategy:legacy?'legacy_fixed':'adaptive',intervention:legacy?'legacy_voicing':null,considered:grid.length,tieRule:'ascending MIDI lexicographic within1e-9cost',runnerUp:runner?{targets:runner.targets,cost:runner.cost}:null,searchMs:performance.now()-start};
 }
 function retireBlockEpoch(at,reason){
  if(!padEpoch)return;const e=padEpoch,t=origin+at;e.retiredAt=at;e.disconnectAt=at+.06;
  e.gate.gain.setValueAtTime(1,t);e.gate.gain.linearRampToValueAtTime(0,t+.06);
  receipts.push({kind:'pad.epoch_retired',at,epoch:e.id,reason,fadeEnd:e.disconnectAt,naturalSourceStopDeadline:e.sourceEnd,sourceStopEvidence:'SuperDough does not return stop handles; permanently isolated epoch awaits its bounded natural envelope end.'});padEpoch=null;
 }
 function newBlockEpoch(){const {id,orbit}=allocateOrbit(),gate=new GainNode(ac,{gain:1});orbit.output.connect(gate).connect(bus.pad.filter);const e={id,orbit,gate,sourceEnd:0,retiredAt:null};padEpochs.push(e);padEpoch=e;return e;}
 function cleanPadEpochs(){
  const now=elapsed(),controller=S.getSuperdoughAudioController();
  for(const e of padEpochs)if(e.retiredAt!==null){
   if(!e.disconnected&&now>=e.disconnectAt){e.orbit.output.disconnect();e.gate.disconnect();e.disconnected=true;receipts.push({kind:'pad.epoch_disconnected',at:now,epoch:e.id,naturalSourceStopDeadline:e.sourceEnd});}
   if(e.disconnected&&now>=e.sourceEnd+.1&&!e.cleaned){e.orbit.disconnect();if(controller.nodes[e.id]===e.orbit)delete controller.nodes[e.id];e.orbit=null;e.gate=null;e.cleaned=true;receipts.push({kind:'pad.epoch_reclaimed',at:now,epoch:e.id,evidence:'Natural-source stop deadline plus100ms elapsed; controller reference removed.'});}
  }
  padEpochs=padEpochs.filter(e=>!e.cleaned);padRetiring=padRetiring.filter(v=>v.ended<2);
 }
 function transitionPad(haps,at,score,id,settings,key){
  const mode=eventMode==='legacy_pad'&&settings.mode==='ensemble'?'block':settings.mode;
  const changing=mode!==padMode;
  if(changing){retireBlockEpoch(at,'mode_change');for(const v of padVoices)releasePadVoice(v,at,.12,'mode_change');padVoices=[];const applied={kind:'pad.mode',at,authored:settings.mode,effective:mode,intervention:eventMode==='legacy_pad'?'legacy_pad':null,scoreRevision:id};receipts.push(applied);padModes.push(applied);padMode=mode;}
  padKey=key;
  if(mode==='silent')return;
  if(mode==='block'){
   const e=padEpoch||newBlockEpoch();for(const h of haps){const duration=Math.max(.01,(+h.whole.end)/(score.tempo/240)-at);e.sourceEnd=Math.max(e.sourceEnd,at+duration+.76);
    playHap({value:{...h.value,orbit:e.id}},'pad',at,duration,{kind:'pattern',scoreRevision:id,scorePadEpoch:e.id,effectivePadMode:'block'}).catch(err=>errors.push({kind:'pad_synth',message:String(err)}));}return;
  }
  const input=haps.map(h=>midi(h.value.note)).sort((a,b)=>a-b),choice=settings.voicing?chooseVoicing(input,padVoices,at,settings.voicing):null;
  const targets=choice?choice.targets:input,remaining=targets.slice(),kept=[],old=padVoices.slice();
  if(choice)receipts.push({kind:'ensemble.voicing',at,scoreRevision:id,...choice});
  const detune=Number.isFinite(lastTargets['pad.detune'])?lastTargets['pad.detune']:settings.detune;
  const glide=Number.isFinite(lastTargets['pad.glide'])?lastTargets['pad.glide']:settings.glide;
  for(const v of old){const i=remaining.indexOf(v.targetMidi);if(i>=0){remaining.splice(i,1);kept.push(v);receipts.push({kind:'ensemble.voice_retained',at,voiceId:v.id,note:v.targetMidi,oscillatorIds:v.oscillatorIds,scoreRevision:id,gate:'unchanged'});}}
  const unmatched=old.filter(v=>!kept.includes(v)),assignment=assignPad(unmatched,remaining,at),used=new Set(),usedNotes=[];
  for(const [v,to]of assignment.pairs){const from=padPitchAt(v,at),t=origin+at;v.curves.push({start:at,end:at+glide,from,to});v.targetMidi=to;
   for(const o of v.osc){o.frequency.cancelScheduledValues(t);o.frequency.setValueAtTime(hz(from),t);if(glide>0)o.frequency.exponentialRampToValueAtTime(hz(to),t+glide);else o.frequency.setValueAtTime(hz(to),t);}
   kept.push(v);used.add(v);usedNotes.push(to);receipts.push({kind:'ensemble.voice_moved',at,voiceId:v.id,oscillatorIds:v.oscillatorIds,fromMidi:from,toMidi:to,fromHz:hz(from),toHz:hz(to),glide,end:at+glide,scoreRevision:id,assignmentCost:assignment.cost,gate:'unchanged'});
  }
  for(const v of unmatched)if(!used.has(v))releasePadVoice(v,at);
  for(const n of remaining){const i=usedNotes.indexOf(n);if(i>=0)usedNotes.splice(i,1);else kept.push(startPadVoice(n,at,score,id,detune));}
  for(const v of kept)v.level.gain.setTargetAtTime(.3*score.padLevel,origin+at,.05);
  padVoices=kept;receipts.push({kind:'ensemble.transition',at,scoreRevision:id,targets,voiceIds:kept.map(v=>v.id),glide,detune,key});
 }
 function schedulePad(a,b,g,id,score){
  const cps=score.tempo/240,settings=padSettings(),groups=new Map();
  for(const h of g.pad.queryArc(a*cps,b*cps)){const start=+h.whole.begin;if(!groups.has(start))groups.set(start,[]);groups.get(start).push(h);}
  for(const [begin,hs]of [...groups].sort((x,y)=>x[0]-y[0])){const key=JSON.stringify(score)+':'+begin+(settings.voicing?':'+JSON.stringify(settings.voicing):''),mode=eventMode==='legacy_pad'&&settings.mode==='ensemble'?'block':settings.mode;if(key===padKey&&mode===padMode)continue;if(mode==='block'&&padMode==='block'&&!hs.some(h=>h.hasOnset()))continue;transitionPad(hs,Math.max(a,begin/cps),score,id,settings,key);}
 }
 function padState(){const now=elapsed(),current=padModes.filter(m=>m.at<=now).at(-1);return {authored:copy(padSettings()),effectiveMode:current?.effective??null,currentAudioClockMode:current?.effective??'not_started',currentModeProvenance:current?copy(current):null,submittedMode:padMode,submittedApplyAt:padModes.at(-1)?.at??null,modeBasis:'Current mode follows submitted commands at/before the AudioContext clock. Submitted mode may be up to80ms ahead; neither field measures heard output.',targetBasis:'targetMidi is a submitted destination, not a new attack. Curves and currentNominalMidi describe nominal pitch; detune is separate.',voices:padVoices.map(v=>({id:v.id,oscillatorIds:v.oscillatorIds,start:v.start,targetMidi:v.targetMidi,currentNominalMidi:v.start<=now?padPitchAt(v,now):null,curves:copy(v.curves),gate:v.start<=now?'open':'scheduled_open'})),retiring:padRetiring.map(v=>({id:v.id,releaseAt:v.releaseAt,stopRequestedAt:v.stopAt,observedEnded:v.ended})),blockEpochs:padEpochs.map(e=>({id:e.id,retiredAt:e.retiredAt,disconnected:!!e.disconnected,naturalSourceStopDeadline:e.sourceEnd,controllerReferenceRetained:!e.cleaned}))};}
 function closePad(){for(const v of padVoices)releasePadVoice(v,Math.max(0,elapsed()),0,'capture_closed');padVoices=[];retireBlockEpoch(Math.max(0,elapsed()),'capture_closed');}
 function assemble(score,speed=1,degree=0,verify=true){
  if(verify)for(const symbol of new Set(score.chords)){
   if(!S.chord(symbol).voicing().queryArc(0,1).some(h=>h.hasOnset()))throw Error('silent_chord:'+symbol);
  }
  const c=chordPattern(score),out={};
  out.pad=c.anchor(69).voicing().s('sawtooth').partials([1,.4,.18,.07,.03]).gain(score.padLevel)
   .attack(.22).decay(.6).sustain(.7).release(.75).lpf(4200).orbit(laneOrbits.pad??1);
  let keys=S.n(notation(score.motif)).slow(2).fast(score.keysRate??1).add(S.n(degree)).set(c);
  if(score.variation==='reverse')keys=keys.lastOf(4,p=>p.rev());
  if(score.variation==='rotate')keys=keys.lastOf(4,p=>p.early(.25));
  if(score.variation==='answer')keys=keys.lastOf(4,p=>p.rev().late(.125));
  out.keys=keys.fmap(v=>foregroundValue(v,'keys',score.motif,degree,score.keysCenter)).s('sine').fm(.7).fmh(2).gain(score.keysLevel).attack(.009).decay(.55).sustain(.17).release(.48).orbit(laneOrbits.keys??2);
  // Root-containing dictionary plus explicit register avoids the published
  // package's old root-mode behavior without changing degree semantics.
  out.bass=S.n(notation(score.bass)).set(c).dict('bodycanvas-bass').anchor(55).voicing().fmap(v=>inRegister(v,36,55)).s('triangle').gain(score.bassLevel)
   .attack(.025).decay(.35).sustain(.65).release(.2).orbit(laneOrbits.bass??3);
  out.arp=S.n(notation(score.arp)).fast(speed).set(c).fmap(v=>foregroundValue(v,'arp',score.arp)).s('triangle')
   .gain(score.arpLevel).attack(.005).decay(.16).sustain(.05).release(.22).orbit(laneOrbits.arp??4);
  if(verify)for(const [lane,p]of Object.entries(out)){
   const h=p.queryArc(0,16).filter(x=>x.hasOnset());
   if(h.length>1024)throw Error('pattern_expansion_limit:'+lane);
   for(const x of h){const v=x.value.note,n=Number.isFinite(Number(v))?Number(v):S.noteToMidi(v);if(!Number.isFinite(n)||n<24||n>89)throw Error('pitch_domain:'+lane+':'+n);}
  }
  return out;
 }
 function wire(){
  const controller=S.getSuperdoughAudioController();
  const master=own(new GainNode(ac,{gain:.8}));output=own(new GainNode(ac,{gain:1}));
  master.connect(output);
  // A fixed, seeded impulse: no changing sample libraries or remote assets.
  const ir=ac.createBuffer(2,Math.round(ac.sampleRate*1.7),ac.sampleRate);let seed=204;
  for(let c=0;c<2;c++){let a=ir.getChannelData(c);for(let i=0;i<a.length;i++){seed=(1664525*seed+1013904223)>>>0;a[i]=((seed/4294967296)*2-1)*Math.exp(-6*i/a.length)*.22;}}
  const room=own(new ConvolverNode(ac,{buffer:ir})),wet=own(new GainNode(ac,{gain:.24}));room.connect(wet).connect(master);
  const delay=own(new DelayNode(ac,{maxDelayTime:2,delayTime:.375})),feedback=own(new GainNode(ac,{gain:.27})),echoLP=own(new BiquadFilterNode(ac,{frequency:2600}));
  fx={feedback,echoLP};delay.connect(echoLP).connect(feedback).connect(delay);delay.connect(own(new GainNode(ac,{gain:.14}))).connect(master);
  for(let i=0;i<lanes.length;i++){
   const {id,orbit}=allocateOrbit();laneOrbits[lanes[i]]=id;
   const filter=new BiquadFilterNode(ac,{type:'lowpass',frequency:normal.cutoff,Q:.6});
   const pan=new StereoPannerNode(ac,{pan:0}),ripple=new GainNode(ac,{gain:1}),level=new GainNode(ac,{gain:1});
   const lfo=new OscillatorNode(ac,{type:'sine',frequency:2}),depth=new GainNode(ac,{gain:0});
   orbit.output.connect(filter).connect(pan).connect(ripple).connect(level).connect(master);
   const echoSend=new GainNode(ac,{gain:i===1||i===3?1:0});level.connect(room);level.connect(echoSend).connect(delay);
   lfo.connect(depth).connect(ripple.gain);lfo.start();bus[lanes[i]]={filter,pan,ripple,level,lfo,depth,echoSend};ownedNodes.push(filter,pan,ripple,level,lfo,depth,echoSend);
  }
  return output;
 }
 function configureTrajectory(options){
  const registry={targetBounds:options.targetBounds,trajectoryTargets:options.trajectoryTargets},key=JSON.stringify([Object.entries(registry.targetBounds||{}).sort(),registry.trajectoryTargets]);if(trajectoryRegistry){if(key!==trajectoryRegistry.key)throw Error('trajectory_registry_immutable');return {configured:true};}
  if(!window.BodyCanvasTrajectory)throw Error('trajectory_module_unavailable');trajectories=window.BodyCanvasTrajectory.create({targetBounds:registry.targetBounds,allowedTargets:registry.trajectoryTargets,receipt:r=>receipts.push(r)});trajectoryRegistry={...registry,key};return {configured:true};
 }
 async function initialize(options={}){
  if(initialized||closed)throw Error('performer_already_initialized_or_closed');
  if(options.audioContext&&(!options.outputNode||options.outputNode.context!==options.audioContext))throw Error('explicit_same_context_music_output_required');
  live=options.live===true;archiveMode=options.archiveSink?'stream':options.archiveMode??'disabled';if(!['stream','disabled'].includes(archiveMode)||archiveMode==='stream'&&typeof options.archiveSink!=='function'||options.archiveSink&&options.archiveMode==='disabled')throw Error('invalid_archive_selection');
  historyLimit=options.historyLimit??512;if(!Number.isSafeInteger(historyLimit)||historyLimit<32||historyLimit>4096)throw Error('invalid_history_limit');
  contextId=options.contextId??null;if(contextId!==null&&(typeof contextId!=='string'||!contextId))throw Error('invalid_audio_context_identity');
  if(options.record===true&&!options.recorderUrl)throw Error('recorder_url_required');
  recording=!options.offline&&options.record!==false&&!!options.recorderUrl;
  if((!live||recording)&&(!Number.isSafeInteger(options.frames)||options.frames<=0))throw Error('finite_recording_frames_required');
  if(options.targetBounds&&options.trajectoryTargets)configureTrajectory(options);
  S.miniAllStrings();S.registerSynthSounds();ownsContext=!options.audioContext;
  ac=options.audioContext||(options.offline?new OfflineAudioContext(2,options.frames,48000):new AudioContext({sampleRate:48000,latencyHint:'interactive'}));
  try{
  S.setAudioContext(ac);const controller=S.getSuperdoughAudioController();if(controller.audioContext!==ac){const rejected=ac;S.setAudioContext(controller.audioContext);if(ownsContext&&!(rejected instanceof OfflineAudioContext))await rejected.close();throw Error('strudel_context_mismatch');}
  if(ownsContext)await S.initAudio({maxPolyphony:96}); // The host owns resume, sink and global polyphony in borrowed mode.
  total=live?Infinity:options.frames;eventMode=options.intervention||'none';trajectories?.setBypassed(eventMode==='trajectories_disabled');
  origin=options.origin??(ac instanceof OfflineAudioContext?0:Math.ceil((ac.currentTime+.3)*ac.sampleRate)/ac.sampleRate);
  if(!Number.isFinite(origin)||origin<ac.currentTime)throw Error('invalid_audio_origin');wire();
  archiveSink=options.archiveSink??null;if(archiveSink)try{for(const row of history()){const accepted=archiveSink(copy(row));if(accepted===false||accepted?.then)throw Error('archive_sink_must_accept_synchronously');acceptedArchiveSequence=row.sequence;}}catch(e){archiveError=String(e);throw e;}
  if(options.outputNode)output.connect(options.outputNode);
  else if(ac instanceof OfflineAudioContext)output.connect(ac.destination);
  if(recording){
   await ac.audioWorklet.addModule(options.recorderUrl);
   recorder=own(new AudioWorkletNode(ac,'bodycanvas-private-recorder',{numberOfInputs:1,numberOfOutputs:1,outputChannelCount:[2],processorOptions:{start:Math.round(origin*ac.sampleRate),total:options.frames}}));
   recorder.port.onmessage=({data})=>{chunks.push(data.channels);if(data.done)recordDone=true;};
   const silent=own(new GainNode(ac,{gain:0}));output.connect(recorder).connect(silent).connect(ac.destination);
  }
  if(window.BodyCanvasInstrument){instrument=window.BodyCanvasInstrument.create({ac,origin:()=>origin,elapsed,controller:()=>S.getSuperdoughAudioController(),allocateOrbit,retainHistory:!live,output:lane=>bus[lane].filter,legacyTrigger:(value,onset,duration)=>S.superdough(value,origin+onset,duration,scoreAt(onset).tempo/240,onset*scoreAt(onset).tempo/240),receipt:r=>receipts.push(r)});instrument.setDiagnostic(eventMode);instrument.admit(program?.instruments,0,revision);}
  else if(Object.values(program?.instruments||{}).some(s=>s.voice==='reed'))throw Error('instrument_module_unavailable');
  program??={score:null,bindings:[],events:[]};graphs=program?.score?assemble(program.score,arpSpeed,keysDegree):null;initialized=true;
  receipts.push({kind:'transport.initialized',at:0,origin,sampleRate:ac.sampleRate,ownsContext,live,recording});
  return {sampleRate:ac.sampleRate,origin,secure:isSecureContext,offline:ac instanceof OfflineAudioContext,ownsContext,live,recording};
  }catch(e){initializationError=String(e);stopOwned();if(ac&&ownsContext&&typeof ac.close==='function'&&ac.state!=='closed')await ac.close();throw e;}
 }
 function prepare(next,id,initial=false,expiresAt=Infinity){
  if(initial&&started)throw Error('initial_prepare_after_start');
  if(closed||archiveError)throw Error(archiveError||'performer_closed');
  validateCoupling(next);
  const g=next.score?assemble(next.score,arpSpeed,keysDegree):null;
  if(next.pad?.voicing&&next.score)for(const chord of new Set(next.score.chords))voicingGrid(S.chord(chord).anchor(69).voicing().queryArc(0,1).map(h=>midi(h.value.note)).sort((a,b)=>a-b),next.pad.voicing.register);
  // Precompile each commissioned event as well: admission is atomic.
  for(const b of next.events){const hs=notation(b.pattern).queryArc(0,1).filter(h=>h.hasOnset());if(hs.length>48)throw Error('event_expansion');
   if(b.placement){const p=b.placement;if(!['keys','arp'].includes(b.lane)||!Number.isFinite(p.low)||!Number.isFinite(p.high)||!Number.isFinite(p.center)||p.low<48||p.low>84||p.high<60||p.high>89||p.center<48||p.center>84||!(p.low<p.high&&p.low<=p.center&&p.center<=p.high)||!/^[a-zA-Z][a-zA-Z0-9_-]{0,47}$/.test(p.stream))throw Error('event_placement');
    for(const score of [next.score,program?.score,queued?.program.score].filter(Boolean))for(const chord of new Set(score.chords))pitchPlacement({lane:b.lane,chord,effectiveDegree:0,extent:degreeExtent(b.pattern),eventPlacement:p});
   }
  }
  if(!initial&&program?.score&&next.score?.tempo!==program.score.tempo)throw Error('tempo_change');
  if(next.trajectoryBatch&&!trajectories)throw Error('trajectory_not_configured');const trajectoryPlan=trajectories?.preflight(next.trajectoryBatch);
  validQueue();
  const sameActive=JSON.stringify(program?.score)===JSON.stringify(next.score);
  const sameQueued=queued&&JSON.stringify(queued.program.score)===JSON.stringify(next.score);
  // Notes already handed to WebAudio cannot be withdrawn through this API.
  // Preserve the published boundary, or reject a replacement of its score.
  if(!initial&&queued&&!sameQueued&&scheduled>queued.at/(queued.program.score.tempo/240))throw Error('queued_score_already_submitted');
  if(ac&&!instrument&&Object.values(next.instruments||{}).some(s=>s.voice==='reed'))throw Error('instrument_module_unavailable');
  instrument?.admit(next.instruments,initial?0:Math.max(scheduled,Math.max(0,elapsed())+.012),id);
  admitCoupling(next,id,initial);
  reconcilePhrases(next.events,id);
  if(initial){commit({program:copy(next),graphs:g,id});}
  else {
   for(const key of ['bindings','events','pad','instruments','coupling'])if(JSON.stringify(program[key])!==JSON.stringify(next[key]))components[key]={requestId:id,admittedAt:elapsed(),stage:'admitted'};
   program.bindings=copy(next.bindings);program.events=copy(next.events);if(next.pad)program.pad=copy(next.pad);else delete program.pad;if(next.coupling)program.coupling=copy(next.coupling);if(next.instruments)program.instruments=copy(next.instruments);if(next.trajectoryBatch)program.trajectoryBatch=copy(next.trajectoryBatch);revision=id;
   receipts.push({kind:'bindings.applied',at:elapsed(),requestId:id,bindings:copy(next.bindings),events:copy(next.events)});
   if(sameQueued){queued.program.bindings=copy(next.bindings);queued.program.events=copy(next.events);if(next.pad)queued.program.pad=copy(next.pad);else delete queued.program.pad;if(next.coupling)queued.program.coupling=copy(next.coupling);if(next.instruments)queued.program.instruments=copy(next.instruments);if(next.trajectoryBatch)queued.program.trajectoryBatch=copy(next.trajectoryBatch);}
   else if(sameActive){if(queued)receipts.push({kind:'score.cancelled',reason:'selected_current_score',requestId:queued.id,at:elapsed(),replacingRequestId:id});queued=null;}
   else queued={program:copy(next),graphs:g,id,at:Math.ceil((Math.max(scheduled+.02,Math.max(0,elapsed())+.1))*next.score.tempo/240),expiresAt};
  }
  pendingEvents=pendingEvents.filter(e=>next.events.some(b=>bindingIdentity(b)===bindingIdentity(e.bindingSpec)));
  trajectories?.commit(trajectoryPlan,initial?0:Math.max(0,elapsed()),expiresAt);
  return {status:'compiled',requestId:id,applyCycle:queued?.at??null};
 }
 function commit(q){program=q.program;graphs=q.graphs;revision=q.id;scoreIdentity=program.score?{requestId:q.id,stage:started&&ac.currentTime>origin?'clock_effective':'prepared',effectiveObservedAt:started&&ac.currentTime>origin?elapsed():null,effectiveObservedAudioTime:started&&ac.currentTime>origin?ac.currentTime:null}:null;if(!components.bindings)for(const key of ['bindings','events','pad','instruments','coupling'])components[key]={requestId:q.id,admittedAt:elapsed(),stage:'admitted'};receipts.push({kind:'program.applied',requestId:q.id,at:elapsed(),program:copy(program),stage:scoreIdentity?.stage??'empty'});}
 function validQueue(){
  if(queued&&queued.at/(queued.program.score.tempo/240)>=queued.expiresAt){receipts.push({kind:'score.cancelled',reason:'scene_deadline',requestId:queued.id,at:elapsed()});queued=null;}
  return queued;
 }
 function scoreAt(t){const q=validQueue();return q&&t*(q.program.score.tempo/240)>=q.at?q.program.score:program.score;}
 function control(at){
  const now=ac.currentTime, age=Math.max(0,elapsed())-body.lastObservationTime;
  const fresh=body.fresh&&Number.isFinite(body.lastObservationTime)&&age>=0&&age<=.22,values=fresh&&eventMode!=='held_expression'?body.values:{};
  const targets={};for(const lane of lanes)for(const[k,v]of Object.entries(normal))targets[lane+'.'+k]=v;
  for(const lane of lanes)targets[lane+'.echo_send']=lane==='keys'||lane==='arp'?1:0;targets['fx.echo_feedback']=.27;targets['fx.echo_tone']=2600;
  targets['arp.speed']=1;targets['keys.degree']=0;
  targets['pad.glide']=padSettings().glide;targets['pad.detune']=padSettings().detune;
  targets['pad.center']=padSettings().voicing?.center??60;targets['pad.spread']=padSettings().voicing?.spread??18;
  targets['coupling.depth']=couplingPhase(elapsed())?.epoch.settings.depth??program?.coupling?.depth??0;
  Object.assign(targets,instrument?.authoredTargets(elapsed())||{});
  let couplingDepthSource='authored';for(const b of(program?.bindings||[])){
   const x=values[b.source];if(x===undefined)continue;
   const domain=routes[b.source]||[0,1];let u=clamp((x-domain[0])/(domain[1]-domain[0]),0,1);
   if(b.curve==='square')u*=u;else if(b.curve==='sqrt')u=Math.sqrt(u);
   targets[b.target]=b.low+(b.high-b.low)*u;
   if(b.target==='coupling.depth')couplingDepthSource='body';
  }
  const baseTargets={...targets};if(trajectoryRegistry)for(const target of trajectoryRegistry.trajectoryTargets)if(targets[target]===undefined)targets[target]=trajectoryRegistry.targetBounds[target][2];const path=trajectories?.compose(targets,Math.max(0,elapsed()));if(path)Object.assign(targets,path.targets);
  const tc=target=>(program?.bindings||[]).find(b=>b.target===target)?.slew||.03;
  for(const lane of lanes){const b=bus[lane],v=k=>targets[lane+'.'+k];
   b.filter.frequency.setTargetAtTime(v('cutoff'),now,tc(lane+'.cutoff'));
   b.filter.Q.setTargetAtTime(v('resonance'),now,tc(lane+'.resonance'));
   b.echoSend.gain.setTargetAtTime(v('echo_send'),now,tc(lane+'.echo_send'));
   b.pan.pan.setTargetAtTime(v('pan'),now,tc(lane+'.pan'));
   b.lfo.frequency.setTargetAtTime(v('ripple_rate'),now,tc(lane+'.ripple_rate'));
   b.depth.gain.setTargetAtTime(v('ripple_depth')*.5,now,tc(lane+'.ripple_depth'));
   b.ripple.gain.setTargetAtTime(1-v('ripple_depth')*.5,now,tc(lane+'.ripple_depth'));
   b.level.gain.setTargetAtTime(v('gain'),now,tc(lane+'.gain'));
  }
  fx.feedback.gain.setTargetAtTime(targets['fx.echo_feedback'],now,tc('fx.echo_feedback'));fx.echoLP.frequency.setTargetAtTime(targets['fx.echo_tone'],now,tc('fx.echo_tone'));
  keysDegree=Math.round(targets['keys.degree']);
  instrument?.control(targets,elapsed(),tc);
  if(padDetune!==targets['pad.detune']){for(const v of padVoices)for(let i=0;i<2;i++)v.osc[i].detune.setTargetAtTime((i===0?-1:1)*targets['pad.detune'],now,tc('pad.detune'));receipts.push({kind:'ensemble.detune',at:elapsed(),cents:targets['pad.detune'],voiceIds:padVoices.map(v=>v.id),slew:tc('pad.detune')});padDetune=targets['pad.detune'];}
  cleanPadEpochs();pruneLive();
  lastTargets=targets;
  controls.push({at:elapsed(),targets,fresh,revision,frame:body.lastFrame,observationTime:body.lastObservationTime,couplingDepthSource,couplingBindingIdentity:cvBindingIdentity((program?.bindings||[]).find(b=>b.target==='coupling.depth')),baseTargets,trajectory:path?.sample??null});
 }
 async function playHap(h,lane,onset,duration,provenance){
  const value={...h.value};const current=elapsed(),identity=provenance.scoreRevision||revision;
  if(onset<current){diagnostics.push({kind:'late_note',requestedOnset:onset,observedAt:current,lateSeconds:current-onset,lane,revision:identity,provenance:copy(provenance)});onset=current+.008;}
  if(value._bodycanvasPitch){
   const meta={...value._bodycanvasPitch,onset},sample=meta.voice.startsWith('pattern:')?couplingSample(onset):null;
   if(sample&&sample.lane===lane){meta.extent=[meta.extent[0],meta.extent[1]+sample.reservedExtra];meta.effectiveDegree+=sample.degreeOffset;meta.couplingDegree=sample.degreeOffset;provenance={...provenance,coupling:copy(sample)};receipts.push(copy(sample));}
   const history=pitchVoices.get(meta.voice)||[];
   const previous=history.filter(p=>p.onset<=onset).at(-1)||null;
   // Submitted future notes cannot be repitched. Preserve their same-phrase
   // octave without misreporting them as a chronologically previous note.
   const committedAnchor=previous?.chord===meta.chord&&previous?.signature===meta.signature?previous:history.find(p=>p.onset>onset&&p.chord===meta.chord&&p.signature===meta.signature)||null;
   const pitch=pitchPlacement(meta,previous,eventMode==='legacy_pitch',committedAnchor);
   history.push(pitch);history.sort((a,b)=>a.onset-b.onset);pitchVoices.set(meta.voice,history);value.note=pitch.placedPitch;delete value._bodycanvasPitch;
   provenance={...provenance,pitch:copy(pitch)};
   receipts.push({kind:'pitch.placed',at:onset,lane,voice:meta.voice,revision:identity,eventId:provenance.event?.id??null,pitch:copy(pitch)});
  }
  if(instrument&&(lane==='keys'||lane==='arp')){const rendered=await instrument.play(value,lane,onset,duration,{stream:provenance.pitch?.voice||(provenance.kind==='gesture'?'event:'+provenance.binding:'pattern:'+lane)});Object.assign(value,rendered.value);provenance={...provenance,instrument:rendered.instrument};}
  else await S.superdough(value,origin+onset,duration,scoreAt(onset).tempo/240,onset*scoreAt(onset).tempo/240);
  notes.push({lane,at:onset,duration,value,revision:identity,provenance,schedulingRequestedAt:current,schedulingAcceptedAt:elapsed(),onsetEvidence:'Engine scheduling request accepted; isolated actual audio onset is not measured.'});
 }
 function flushEvents(horizon){
  const waiting=[];
  pendingEvents.sort((a,b)=>a.onset-b.onset);
  for(const e of pendingEvents){
   if(e.onset>horizon){waiting.push(e);continue;}
   const score=scoreAt(e.onset),cps=score.tempo/240;
   const chord=chordPattern(score).queryArc(e.onset*cps,e.onset*cps+.00001)[0]?.value?.chord;if(!chord)continue;
   const meta=foregroundRegisters[e.lane]?{lane:e.lane,chord,requestedDegree:e.degree,bodyDegree:0,effectiveDegree:e.degree,extent:degreeExtent(e.bindingSpec.pattern),signature:e.bindingSpec.placement?JSON.stringify([e.bindingSpec.pattern,placementIdentity(e.bindingSpec.placement)]):bindingIdentity(e.bindingSpec),voice:eventVoice(e.bindingSpec),...(e.bindingSpec.placement?{eventPlacement:copy(e.bindingSpec.placement)}:{}),legacyAnchor:74,legacyRegister:[60,84]}:null;
   const pitched=meta?{note:pitchPlacement(meta).placedPitch,_bodycanvasPitch:meta}:S.n(e.degree).chord(chord).anchor(74).voicing().queryArc(0,1)[0]?.value;if(!pitched)continue;
   const v={...(meta?pitched:inRegister(pitched,e.lane==='bass'?36:60,e.lane==='bass'?55:84)),orbit:laneOrbits[e.lane],
    gain:score[e.lane==='pad'?'padLevel':e.lane==='keys'?'keysLevel':e.lane==='bass'?'bassLevel':'arpLevel']*e.strength*1.7,
    s:e.lane==='pad'?'triangle':'sine',fm:e.lane==='pad'?.2:.65,fmh:2,attack:.006,decay:.24,sustain:.05,release:.32};
   const q=validQueue(),scoreRevision=q&&e.onset*cps>=q.at?q.id:revision;
   playHap({value:v},e.lane,e.onset,e.duration,{kind:'gesture',binding:e.binding,event:e.event,chord,scoreRevision,commissionRevision:e.revision,phrase:copy(e.phrase)}).catch(err=>errors.push({kind:'event_synth',message:String(err)}));
  }
  pendingEvents=waiting;
 }
 function schedule(){
  try{
   if(!started||closed||archiveError)return;observeClock();
   const referenceScore=program?.score||validQueue()?.program.score;if(!referenceScore)return;
   const now=Math.max(0,elapsed()),cps=referenceScore.tempo/240,cycle=Math.floor(now*cps);
   validQueue();if(queued&&now*cps>=queued.at){commit(queued);queued=null;}
   flushEvents(Math.min(total/ac.sampleRate,now+.08));
   if(program.score&&cycle!==lastCycle){
    lastCycle=cycle;const u=lastTargets['arp.speed'];
    const speed=[.5,1,2,4].reduce((a,b)=>Math.abs(b-u)<Math.abs(a-u)?b:a);
    graphs=assemble(program.score,speed,keysDegree,false);arpSpeed=speed;lastDegree=keysDegree;
    receipts.push({kind:'cycle',at:now,cycle,arpSpeed,keysDegree,revision});
   }
   if(program.score&&lastDegree!==keysDegree){graphs.keys=assemble(program.score,arpSpeed,keysDegree,false).keys;lastDegree=keysDegree;}
   const end=Math.min(total/ac.sampleRate,now+.08),begin=Math.max(scheduled,now);
   if(end<=begin)return;
   const boundary=queued?queued.at/cps:Infinity;
   const spans=boundary>begin&&boundary<end?[[begin,boundary,graphs,revision],[boundary,end,assemble(queued.program.score,arpSpeed,keysDegree,false),queued.id]]:
    [[begin,end,boundary<=begin?assemble(queued.program.score,arpSpeed,keysDegree,false):graphs,boundary<=begin?queued.id:revision]];
   for(const[a,b,g,id]of spans){if(!g)continue;schedulePad(a,b,g,id,scoreAt(a));for(const lane of lanes.filter(x=>x!=='pad')){const haps=g[lane].queryArc(a*cps,b*cps).filter(h=>h.hasOnset()).sort((x,y)=>(+x.whole.begin)-(+y.whole.begin));
    for(const h of haps)playHap(h,lane,+h.whole.begin/cps,(+h.whole.end-+h.whole.begin)/cps,{kind:'pattern',scoreRevision:id}).catch(e=>errors.push({kind:'synth',message:String(e)}));
   }const chord=chordPattern(scoreAt(a)).queryArc(a*cps,a*cps+.00001)[0]?.value?.chord;if(chord){const [pc,tones]=foregroundChords[chord];instrument?.retirePitches(tones.map(n=>(n+pc)%12),a);}}
   scheduled=end;
  }catch(e){errors.push({kind:'scheduler',message:String(e)});}
 }
 function start(domains){if(!initialized||closed||archiveError||started)throw Error('performer_not_available');routes=domains;started=true;timer=setInterval(schedule,20);controlTimer=setInterval(()=>control(elapsed()),10);receipts.push({kind:'transport.started',at:elapsed(),origin,audioTime:ac.currentTime,contextState:ac.state,evidence:'Scheduling started; not measured playback.'});schedule();return {origin};}
 function update(view,physical){
  if(closed||archiveError)throw Error(archiveError||'performer_closed');
  body=copy(view);latestBody=ac.currentTime;
  for(const e of physical){events.push({...e,receivedAt:elapsed(),revision});
   trajectories?.event(e,Math.max(0,elapsed()),eventMode==='events_disabled'||eventMode==='held_expression');
   if(e.phase==='lost')pendingEvents=pendingEvents.filter(p=>p.event.kind!==e.kind);
   const age=Math.max(0,elapsed())-e.time;
   if(!Number.isFinite(e.time)||age<0||age>.22){receipts.push({kind:'event.rejected',reason:'stale_or_future_qualification',eventId:e.id,at:elapsed(),sourceTime:e.time});continue;}
   if(e.phase==='lost')continue;
   if(eventMode==='events_disabled'||eventMode==='held_expression')continue;
   if(acceptedEvents.has(e.id)){receipts.push({kind:'event.rejected',reason:'duplicate_qualification',eventId:e.id,at:elapsed()});continue;}
   let accepted=false;
   for(const b of(program?.events||[])){
    if(b.condition!==e.kind||b.phase!==e.phase)continue;
    if(!program.score){receipts.push({kind:'event.rejected',reason:'no_score',binding:b.id,eventId:e.id,at:elapsed()});continue;}
    const p=eventPhrases.get(b.id),cursor=p.nextCycle;
    // The declared diagnostic replays the former restart behavior. Normal
    // performance advances one Strudel cycle per accepted matching occurrence.
    const cycle=eventMode==='phrase_restart'?0:cursor,t=Math.max(0,elapsed())+.012;
    const hs=notation(b.pattern).queryArc(cycle,cycle+1).filter(h=>h.hasOnset());
    const cell=hs.map(h=>({degree:Number(h.value),offset:(+h.whole.begin)-cycle,length:(+h.whole.end)-(+h.whole.begin)}));
    const phrase={cursor,cycle,nextCycle:cursor+1,pattern:b.pattern,commissionRevision:p.commissionRevision,intervention:eventMode==='phrase_restart'?'phrase_restart':null};
    p.nextCycle++;accepted=true;
    receipts.push({kind:'event.fired',binding:b.id,eventId:e.id,at:t,revision,condition:e.kind,phase:e.phase,phrase:copy(phrase),cell});
    for(const h of cell)pendingEvents.push({onset:t+h.offset*b.duration,duration:Math.max(.08,h.length*b.duration),degree:h.degree,lane:b.lane,strength:b.strength,binding:b.id,bindingSpec:copy(b),event:copy(e),revision,phrase:copy(phrase)});
   }
   if(accepted){acceptedEvents.add(e.id);if(live)acceptedEventTimes.set(e.id,e.time);}
  }
  flushEvents(Math.min(total/ac.sampleRate,Math.max(0,elapsed())+.08));
  return {at:elapsed(),events:events.length};
 }
 function state(){validQueue();observeClock();return {transport:{initialized,started,contextId,contextState:ac?.state??null,live,ownsContext,closed,recording,origin,sampleRate:ac?.sampleRate??null,archiveStatus:{mode:archiveMode,acceptedThroughSequence:acceptedArchiveSequence,durability:'Unknown; synchronous queue acceptance is not durable/drained storage.'},archiveError,initializationError,lastSequence:sequence,droppedThrough:copy(droppedThrough),subscriberFailures:copy(subscriberFailures),retainedHistory:live?'bounded; complete append archive is caller sink':'full'},componentProvenance:{score:copy(scoreIdentity),admitted:copy(components)},at:Math.max(0,elapsed()),currentAudioTime:ac?.currentTime??null,recordDone,revision,program:copy(program),editableProgram:{...copy(program),...(queued?{score:copy(queued.program.score)}:{})},pad:padState(),coupling:couplingState(),instruments:instrument?.state()??null,trajectories:trajectories?.state(Math.max(0,elapsed()))??null,pendingScore:queued?{requestId:queued.id,score:copy(queued.program.score),applyCycle:queued.at,expiresAt:Number.isFinite(queued.expiresAt)?queued.expiresAt:null}:null,eventPhrases:(program?.events||[]).map(b=>({binding:b.id,pattern:b.pattern,nextCycle:eventPhrases.get(b.id)?.nextCycle,commissionRevision:eventPhrases.get(b.id)?.commissionRevision})),effects:{ripple:Object.fromEntries(lanes.map(lane=>[lane,{requestedDepth:lastTargets[lane+'.ripple_depth']??0,requestedRate:lastTargets[lane+'.ripple_rate']??2,nativeDepth:(bus[lane]?.depth.gain.value??0)*2}])),dependencyMeaning:'A rate route changes no amplitude modulation at depth0; nonzero depth is necessary but not proof of heard output or a sounding lane.',requested:Object.fromEntries(Object.entries(lastTargets).filter(([k])=>k.endsWith('.resonance')||k.endsWith('.echo_send')||k.startsWith('fx.'))),currentParameters:{echoFeedback:fx.feedback?.gain.value,echoTone:fx.echoLP?.frequency.value,lanes:Object.fromEntries(lanes.map(lane=>[lane,{resonance:bus[lane]?.filter.Q.value,echoSend:bus[lane]?.echoSend.gain.value}]))},basis:'Requested continuous controls and native AudioParam values at snapshot clock; not isolated audibility.'},eventIntervention:eventMode,notes:notes.length,recentNotes:copy(notes.slice(-10)),scoreLifecycle:criticalScores.map(r=>({kind:r.kind,at:r.at,sequence:r.sequence,emittedAudioTime:r.emittedAudioTime,emittedAudioContextId:r.emittedAudioContextId,emittedAt:r.emittedAt,stage:r.stage??null,requestId:r.requestId,reason:r.reason??null,replacingRequestId:r.replacingRequestId??null,score:r.program?.score?copy(r.program.score):null})),execution:copy(receipts.slice(-10)),errors:copy(errors.slice(-8)),timingDiagnostics:diagnostics.length,arpSpeed,keysDegree};}
 function drain(){const data=chunks;chunks=[];return data.map(ch=>ch.map(a=>{let str='';for(let i=0;i<a.length;i++)str+=String.fromCharCode(...new Uint8Array(a.buffer,i*4,4));return btoa(str);}));}
 function stopOwned(){
  clearInterval(timer);clearInterval(controlTimer);if(closed)return;
  const reason=initializationError?'initialize_failed':archiveError?'archive_failed':'producer_closed';
  if(scoreIdentity)scoreIdentity={...scoreIdentity,priorStage:scoreIdentity.stage,stage:'retired',retiredAt:Math.max(0,elapsed()),reason};
  if(queued){receipts.push({kind:'score.cancelled',at:Math.max(0,elapsed()),requestId:queued.id,reason});queued=null;}
  closed=true;
  for(const retire of [()=>trajectories?.close(Math.max(0,elapsed())),()=>instrument?.close(),closePad])try{retire();}catch(e){errors.push({kind:'cleanup.error',at:Math.max(0,elapsed()),message:String(e)});}
  if(output){output.gain.cancelScheduledValues(ac.currentTime);output.gain.value=0;}
  for(const n of ownedNodes){if(n instanceof OscillatorNode)try{n.stop();}catch(e){}n.disconnect();}
  for(const {id,orbit}of ownedOrbits){orbit.output.disconnect();const c=S.getSuperdoughAudioController();if(c.nodes[id]===orbit){orbit.disconnect();delete c.nodes[id];}}
  receipts.push({kind:'transport.closed',at:Math.max(0,elapsed()),ownsContext});
 }
 async function finish(){stopOwned();if(ac&&ownsContext&&!(ac instanceof OfflineAudioContext)&&ac.state==='running')await ac.suspend();return {state:state(),notes,events,controls,receipts,errors,diagnostics};}
 async function close(){stopOwned();if(ac&&ownsContext&&typeof ac.close==='function'&&ac.state!=='closed')await ac.close();}
 async function renderOffline(){const b=await ac.startRendering();let peak=0,sum=0;for(let c=0;c<2;c++)for(const v of b.getChannelData(c)){peak=Math.max(peak,Math.abs(v));sum+=v*v;}return {frames:b.length,peak,rms:Math.sqrt(sum/(2*b.length))};}
 return {configureTrajectory,initialize,prepare,start,update,state,subscribe,drain,finish,close,renderOffline};
 }
 return {create,...create()};
})();
