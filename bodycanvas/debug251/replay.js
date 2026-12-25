/* Pure replay queries: every selection is recomputed from the requested clock. */
(function(root){
'use strict';
const time = r => Number(r.at);
function latest(rows,t,key=time){let result=null;for(const r of rows||[]){const at=key(r);if(Number.isFinite(at)&&at<=t&&(!result||at>=key(result)))result=r;}return result;}
function seen(rows,t,key=time){return(rows||[]).filter(r=>Number.isFinite(key(r))&&key(r)<=t);}
function requestAt(r,t){
 const start=r.initialization?0:r.dispatchedAt;
 if(start===null||start===undefined||start>t)return{status:'not dispatched',response:null,admission:null,execution:[],lifecycle:[]};
 const response=Number.isFinite(r.arrivalAt)&&r.arrivalAt<=t?r.response:null;
 const admission=r.admission&&Number.isFinite(r.admission.at)&&r.admission.at<=t?r.admission:null;
 const lifecycle=seen(r.lifecycle,t);
 const cancelled=lifecycle.some(x=>x.kind==='cancel_requested'||x.kind==='cancel_request');
 const settled=Number.isFinite(r.settledAt)&&r.settledAt<=t;
 const execution=seen(r.execution,t,r=>Math.max(r.at??Infinity,r.observedAt??-Infinity));
 let status=response?'response received':cancelled?'cancellation requested':settled?'settled without response':'in flight';
 if(admission)status=admission.status==='applied'?'admitted (compiler receipt)':`rejected: ${admission.reason||admission.status}`;
 if(cancelled&&settled&&!response)status='cancelled / settled without response';
 return{status,response,admission,execution,lifecycle};
}
function noteAt(note,browser){
 if(note.provenance?.kind!=='ensemble')return note;
 // Ensemble rows are finalized in place on later retirement. Their saved end
 // cannot establish what was known at the onset; only a release witness can.
 const output={...note,duration:null};delete output.gateEnd;delete output.stopRequestedAt;
 const release=latest(browser.filter(e=>e.kind==='ensemble.voice_released'&&e.voiceId===note.provenance.voiceId),Infinity);
 if(release){output.duration=Math.max(0,release.at-note.at);output.gateEnd=release.at;output.stopRequestedAt=release.stopRequestedAt;output.lifetimeBasis='Explicit ensemble.voice_released receipt at/before playhead.';}
 else output.lifetimeBasis='Open/unknown lifetime: finalized archive release fields withheld until explicit release receipt.';
 return output;
}
function viewAt(c,t){
 const browser=seen(c.browser,t,r=>Math.max(r.at??Infinity,r.observedAt??-Infinity));
 const feature=latest(c.features,t),tracking=latest(c.tracking,t),control=latest(c.controls,t),state=latest(c.states,t);
 const observation=feature?.view.lastObservationTime??feature?.sourceAt??feature?.at;
 const featureFresh=!!feature&&feature.view.fresh!==false&&t-observation<=.22&&t-observation>=0&&t-feature.at<=.22;
 const trackingFresh=!!tracking&&t-tracking.at<=.22&&t-tracking.sourceAt<=.22;
 return{t,feature,featureFresh,tracking,trackingFresh,control,state,story:latest(c.story,t,r=>r.atSeconds),
 notes:seen(c.notes,t,r=>Math.max(r.at,r.schedulingAcceptedAt??-Infinity)).map(n=>noteAt(n,browser)),gestures:seen(c.gestures,t,r=>r.receivedAt??r.time),
 browser,
 requests:c.requests.map(r=>({request:r,...requestAt(r,t)}))};
}
function patchAt(v){
 const snapshot=v.state?.state;let program=snapshot?.program,at=v.state?.at??-Infinity;
 for(const e of v.browser){if(e.at<at)continue;if(e.kind==='program.applied'&&e.program){program=e.program;at=e.at;}else if(e.kind==='bindings.applied'&&program){program={...program,bindings:e.bindings,events:e.events};at=e.at;}}
 const terminalIds=new Set(v.browser.filter(e=>e.kind==='program.applied'||e.kind==='score.cancelled').map(e=>e.requestId));
 const pending=v.requests.filter(q=>q.admission?.status==='applied'&&q.admission.compiled?.applyCycle!=null&&!terminalIds.has(q.request.id)&&(!v.state||v.state.at<q.admission.at||snapshot?.pendingScore?.requestId===q.request.id)).at(-1);
 const pendingScore=pending?(snapshot?.pendingScore?.requestId===pending.request.id?snapshot.pendingScore.score:pending.response?.edits?.find(e=>e.op==='score')?.score):null;
 const arms=new Map(),instances=new Map();for(const e of v.browser){if(e.kind==='arm.armed')arms.set(e.id,e);if(['arm.fired','arm.expired','arm.cancelled'].includes(e.kind))arms.delete(e.id);if(e.kind==='trajectory.applied')instances.set(e.instanceId,e);if(['trajectory.completed','trajectory.cancelled'].includes(e.kind))instances.delete(e.instanceId);}
 return{program,at,pending,pendingScore,arms:[...arms.values()],instances:[...instances.values()]};
}
const api={latest,seen,requestAt,viewAt,patchAt,noteAt};
root.DebugReplay=api;
if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(typeof globalThis!=='undefined'?globalThis:this);
