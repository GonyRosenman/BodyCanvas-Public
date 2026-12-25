import {GeometryComposer} from './geometry.js';
import {CHORDS} from './harmonic-graph.js';
import {NOTE_NAMES} from './harmony.js';
const mod=n=>(n%12+12)%12,clash=(n,pc)=>[1,6].includes(Math.abs(mod(n-pc+6)-6));
/** Local chord evidence is distinct from global key and from our generated notes. */
export class LocalGeometryComposer extends GeometryComposer {
  get noteDwell(){return .12;}
  reset(){super.reset();this.heard=new Float64Array(12);this.localTime=null;this.localMidi=null;this.noteVoiced=0;this.readyProcessed=false;}
  hear(vocal,time,voiced,center){
    const dt=this.localTime===null?0:Math.max(0,Math.min(.03,time-this.localTime));this.localTime=time;
    for(let i=0;i<12;i++)this.heard[i]*=Math.exp(-dt/6);
    const fresh=voiced&&vocal&&time-vocal.time<.001;
    if(fresh){
      if(vocal.midi!==this.localMidi){this.localMidi=vocal.midi;this.noteVoiced=0;this.readyProcessed=false;}
      if(vocal.evidenceReady!==false)this.heard[vocal.pc]+=dt;
      else this.readyProcessed=false;
      this.noteVoiced+=dt;
    }else if(time-this.lastActive>.35){this.noteVoiced=0;this.readyProcessed=false;}
    super.hear(vocal,time,voiced,center);
    // The third heard pitch matures after its onset callback. Re-evaluate at
    // that actual voiced threshold, not the next note or a four-second timer.
    if(fresh&&vocal.evidenceReady!==false&&!this.world&&!this.readyProcessed&&this.noteVoiced>=this.noteDwell&&this.heard[vocal.pc]>=.12){this.readyProcessed=true;this.plan(time,false);}
  }
  candidates(){
    if(this.world)return super.candidates();
    return CHORDS.filter(c=>c.pcs.includes(this.vocal.pc)&&c.pcs.every(pc=>this.heard[pc]>=.12));
  }
  plan(time,develop){
    if(this.world||!this.current)return super.plan(time,develop);
    if(this.noteVoiced<this.noteDwell)return; // Existing per-voice conflict relief remains immediate.
    if(this.candidates().length)return super.plan(time,develop);
    if(develop)return;
    const old=this.current,pc=this.vocal.pc;
    if(old.nodeId===undefined&&old.notes.every(n=>!clash(n,pc))){
      const notes=old.notes.map(n=>{while(n>this.vocal.midi-3)n-=12;return n;}).sort((a,b)=>a-b);
      const pcs=[...new Set([...notes.map(mod),pc])];
      // Keep the open anchor; the singer may supply an extra consonant tone.
      // Generated tones never enter heard[] or create a supposed key.
      const changedPcs=JSON.stringify([...pcs].sort((a,b)=>a-b))!==JSON.stringify([...old.pcs].sort((a,b)=>a-b));
      if(JSON.stringify(notes)!==JSON.stringify(old.notes)||changedPcs)this.commit({...old,notes,pcs,label:NOTE_NAMES[old.root]+' · open anchor'},time,false);
      return;
    }
    // A persistent incompatible center may choose a new sparse foundation.
    const notes=[this.vocal.midi-12,this.vocal.midi-5];
    this.commit({root:pc,quality:'open5',pcs:[pc,mod(pc-5)],notes,label:NOTE_NAMES[pc]+' · open fifth'},time,false);
  }
  commit(next,time,develop){
    const localEvidence=this.world?null:{pcs:[...this.heard].flatMap((seconds,pc)=>seconds>=.12?[pc]:[]),requiredVoicedSeconds:.12,globalKeyUnknown:true};
    super.commit(next,time,develop,{localEvidence});
  }
}
