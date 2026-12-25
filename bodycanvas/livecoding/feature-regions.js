/* Live Tasks adapter for chamber.body-observations/1. Source clocks remain source
 * clocks. This module does not invent an AudioContext time or a capture/onset
 * mapping from the post-inference audioCorrelation. NG owns that explicit bridge.
 */
globalThis.BodyCanvasRegionalFeatures=(()=>{
 const finite=x=>typeof x==='number'&&Number.isFinite(x),clone=x=>JSON.parse(JSON.stringify(x)),F=BodyCanvasFeatures;
 const fine=['finger_spread','finger_pinch','finger_flicker'],facial=['mouth_open','left_eye_open','right_eye_open','brow_height'];
 const reference=s=>s?Object.fromEntries(['sequence','epoch','mode','sourceClock','sourceTime','frame','inferenceTimestampMs','startedAtMs','completedAtMs','dimensions','audioCorrelation'].map(k=>[k,s[k]??null])):null;
 const regionFresh=(s,now)=>!!(s&&finite(now)&&finite(s.startedAtMs)&&finite(s.completedAtMs)&&s.startedAtMs<=s.completedAtMs&&s.completedAtMs<=now&&now-s.startedAtMs<=220);
 class RegionalFeatures{
  constructor(){this.reset(null);}
  reset(sourceId){this.sourceId=sourceId;this.closed=false;this.regions={pose:null,hands:null,face:null};this.cache={pose:null,hands:null,face:null};this.poseHistory=[];this.poseEngine=null;this.handMotion=null;this.faceMotion=null;this.fingerGate=null;this.events=[];this.retirements=[];this.serial=0;this.supported={};this.problems=[];this.lastNow=null;}
  _resetRegion(name,s){
   const aspect=s.dimensions.width/s.dimensions.height;
   if(name==='pose'){this.poseEngine=new F.Features(aspect,{liveGeometry:true,retainHistory:false});this.poseHistory=[];}
   if(name==='hands'){this.handMotion=new F.Motion(aspect,{liveGeometry:true});this.fingerGate=new F.Features(aspect,{retainHistory:false});}
   if(name==='face')this.faceMotion=new F.Motion(aspect,{liveGeometry:true});this.cache[name]=null;
  }
  _event(region,e,s){this.events.push({id:`${this.sourceId}:${region}:${s.epoch}:${++this.serial}`,kind:e.kind,phase:e.phase,strength:e.strength,sourceTime:e.time,sourceClock:s.sourceClock,frame:e.frame??null,region,sourceReference:reference(s),basis:'Original-region geometric qualification; audio/capture onset is not established.'});if(this.events.length>256)this.events.shift();}
  _smooth(name,raw,s,previous){
   const dt=previous?s.sourceTime-previous.sourceTime:null,fresh=dt!==null&&dt>0&&dt<=.22,alpha=fresh?-Math.expm1(-dt/.02):1,old=this.cache[name]?.values||{},values={};
   for(const [k,v]of Object.entries(raw))if(finite(v))values[k]=Object.hasOwn(old,k)?old[k]+alpha*(v-old[k]):v;return values;
  }
  update(envelope,nowMs=performance.now()){
   if(envelope?.schema!=='chamber.body-observations/1'||typeof envelope.sourceId!=='string'||!envelope.sourceId||!finite(nowMs))throw Error('regional_observation_contract');
   if(this.sourceId!==envelope.sourceId)this.reset(envelope.sourceId);this.closed=!!envelope.closed;
   const pending=Object.entries(envelope.regions||{}).filter(([name,s])=>['pose','hands','face'].includes(name)&&s).sort((a,b)=>a[1].completedAtMs-b[1].completedAtMs||a[1].sourceTime-b[1].sourceTime);
   for(const [name,raw]of pending){
    const s=clone(raw),previous=this.regions[name];
    if(previous&&s.epoch===previous.epoch&&s.sequence<=previous.sequence)continue;
    if(!Number.isSafeInteger(s.sequence)||s.sequence<1||!Number.isSafeInteger(s.epoch)||s.epoch<0||!finite(s.sourceTime)||typeof s.sourceClock!=='string'||!s.sourceClock||!finite(s.startedAtMs)||!finite(s.completedAtMs)||s.startedAtMs>s.completedAtMs||s.completedAtMs>nowMs||!Number.isInteger(s.dimensions?.width)||!Number.isInteger(s.dimensions?.height)||Math.min(s.dimensions.width,s.dimensions.height)<=0){this.problems.push({region:name,reason:'invalid_original_observation',reference:reference(s)});if(this.problems.length>32)this.problems.shift();continue;}
    const boundary=!previous||s.epoch!==previous.epoch||s.sourceClock!==previous.sourceClock||s.mode!==previous.mode||s.sourceTime<=previous.sourceTime||s.dimensions.width!==previous.dimensions.width||s.dimensions.height!==previous.dimensions.height;
    if(boundary)this._resetRegion(name,s);
    const prior=boundary?null:previous,dt=prior?s.sourceTime-prior.sourceTime:null,fresh=dt!==null&&dt>0&&dt<=.22,data=s.data||{};
    if(name==='pose'){
     const row={frame:s.frame??null,pose:data.landmarks??[],pose_world:data.worldLandmarks??[],hands:[],face:[]},record=this.poseEngine.observe(row,s.sourceTime);
     this.cache.pose={values:record.values,gates:record.gates,metadata:record.motion,fieldReported:data.landmarks!==null&&data.landmarks!==undefined};
     for(const e of record.events)this._event(name,e,s);
     this.poseHistory.push({sample:s,row});if(this.poseHistory.length>8)this.poseHistory.shift();
    }else if(name==='hands'){
     const association=this.poseHistory.filter(p=>p.sample.sourceClock===s.sourceClock&&p.sample.mode===s.mode&&p.sample.sourceTime<=s.sourceTime&&s.sourceTime-p.sample.sourceTime<=.22&&p.sample.dimensions.width===s.dimensions.width&&p.sample.dimensions.height===s.dimensions.height&&regionFresh(p.sample,nowMs)).at(-1);
     const row={pose:association?.row.pose??[],hands:data.landmarks??[]},rawValues=this.handMotion._hands(row,fresh,dt),values=this._smooth(name,rawValues,s,prior),before=this.fingerGate.events.length;
     this.fingerGate._gate('finger_motion',rawValues.finger_flicker,s.sourceTime,s.frame??null,.22,.08,.055);
     for(const e of this.fingerGate.events.slice(before))this._event(name,e,s);
     this.fingerGate.events=this.fingerGate.events.slice(-32);
     this.cache.hands={values,gates:{...this.fingerGate.gates},metadata:clone(this.handMotion.metadata.hands),association:association?reference(association.sample):null,fieldReported:data.landmarks!==null&&data.landmarks!==undefined};
    }else{
     const values=this._smooth(name,this.faceMotion._face({face:data.landmarks??[]}),s,prior);this.cache.face={values,gates:{},metadata:clone(this.faceMotion.metadata.face),fieldReported:data.landmarks!==null&&data.landmarks!==undefined};
    }
    this.regions[name]=s;
   }
   const view=this.snapshot(nowMs);
   for(const [key,old]of Object.entries(this.supported))if(old&&!view.support[key]?.available){this.retirements.push({id:`support:${this.sourceId}:${++this.serial}`,source:key,observedAtMs:nowMs,previousReference:clone(old),reason:view.support[key]?.reason??'source_unavailable',basis:'Eligibility retirement, not a measured release or detector onset.'});if(this.retirements.length>256)this.retirements.shift();}
   this.supported=Object.fromEntries(Object.entries(view.support).filter(([,s])=>s.available).map(([k,s])=>[k,s.sourceReference]));this.lastNow=nowMs;return view;
  }
  snapshot(nowMs=performance.now()){
   if(!finite(nowMs))throw Error('regional_read_clock');const values={},support={},gates={},regions={};
   for(const name of ['pose','hands','face']){
    const s=this.regions[name],c=this.cache[name],fresh=!this.closed&&regionFresh(s,nowMs),keys=name==='hands'?fine:name==='face'?facial:Object.keys(c?.values||{}),ref=reference(s),reason=this.closed?'source_closed':!s?'unobserved':!fresh?'stale_or_incomparable_observation':!c?.fieldReported?'field_unreported':null;
    regions[name]={sourceReference:ref,inferenceAgeMs:s?nowMs-s.startedAtMs:null,eligible:fresh&&!!c?.fieldReported,reason,metadata:clone(c?.metadata??null),...(name==='hands'?{poseAssociation:clone(c?.association??null)}:{})};
    for(const key of keys){const available=fresh&&!!c?.fieldReported&&finite(c.values[key]);support[key]={available,reason:available?null:reason??'unsupported_geometry_or_derivative',region:name,sourceReference:ref,confidencePolicy:name==='pose'?'Actual pose/world visibility guards retained.':'Live adapter: unreported confidence permits valid geometry; supplied visibility/presence honored, no synthetic confidence.',audioClockMeaning:'Raw post-inference correlation is retained; root must qualify the original clock association.'};if(available)values[key]=c.values[key];}
    if(fresh&&c?.fieldReported)for(const [kind,value]of Object.entries(c.gates||{}))gates[kind]=value;
   }
   return {schema:'bodycanvas.regional-features/1',sourceId:this.sourceId,closed:this.closed,readPerformanceTimeMs:nowMs,values,support,regions,gates,problems:clone(this.problems),clockMeaning:'Values/derivatives use independent original region clocks. No performer elapsed/audio event time is supplied.'};
  }
  drain(){const events=this.events,retirements=this.retirements;this.events=[];this.retirements=[];return {events,retirements};}
 }
 // BodyCanvasLive.update(view,events) input. The caller owns the clock bridge:
 // toElapsed(sourceReference) returns performer elapsed seconds for that original
 // region observation, or null when no qualified mapping exists. Unmapped regions
 // and events are omitted (listed), never assigned a guessed time. View freshness is
 // bounded by its OLDEST contributing region.
 function performerInput(snapshot,drained,toElapsed){
  if(snapshot?.schema!=='bodycanvas.regional-features/1'||typeof toElapsed!=='function')throw Error('performer_input_contract');
  const at={},omitted=[],values={};
  for(const [name,r]of Object.entries(snapshot.regions)){if(!r.eligible)continue;const t=toElapsed(clone(r.sourceReference));if(finite(t))at[name]=t;else omitted.push({region:name,reason:'unmapped_source_clock'});}
  for(const [k,v]of Object.entries(snapshot.values)){const region=snapshot.support[k]?.region;if(Object.hasOwn(at,region))values[k]=v;}
  const used=[...new Set(Object.keys(values).map(k=>snapshot.support[k].region))],times=used.map(n=>at[n]),pose=snapshot.regions.pose;
  const gates=omitted.length?{}:clone(snapshot.gates),events=[]; // merged gates carry no region; withhold all if any eligible region is unmapped
  for(const e of drained?.events||[]){const t=toElapsed(clone(e.sourceReference));if(finite(t))events.push({id:e.id,kind:e.kind,phase:e.phase,time:t,strength:e.strength,frame:e.frame,region:e.region});else omitted.push({event:e.id,reason:'unmapped_source_clock'});}
  return {view:{fresh:!snapshot.closed&&times.length>0,lastObservationTime:times.length?Math.min(...times):null,lastFrame:pose?.sourceReference?.frame??null,values,gates,regions:used},events,omitted};
 }
 return {RegionalFeatures,performerInput};
})();
