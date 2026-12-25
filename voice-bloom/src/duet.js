import {TonalMemory} from './tonality.js';
import {NOTE_NAMES} from './harmony.js';
const mod=n=>(n%12+12)%12;
const MAJOR=[0,2,4,5,7,9,11],MINOR=[0,2,3,5,7,8,10];
/** A singer-led companion: composition is provisional, tuning follows past voice only. */
export class SingerDuet {
  constructor({onHarmony,onTune,onEvent=()=>{},maxTuningOffset=.75}){Object.assign(this,{onHarmony,onTune,onEvent,maxTuningOffset});this.reset();}
  get tuningSlewSeconds() { return .35; }
  reset(){this.memory=new TonalMemory();this.world=null;this.current=null;this.vocal=null;this.lastActive=-Infinity;this.lastFrame=null;this.hold=0;this.offset=0;this.lastDevelop=0;this.nextEvidence=0;}
  live(time){return !!this.current&&time-this.lastActive<.18;}
  fresh(time){return this.lastFrame!==null&&time-this.lastActive<.04;}
  hear(vocal,time,voiced,center){
    if(time-this.lastActive>3&&this.vocal)this.reset();
    if(!voiced||!vocal||time-vocal.time>.001){this.lastFrame=null;if(time-this.lastActive>.35){this.hold=0;this.lastDevelop=0;}return;}
    const dt=this.lastFrame===null?0:Math.min(.03,time-this.lastFrame),changed=!this.vocal||vocal.midi!==this.vocal.midi;
    this.hold=changed?0:this.hold+dt;this.lastFrame=time;this.lastActive=time;
    this.vocal={...vocal};if(vocal.evidenceReady!==false)this.memory.observe(vocal.pc,dt);
    let offset=center-vocal.midi;offset-=12*Math.round(offset/12);offset=Math.max(-this.maxTuningOffset,Math.min(this.maxTuningOffset,offset));
    const slew = this.tuningSlewSeconds;
    this.offset=changed||slew===0?offset:this.offset+(1-Math.exp(-dt/slew))*(offset-this.offset);
    this.onTune({type:'tuning',time,semitones:this.offset,acceptedMidi:vocal.midi,centerMidi:center,newNote:changed});
    if(this.memory.world&&(!this.world||this.world.root!==this.memory.world.root||this.world.name!==this.memory.world.name)){
      this.world={...this.memory.world};this.onEvent({type:'tonal-world',time,...this.world});
    }
    if(time>=this.nextEvidence){
      this.nextEvidence=time+.5;
      this.onEvent({type:'key-evidence',time,candidates:this.memory.rank().slice(0,2),context:this.world?{root:this.world.root,name:this.world.name}:null,voicedSeconds:this.memory.total});
    }
    if(!this.current||changed)this.plan(time,false);
    else if(this.hold-this.lastDevelop>=4){this.plan(time,true);this.lastDevelop=this.hold;}
    if(changed)this.lastDevelop=0;
  }
  plan(time,develop){
    const v=this.vocal,previous=this.current?.notes??[],options=[];
    if(this.world){
      const scale=(this.world.name==='major'?MAJOR:MINOR).map(n=>mod(n+this.world.root));
      for(let i=0;i<7;i++){
        const pcs=[scale[i],scale[(i+2)%7],scale[(i+4)%7]];
        if(mod(pcs[2]-pcs[0])!==7)continue;
        if(!pcs.includes(v.pc))continue;
        const others=pcs.filter(pc=>pc!==v.pc),notes=others.map(pc=>{let n=v.midi-4;while(mod(n)!==pc)n--;return n;}).sort((a,b)=>a-b);
        if(notes.some(n=>n<33))continue;
        const quality=mod(pcs[1]-pcs[0])===3?'m':'';
        const motion=notes.reduce((sum,n,i)=>sum+Math.abs(n-(previous[i]??v.midi-12)),0);
        const repeated=this.current?.root===pcs[0];
        options.push({root:pcs[0],pcs,notes,quality,label:NOTE_NAMES[pcs[0]]+quality,score:motion+(develop&&repeated?8:0)+(!develop&&!repeated?1:0)});
      }
    }
    options.sort((a,b)=>a.score-b.score);
    // A melody alone may not establish a key. Open intervals preserve that uncertainty.
    const open=develop&&this.current?.quality==='open5'?7:5;
    const next=options[0]??{root:v.pc,pcs:[v.pc,mod(v.pc-open)],notes:[v.midi-12,v.midi-open],quality:open===5?'open5':'open4',label:NOTE_NAMES[v.pc]+' · open '+(open===5?'fifth':'fourth')};
    this.current=next;
    this.onHarmony({type:'harmony',time,initial:previous.length===0,root:next.root,quality:next.quality,label:next.label,notes:next.notes,supportPcs:next.pcs,singerSuppliesPc:v.pc,centerMidi:v.midi+this.offset,tuningSemitones:this.offset,reason:develop?'held-note development':'singer-led interval',key:this.world?NOTE_NAMES[this.world.root]+' '+this.world.name+' (context)':null});
  }
  tick(){}
}
