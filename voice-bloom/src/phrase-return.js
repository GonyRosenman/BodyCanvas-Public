import {LocalGeometryComposer} from './local-geometry.js';
import {GestureAnalyzer} from './gesture.js';
import {CHORDS,relationship,registeredVoicing} from './harmonic-graph.js';
import {NOTE_NAMES} from './harmony.js';
const pc=n=>(n%12+12)%12;
/** One authored local-triad phrase grammar. Source facts never consume its output. */
export class PhraseReturnComposer extends LocalGeometryComposer {
  // The follower already smooths the singer's pitch center. Use that same
  // center for pads and replies instead of trailing it with another filter.
  get tuningSlewSeconds() { return 0; }

  constructor({sampleRate,onNote,onInterrupt,...options}){
    super(options);this.rate=sampleRate;this.gesture=new GestureAnalyzer(sampleRate);this.emitNote=onNote;this.onInterrupt=onInterrupt;
    const emit=this.onHarmony;this.onHarmony=e=>emit({...e,key:null,musicalPolicy:'phrase-return-v1',decision:this.decisionKind??'source support',chordProposal:this.chordProposal,goalGeneration:this.goalGeneration,contexts:this.memory.rank().slice(0,3),contextEligible:this.memory.total>=2.5&&[...this.memory.hist].filter(v=>v>.18).length>=3,authoredLocalAnchor:true});
  }
  reset(){super.reset();this.gesture?.reset();this.context=null;this.contextGeneration=null;this.consumed=null;this.goal=null;this.planNotes=[];this.planIndex=0;this.goalGeneration=0;this.lastRms=0;this.rawVoicedTime=-Infinity;this.lastLead=null;this.settledToken=null;this.outputEnabled??=true;}
  setOutputEnabled(enabled,time){if(enabled===this.outputEnabled)return;this.cancel(time,'output bypass/enable boundary');this.outputEnabled=enabled;}
  cancel(time,reason){
    if(this.goal||this.planIndex<this.planNotes.length){this.onInterrupt?.(time);this.onEvent({type:'phrase-state',time,active:false,reason,goalGeneration:this.goalGeneration});}
    this.goal=null;this.planNotes=[];this.planIndex=0;this.goalGeneration++;
    if(this.context?.motif.length)this.consumed=this.context.motif.at(-1).sample;
  }
  prepareContext(frame){
    const time=frame.inputThroughSample/this.rate;if(this.vocal&&time-this.lastActive>3)this.reset();
    const s=this.gesture.observe(frame);this.context=s;
    if(s.contextReset||s.generation!==this.contextGeneration||s.reentry||s.registeredChanged){this.cancel(time,'fresh source encounter/note');this.consumed=null;this.settledToken=null;this.contextGeneration=s.generation;}
    if(s.rawVoiced)this.rawVoicedTime=time;
    // Pending raw singing invalidates a plan before tick can emit at this sample.
    if(s.unacceptedVoiced)this.cancel(time,'pending raw singing');
    if(s.freshAccepted)this.lastRms=Number.isFinite(frame.rms)?frame.rms:0;
  }
  chordEvidence(chord) {
    return chord.pcs.filter(pitchClass => this.heard[pitchClass] >= .12);
  }
  candidates() {
    const singer = this.vocal.pc;
    if (this.heard[singer] < .12) return [];
    return CHORDS.filter(chord => chord.pcs.includes(singer) && this.chordEvidence(chord).length >= 2);
  }
  compareEvidence(a, b) {
    const heardA = this.chordEvidence(a), heardB = this.chordEvidence(b);
    // A fully heard chord outranks a proposal. Between proposals, prefer the
    // better-supported pair of sung pitches, leaving voice leading to break ties.
    return heardB.length - heardA.length || (heardA.length === 2
      ? heardB.reduce((sum, pitch) => sum + this.heard[pitch], 0) -
        heardA.reduce((sum, pitch) => sum + this.heard[pitch], 0)
      : 0);
  }
  commitDecision(next,time,kind){
    if(this.current?.nodeId===next.nodeId&&this.current?.quality===next.quality&&JSON.stringify(this.current.notes)===JSON.stringify(next.notes))return;
    this.decisionKind=kind;
    const chord = CHORDS[next.nodeId];
    // Report the singer's contribution even after global context suppresses
    // LocalGeometry's threshold snapshot.
    this.chordProposal = chord ? {
      sung: this.chordEvidence(chord),
      proposed: chord.pcs.filter(pitchClass => this.heard[pitchClass] < .12),
    } : null;
    super.commit(next,time,false);
  }
  plan(time,develop,allowReanchor=false){
    if(develop||!this.vocal)return; // No inherited fixed four-second development.
    if(this.current&&this.noteVoiced<.12)return;
    const previous=this.current?.notes??[];
    const eligible=this.candidates().flatMap(chord=>{
      const v=registeredVoicing(chord,this.vocal.midi,previous);
      return v?[{...chord,nodeId:chord.id,...v}]:[];
    });
    // Brief melody can pass over the active support. Preserve a registered
    // voice when available. If clash relief is already damping every pad,
    // allow a heard triad to restore support without a provisional fifth.
    const continuous=eligible.filter(chord=>chord.motion.retained.length);
    const allPadsRelieved=previous.length>0&&previous.every(note=>{
      const interval=Math.abs(pc(note-this.vocal.pc+6)-6);
      return interval===1||interval===6;
    });
    const candidates=!this.current||allowReanchor?eligible:
      continuous.length||!allPadsRelieved?continuous:eligible;
    candidates.sort((a,b)=>this.chordEvidence(b).length-this.chordEvidence(a).length||
      (b.nodeId===this.current?.nodeId)-(a.nodeId===this.current?.nodeId)||
      this.compareEvidence(a,b)||a.cost-b.cost||a.id-b.id);
    if(candidates.length){
      const chord = candidates[0];
      this.commitDecision(chord,time,this.chordEvidence(chord).length===3?'heard local support':'provisional chord completion');
      return;
    }
    if(this.current&&!allowReanchor)return;
    const v=this.vocal,notes=[v.midi-12,v.midi-5];this.commitDecision({root:v.pc,quality:'open5',pcs:[v.pc,pc(v.pc-5)],notes,label:NOTE_NAMES[v.pc]+' · provisional open fifth'},time,'provisional source foundation');
  }
  hear(vocal,time,voiced,center){
    super.hear(vocal,time,voiced,center);
    const s=this.context,token=s?.motif.at(-1)?.sample;
    if(s?.freshAccepted&&this.noteVoiced>=.12&&token!==this.settledToken){this.settledToken=token;this.plan(time,false);}
  }
  responseGain(time){const age=time-this.lastActive;if(!this.current||age<0||age>=2.6)return 0;return age<.18?1:Math.exp(-(age-.18)/1.8)*Math.min(1,(2.6-age)/.4);}
  live(time){return this.responseGain(time)>0;}
  begin(time,phase){
    const s=this.context,token=s.motif.at(-1)?.sample;if(token===undefined||token===this.consumed)return;
    this.consumed=token;const all=s.motif,source=all.slice(0,-1).slice(-4).map(n=>{const i=all.indexOf(n);return{...n,endSample:all[i+1].sample,gapSeconds:(all[i+1].sample-n.sample)/this.rate};});
    let direction=0;for(let i=1;i<source.length;i++)if(source[i].midi!==source[i-1].midi){direction=Math.sign(source[i].midi-source[i-1].midi);break;}
    const previous=this.current;
    if(phase==='voice'&&!previous.pcs.includes(this.vocal.pc))this.plan(time,false,true);
    const reanchored=this.current!==previous;
    const anchor={...this.current,notes:[...this.current.notes]},goal={generation:++this.goalGeneration,createdSample:Math.round(time*this.rate),token,source,anchor,direction,kind:direction<0?'depart-return':'hold-anchor',startHeld:s.heldAcceptedSeconds,departed:false,returned:false};this.goal=goal;
    if(!reanchored&&direction<0&&anchor.nodeId!==undefined){
      const from=CHORDS[anchor.nodeId],choices=this.candidates().filter(c=>c.id!==from.id&&relationship(from,c)).flatMap(chord=>{const v=registeredVoicing(chord,this.vocal.midi,anchor.notes);return v&&v.motion.retained.length?[{...chord,nodeId:chord.id,...v}]:[];});
      choices.sort((a,b)=>this.compareEvidence(a,b)||a.cost-b.cost||a.id-b.id);if(choices.length){this.commitDecision(choices[0],time,'phrase common-tone departure');goal.departed=true;}
    }
    this.makeMotif(time,phase,goal);
    goal.returnNotBefore=Math.max(time+.4,(this.planNotes.at(-1)?.time??time)+(this.planNotes.at(-1)?.duration??0));
    this.onEvent({type:'phrase-plan',time,phase,musicalPolicy:'phrase-return-v1',goalGeneration:goal.generation,createdSample:goal.createdSample,descriptorSample:s.inputThroughSample,triggerToken:token,source,goal:goal.kind,departed:goal.departed,anchorId:anchor.nodeId??null,anchorNotes:anchor.notes,currentId:this.current.nodeId??null,currentNotes:[...this.current.notes],returnNotBefore:goal.returnNotBefore,mapping:'first completed nonzero interval sign; authored, not inferred intent'});
  }
  makeMotif(time,phase,goal){
    const chord=this.current,v=this.vocal.midi,source=goal.source,gaps=source.slice(0,2).map(n=>n.gapSeconds);let offsets=[.04,.44],notes=[];
    if(chord.nodeId!==undefined&&gaps.length===2){
      const scale=Math.min(1,.4/Math.max(...gaps)),scaled=gaps.map(g=>g*scale);if(scaled.some(g=>!Number.isFinite(g)||g<.12)){this.onEvent({type:'phrase-motif-rejected',time,goalGeneration:goal.generation,reason:'source gaps cannot preserve ratios with120–400ms spacing',source,scale});return;}
      const third=chord.quality==='m'?3:4,pairs=[];for(let root=48;root+third<=84;root++)if(pc(root)===chord.root&&root!==v&&root+third!==v)pairs.push({root,cost:Math.abs(root+third*.5-(v+7))+(this.lastLead===null?0:Math.abs(root-this.lastLead)*.2)});
      pairs.sort((a,b)=>a.cost-b.cost||a.root-b.root);if(!pairs.length)return;
      const base=pairs[0].root,ascending=goal.kind==='hold-anchor';notes=ascending?[base,base+2,base+third]:[base+third,base+2,base];offsets=[.04,.04+scaled[0],.04+scaled[0]+scaled[1]];
    }else{notes=chord.notes.slice(0,2).map(n=>{while(n<48)n+=12;while(n>84)n-=12;return n;});}
    this.planNotes=notes.map((midi,i)=>({time:time+offsets[i],midi,duration:.22,sourceSample:source[Math.min(i,source.length-1)]?.sample??goal.token,chordId:chord.nodeId??null,passing:notes.length===3&&i===1,target:notes.length===3&&i===1?notes[2]:null,deadline:notes.length===3&&i===1?time+offsets[2]:null,phase,generation:goal.generation}));this.planIndex=0;
  }
  returnAnchor(time){
    if(this.planIndex<this.planNotes.length){this.onInterrupt?.(time);this.onEvent({type:'phrase-motif-cancelled',time,goalGeneration:this.goal.generation,reason:'anchor return invalidates old chord slots'});this.planNotes=[];this.planIndex=0;}
    this.commitDecision(this.goal.anchor,time,'phrase conditional return');this.goal.returned=true;
  }
  tick(time){
    const s=this.context;if(!this.outputEnabled||!s||!this.current||!this.vocal||time-this.lastActive>=2.6)return;
    if(s.unacceptedVoiced)return;
    const singing=this.fresh(time)&&s.freshAccepted,rest=time-this.lastActive>=.18&&time-this.rawVoicedTime>=.12&&!s.rawVoiced;
    if(!singing&&!rest)return;
    if(!this.goal&&(singing&&s.heldAcceptedSeconds>=.9||rest))this.begin(time,singing?'voice':'rest');
    const goal=this.goal;if(!goal)return;
    if(goal.departed&&!goal.returned&&time>=goal.returnNotBefore&&goal.anchor.pcs.includes(this.vocal.pc)&&(singing&&s.heldAcceptedSeconds-goal.startHeld>=1.2||rest))this.returnAnchor(time);
    while(this.planIndex<this.planNotes.length&&this.planNotes[this.planIndex].time<time-.001)this.planIndex++;
    const note=this.planNotes[this.planIndex];if(!note||time<note.time)return;this.planIndex++;
    if(note.generation!==goal.generation||note.chordId!==(this.current.nodeId??null)||(!note.passing&&!this.current.pcs.includes(pc(note.midi))))return;
    const velocity=Math.max(.04,Math.min(.85,this.lastRms*12));
    this.emitNote?.({type:'arranged-note',lane:'partner',phase:note.phase,time,midi:note.midi,soundingMidi:note.midi+this.offset,duration:note.duration,velocity,step:this.planIndex-1,triggerAcceptedTime:this.lastActive,singerMidi:this.vocal.midi,supportPcs:[...this.current.pcs],musicalPolicy:'phrase-return-v1',goalGeneration:goal.generation,descriptorSample:s.inputThroughSample,motifSourceSample:note.sourceSample,motifTransform:goal.kind==='hold-anchor'?'local ascending cell':'local descending cell',passing:note.passing,resolutionTarget:note.target,resolutionDeadline:note.deadline});this.lastLead=note.midi;
  }
}
