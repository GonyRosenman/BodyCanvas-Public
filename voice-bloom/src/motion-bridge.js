import{Tone,Random}from'../vendor/chamber/dsp.js';
const distance=(a,b)=>Math.abs(((a-b+6)%12+12)%12-6);
/** Output-only uncertainty support. This never supplies a note or key to the composer. */
export class MotionBridge{
 constructor(rate,onEvent){this.rate=rate;this.onEvent=onEvent;this.voices=[];this.random=new Random(405);this.trusted=null;this.pending=null;this.lastRaw=-Infinity;this.lastAccepted=null;this.active=false;this.silenced=false;this.mix=0;this.scoreGain=1;this.level=0;this.rms=0;this.disagreement=0;this.agreement=0;this.entered=-Infinity;this.replied=false;this.motion=[];this.lastSafeHandoff=false;this.entryAccepted=null;this.outL=this.outR=0;this.controls={cutoff:2900,color:.06,detune:0,drive:0,chorus:0,upper:.06,modulation:0,glide:.002,resonance:0};}
 retire(time){for(const v of this.voices)if(!v.retired){const env=v.tone.envelope(time);v.tone.timbre={...v.tone.timbre,release:.04};v.tone.releasedAt=time;v.tone.releaseLevel=env;v.tone.gateEnd=Math.min(v.tone.gateEnd,time);v.retired=true;}}
 make(time,phase='motion'){
  this.retire(time);for(const ratio of[.5,.75]){const midi=this.trusted+12*Math.log2(ratio),tone=new Tone('bridge',0,midi,time,phase==='answer'?this.lastRaw+1.8:Infinity,{wave:'fm',attack:.025,decay:.6,sustain:.85,release:.8,level:.7,color:.04,glide:.006},.65,ratio===.5?-.15:.15,this.random);this.voices.push({tone,ratio,retired:false});this.onEvent({type:'bridge-note',lane:'bridge',time,phase,soundingMidi:midi,ratio,sourceCenter:this.trusted});}
 }
 observe({time,voiced,center,rawMidi,rms,accepted,scoreCenter,soundingPitches=[],rebase=false}){
  const previousRaw=this.lastRaw,valid=voiced&&Number.isFinite(center),dt=.02;
  if(!valid){
   if(this.active&&this.lastSafeHandoff&&!this.pending&&time-this.lastRaw<.08){this.active=false;this.retire(time);this.onEvent({type:'bridge-state',time,active:false,reason:'latest confirmed note released'});}
   return;
  }
  if(time-previousRaw>3){
   this.retire(time);if(this.active||this.silenced)this.onEvent({type:'bridge-state',time,active:false,reason:'new encounter clears old bridge'});
   this.trusted=center;this.pending=null;this.lastAccepted=null;this.active=false;this.silenced=false;this.disagreement=this.agreement=0;this.replied=false;
  }
  const reentry=time-previousRaw>.18;
  if(reentry){this.motion=[];this.trusted=center;this.pending=null;this.lastAccepted=null;this.lastSafeHandoff=false;}
  if(time-previousRaw>.06)this.motion=[];
  if(this.trusted===null)this.trusted=center;
  if(Math.abs(center-this.trusted)>9){if(!this.pending||Math.abs(center-this.pending.midi)>.65)this.pending={midi:center,since:time};if(time-this.pending.since>=.22){this.trusted=center;this.pending=null;}}
  else{this.trusted=center;this.pending=null;}
  this.lastRaw=time;this.rms=rms;
  this.motion.push({time,midi:this.trusted});while(this.motion.length&&time-this.motion[0].time>.18)this.motion.shift();
  let path=0;for(let i=1;i<this.motion.length;i++)path+=Math.abs(this.motion[i].midi-this.motion[i-1].midi);
  const span=time-this.motion[0].time,travel=this.trusted-this.motion[0].midi;
  const connected=span>=.12&&Math.abs(travel)>=.16&&Math.abs(travel)/Math.max(.001,path)>=.82;
  const audibleCenter=Number.isFinite(rawMidi)?rawMidi:this.trusted;
  const risky=soundingPitches.some(n=>{const d=distance(audibleCenter,n);return Math.abs(d-1)<.45||Math.abs(d-6)<.45;});
  if(reentry&&this.active){this.retire(time);this.onEvent({type:'bridge-state',time,active:false,reason:'fresh singing takes over'});this.active=false;this.silenced=false;this.disagreement=this.agreement=0;}
  if(this.silenced&&accepted!==null)this.silenced=false;
  const delta=Number.isFinite(scoreCenter)?distance(this.trusted,scoreCenter):0;
  this.disagreement=delta>.4&&connected&&risky?this.disagreement+dt:0;
  if(!this.active&&(this.disagreement>=.04||this.pending)){
   this.active=true;this.silenced=false;this.entered=time;this.replied=false;this.agreement=0;this.entryAccepted=this.lastAccepted;this.make(time);this.onEvent({type:'bridge-state',time,active:true,reason:this.pending?'register uncertainty':'continuous center differs from score',sourceCenter:this.trusted});
  }
  if(this.active){
   if(accepted!==null&&this.lastAccepted!==null&&accepted!==this.lastAccepted&&!rebase)this.make(time);
   for(const v of this.voices)if(!v.retired&&time<v.tone.gateEnd)v.tone.retune(this.trusted+12*Math.log2(v.ratio));
   this.lastSafeHandoff=accepted!==null&&!this.pending&&!connected&&!risky&&delta<.2;this.agreement=this.lastSafeHandoff?this.agreement+dt:0;
   if(this.agreement>=.04&&(accepted!==this.entryAccepted||time-this.entered>=.3)){this.active=false;this.retire(time);this.onEvent({type:'bridge-state',time,active:false,reason:'settled score agrees'});}
  }
  if(accepted!==null)this.lastAccepted=accepted;
 }
 tick(time){
  const age=time-this.lastRaw;
  if(this.active&&age>=.32&&!this.replied){this.replied=true;this.make(time,'answer');}
  if(this.active&&age>=2.8){this.active=false;this.silenced=true;this.retire(time);this.onEvent({type:'bridge-state',time,active:false,reason:'bounded bridge answer ended'});}
  const desired=this.active||this.silenced?1:0;this.mix+=(1-Math.exp(-1/(this.rate*.025)))*(desired-this.mix);this.scoreGain=1-this.mix;
  const tail=age<=1.8?1:Math.max(0,2.8-age)**2,target=this.active?Math.min(.7,.24+this.rms*2.2)*tail:0;this.level+=(1-Math.exp(-1/(this.rate*.03)))*(target-this.level);
  this.outL=this.outR=0;for(const v of this.voices){const x=v.tone.tick(time,this.rate,this.controls)*this.level*this.mix/Math.sqrt(2);this.outL+=x*Math.sqrt((1-v.tone.pan)/2);this.outR+=x*Math.sqrt((1+v.tone.pan)/2);}
  if(Math.round(time*this.rate)%128===0)this.voices=this.voices.filter(v=>!v.tone.finished);
 }
}
