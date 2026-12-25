import {LocalGeometryComposer} from './local-geometry.js';
/** Vocal key-up answers from past harmony; only fresh singing changes inference. */
export class InstrumentComposer extends LocalGeometryComposer {
  constructor({onNote,onInterrupt,...options}){super(options);this.onNote=onNote;this.onInterrupt=onInterrupt;}
  reset(){super.reset();this.answering=false;this.answerStep=0;this.nextAnswer=Infinity;this.replyOffsets=[];this.lastRms=0;this.triggerTime=-Infinity;this.rawVoicedTime=-Infinity;this.fastPlanned=false;}
  get noteDwell(){return .04;}
  hear(vocal,time,voiced,center){
    const fresh=voiced&&vocal&&time-vocal.time<.001;
    if(fresh){
      const reentry=time-this.lastActive>.18,changed=vocal.midi!==this.vocal?.midi;
      if(reentry||changed){
        this.onInterrupt?.(time);this.fastPlanned=false;
        if(this.answering)this.onEvent({type:'response-state',time,active:false,reason:'fresh singing takes over'});
      }
      this.answering=false;this.answerStep=0;this.nextAnswer=Infinity;
    }
    super.hear(vocal,time,voiced,center);
    if(voiced)this.rawVoicedTime=time;
    if(fresh){this.lastRms=vocal.rms??0;this.triggerTime=time;}
    if(fresh&&!this.fastPlanned&&this.noteVoiced>=this.noteDwell){this.fastPlanned=true;this.plan(time,false);}
  }
  responseGain(time){
    const age=time-this.lastActive;
    if(!this.current||age<0||age>=2.6)return 0;
    return age<.18?1:Math.exp(-(age-.18)/1.8)*Math.min(1,(2.6-age)/.4);
  }
  live(time){return this.responseGain(time)>0;}
  answerOffsets(){return [.32,.92,1.52,2.12];}
  tick(time){
    const age=time-this.lastActive;
    if(!this.current||age<.18)return;
    if(age>=2.6){
      if(this.answering){this.answering=false;this.onEvent({type:'response-state',time,active:false,reason:'bounded answer ended'});}
      return;
    }
    if(time-this.rawVoicedTime<.12)return; // Do not start old replies during a pending voiced transition.
    if(!this.answering){
      this.answering=true;this.answerStep=0;this.replyOffsets=this.answerOffsets();this.nextAnswer=this.lastActive+this.replyOffsets[0];
      this.onEvent({type:'response-state',time,active:true,until:this.lastActive+2.6,triggerAcceptedTime:this.triggerTime,reason:'answer from last committed harmony'});
    }
    // Pending raw voiced input may have withheld earlier slots. Skip them;
    // never dump a backlog as sample-adjacent attacks after the gate opens.
    while(this.answerStep<this.replyOffsets.length&&this.nextAnswer<time-.001){this.answerStep++;this.nextAnswer=this.lastActive+(this.replyOffsets[this.answerStep]??Infinity);}
    if(this.answerStep>=this.replyOffsets.length||time<this.nextAnswer)return;
    const pool=this.current.notes.map(n=>{while(n<48)n+=12;while(n>76)n-=12;return n;});
    const figure=[0,1,1,0],midi=pool[figure[this.answerStep]%pool.length];
    this.onNote?.({type:'arranged-note',lane:'response',time,midi,soundingMidi:midi+this.offset,duration:.24,velocity:.26,step:this.answerStep,triggerAcceptedTime:this.triggerTime,supportPcs:[...this.current.pcs]});
    this.answerStep++;this.nextAnswer=this.lastActive+(this.replyOffsets[this.answerStep]??Infinity);
  }
}
