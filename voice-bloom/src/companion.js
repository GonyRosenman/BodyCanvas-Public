import { SingingCompanion, clamp } from './singing-companion.js';

// One instance per performance. All decisions use only reports already delivered.
export class Companion extends SingingCompanion {
  constructor(sampleRate) {
    super(sampleRate);
    this.chroma=new Float64Array(12);
    this.voices=Array.from({length:16},()=>({gain:0,goal:0,phase:0,role:null}));
    this.side=0;
    this.tonic=-1;
    this.tune=0;
    this.halo=new Float32Array(Math.round(sampleRate*.171));
    this.echoPos=0;
    this.palm=0;
    this.felt=0;
    this.linePan=1;
    this.replyIndex=0;
    this.replyCount=0;
    this.delay=new Float32Array(Math.round(sampleRate*.0217));
    this.ptr=0;
    this.pulse=.255;
    this.attacks=new Float64Array(12);
    this.total=0;
    this.density=.28;
    this.lastAccent=-Infinity;
    this.trough=1;
    this.noise=29;this.lastNoise=0;
    this.hit=this.kick=this.snap=0;this.drumPhase=0;
    this.kDecay=Math.exp(-19/sampleRate);
    this.sDecay=Math.exp(-29/sampleRate);
    this.hDecay=Math.exp(-64/sampleRate);
    this.energy=0;
    this.next=Infinity;
    this.motif=[1,-1,1];
    this.index=0;
    this.answering=false;
    this.lastPluck=-Infinity;
    this.lastLine=64; this.chord=null; this.change=-Infinity;
  }

  accent(t){
    // Score pulse lengths from recent accents, with a bias to the existing
    // clock. An early syllable may pull the next stroke closer, never backdate.
    const rate=this.rate;
    if(t-this.lastAccent>rate*2)this.total=0;
    this.density=.28;
    const interval=(t-this.lastAccent)/rate;
    this.density=interval>2?.28:.7*this.density+.3*clamp((.63-interval)/.39,0,1);
    this.lastAccent=t;
    this.attacks[this.total++%12]=t;
    if(this.total<3)return;
    let best=-Infinity,period=this.pulse;
    for(let ms=185;ms<=335;ms+=5){
      const step=rate*ms*.001;
      let score=-.55*Math.abs(ms*.001-this.pulse)/.05;
      for(let i=1;i<Math.min(12,this.total);i++){
        const dt=(t-this.attacks[(this.total-1-i)%12])/step;
        const beats=Math.round(dt);
        const err=Math.abs(dt-beats);
        if(beats>0)score+=Math.max(0,1-err*3)*(beats%2===0?1.12:1)/(1+.15*i);
      }
      if(score>best){best=score;period=ms*.001;}
    }
    this.pulse+=.32*(period-this.pulse);
    if(Number.isFinite(this.next)){
      const delta=(t-this.next)/(rate*this.pulse);
      const offset=delta-Math.round(delta);
      if(Math.abs(offset)<.32)this.next=Math.max(t,this.next+Math.round(.48*offset*rate*this.pulse));
    }
  }

  begin(t) {
    const elapsed=(t-this.last)/this.rate;
    if(elapsed>3){
      this.pulse=.255;
      this.chroma.fill(0);this.tonic=-1;this.tune=0;
      this.chord=null;
    } else if(elapsed>.18&&elapsed<1.3) {
      const gap=elapsed/Math.max(1,Math.round(elapsed/this.pulse));
      if(this.total<3)this.pulse=clamp(.87*this.pulse+.13*gap,.19,.32);
      if(this.note!==this.previous){
        this.motif.shift();
        this.motif.push(Math.sign(this.note-this.previous));
      }
    }
    for(let i=0;i<12;i++)this.chroma[i]*=.90;
    this.chroma[this.note%12]++;

    this.until=t+this.rate*1.35;
    if(this.next===Infinity||t-this.lastPick>.6*this.rate){
      this.next=t;
      this.index=0;
    }
    this.stage=0;
  }
  leave(t) {this.replyIndex=0;this.until=t+this.rate*1.5;}
  // Choose among six triads containing the sung pitch. No snapped scale input.
  harmonize(t,move) {
    const old=this.chord, pc=this.note%12;
    // Relative major / minor collection, weighted by the recent sung pitch classes.
    const previousKey=this.tonic;
    let top=-Infinity,mask=0;
    for(let key=0;key<12;key++){
      let total=0,bits=0;
      for(const d of [0,2,4,5,7,9,11]){
        const n=(d+key)%12;
        total+=this.chroma[n];
        bits|=1<<n;
      }
      if(key===previousKey)total+=.42;
      if(total>top){top=total;mask=bits;this.tonic=key;}
    }
    let best=-Infinity, choice;
    for(const third of [4,3])for(const degree of [0,third,7]){
      const root=(pc+12-degree)%12;
      const same=old&&root===old.root&&old.third===third;
      if(move&&same)continue;
      const notes=[root,(root+third)%12,(root+7)%12];
      let evidence=0;
      for(const n of notes)evidence+=this.chroma[n]+(top>3&&(mask&(1<<n))?.83:0);
      const fifths=old&&(root-old.root+12)%12===5;
      if(fifths)evidence+=.42;
      const bass=36+root;
      // Hold the third when a root moves to its relative minor or major.
      let inner=48+notes[1];
      if(old&&notes.includes(old.inner%12)&&old.inner%12!==root)inner=old.inner;
      if(inner-bass<5)inner+=12;
      const common=old&&old.inner===inner;
      const score=evidence+(same?1:0)+(common ? .85:0)+(degree===0 ? .48:0)
        -(old ? .055*Math.abs(bass-old.bass):0);
      if(score>best) {best=score;choice={root,third,bass,inner,notes};}
    }
    // Retire a moving note across a conflicting chord change.
    for (const v of this.voices) {
      if (v.role==='line'&&!choice.notes.includes(v.midi%12))v.goal=0;
    }
    if(!old||choice.root!==old.root||choice.third!==old.third)this.since=t;
    choice.color=choice.third===4?9:10;
    if(top>3&&!(mask&(1<<((choice.root+choice.color)%12))))choice.color=12;
    this.chord=choice;
    this.change=t;
  }
  voice(t,role,midi,gain) {
    // A semitone against a currently followed pitch is expensive for a
    // fresh attack. Prefer a close chord member and preserve bass register.
    if(this.note!==null && Math.abs((midi-this.note+126)%12-6)===1){
      let cost=Infinity,choice=midi;
      const previous=role==='bass'?this.lastBass:role==='line'?this.lastLine:null;
      for(let d=-7;d<=7;d++){
        const candidate=midi+d;
        if(candidate<33||candidate>78||!this.chord.notes.includes(candidate%12))continue;
        const distance=Math.abs((candidate-this.note+126)%12-6);
        if(distance===1||distance===6)continue;
        let score=Math.abs(d)+(previous!=null?.18*Math.abs(previous-candidate):0);
        if(distance===0&&role!=='bass')score+=2;
        for(const other of this.voices){
          if(other.goal&&other.midi===candidate)score+=other.start===t?15:1;
        }
        if(score<cost){choice=candidate;cost=score;}
      }
      midi=choice;
    }
    if(role==='bass')this.lastBass=midi;
    if(role==='line')this.lastLine=midi;
    let v=this.voices[0];
    for(const u of this.voices){
      if(u.midi===midi)u.goal=0;
      if((u.goal||u.gain)*(u.tail||0)<(v.goal||v.gain)*(v.tail||0)||u.goal===0&&u.gain<1e-6)v=u;
    }
    v.role=role;
    v.midi=midi;
    v.gain=.000001;
    v.phase=0;
    v.tail=1;
    v.goal=gain*this.drive;
    v.step=440*2**((midi+this.tune-69)/12)/this.rate;
    v.pan=role==='bass'?0:role==='inner'?((midi*7)%11-5)*.102:(this.linePan*=-1)*.42;
    v.start=t;
    v.bell=1;
    v.damp=Math.exp(-(role==='inner'?13:8)/this.rate);
    v.tine=0;
    v.tineStep=v.step*(role==='inner'?3.006:2.008);
    v.bloom=0;
    v.string=0;
    v.fast=Math.exp(-45/this.rate);
    v.spark=1;
    v.alt=v.step*(role==='inner'?1.0041:.9972);
    v.end=t+Math.round(this.rate*(role==='bass'?.53:1.02));
    v.decay=Math.exp(-(role==='bass'?2.8:role==='inner'?2.25:3.4)/this.rate);
    v.bright=.65+.45*this.brightness;
    this.onNote?.(t,midi,role,v.goal);
  }

  sequence(t){
    if(t>=this.until){this.next=Infinity;return;}
    const n=this.index%8,answer=this.note===null;
    if(!answer&&(!this.chord||n%4===0)){
      const move=this.stage<2&&t-this.last>this.rate*(this.stage+1)*.9;
      if(move)this.stage++;
      // Allow a passing sung step to settle before replacing the band.
      const age=(t-this.last)/this.rate;
      if(!this.chord||move||age>.145||this.chord.notes.includes(this.note%12))this.harmonize(t,move);
    }
    if(!this.chord){this.next=Infinity;return;}
    const {bass,third}=this.chord;
    const base=bass<41?bass+12:bass;
    const color=this.chord.color;
    const activity=this.density*clamp(1.35-(t-this.lastAccent)/this.rate,0,1);
    const busy=(.22+1.7*activity)*this.drive;
    // Different bass under shared shell. Major sixth becomes relative minor
    // seventh, minor seventh becomes relative major sixth.
    const relative=third===4?-3:3;
    const extension=color!==12&&t-this.since>this.rate*this.pulse*7.5&&((this.index>>3)%2===1);
    let foundation=bass;
    if(extension){
      foundation+=relative;
      if(foundation<34)foundation+=12;
      if(foundation>48)foundation-=12;
    }
    const resting=activity<.32;
    if(!answer||t-this.lastAccent<.56*this.rate){
      if(n===0||n===5||n===4){this.kick=.143*busy;this.drumPhase=0;}
      if(n===2||n===6)this.snap=.082*busy;
      this.hit=(n%2?.052:.033)*busy;
    }
    if(n===0||n===4||(!resting&&(n===3||n===7))){
      this.voice(t,'bass',foundation+(n===3?7:n===7?12:0),n%4?.10:.203);
    }
    if(n===0||(resting?n===4:n===3||n===6)){
      this.voice(t,'inner',base+third+12,.137);
      this.voice(t,'inner',base+color,resting?.073:.094);
      this.voice(t,'inner',base+7,.132);
    }
    if((answer&&n%4!==0)||(!answer&&(n===5||(!resting&&n===1)))){
      const order=this.motif[2]>0?[0,third,7,color]:[color,7,third,0];
      let melody=order[(n+(this.index>>3))%4];
      if(answer&&this.energy<.000025){
        if(this.replyIndex===0)this.replyCount++;
        const shape=this.replyCount%3;
        const path=shape===1?[2,1,0,1,0,2]:shape===2?[0,1,2,1,0,1]:[1,3,2,0,1,0];
        melody=[0,third,7,color][path[this.replyIndex++%6]];
      }
      if(!answer||this.energy<.000025){
        this.answering=answer;
        this.voice(t,answer?'answer':'line',base+12+melody,answer?.162:.098);
      }
    }
    this.lastPick=t;
    this.next=t+Math.round(this.rate*this.pulse*(n%2===0?1.035:.965));
    this.index++;
  }
  tick(t,input=0) {
    this.ring[this.head]=input;
    if(++this.head===this.ring.length)this.head=0;
    this.energy+=(input*input-this.energy)*500/this.rate;
    if(this.answering&&this.energy>.000025)this.silenceAnswer(t);
    if(t>=this.next)this.sequence(t);
    let bass=0,keys=0,fill=0,drums=0,side=0;
    for(const v of this.voices){
      if(t>=v.end)v.goal=0;
      if(!v.goal&&v.gain<1e-7)continue;
      v.gain+=(v.goal-v.gain)*(v.goal?290:v.role==='answer'?450:52)/this.rate;
      v.tail*=v.decay;
      v.phase=(v.phase+v.step)%1;
      const x=v.phase*2*Math.PI;
      v.bell*=v.damp;

      const env=v.gain*v.tail;
      if(v.role==='bass'){
        const a=Math.sin(x+.17*v.bell);
        bass+=env*(a+.31*Math.sin(2*x)+.24*v.bell*Math.sin(4*x));
      }else{
        v.tine=(v.tine+v.tineStep)%1;
        const tine=Math.sin(6.283185307*v.tine);
        const inner=v.role==='inner';
        const depth=(inner?.85:1.32)*v.bell*v.bright;
        const body=Math.sin(x+depth*tine);
        const pick=.34*v.bell*Math.sin(5*x+.4*tine);
        // Felt attack, coupled detuned string, then a slower bowed layer.
        v.spark*=v.fast;
        v.bloom+=(1-v.bloom)*9/this.rate;
        v.string=(v.string+v.alt)%1;
        const y=6.283185307*v.string;
        const string=Math.sin(y+.19*Math.sin(2*y))+.33*Math.sin(2*y)+.17*Math.sin(3*y);
        const bow=v.bloom*string;
        const glass=v.spark*Math.sin(7*x+.86*tine);
        const tone=env*(.72*body+.25*tine+pick+.18*Math.sin(2*x)+
          (inner?.62:.27)*bow+.33*glass+.22*Math.sin(y));
        if(inner)keys+=tone;else fill+=tone;
        side+=tone*v.pan+.09*env*(Math.sin(y)-Math.sin(x));
      }
    }
    if(this.hit+this.snap+this.kick>1e-7){
      this.noise=(Math.imul(this.noise,1664525)+1013904223)>>>0;
      const white=this.noise/2147483648-1;
      this.drumPhase+=(54+110*this.kick/.16)/this.rate;
      drums+=this.kick*Math.sin(2*Math.PI*this.drumPhase)+
        this.snap*(.63*white+.51*Math.sin(2*Math.PI*185*(t-this.lastPick)/this.rate))+
        this.hit*(white-this.lastNoise)*.46;
      this.palm+=(white-this.palm)*.27;
      this.felt+=(this.palm-this.felt)*.15;
      drums+=this.snap*.61*(this.palm-this.felt);
      side+=.11*this.hit*(white-this.lastNoise);
      this.lastNoise=white;
      this.hit*=this.hDecay;
      this.kick*=this.kDecay;
      this.snap*=this.sDecay;
    }
    const delayed=this.delay[this.ptr];
    this.delay[this.ptr]=keys+fill;
    if(++this.ptr===this.delay.length)this.ptr=0;
    const room=this.halo[this.echoPos];
    this.halo[this.echoPos]=keys+.28*room;
    if(++this.echoPos===this.halo.length)this.echoPos=0;
    keys+=.14*room;
    this.side=1.32549*(side+.21*delayed+.15*room);

    return 1.16*bass+1.20*keys+1.15*fill+1.09304*drums;
  }
}
