import {BranchAnswer} from './branch-answer.js';
import {SceneComposer} from './scene-composer.js';import {admissibleLattice,pc} from './lattice.js';import {CHORDS} from './harmonic-graph.js';
/** A finite multipart reply. Singing alone supplies evidence; silence cannot earn a third. */
export class BloomComposer extends SceneComposer {
 constructor({onBundle,lab=false,branching=false,canAnswer,...options}){
  super({...options,maxTuningOffset:1.25,scene:lab?options.scene:'weave'});this.lab=lab;this.labRate=1;this.branching=branching;this.canAnswer=canAnswer;this.branches=lab?new BranchAnswer(this):null;this.onBundle=onBundle;const emit=this.onNote,events=this.onEvent;
  this.onNote=e=>emit?.(this.lab?e:{...e,scene:'bloom'});this.onEvent=e=>{if(e.type==='response-state'){if(!e.active&&e.reason==='bounded scene answer ended'&&e.time<this.lastActive+2.8)return;this.bloomResponseActive=e.active;if(e.active)e={...e,until:this.lastActive+2.8};}events(e.type==='scene-policy'&&!this.lab?{...e,scene:'bloom'}:e);};
 }
 reset(){super.reset();this.branches?.clear();this.answerGroupSent=false;this.bloomResponseActive=false;}
 setScene(scene,time){if(this.lab)super.setScene(scene,time);}
 setBranching(enabled,time){if(!this.lab||enabled===this.branching)return;this.branching=enabled;this.branches.clear();this.interruptCause={sceneSwitch:true};this.onInterrupt?.(time);}
 setLabRate(rate){this.labRate=Math.max(.5,Math.min(4,rate));} // This dedicated mode has its own response; hidden palette controls do not change it.
 hear(...args){super.hear(...args);if(this.policy)this.policy={...this.policy,interval:this.lab?Math.max(this.policy.gesture==='moving'?.55:.20,Math.min(1.6,1/this.labRate)):Math.max(.7,this.policy.interval)};if(this.context?.freshAccepted){if(this.branching)this.branches.heard();this.answerGroupSent=false;if(this.bloomResponseActive)this.onEvent({type:'response-state',time:args[1],active:false,reason:'fresh singer takes over Bloom'});}}
 tick(time){super.tick(time);if(this.branching)this.branches.tick(time);if(this.bloomResponseActive&&time>=this.lastActive+2.8)this.onEvent({type:'response-state',time,active:false,reason:'bounded Bloom decay ended'});}
 responseGain(time){const age=time-this.lastActive;if(!this.current||age<0||age>=2.8)return 0;return age<=1.8?1:(2.8-age)**2;}
 play(time,phase){
  if(phase==='voice')return super.play(time,phase);
  if(this.branching)return;
  if(this.answerGroupSent)return;this.answerGroupSent=true;
  const due=this.lastActive+.32;
  if(time-due>.001){this.onEvent({type:'answer-skipped',time,reason:'withheld answer slot expired'});return;}
  this.interruptCause={answerHandoff:true};this.onInterrupt?.(time);
  const v=this.vocal,lattice=admissibleLattice({singerMidi:v.midi,chord:this.current,heard:this.heard,lastSung:this.lastSung,time,padPitches:this.padPitches()}),node=CHORDS[this.current.nodeId];
  const available=lattice.map(n=>n.pc),triad=node&&node.pcs.every(p=>available.includes(p));
  const wanted=triad?[...node.pcs]:[v.pc,(v.pc+7)%12].filter(p=>available.includes(p));
  for(const n of lattice)if(!triad&&wanted.length<2&&!wanted.includes(n.pc))wanted.push(n.pc);
  const notes=[];for(const p of wanted){let n=Math.max(48,Math.min(69,v.midi));while(pc(n)!==p)n++;notes.push(n);}notes.sort((a,b)=>a-b);
  for(let i=1;i<notes.length;i++)while(notes[i]-notes[i-1]<3)notes[i]+=12;
  const events=notes.slice(0,3).map((midi,i)=>({type:'arranged-note',lane:'scene-answer',role:'answer',scene:'bloom',phase:'rest',time,midi,soundingMidi:midi+this.offset,duration:Math.max(.01,this.lastActive+1.8-time),velocity:Math.max(.04,Math.min(.75,this.sceneRms*10)),brightness:1,pan:(i-(notes.length-1)/2)*.26,orbitPhase:i*2.1,orbitDepth:.30,orbitRate:.22,triggerAcceptedTime:this.triggerTime,descriptorSample:this.context.inputThroughSample,singerMidi:v.midi,supportPcs:[...this.current.pcs],latticePcs:available}));
  const admitted=this.onBundle?.(events)??[];if(!admitted.length)return;
  const pcs=[...new Set(admitted.map(e=>pc(e.midi)))],identified=triad&&pcs.length===3&&node.pcs.every(p=>pcs.includes(p));
  this.onEvent({type:'answer-voicing',time,notes:admitted.map(e=>e.midi),soundingNotes:admitted.map(e=>e.soundingMidi),supportPcs:pcs,identifiedNode:identified?node.id:null,label:identified?node.label+' triad answer':pcs.length===2?'Open duet answer':'Single-tone answer',holdUntil:this.lastActive+1.8,decayUntil:this.lastActive+2.8,triggerAcceptedSample:Math.round(this.triggerTime*this.rate),descriptorSample:this.context.inputThroughSample,tuningSemitones:this.offset});
 }
}
