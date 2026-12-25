import {RhythmMemory} from './rhythm-memory.js';
import {InstrumentComposer} from './instrument.js';import {GestureAnalyzer} from './gesture.js';import {SceneRouter} from './scene-router.js';import {scenePolicy,classifyGesture} from './scene-policies.js';import {admissibleLattice,resolveStep} from './lattice.js';
/** Shared harmonic inference; scene policies schedule abstract steps, never cached pitches. */
export class SceneComposer extends InstrumentComposer {
 constructor({sampleRate,scene='weave',rhythmMemory=false,restOnly=false,padPitches=()=>[],...options}){super(options);this.rate=sampleRate;this.restOnly=restOnly;this.gesture=new GestureAnalyzer(sampleRate);this.router=new SceneRouter(scene);this.padPitches=padPitches;this.nextContextEvent=0;this.rhythm=rhythmMemory?new RhythmMemory(this):null;}
 reset(){super.reset();this.rhythm?.reset();this.nextLead=Infinity;this.nextReply=Infinity;this.replyStep=0;this.lastMovingAdmitSample=null;this.figureStep=0;this.lastLead=null;this.lastAttack=-Infinity;this.replyActive=false;this.classification='phrased';this.restPlan=[];this.sceneRms=0;this.lastSung=new Float64Array(12).fill(-Infinity);}
 prepareContext(frame){this.context=this.gesture.observe(frame);}
 setScene(choice,time){if(choice!==this.router.active)this.rhythm?.cancel(time,'scene changed');const e=this.router.setChoice(choice);if(e){this.interruptCause={sceneSwitch:true};this.onInterrupt?.(time);this.figureStep=0;this.lastLead=null;this.onEvent({type:'scene-transition',time,...e,boundary:'manual',descriptorSample:this.context?.inputThroughSample??0,reason:'manual scene choice'});}}
 hear(vocal,time,voiced,center){
  this.interruptCause={reentry:time-this.lastActive>.18,changed:!!vocal&&vocal.midi!==this.vocal?.midi,singerMidi:vocal?.midi};
  super.hear(vocal,time,voiced,center);const s=this.context;if(!s)return;this.rhythm?.observe(s);
  this.classification=classifyGesture(s,this.classification);this.router.observe(s,this.rate,this.classification);
  if(s.freshAccepted){this.sceneRms=s.reentry?this.lastRms:Math.max(this.lastRms,this.sceneRms*Math.exp(-.02/.25));this.lastSung[this.vocal.pc]=time;if(this.replyActive)this.onEvent({type:'response-state',time,active:false,reason:'fresh singer takes over'});this.replyActive=false;}
  if(s.freshAccepted&&s.reentry&&this.router.active==='weave')this.lastLead=null;
  if(s.freshAccepted&&(s.reentry||s.registeredChanged)){this.nextLead=Math.max(time+.04,this.lastAttack+.12);this.nextReply=Infinity;this.replyStep=0;this.figureStep=0;this.replyActive=false;}
  this.policy=scenePolicy(this.router.active,s,this.classification);
  if(time>=this.nextContextEvent||s.contextReset||s.reentry||s.registeredChanged){this.onEvent({...s});this.nextContextEvent=time+.1;}
 }
 switchAt(time,boundary){
  const e=this.router.execute(this.context,time,boundary);if(!e)return;
  this.interruptCause={sceneSwitch:true};this.onInterrupt?.(time);this.figureStep=0;this.lastLead=null;this.policy=scenePolicy(this.router.active,this.context,this.classification);this.onEvent(e);
 }
 makeAnswer(){
  const motif=this.context.motif,raw=motif.slice(-4),nonzero=raw.filter(n=>n.interval!==0);
  const source=nonzero.length?nonzero:[{interval:1,duration:.4,sample:this.context.inputThroughSample},{interval:-1,duration:.5,sample:this.context.inputThroughSample}];
  const transform=this.router.active==='shadow'?'retrograde':this.router.active==='current'?'fragment-repeat':'inversion',seq=transform==='retrograde'?[...source].reverse():source;
  const plan=Array.from({length:Math.max(2,Math.min(this.router.active==='shadow'?3:4,seq.length))},(_,i)=>{const n=seq[i%seq.length];let d=n.interval;while(Math.abs(d)>7)d-=12*Math.sign(d);return {step:(Math.abs(d)>3?2:1)*Math.sign(d||1)*(transform==='inversion'?-1:1),gap:Math.max(.25,Math.min(.6,n.duration||.4)),sourceSample:n.sample,transform};});
  const total=plan.slice(0,-1).reduce((s,p)=>s+p.gap,0),scale=total>1.68?1.68/total:1;let at=.32;for(const p of plan){p.offset=at;at+=p.gap*scale;}return plan;
 }
 play(time,phase){
  const s=this.context;if(!this.current||!this.vocal||!s)return;
  this.switchAt(time,'motif admission');const p=this.policy,lattice=admissibleLattice({singerMidi:this.vocal.midi,chord:this.current,heard:this.heard,lastSung:this.lastSung,time,padPitches:this.padPitches()});
  const answer=phase==='rest'?this.restPlan[this.replyStep]:null,step=answer?.step??p.figure[this.figureStep%p.figure.length];
  const material=phase==='rest'&&this.replyStep===this.restPlan.length-1?lattice.filter(n=>[this.vocal.pc,(this.vocal.pc+7)%12].includes(n.pc)):lattice;
  const band=this.router.active==='current'?[Math.max(33,this.vocal.midi-24)-this.vocal.midi,Math.min(...this.current.notes)-1-this.vocal.midi]:p.band;
  const midi=resolveStep(step,material,{singerMidi:this.vocal.midi,lastMidi:this.lastLead,band,anchorMidi:this.vocal.midi+(this.router.active==='weave'?7:this.router.active==='shadow'?-7:-12),floorMidi:this.router.active==='current'?33:43,maxLeap:this.router.active==='shadow'?5:7,relative:phase==='rest'});
  this.figureStep++;if(midi===null)return;
  const e={type:'arranged-note',lane:'scene-lead',role:'lead',scene:this.router.active,phase,time,midi,soundingMidi:midi+this.offset,duration:p.duration,velocity:Math.max(.04,Math.min(.85,this.sceneRms*12)),brightness:p.brightness,
   figureStep:this.figureStep,motifStep:answer?.step??null,motifTransform:answer?.transform??null,motifSourceSample:answer?.sourceSample??null,descriptorSample:s.inputThroughSample,singerMidi:this.vocal.midi,latticePcs:lattice.map(n=>n.pc),evidence:lattice,supportPcs:[...this.current.pcs],triggerAcceptedTime:this.triggerTime,gesture:p.gesture};
  if(this.onNote?.(e)!==false){this.lastLead=midi;this.lastAttack=time;}
  this.onEvent({type:'scene-policy',time,scene:this.router.active,phase,gesture:p.gesture,interval:p.interval,heldAcceptedSeconds:s.heldAcceptedSeconds,changeRateHz:s.changeRateHz,descriptorSample:s.inputThroughSample,reason:p.reason});
 }
 tick(time){
  const s=this.context;if(!s||!this.current)return;
  if(this.rhythm&&this.router.choice==='current'){this.rhythm.tick(time);return;}
  if(this.fresh(time)&&s.freshAccepted){
   if(this.restOnly)return;
   if(time>=this.nextLead){const token=s.motif.at(-1)?.sample;if(this.policy.gesture==='moving'&&(this.lastMovingAdmitSample===token||time<this.lastAttack+.5)){this.nextLead=time+.02;return;}this.play(time,'voice');if(this.policy.gesture==='moving')this.lastMovingAdmitSample=token;this.nextLead=time+this.policy.interval;}
   return;
  }
  const age=time-this.lastActive;if(age>=2.6){if(this.replyActive){this.replyActive=false;this.onEvent({type:'response-state',time,active:false,reason:'bounded scene answer ended'});}return;}if(age<.18||time-this.rawVoicedTime<.12)return;
  if(!this.replyActive){this.replyActive=true;this.replyStep=0;this.restPlan=this.makeAnswer();this.nextReply=this.lastActive+this.restPlan[0].offset;this.onEvent({type:'response-state',time,active:true,until:this.lastActive+2.6,reason:'scene answers from accepted gesture'});}
  while(this.replyStep<this.restPlan.length&&this.nextReply<time-.001){this.replyStep++;this.nextReply=this.replyStep<this.restPlan.length?this.lastActive+this.restPlan[this.replyStep].offset:Infinity;}
  if(this.replyStep>=this.restPlan.length||time<this.nextReply||age>2)return;
  this.play(time,'rest');this.replyStep++;this.nextReply=this.replyStep<this.restPlan.length?this.lastActive+this.restPlan[this.replyStep].offset:Infinity;
 }
}
