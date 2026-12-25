/* Finite control-band paths and one-shot promises. No audio, score or body policy. */
window.BodyCanvasTrajectory = (() => {
 const copy=x=>JSON.parse(JSON.stringify(x));
 const canonical=x=>JSON.stringify(x,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)?Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
 const fields=(x,names)=>{if(!x||typeof x!=='object'||Array.isArray(x)||Object.keys(x).sort().join('|')!==names.slice().sort().join('|'))throw Error('trajectory_fields');};
 const finite=(x,lo,hi)=>typeof x==='number'&&Number.isFinite(x)&&x>=lo&&x<=hi;
 const validId=id=>typeof id==='string'&&/^[a-zA-Z][a-zA-Z0-9_-]{0,47}$/.test(id);
 function create({targetBounds,allowedTargets,receipt}){
  const allowed=new Set(allowedTargets),templates=new Map(),arms=new Map(),consumed=new Set(),seen=new Set(),instances=[];let active=null,pending=null,serial=0,lastBatch=null,instanceSerial=0,closed=false,bypassed=false;
  for(const target of allowed){const b=targetBounds[target];if(!Array.isArray(b)||!finite(b[0],-1e9,1e9)||!finite(b[1],-1e9,1e9)||b[0]>=b[1])throw Error('trajectory_registry:'+target);}
  function validatePath(s){
   fields(s,['id','durationSeconds','tracks']);if(!validId(s.id)||!finite(s.durationSeconds,2,20)||!Array.isArray(s.tracks)||s.tracks.length<1||s.tracks.length>4)throw Error('trajectory_settings');const used=new Set();
   for(const track of s.tracks){fields(track,['target','knots']);if(!allowed.has(track.target)||used.has(track.target))throw Error('trajectory_target:'+track.target);used.add(track.target);const ks=track.knots;if(!Array.isArray(ks)||ks.length<2||ks.length>5)throw Error('trajectory_knots');
    for(let i=0;i<ks.length;i++){const k=ks[i];fields(k,['atFraction','low','high']);if(!finite(k.atFraction,0,1)||!finite(k.low,0,1)||!finite(k.high,k.low,1)||(i&&ks[i-1].atFraction>=k.atFraction))throw Error('trajectory_band');}
    if(ks[0].atFraction!==0||ks.at(-1).atFraction!==1||ks[0].low!==0||ks[0].high!==1||ks.at(-1).low!==0||ks.at(-1).high!==1)throw Error('trajectory_identity_endpoints');
   }return canonical(s);
  }
  function validateArm(b){fields(b,['id','condition','phase','expiresAfterSeconds','trajectory']);if(!validId(b.id)||typeof b.condition!=='string'||!['onset','release'].includes(b.phase)||!finite(b.expiresAfterSeconds,2,20))throw Error('trajectory_arm');validatePath(b.trajectory);return canonical(b);}
  function preflight(batch){
   if(!batch)return null;fields(batch,['serial','commands']);if(!Number.isInteger(batch.serial)||batch.serial<1||!Array.isArray(batch.commands)||batch.commands.length>16)throw Error('trajectory_batch');const hash=canonical(batch);
   if(batch.serial<serial)throw Error('trajectory_stale_batch');if(batch.serial===serial){if(hash!==lastBatch)throw Error('trajectory_batch_changed');return null;}if(closed)throw Error('trajectory_closed');
   const plannedTemplates=new Map(),plannedArms=new Map();
   const path=s=>{const h=validatePath(s),old=plannedTemplates.get(s.id)||templates.get(s.id)?.hash;if(old&&old!==h)throw Error('trajectory_id_changed:'+s.id);plannedTemplates.set(s.id,h);};
   for(const cmd of batch.commands){if(cmd.op==='trajectory'){fields(cmd,['op','settings']);path(cmd.settings);}else if(cmd.op==='arm_trajectory'){fields(cmd,['op','binding']);const b=cmd.binding,h=validateArm(b),old=plannedArms.get(b.id)||arms.get(b.id)?.hash;if(old&&old!==h)throw Error('trajectory_arm_id_changed:'+b.id);plannedArms.set(b.id,h);path(b.trajectory);}else if(cmd.op==='cancel_trajectory'||cmd.op==='cancel_arm'){fields(cmd,['op','id']);if(!validId(cmd.id))throw Error('trajectory_cancel_id');}else throw Error('trajectory_command');}
   return {batch:copy(batch),hash,plannedTemplates};
  }
  function stopPath(now,reason){if(!active)return;active.status='cancelled';active.terminalAt=now;active.reason=reason;receipt({kind:'trajectory.cancelled',at:now,id:active.settings.id,instanceId:active.instanceId,origin:active.origin,armId:active.armId,reason});active=null;}
  function stopArm(now,reason){if(!pending)return;pending.status='cancelled';pending.terminalAt=now;pending.reason=reason;receipt({kind:'arm.cancelled',at:now,id:pending.binding.id,reason});pending=null;}
  function tick(now){
   if(pending&&now>=pending.deadline){pending.status='expired';pending.terminalAt=pending.deadline;receipt({kind:'arm.expired',at:pending.deadline,observedAt:now,id:pending.binding.id,reason:pending.expiryReason});pending=null;}
   if(active&&now>=active.start+active.settings.durationSeconds){const done=active;done.status='completed';done.terminalAt=done.start+done.settings.durationSeconds;receipt({kind:'trajectory.completed',at:done.terminalAt,observedAt:now,id:done.settings.id,instanceId:done.instanceId,origin:done.origin,armId:done.armId});active=null;}
  }
  function launch(settings,now,origin,armId=null){stopPath(now,'replaced');const v={instanceId:'trajectory-'+(++instanceSerial),settings:copy(settings),start:now,status:'applied',origin,armId};instances.push(v);active=v;consumed.add(settings.id);receipt({kind:'trajectory.applied',at:now,id:settings.id,instanceId:v.instanceId,origin,armId,settings:copy(settings)});return v;}
  function commit(plan,now,expiresAt=Infinity){
   if(!plan)return;const checked=preflight(plan.batch);if(!checked)return;tick(now);
   for(const [id,hash]of checked.plannedTemplates)if(!templates.has(id))templates.set(id,{hash});serial=checked.batch.serial;lastBatch=checked.hash;
   for(const cmd of checked.batch.commands){
    if(cmd.op==='trajectory'){if(consumed.has(cmd.settings.id))receipt({kind:'trajectory.preserved',at:now,id:cmd.settings.id,reason:'id_already_consumed'});else launch(cmd.settings,now,'direct');}
    else if(cmd.op==='cancel_trajectory'){if(active?.settings.id===cmd.id)stopPath(now,'explicit');}
    else if(cmd.op==='cancel_arm'){if(pending?.binding.id===cmd.id)stopArm(now,'explicit');}
    else {const b=cmd.binding,existing=arms.get(b.id);if(existing){receipt({kind:'arm.preserved',at:now,id:b.id,status:existing.status});continue;}stopArm(now,'replaced');const ttl=now+b.expiresAfterSeconds,r={hash:canonical(b),binding:copy(b),armedAt:now,deadline:Math.min(ttl,expiresAt),expiryReason:expiresAt<=ttl?'scene_deadline':'ttl',status:'armed'};arms.set(b.id,r);pending=r;receipt({kind:'arm.armed',at:now,id:b.id,deadline:r.deadline,expiryReason:r.expiryReason,binding:copy(b)});tick(now);}
   }
  }
  function event(e,now,suppressed=false){
   tick(now);if(typeof e.id!=='string'||seen.has(e.id))return;seen.add(e.id);if(!pending)return;const age=now-e.time;if(!Number.isFinite(e.time)||age<0||age>.22||e.time<=pending.armedAt)return;
   if(e.phase==='lost'){if(e.kind===pending.binding.condition)stopArm(now,'tracking_lost');return;}
   if(suppressed||e.kind!==pending.binding.condition||e.phase!==pending.binding.phase)return;
   const arm=pending;pending=null;arm.status='fired';arm.terminalAt=now;arm.eventId=e.id;receipt({kind:'arm.fired',at:now,id:arm.binding.id,eventId:e.id,sourceTime:e.time,armedAt:arm.armedAt,deadline:arm.deadline});const path=launch(arm.binding.trajectory,now,'arm',arm.binding.id);arm.instanceId=path.instanceId;
  }
  function compose(base,now){
   tick(now);const targets={...base};if(!active||now<active.start)return {targets,sample:null};const u=Math.min(1,(now-active.start)/active.settings.durationSeconds),tracks=[];
   for(const track of active.settings.tracks){let a=track.knots[0],b=track.knots.at(-1);for(let i=1;i<track.knots.length;i++)if(u<=track.knots[i].atFraction){a=track.knots[i-1];b=track.knots[i];break;}const p=(u-a.atFraction)/(b.atFraction-a.atFraction),low=a.low+(b.low-a.low)*p,high=a.high+(b.high-a.high)*p,[min,max]=targetBounds[track.target],before=base[track.target];if(!Number.isFinite(before)||before<min-1e-7||before>max+1e-7)throw Error('trajectory_base_domain:'+track.target);const normalized=(before-min)/(max-min),after=min+(low+normalized*(high-low))*(max-min);if(!bypassed)targets[track.target]=after;tracks.push({target:track.target,base:before,normalized,low,high,width:high-low,composed:after,applied:bypassed?before:after});}
   return {targets,sample:{id:active.settings.id,instanceId:active.instanceId,origin:active.origin,armId:active.armId,progress:u,bypassed,tracks}};
  }
  function state(now){tick(now);return {active:active?copy(active):null,pendingArm:pending?copy(pending):null,recentInstances:copy(instances.slice(-8)),recentArms:copy([...arms.values()].slice(-8)),batchSerial:serial,bypassed,closed,basis:'Control-clock lifecycle and normalized band composition, not measured audibility. Templates immutable; direct IDs consumed; fresh arm IDs create fresh instances.'};}
  function close(now){tick(now);stopArm(now,'source_end');stopPath(now,'source_end');closed=true;}
  return {preflight,commit,compose,event,state,close,setBypassed:value=>bypassed=!!value};
 }
 return {create};
})();
