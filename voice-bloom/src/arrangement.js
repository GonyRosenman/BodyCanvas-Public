import {NOTE_NAMES} from './harmony.js';
import {TonalMemory} from './tonality.js';
const mod = n => (n % 12 + 12) % 12;
const distance = (a,b) => Math.abs(mod(a-b+6)-6);
const MAJOR=[0,2,4,5,7,9,11], MINOR=[0,2,3,5,7,8,10];
const TYPES=[{suffix:'',intervals:[0,4,7]},{suffix:'m',intervals:[0,3,7]},{suffix:'sus2',intervals:[0,2,7]},{suffix:'sus4',intervals:[0,5,7]},{suffix:'5',intervals:[0,7]}];
const VOICINGS=new Map();
function voicingOptions(pcs){
  const key=[...pcs].sort((a,b)=>a-b).join(',');
  if(VOICINGS.has(key))return VOICINGS.get(key);
  const options=[];
  const search=notes=>{
    if(notes.length===pcs.length){options.push(notes);return;}
    const last=notes.at(-1);
    // Wide low foundation, useful thirds above C3. No close low clusters.
    for(let n=last===undefined?36:last+(last<48?5:3);n<=72;n++){
      if(!pcs.includes(mod(n))||notes.some(p=>mod(p)===mod(n)))continue;
      if(notes.length&&n-notes[0]>24)continue;
      search([...notes,n]);
    }
  };
  search([]);VOICINGS.set(key,options);return options;
}
// Enumerate pitch-only templates at module setup, before any audio callback.
// Live decisions still score against only the current singer and past voicing.
for(let root=0;root<12;root++)for(const type of TYPES)voicingOptions(type.intervals.map(pc=>mod(pc+root)));
for(let a=0;a<12;a++)for(let b=a+1;b<12;b++)voicingOptions([a,b]);
// Conservative accommodation must consider the singer, actual pad and bass
// together. Pairwise vocal gates alone miss an augmented combined triad.
function neutralFoundation(notes,root,singer){
  const pcs=[...new Set([...notes,root,singer].map(mod))];
  return !pcs.some(pc=>pcs.some(other=>[1,6].includes(distance(pc,other)))||pcs.includes(mod(pc+4))&&pcs.includes(mod(pc+8)));
}
const FIGURE=[0,1,2,1,0,2,1,-1], SLOTS=[0,2,3,6,8,10,11,14];
/** Sparse harmonic rhythm. Local ornament never rewrites the tonal world. */
export class SustainComposer {
  constructor({bpm=64,onHarmony,onNote,onEvent=()=>{},layered=false}) {Object.assign(this,{bpm,onHarmony,onNote,onEvent,layered});this.activity=.65;this.air=.55;this.reset();}
  reset() {
    this.vocal=null;this.current=null;this.world=null;this.memory=new TonalMemory();this.pending=null;
    this.lastActive=-Infinity;this.lastFrame=null;this.totalVoiced=0;this.hold=0;
    this.nextEighth=Infinity;this.step=0;this.lastCommit=-Infinity;this.voicedAtPlan=0;this.lastPlanBar=-1;
    this.lastBell=null;this.bellChord=null;this.bellOctave=0;
  }
  hear(vocal,time,voiced) {
    if(time-this.lastActive>3&&this.vocal)this.reset();
    if(!voiced||!vocal||time-vocal.time>.001){this.lastFrame=null;if(time-this.lastActive>.35){this.hold=0;this.pending=null;}return;}
    const dt=this.lastFrame===null?0:Math.min(.03,time-this.lastFrame);
    this.lastFrame=time;this.lastActive=time;this.totalVoiced+=dt;
    const changed=!this.vocal||this.vocal.pc!==vocal.pc;
    this.hold=changed?0:this.hold+dt;this.vocal={...vocal};
    this.memory.observe(vocal.pc,dt);
    if(this.memory.world&&(!this.world||this.world.root!==this.memory.world.root||this.world.name!==this.memory.world.name)) {
      this.world={...this.memory.world};this.onEvent({type:'tonal-world',time,...this.world});
    }
    if(!this.current){this.nextEighth=time;this.plan(time,'voice arrived');}
    if(this.current.pcs.includes(vocal.pc))this.pending=null;
    else if(!this.pending||this.pending.pc!==vocal.pc)this.pending={pc:vocal.pc,since:time,voiced:0};
    else this.pending.voiced+=dt;
  }
  get active(){return this.vocal!==null;}
  live(time){return !!this.vocal&&time-this.lastActive<=.18;}
  fresh(time){return this.lastFrame!==null&&this.live(time)&&time-this.lastActive<.04;}
  candidates(localBorrowing=false) {
    const scale=this.world&&!localBorrowing?(this.world.name==='major'?MAJOR:MINOR).map(p=>mod(p+this.world.root)):null,result=[];
    for(let root=0;root<12;root++)for(const type of TYPES){
      const pcs=type.intervals.map(p=>mod(root+p));
      if(scale&&pcs.some(p=>!scale.includes(p)))continue;
      result.push({root,pcs,quality:type.suffix,label:NOTE_NAMES[root]+type.suffix});
    }
    return result;
  }
  voice(pcs,bassRoot=null) {
    const previous=this.current?.notes??[48,55,60],singer=this.vocal.midi,options=[];
    const alternatives=[{notes:voicingOptions(pcs),omission:0}];
    if(pcs.length>=3&&pcs.includes(mod(singer))){
      const otherPcs=pcs.filter(pc=>pc!==mod(singer));
      alternatives.push({notes:voicingOptions(otherPcs),omission:4.5});
    }
    for(const alternative of alternatives)for(const notes of alternative.notes){
      let cost=alternative.omission;
      for(let i=0;i<notes.length;i++){
        const n=notes[i],gap=Math.abs(n-singer);
        cost+=Math.abs(n-(previous[i]??previous.at(-1)))*.45;
        cost+=Math.max(0,n-(singer-3))*4+Math.max(0,(singer>=57?48:43)-n)*(singer>=57?1.5:.5);
        if(bassRoot!==null&&n<=52){const gap=Math.abs(n-(36+bassRoot));if(gap>0&&gap<3)cost+=(3-gap)*8;}
        if(gap<.5)cost+=10;else if(gap<3)cost+=(3-gap)*2;
        if(previous.includes(n))cost-=3;
      }
      options.push({notes,cost});
    }
    options.sort((a,b)=>a.cost-b.cost||a.notes[0]-b.notes[0]);
    return options[0]?.notes??[singer-12];
  }
  plan(time,reason) {
    if(!this.vocal)return;
    let chord;
    if(this.totalVoiced<1.4){
      let note=this.vocal.midi-12;while(note>60)note-=12;
      chord={open:true,root:this.vocal.pc,pcs:[this.vocal.pc],notes:[note],quality:'octave',label:NOTE_NAMES[this.vocal.pc]+' · gathering'};
    } else {
      const pending=this.pending;
      const total=this.memory.hist.reduce((a,b)=>a+b,0)||1,develop=reason==='common-tone development'||reason==='phrase development';
      let candidates=this.candidates(),borrowed=false,accommodate=false;
      if(reason==='persistent melodic change'){
        // Once an excursion genuinely persists, adapt local harmony. Borrowing
        // a compatible chord is distinct from replacing the global world.
        const compatible=candidates.filter(c=>c.pcs.includes(this.vocal.pc));
        borrowed=compatible.length===0&&this.world!==null;
        candidates=compatible.length?compatible:this.candidates(true).filter(c=>c.pcs.includes(this.vocal.pc));
      }
      // A short chromatic phrase can be heard without immediately changing a
      // minor third to a major third. Retain the current compatible foundation;
      // persistent singing still earns a full borrowed chord on a later beat.
      const scale=this.world?(this.world.name==='major'?MAJOR:MINOR).map(p=>mod(p+this.world.root)):null;
      if(reason==='persistent melodic change'&&scale&&!scale.includes(this.vocal.pc)&&pending&&pending.voiced<1.8){
        const pcs=this.current.pcs.filter(pc=>![1,6].includes(distance(pc,this.vocal.pc)));
        const notes=this.current.notes.filter(n=>pcs.includes(mod(n)));
        if(pcs.length>=2&&neutralFoundation(notes,this.current.root,this.vocal.pc)){
          chord={...this.current,pcs,notes,quality:'accommodation',label:NOTE_NAMES[this.current.root]+' · open',accommodating:true};
          reason='chromatic accommodation';
        }else{
          const foundations=this.candidates().filter(c=>c.quality==='5'&&neutralFoundation(c.pcs,c.root,this.vocal.pc));
          if(foundations.length){candidates=foundations;accommodate=true;}
        }
      }
      for(const c of chord?[]:candidates){
        c.notes=this.voice(c.pcs,c.root);
        const evidence=c.pcs.reduce((s,p)=>s+this.memory.hist[p],0)/total;
        const clashes=c.pcs.filter(p=>[1,6].includes(distance(p,this.vocal.pc))).length;
        const common=this.current?c.pcs.filter(p=>this.current.pcs.includes(p)).length:0;
        const motion=this.current?c.notes.reduce((s,p,i)=>s+Math.abs(p-(this.current.notes[i]??this.current.notes.at(-1))),0):0;
        c.score=2*evidence-1.7*clashes+common*.22-motion*.025+(c.pcs.includes(this.vocal.pc)?.45:0);
        if(this.current&&c.label===this.current.label)c.score+=develop?-.6:1.1;
        if(this.current&&c.root===this.current.root)c.score+=develop?-.3:.45;
        // Intentional growth should reveal a consonant third and genuinely
        // different pitch material, rather than rename the same sus voicing.
        if(develop&&['','m'].includes(c.quality))c.score+=1;
        if(develop&&this.current&&c.pcs.length===this.current.pcs.length&&c.pcs.every(p=>this.current.pcs.includes(p)))c.score-=1;
        if(this.current&&develop){const move=distance(c.root,this.current.root);c.score+=[3,4,5].includes(move)?.2:move===6?-.8:0;}
        if(!this.world&&this.totalVoiced<3&&c.pcs.length===2)c.score+=.45;
        if(this.world&&c.root===this.world.root)c.score+=.15;
        // A chromatic singer may require borrowing. Prefer not to introduce
        // further unsupported alterations merely for a slightly shorter move.
        if(borrowed){const scale=(this.world.name==='major'?MAJOR:MINOR).map(pc=>mod(pc+this.world.root));
          c.score-=.35*c.pcs.filter(pc=>pc!==this.vocal.pc&&!scale.includes(pc)).length;}
      }
      candidates.sort((a,b)=>b.score-a.score);chord??=candidates[0];
      if(accommodate){chord={...chord,quality:'accommodation',label:NOTE_NAMES[chord.root]+' · open',accommodating:true};reason='chromatic accommodation';}
      if(this.current&&!this.current.open&&chord.label===this.current.label){if(!chord.accommodating)this.pending=null;return;}
    }
    const initial=this.current===null;this.current=chord;this.lastCommit=time;this.voicedAtPlan=this.totalVoiced;this.lastPlanBar=Math.floor(this.step/8);if(!chord.accommodating)this.pending=null;
    this.onHarmony({type:'harmony',time,initial,reason,label:chord.label,root:chord.root,quality:chord.quality,
      notes:chord.notes,supportPcs:chord.pcs,singerSuppliesPc:chord.notes.some(n=>mod(n)===this.vocal.pc)?null:this.vocal.pc,vocalPc:this.vocal.pc,midi:this.vocal.midi,bassMidi:36+chord.root,
      key:this.world?NOTE_NAMES[this.world.root]+' '+this.world.name+' · stable estimate':'Tonal center uncertain',
      heldVoicedSeconds:this.hold,totalVoicedSeconds:this.totalVoiced,arrangement:'evolving'});
  }
  tick(time) {
    if(time<this.nextEighth)return;this.nextEighth=time+30/this.bpm;
    if(!this.live(time)||!this.current)return;
    const beat=this.step%2===0,bar=Math.floor(this.step/8),slot=this.step%16;
    // Immediate conflict relief belongs to voices; chord commits use harmonic
    // rhythm and re-check the current pending voice at the execution beat.
    if(beat&&this.current.open&&this.totalVoiced>=1.4)this.plan(time,'harmonic opening');
    else if(beat&&this.pending&&this.pending.pc===this.vocal.pc&&this.pending.voiced>=.65&&time-this.lastCommit>=120/this.bpm)this.plan(time,'persistent melodic change');
    else if(beat&&!this.current.open&&this.hold>=2.5&&this.totalVoiced-this.voicedAtPlan>=3.5)this.plan(time,'common-tone development');
    // Elapsed bars alone never demand a new chord. Sustained vocal evidence
    // above drives intentional growth even when the singer has not paused.
    const chord=this.current;
    if(slot===0)this.onEvent({type:'motif',time,motif:'bell-arch',phrase:Math.floor(this.step/16),chord:chord.label,vocalPc:this.vocal.pc});
    if(!chord.open){
      const emit=(lane,midi,duration,velocity,motifStep)=>this.onNote({type:'arranged-note',time,lane,midi,duration,velocity,motif:'bell-arch',motifStep,phrase:Math.floor(this.step/16),vocalPc:this.vocal.pc,supportPcs:chord.pcs,chord:chord.label});
      if(this.step%8===0&&! [1,6].includes(distance(chord.root,this.vocal.pc)))emit('bass',36+chord.root,60/this.bpm*1.6,.12,null);
      const at=SLOTS.indexOf(slot);
      if(at>=0&&FIGURE[at]>=0){
        const root=60+chord.root,pool=chord.pcs.map(pc=>root+mod(pc-chord.root)).filter(n=>![0,1,2,6].includes(distance(n,this.vocal.pc)));
        if(pool.length){
          const selected=pool[FIGURE[at]%pool.length];
          if(this.bellChord!==chord.label){
            const fullPool=chord.pcs.map(pc=>root+mod(pc-chord.root));
            const offsets=[0,-12,12].filter(o=>fullPool.every(n=>n+o>=60&&n+o<=90));
            // Preserve already sensible intervals; avoid climbing octaves merely
            // to replace an intentional fifth with a slightly shorter leap.
            offsets.sort((a,b)=>this.lastBell===null||Math.abs(selected-this.lastBell)<=7?Math.abs(a)-Math.abs(b):Math.abs(selected+a-this.lastBell)-Math.abs(selected+b-this.lastBell));
            this.bellOctave=offsets[0]??0;this.bellChord=chord.label;
          }
          const midi=selected+this.bellOctave;
          emit('bell',midi,1.5,at===0?.32:.25,at);this.lastBell=midi;
        }
      }
      // Complementary synth rhythms share the chord, never the bell event list.
      // Fresh acceptance is stricter than the release grace used by the pad.
      if(this.layered&&this.fresh(time)&&this.activity>.01){
        const pcs=chord.pcs.filter(pc=>![0,1,2,6].includes(distance(pc,this.vocal.pc)));
        const fold=(midi,low,high)=>{while(midi<low)midi+=12;while(midi>high)midi-=12;return midi;};
        const rippleSlots=this.activity>.8?[1,4,5,7,9,12,13,15]:this.activity>.4?[1,4,5,9,12,13]:[1,5,9,13];
        const index=rippleSlots.indexOf(slot);
        if(pcs.length&&index>=0){
          const contour=[0,1,2,1,2,0,1,0],n=contour[index%contour.length];
          const midi=fold(60+chord.root+mod(pcs[n%pcs.length]-chord.root)+(n>=pcs.length?12:0),60,76);
          emit('ripple',midi,.23,index%3===0?.3:.23,index);
        }
        const haloSlots=this.activity>.65?[5,7,13,15]:[7,15],high=haloSlots.indexOf(slot);
        if(pcs.length&&high>=0&&this.air>.01&&this.activity>.2){
          const pc=pcs[(pcs.length-1-high%pcs.length+pcs.length)%pcs.length];
          emit('halo',fold(72+chord.root+mod(pc-chord.root),72,88),.38,.22,high);
        }
      }
    }
    this.step++;
  }
}
