import {SingerDuet} from './duet.js';
import {CHORDS,relationship,registeredVoicing,voiceMotion} from './harmonic-graph.js';
import {NOTE_NAMES} from './harmony.js';
const mod=n=>(n%12+12)%12,MAJOR=[0,2,4,5,7,9,11],MINOR=[0,2,3,5,7,8,10];
/** Explicit common-tone adjacency controls composition; registered motion chooses its realization. */
export class GeometryComposer extends SingerDuet {
  reset(){super.reset();this.visited=new Set();}
  hear(vocal,time,voiced,center){
    if(voiced&&vocal&&time-vocal.time<.001&&this.vocal?.midi!==vocal.midi){
      this.visited=new Set(this.current?.nodeId===undefined?[]:[this.current.nodeId]);
    }
    if(time-this.lastActive>.35)this.visited=new Set(this.current?.nodeId===undefined?[]:[this.current.nodeId]);
    super.hear(vocal,time,voiced,center);
  }
  candidates(){
    const scale=this.world?(this.world.name==='major'?MAJOR:MINOR).map(pc=>mod(pc+this.world.root)):null;
    return scale?CHORDS.filter(c=>c.pcs.includes(this.vocal.pc)&&c.pcs.every(pc=>scale.includes(pc))):[];
  }
  plan(time,develop){
    const v=this.vocal,previous=this.current,old=previous?.notes??[],from=CHORDS[previous?.nodeId];
    const candidates=this.candidates();
    const eligible=candidates.flatMap(chord=>{
      const edge=from?relationship(from,chord):null;
      if(develop&&(!edge||chord.id===from.id||this.visited.has(chord.id)))return [];
      const voicing=registeredVoicing(chord,v.midi,old);if(!voicing)return [];
      return [{chord,edge,...voicing,priority:from?.id===chord.id?0:edge?1:2}];
    });
    // Staying in a compatible chord is preferred on a role handoff. Otherwise
    // try an actual neighbor before explicitly re-anchoring to a different region.
    eligible.sort((a,b)=>a.priority-b.priority||a.cost-b.cost||a.chord.id-b.chord.id);
    if(develop&&!eligible.length)return;
    const choice=eligible[0];let next;
    if(choice)next={...choice.chord,nodeId:choice.chord.id,notes:choice.notes};
    else{
      if(develop)return; // One pitch cannot establish a major/minor graph node.
      next={root:v.pc,quality:'open5',pcs:[v.pc,mod(v.pc-5)],notes:[v.midi-12,v.midi-5],label:NOTE_NAMES[v.pc]+' · open fifth'};
    }
    this.commit(next,time,develop);
  }
  commit(next,time,develop,extra={}){
    const v=this.vocal,previous=this.current,old=previous?.notes??[],from=CHORDS[previous?.nodeId];
    const to=CHORDS[next.nodeId],same=from&&to&&from.id===to.id,edge=from&&to?relationship(from,to):null;
    const motion=voiceMotion(old,next.notes),kind=!previous?'opening':same?'support revoice':edge?edge.kind:to?'re-anchor':'open foundation';
    const geometry={kind,from:from?.id??null,to:to?.id??null,fromLabel:previous?.label??null,toLabel:next.label,commonPcs:edge?.commonPcs??[],previousNotes:old,notes:next.notes,...motion,singerMidi:v.midi,nominalMidi:true,reason:develop?'unused compatible common-tone neighbor':same?'same chord, singer changes support role':edge?'compatible adjacent chord':'no compatible adjacent node; provisional foundation or re-anchor',...extra};
    this.current=next;if(to)this.visited.add(to.id);
    this.onHarmony({type:'harmony',time,initial:previous===null,root:next.root,quality:next.quality,label:next.label,notes:next.notes,supportPcs:next.pcs,singerSuppliesPc:v.pc,centerMidi:v.midi+this.offset,tuningSemitones:this.offset,reason:develop?'geometric held development':'singer-led geometric support',geometry,key:this.world?NOTE_NAMES[this.world.root]+' '+this.world.name+' (context)':null});
  }
}
