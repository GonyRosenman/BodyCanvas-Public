import {InstrumentComposer} from './instrument.js';
import {GestureAnalyzer} from './gesture.js';
const mod=n=>(n%12+12)%12,clash=(a,b)=>[1,6].includes(Math.abs(mod(a-b+6)-6));
const OFFSETS=[6,10,4,-4,7,3,11,2],RHYTHM=[.48,.64,.40,.56];
/** One melodic musician across singing and rests; no second reply layer. */
export class MelodicPartner extends InstrumentComposer {
  constructor({sampleRate,...options}){super(options);this.gesture=new GestureAnalyzer(sampleRate);this.emitNote=this.onNote;this.onNote=e=>this.play(e.time,'rest',e.triggerAcceptedTime);}
  reset(){super.reset();this.gesture?.reset();this.context=null;this.replyMotif=[];this.nextLead=Infinity;this.phraseStep=0;this.lastPartnerMidi=null;this.partnerRms=0;}
  prepareContext(frame){this.context=this.gesture.observe(frame);}
  answerOffsets(){
    const source=this.context?.motif.slice(-4)??[];
    if(source.length<2){this.replyMotif=[];return super.answerOffsets();}
    // Echo the accepted contour, not every pitch frame. Resolve these targets
    // against the actual supported harmony only when each reply is admitted.
    const first=source[0].midi,gaps=source.slice(0,-1).map(n=>Math.max(.24,n.duration)),total=gaps.reduce((s,v)=>s+v,0),scale=Math.min(1,1.68/total);let offset=.32;
    this.replyMotif=source.map((n,i)=>{const plan={...n,sourceDuration:n.duration,targetMidi:this.vocal.midi+7+n.midi-first,offset,duration:Math.max(.16,Math.min(.38,n.duration*.65))};offset+=(gaps[i]??0)*scale;return plan;});
    return this.replyMotif.map(n=>n.offset);
  }
  hear(vocal,time,voiced,center){
    const fresh=voiced&&vocal&&time-vocal.time<.001,reentry=fresh&&(time-this.lastActive>.18||vocal.midi!==this.vocal?.midi);
    super.hear(vocal,time,voiced,center);
    if(fresh){
      this.partnerRms=reentry||this.partnerRms===0?(vocal.rms??0):Math.max(vocal.rms??0,this.partnerRms*Math.exp(-.02/.25));
      if(reentry){this.nextLead=time+.04;this.phraseStep=0;this.replyMotif=[];}
    }
  }
  play(time,phase,triggerAcceptedTime=this.triggerTime){
    if(!this.current||!this.vocal)return false;
    const echo=phase==='rest'?this.replyMotif[this.answerStep]:null;
    const v=this.vocal,pcs=this.current.pcs.filter(pc=>!clash(pc,v.pc));
    // Most voiced gestures answer with another chord member. A periodic
    // octave resolution may use the sung class, never the exact sung MIDI.
    const other=pcs.filter(pc=>pc!==v.pc),allowSinger=phase==='rest'||this.phraseStep%3===1||!other.length;
    const allowed=allowSinger?pcs:other,candidates=[];
    for(let midi=Math.max(48,v.midi-7);midi<=Math.min(84,v.midi+12);midi++){
      if(midi===v.midi||!allowed.includes(mod(midi)))continue;
      const motion=this.lastPartnerMidi===null?0:Math.abs(midi-this.lastPartnerMidi);
      const target=echo?.targetMidi??v.midi+OFFSETS[this.phraseStep%OFFSETS.length];
      candidates.push({midi,motion,cost:Math.abs(midi-target)+motion*.35+(!echo&&midi===this.lastPartnerMidi?6:0)});
    }
    const nearby=candidates.filter(c=>c.motion<=7),compatible=nearby.length?nearby:candidates;
    const alternatives=compatible.filter(c=>c.midi!==this.lastPartnerMidi),pool=echo?compatible:alternatives.length?alternatives:compatible;
    pool.sort((a,b)=>a.cost-b.cost||a.midi-b.midi);if(!pool.length)return false;
    const midi=pool[0].midi,velocity=Math.max(.04,Math.min(.85,this.partnerRms*12));
    this.emitNote?.({type:'arranged-note',lane:'partner',phase,time,midi,soundingMidi:midi+this.offset,duration:phase==='voice'?.34:echo?.duration??.40,velocity,step:this.phraseStep,triggerAcceptedTime,singerMidi:v.midi,supportPcs:[...this.current.pcs],...(echo?{motifTransform:'source-contour echo',motifSourceSample:echo.sample,motifSourceMidi:echo.midi,motifSourceDuration:echo.sourceDuration,motifInterval:echo.interval,motifTargetMidi:echo.targetMidi}: {})});
    this.lastPartnerMidi=midi;this.phraseStep++;return true;
  }
  tick(time){
    super.tick(time);
    if(time<this.nextLead||!this.fresh(time))return;
    const played=this.play(time,'voice');
    this.nextLead=time+(played?RHYTHM[(this.phraseStep-1)%RHYTHM.length]:.02);
  }
}
