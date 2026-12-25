import {CHORDS} from './harmonic-graph.js';
import {admissibleLattice,pc} from './lattice.js';
/** Finite, fractal-inspired transformations of heard intervals and durations.
 * Plans hold abstract directions; physical notes are resolved only at admission. */
export class BranchAnswer {
 constructor(host){this.host=host;this.generation=0;this.clear();}
 clear(){this.plan=null;this.index=0;this.armed=false;this.actual=new Map();this.lastMidi=null;}
 heard(){if(this.plan)this.host.onEvent({type:'branch-state',time:this.host.context.time,active:false,reason:'fresh singing cancels branches'});this.clear();this.armed=true;}
 begin(time){
  const h=this.host,motif=h.context.motif.slice(-4),source=motif.length?motif:[{interval:0,duration:.4,sample:null}],gaps=[];
  for(let i=0;i<6;i++){const n=source[i%source.length],depth=Math.floor(Math.log2(i+2));gaps.push(Math.max(.14,Math.min(.5,(n.duration||.4)*(.75/2**Math.max(0,depth-1)))));}
  const total=gaps.reduce((s,n)=>s+n,0),scale=Math.min(1,1.86/total);let at=.32;
  this.generation++;this.plan=Array.from({length:7},(_,i)=>{const n=source[(i?Math.floor((i-1)/2):0)%source.length],depth=Math.floor(Math.log2(i+1));let interval=n.interval||0;while(Math.abs(interval)>7)interval-=12*Math.sign(interval);const entry={id:i,parent:i?Math.floor((i-1)/2):null,depth,offset:at,direction:(i%2?1:-1)*Math.sign(interval||1),interval:Math.max(1,Math.round(Math.abs(interval)/2**depth)),duration:Math.max(.12,Math.min(.34,(gaps[i]??.2)*scale*.8)),sourceSample:n.sample,sourceDuration:n.duration,heardInterval:n.interval};at+=(gaps[i]??0)*scale;return entry;});
  this.armed=false;h.interruptCause={answerHandoff:true};h.onInterrupt?.(time);
  h.onEvent({type:'branch-plan',time,generation:this.generation,triggerAcceptedSample:Math.round(h.lastActive*h.rate),intents:this.plan.map(n=>({...n})),sourceMotif:source.map(n=>({...n})),reason:'finite interval/rhythm transforms; physical pitches unresolved'});
 }
 tick(time){
  const h=this.host,age=time-h.lastActive;
  if(!h.current||!h.vocal||h.fresh(time)||time-h.rawVoicedTime<.12||age>=2.8)return;
  if(!this.plan){if(!this.armed||age<.18)return;this.begin(time);}
  while(this.index<this.plan.length&&h.lastActive+this.plan[this.index].offset<time-.001){h.onEvent({type:'branch-skipped',time,id:this.plan[this.index++].id,reason:'past slot is never replayed'});}
  if(this.index>=this.plan.length||time<h.lastActive+this.plan[this.index].offset)return;
  const n=this.plan[this.index++];
  if(h.canAnswer?.()===false){h.onEvent({type:'branch-skipped',time,id:n.id,reason:'continuous bridge owns generated output'});return;}
  const lattice=admissibleLattice({singerMidi:h.vocal.midi,chord:h.current,heard:h.heard,lastSung:h.lastSung,time,padPitches:h.padPitches()}),node=CHORDS[h.current.nodeId],identified=node&&node.pcs.every(p=>lattice.some(n=>n.pc===p));
  const wanted=identified?node.pcs:[h.vocal.pc,pc(h.vocal.pc+7)].filter(p=>h.current.pcs.includes(p)),allowed=lattice.filter(n=>wanted.includes(n.pc));
  const parent=this.actual.get(n.parent),base=parent??h.vocal.midi,target=n.id===0?h.vocal.midi:base+n.direction*(n.depth===1?12:7)+n.direction*n.interval;
  const candidates=[];for(let m=48;m<=84;m++)if(allowed.some(n=>n.pc===pc(m)))candidates.push(m);
  candidates.sort((a,b)=>Math.abs(a-target)-Math.abs(b-target)||a-b);
  const midi=candidates.find(m=>m!==this.lastMidi)??candidates[0];if(midi===undefined)return;
  const velocity=Math.max(.05,Math.min(.75,h.sceneRms*10))*.87**n.depth;
  const parts=[{midi,duration:n.duration,velocity,pan:n.direction*.28}];
  if(n.id===0&&identified){const rootPc=node.root;let anchor=48;while(pc(anchor)!==rootPc)anchor++;if(anchor!==midi)parts.unshift({midi:anchor,duration:Math.max(.01,h.lastActive+1.8-time),velocity:velocity*.55,pan:-.12});}
  const events=parts.map(p=>({type:'arranged-note',lane:'scene-answer',role:'answer',scene:'bloom',phase:'rest',time,...p,soundingMidi:p.midi+h.offset,brightness:1,orbitDepth:.18,orbitPhase:n.id*.9,orbitRate:.18,labOwned:true,branchId:n.id,branchGeneration:this.generation,triggerAcceptedTime:h.triggerTime,descriptorSample:h.context.inputThroughSample,singerMidi:h.vocal.midi,supportPcs:[...wanted],latticePcs:allowed.map(n=>n.pc)}));
  const admitted=h.onBundle?.(events)??[];if(!admitted.some(e=>e.midi===midi))return;
  this.actual.set(n.id,midi);this.lastMidi=midi;
  h.onEvent({type:'branch-note',time,generation:this.generation,id:n.id,parentId:parent===undefined?null:n.parent,intendedParentId:n.parent,depth:n.depth,direction:n.direction,heardInterval:n.heardInterval,sourceDuration:n.sourceDuration,motifSourceSample:n.sourceSample,targetMidi:target,notes:admitted.map(e=>e.midi),soundingNotes:admitted.map(e=>e.soundingMidi),supportPcs:[...wanted],identifiedNode:identified?node.id:null,triggerAcceptedSample:Math.round(h.lastActive*h.rate),descriptorSample:h.context.inputThroughSample});
 }
}
