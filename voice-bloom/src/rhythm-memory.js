import {admissibleLattice,resolveStep,pc} from './lattice.js';

/** A held singer can play one two-cycle rhythm learned from completed decisions.
 * No tempo estimate, audio capture, inferred syllables or future token durations. */
export class RhythmMemory {
 constructor(host){this.host=host;this.reset();}
 reset(){this.plan=null;this.index=0;this.consumed=null;this.levels=new Map();this.generation=null;this.serial=0;}
 cancel(time,reason){
  if(this.plan){this.host.interruptCause={sceneSwitch:true};this.host.onInterrupt?.(time);this.host.onEvent({type:'sequence-state',time,active:false,reason,generation:this.plan.generation});}
  this.plan=null;this.index=0;
 }
 observe(s){
  if(s.generation!==this.generation){this.cancel(s.time,'source context reset');this.levels.clear();this.consumed=null;this.generation=s.generation;}
  if(s.reentry||s.registeredChanged)this.cancel(s.time,'fresh singer takes over');
  if(s.freshAccepted){const token=s.motif.at(-1)?.sample;if(token!==undefined)this.levels.set(token,Math.max(this.levels.get(token)??0,s.inputLevel??0));}
  const keep=new Set(s.motif.map(n=>n.sample));for(const key of this.levels.keys())if(!keep.has(key))this.levels.delete(key);
 }
 begin(time){
  const h=this.host,s=h.context,token=s.motif.at(-1)?.sample;
  if(token===undefined||token===this.consumed||s.motif.length<2)return;
  this.consumed=token;
  const heard=s.motif.slice(-5),source=heard.slice(0,-1).map((n,i)=>({sample:n.sample,endSample:heard[i+1].sample,gapSeconds:(heard[i+1].sample-n.sample)/h.rate,level:this.levels.get(n.sample)??0}));
  const total=source.reduce((v,n)=>v+n.gapSeconds,0),scale=Math.min(1,1.6/total);
  // A common scale preserves ratios; reject an infeasible plan rather than
  // independently lengthening steps or violating the minimum attack interval.
  if(!source.length||source.some(n=>!Number.isFinite(n.gapSeconds)||n.gapSeconds*scale<.12)){
   h.onEvent({type:'sequence-rejected',time,reason:'source rhythm cannot fit minimum120ms spacing within1600ms cycle',source,scale});return;
  }
  const lattice=admissibleLattice({singerMidi:h.vocal.midi,chord:h.current,heard:h.heard,lastSung:h.lastSung,time,padPitches:h.padPitches()}).filter(n=>h.current.pcs.includes(n.pc));
  const band=[Math.max(33,h.vocal.midi-24)-h.vocal.midi,Math.min(...h.current.notes)-1-h.vocal.midi];
  const first=resolveStep(0,lattice,{singerMidi:h.vocal.midi,band,anchorMidi:h.vocal.midi-12,floorMidi:33});
  if(first===null)return;
  const second=resolveStep(0,lattice.filter(n=>n.pc!==pc(first)),{singerMidi:h.vocal.midi,band,anchorMidi:first+4,floorMidi:33});
  const pitches=second===null?[first]:[first,second],maximum=Math.max(...source.map(n=>n.level),1e-9),baseVelocity=Math.max(.04,Math.min(.85,h.sceneRms*12));
  let offset=.04;const steps=[];
  for(let cycle=0;cycle<2;cycle++)for(let i=0;i<source.length;i++){const n=source[i],gap=n.gapSeconds*scale;steps.push({cycle,index:i,offset,gap,midi:pitches[i%pitches.length],velocity:baseVelocity*(.45+.55*n.level/maximum),sourceSample:n.sample,sourceEndSample:n.endSample,sourceGap:n.gapSeconds,sourceLevel:n.level});offset+=gap;}
  this.plan={generation:++this.serial,time,descriptorSample:s.inputThroughSample,token,pitches,source,scale,cycleSeconds:total*scale,steps};this.index=0;
  h.interruptCause={sceneSwitch:true};h.onInterrupt?.(time);
  h.onEvent({type:'sequence-plan',time,generation:this.plan.generation,descriptorSample:s.inputThroughSample,triggerToken:token,source:source.map(n=>({...n})),pitches:[...pitches],scale,cycleSeconds:total*scale,repeats:1,steps:steps.map(n=>({...n})),reason:'completed heard decision gaps and relative accents; fixed supported pitch set'});
 }
 tick(time){
  const h=this.host,s=h.context;if(!s||!h.current||!h.vocal)return;
  if(time-h.lastActive>=.18){this.cancel(time,'singer stopped');return;}
  if(!s.freshAccepted||!h.fresh(time))return;
  if(!this.plan&&s.heldAcceptedSeconds>=.9)this.begin(time);
  const p=this.plan;if(!p)return;
  while(this.index<p.steps.length&&p.time+p.steps[this.index].offset<time-.001){h.onEvent({type:'sequence-skipped',time,generation:p.generation,index:this.index++,reason:'expired slot is never replayed'});}
  if(this.index>=p.steps.length){this.plan=null;return;}
  const n=p.steps[this.index];if(time<p.time+n.offset)return;this.index++;
  const lattice=admissibleLattice({singerMidi:h.vocal.midi,chord:h.current,heard:h.heard,lastSung:h.lastSung,time,padPitches:h.padPitches()});
  if(!h.current.pcs.includes(pc(n.midi))||!lattice.some(m=>m.pc===pc(n.midi))){h.onEvent({type:'sequence-skipped',time,generation:p.generation,index:this.index-1,reason:'planned fixed pitch no longer supported'});return;}
  const e={type:'arranged-note',lane:'scene-lead',role:'lead',scene:'current',phase:'voice',time,midi:n.midi,soundingMidi:n.midi+h.offset,duration:Math.max(.08,Math.min(.22,n.gap*.6)),velocity:n.velocity,brightness:1,sequenceGeneration:p.generation,sequenceStep:this.index-1,sequenceCycle:n.cycle,motifSourceSample:n.sourceSample,motifSourceEndSample:n.sourceEndSample,sourceDecisionGap:n.sourceGap,sourceLevel:n.sourceLevel,plannedSample:Math.round(p.time*h.rate),descriptorSample:s.inputThroughSample,singerMidi:h.vocal.midi,supportPcs:[...h.current.pcs],latticePcs:lattice.map(m=>m.pc),triggerAcceptedTime:h.triggerTime};
  if(h.onNote?.(e)!==false){h.lastLead=n.midi;h.lastAttack=time;}
 }
}
