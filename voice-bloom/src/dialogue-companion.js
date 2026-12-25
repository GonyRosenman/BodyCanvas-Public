import { SingingCompanion, clamp } from './singing-companion.js';

// One instance per performance. All decisions use only reports already delivered.
export class DialogueCompanion extends SingingCompanion {
  constructor(sampleRate) {
    super(sampleRate);
    this.chroma=new Float64Array(12);
    this.voices=Array.from({length:16},()=>({gain:0,goal:0,phase:0,role:null}));
    this.side=0;
    this.tonic=-1;
    this.tune=0;
    this.halo=new Float32Array(Math.round(sampleRate*.171));
    this.echoPos=0;
    this.linePan=1;
    this.replyIndex=0;
    this.delay=new Float32Array(Math.round(sampleRate*.0217));
    this.ptr=0;
    this.pulse=.255;
    this.attacks=new Float64Array(12);
    this.total=0;
    this.lastAccent=-Infinity;
    this.trough=1;
    this.energy=0;
    this.next=Infinity;
    this.answering=false;
    this.lastLine=64; this.chord=null; this.change=-Infinity;
  }

  accent(t){
    // Score pulse lengths from recent accents, with a bias to the existing
    // clock. An early syllable may pull the next stroke closer, never backdate.
    const rate=this.rate;
    if(t-this.lastAccent>rate*2)this.total=0;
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
    if(this.note===null || this.stage!==2)return;
    if(Number.isFinite(this.next)){
      const delta=(t-this.next)/(rate*this.pulse);
      const offset=delta-Math.round(delta);
      if(Math.abs(offset)<.32)this.next=Math.max(t,this.next+Math.round(.48*offset*rate*this.pulse));
    }
  }

  // Collect the contour and duration of the singer's last distinct plateaux.
  begin(t) {
    const dt=(t-this.last)/this.rate;
    if(dt>3.5){
      this.phrase=[];this.chroma.fill(0);this.chord=null;
      this.pulse=.28;this.tune=0;this.tonic=-1;this.turn=0;
      this.lastLine=63;
    }
    if(dt>.13&&dt<1.1){
      this.pulse=clamp(.72*this.pulse+.28*dt/Math.max(1,Math.round(dt/this.pulse)),.19,.39);
    }
    for(let i=0;i<12;i++)this.chroma[i]*=.88;
    this.chroma[this.note%12]+=1;
    if(this.phrase.length&&dt<1.35)this.phrase.at(-1).beats=clamp(Math.round(dt/this.pulse),1,3);
    if(this.phrase.length===5)this.phrase.shift();
    this.phrase.push({m:this.note,beats:1});
    this.stage=0;
    this.replyIndex=0;
    if(!this.chord||t-this.change>.36*this.rate||this.wasRest)this.next=t;
    else this.next=Math.min(this.next,this.change+Math.round(.36*this.rate));
    this.reopen=this.wasRest;this.wasRest=false;
    this.until=t+this.rate*1.5;
  }
  leave(t){
    this.replyIndex=0;
    this.wasRest=true;
    this.turn++;
    this.until=t+this.rate*1.4;
    this.next=t+Math.round(.048*this.rate);
  }

  // Every candidate contains the vocal as root, third, fifth or extension.
  // Compare functional motion and voice leading in the same search.
  choose(t,move){
    const old=this.chord;
    let weight=-Infinity,scale=0,key=0;
    for(let k=0;k<12;k++){
      let mask=0,total=0;
      for(const d of [0,2,4,5,7,9,11]){
        const pc=(k+d)%12;
        mask|=1<<pc;total+=this.chroma[pc];
      }
      if(k===this.tonic)total+=.27;
      if(total>weight){weight=total;scale=mask;key=k;}
    }
    this.tonic=key;
    const pc=this.note%12;
    let best=-Infinity,pick;
    const direction=Math.sign(this.note-(this.phrase.at(-2)?.m??this.note));
    for(const form of [[0,4,7,9],[0,3,7,10],[0,4,7,10],[0,2,7,9],[0,3,7,14]]){
      for(const d of form){
        const root=(pc+24-d)%12;
        const notes=form.map(i=>(root+i)%12);
        if(notes.some(n=>Math.abs((n-pc+18)%12-6)===1))continue;
        const same=old&&old.root===root;
        if(move&&same)continue;
        const bass=36+root-(root>=10?12:0);
        const fifth=old&&(root-old.root+12)%12===5;
        const relative=old&&[3,9].includes((root-old.root+12)%12);
        let score=(d===0?1.8:d===form[1]?1.1:d===7?.8:0)
          +(same?1.3:fifth?1.45:relative?1:0);
        if(!old&&d!==0)continue;
        if(old)score-=.11*Math.abs(old.bass-bass);
        for(const n of notes){
          score+=Math.min(2,this.chroma[n])*.34;
          if(weight>2.1&&!(scale&(1<<n)))score-=1.45;
        }
        if(form[1]===2)score+=weight<2.1?1:-.6;
        for(let low=48;low<=60;low++){
          if(!notes.includes(low%12)||low%12===pc||low-bass<7)continue;
          for(let top=low+3;top<=Math.min(low+12,69);top++){
            if(!notes.includes(top%12)||top%12===pc||top-low===6||top-low===12)continue;
            let q=score-.075*Math.abs(top-62)-.06*Math.abs(low-53);
            if(![low%12,top%12,pc].includes(notes[1]))q-=1.25;
            if([low%12,top%12].includes(root))q-=.38;
            if(old){
              const a=low-old.low,b=top-old.top;
              q-=.14*(Math.abs(a)+Math.abs(b));
              if(!a||!b)q+=.55;
              if(direction*b<0)q+=.7;
              if(!a&&!b&&same&&old.pc===pc)q-=1;
              if((top-bass)%12===7&&(old.top-old.bass)%12===7&&b*(bass-old.bass)>0)q-=2;
            }
            if(q>best){best=q;pick={notes,root,bass,low,top,pc};}
          }
        }
      }
    }
    return pick;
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
    v.end=t+Math.round(this.rate*(role==='bass'?.85:role==='inner'?1.46:.71));
    v.decay=Math.exp(-(role==='bass'?2.4:role==='inner'?1.62:3.1)/this.rate);
    v.bright=.65+.45*this.brightness;
    this.onNote?.(t,midi,role,v.goal);
  }

  sequence(t){
    if(t>=this.until){this.next=Infinity;return;}
    const r=this.rate;
    if(this.note===null){
      if(!this.chord||this.replyIndex>=3){this.next=Infinity;return;}
      if(this.energy>.000025){this.next=t+Math.round(.025*r);return;}
      const i=this.replyIndex++,p=this.phrase;
      const cur=p[Math.max(0,p.length-3+i)]??p.at(-1);
      const before=p[Math.max(0,p.length-4+i)]??cur;
      const gap=cur.m-before.m;
      const target=i===0?this.chord.top+3:
        this.lastLine+(gap?clamp(gap,-5,5)*(this.turn%2?1:-1):i===1?3:-4);
      let winner=-Infinity,m=60;
      for(let a=54;a<=74;a++){
        const consonant=this.chord.notes.includes(a%12);
        if(!consonant)continue;
        let score=-Math.abs(a-target)-.27*Math.abs(a-this.lastLine);
        if(a===this.lastLine)score-=6;
        if(i===2&&(a%12===this.chord.root||a%12===this.chord.pc))score+=2;
        if(score>winner){winner=score;m=a;}
      }
      this.lastLine=m;
      this.answering=true;
      this.voice(t,'answer',m,[.176,.139,.119][i]);
      this.next=t+Math.round(this.pulse*r*(i===0?.86:1.08)*cur.beats);
      return;
    }
    const age=(t-this.last)/r;
    const move=age>.82&&this.stage===1;
    const old=this.chord;
    if(!this.stage||move){
      const next=this.choose(t,move);
      this.chord=next;
      for(const v of this.voices)if(!next.notes.includes(v.midi%12))v.goal=0;
      this.change=t;
      const first=!old||this.reopen;
      this.reopen=false;
      if(first||next.bass!==old.bass||t-this.bassAt>r*1.32){
        this.voice(t,'bass',next.bass,move?.126:.171);
        this.bassAt=t;
      }
      if(first||old.low!==next.low||!this.voices.some(v=>v.goal&&v.midi===next.low))
        this.voice(t,'inner',next.low,.135);
      if(first||old.top!==next.top||!this.voices.some(v=>v.goal&&v.midi===next.top))
        this.voice(t,'inner',next.top,.145);
      this.stage=move?2:1;
      this.next=t+Math.round(r*this.pulse*(move?1.5:1));
      return;
    }
    if(this.stage===1){
      if(age>.16&&this.energy>.000025){
        const soprano=old.top;
        const prev=this.phrase.at(-2);
        const descending=prev&&this.note>prev.m;
        const target=soprano+(descending?-4:4);
        let m=soprano,cost=Infinity;
        for(let a=53;a<=73;a++){
          if(!old.notes.includes(a%12)||a%12===old.pc||a===old.low||a===soprano)continue;
          const dist=Math.abs(a-target)+.24*Math.abs(a-this.lastLine);
          if(dist<cost){cost=dist;m=a;}
        }
        if(m!==soprano)this.voice(t,'line',m,.114);
      }
      this.next=Math.max(t+1,this.last+Math.ceil(.84*r));
    }else{
      // A held pitch gets one reharmonization then a descending countermelody.
      if(this.stage<5){
        const key=[old.top,old.low,old.bass+12][this.stage-2];
        this.voice(t,'line',key,.12-.012*(this.stage-2));
        this.stage++;
      }
      this.next=t+Math.round(this.pulse*r*1.6);
    }
  }
  tick(t,input=0) {
    this.ring[this.head]=input;
    if(++this.head===this.ring.length)this.head=0;
    this.energy+=(input*input-this.energy)*500/this.rate;
    if(this.answering&&this.energy>.000025)this.silenceAnswer(t);
    if(t>=this.next)this.sequence(t);
    let bass=0,keys=0,fill=0,side=0;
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
        if(inner)keys+=tone;
        else fill+=.55*tone+.61*env*(Math.sin(x+.37*Math.sin(y))+ .39*Math.sin(2*x+.58*v.bloom)+.11*Math.sin(4*x));
        side+=tone*v.pan+.09*env*(Math.sin(y)-Math.sin(x));
      }
    }
    const delayed=this.delay[this.ptr];
    this.delay[this.ptr]=keys+fill;
    if(++this.ptr===this.delay.length)this.ptr=0;
    const room=this.halo[this.echoPos];
    this.halo[this.echoPos]=keys+.28*room;
    if(++this.echoPos===this.halo.length)this.echoPos=0;
    keys+=.14*room;
    this.side=1.32549*(side+.21*delayed+.15*room);

    return 1.16*bass+1.20*keys+1.15*fill;
  }
}
