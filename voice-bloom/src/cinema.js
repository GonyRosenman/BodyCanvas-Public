import {Score} from './score.js';
// Per-take circular history. Only voiced, stable past windows can seed the choir.
const tau=2*Math.PI, limit=x=>Math.max(0,Math.min(1,x));
export class Cinema {
  constructor(rate,style='original') {
    this.score=style==='lantern'||style==='tide'?new Score(style,rate,0):null;
    this.strings=Array.from({length:24},()=>({amp:0,phase:0,speed:0,off:true,age:0,m:0}));
    this.part=0;this.bed=1;this.bedGoal=1;
    this.r=rate;
    this.buf=new Float32Array(Math.ceil(2.5*rate));
    this.grains=Array.from({length:16},()=>({age:1,len:1,pos:0,speed:1,gain:0,pan:0}));
    this.intervals=new Float64Array(3).fill(.26);
    this.seed=this.last=this.hit=this.phrase=-Infinity;
    this.fast=this.slow=this.count=this.beat=this.index=this.next=this.scatter=0;
    this.arc=this.swell=this.gate=this.low=this.env=this.ph=this.freq=this.level=0;
    this.armed=true;
    this.captures=this.steps=this.phrases=0;
  }
  process(d,t,x,mid) {
    const r=this.r, b=this.buf, c=d.chord;
    b[t%b.length]=x;
    this.fast+=(x*x-this.fast)*220/r;
    this.slow+=(this.fast-this.slow)*11/r;
    const live=c && d.note!==null && t-d.lastVoice<.075*r;
    if(this.fast<this.slow*.82) this.armed=true;
    if(live) {
      const gap=(t-this.last)/r;
      if(gap>.26) {
        if(gap>3.8) {
          if(this.score && this.score.at>=0)this.score=new Score(this.score.baseStyle,r,this.score.epoch+1);
          this.phrases=this.count=this.beat=0;
          this.intervals.fill(.26);
          this.hit=-Infinity;
        }
        this.phrase=t;
        this.phrases++;
        this.next=t;
        this.armed=true;
      }
      this.last=t;
      if(this.armed && this.fast>Math.max(.000016,1.38*this.slow) && t-this.hit>.14*r) {
        const span=(t-this.hit)/r;
        if(span<=.75) this.intervals[this.count++%3]=span;
        this.hit=t;
        this.armed=false;
      }
      if(t-d.anchor>.11*r && d.note===d.confirmed && t-this.seed>.105*r &&
          this.slow>.000025 && this.fast>.28*this.slow) {
        this.seed=t;
        this.pitch=d.note;
        this.norm=Math.min(12,.09/Math.sqrt(this.slow));
        this.captures++;
      }
    }
    const age=(t-this.last)/r, hold=(t-this.phrase)/r;
    // Build through three phrases, then leave one exposed entrance.
    const reveal=this.phrases%4===0 && hold<.72;
    const intensity=limit(.21+.22*((this.phrases+3)%4)+.29*Math.min(2,hold));
    this.arc+=((reveal?0:intensity)-this.arc)*9/r;
    this.gate+=((reveal?.07:1)-this.gate)*24/r;
    const duck=1-.60*limit(this.fast*1150);
    if(c && age<.86 && t>=this.next) {
      const k=this.beat++%6;
      if(this.score){
        const cue=this.score.decide(t,this.phrases,c,d.note,age>.115,hold>.56,this.intervals[0]+this.intervals[1]+this.intervals[2]<.64);
        if(cue){
          this.bedGoal=cue.bed;
          if(cue.midi!==null){
            const v=this.strings[this.part++%24];
            v.m=cue.midi;
            v.speed=440*2**((v.m-69)/12)/r;
            v.phase=v.age=0;v.off=false;v.amp=cue.level*(cue.rest?.79:.55);
            v.bright=cue.bright;v.rest=cue.rest;
            v.pan=this.part%2?.29:-.29;
          }
        }
      }
      let m=k===0||k===3?c.bass+12:k===2||k===5?c.top:c.low;
      if(d.note!=null && Math.abs(m-d.note)<=2) m=c.bass;
      this.freq=440*2**((m-69)/12);
      this.level=(k===0?1:k%2?.56:.78)*(.65+.35*limit(hold));
      this.env*=.96;
      const span=this.intervals[k%3];
      this.next=t+Math.round(r*(span>.38?span*.5:span));
      this.steps++;
    }
    this.ph=(this.ph+this.freq/r)%1;
    this.env+=(this.level-this.env)*510/r;
    this.level*=1-13/r;
    const wave=Math.sin(tau*this.ph+.85*this.env*Math.sin(2*tau*this.ph))+.35*(2*this.ph-1);
    this.low+=(wave-this.low)*Math.min(.85,(2900+17500*limit(this.slow*240)*this.env)/r);
    if(c && t-this.seed<1.23*r && age<1.16 && t>=this.scatter) {
      const j=this.index++, g=this.grains[j%16];
      let m=j%2?c.low:c.top;
      if(d.note!==null && Math.abs(m-d.note)<3) m=c.bass+12;
      while(m-this.pitch>8) m-=12;
      while(m-this.pitch< -15) m+=12;
      g.speed=2**((m-this.pitch+(j%2?.024:-.024))/12);
      g.len=Math.floor(.078*r/g.speed);
      // Phase-align overlapping grains of the same part on the last stable vowel.
      const period=r/(440*2**((this.pitch-69)/12));
      const offset=(t*g.speed)%period;
      const start=this.seed-Math.ceil(.084*r);
      let zero=start;
      for(let a=start;a>start-Math.min(.021*r,1.25*period);a--){
        if(b[(a+b.length)%b.length]>=0 && b[(a-1+b.length)%b.length]<0){zero=a;break;}
      }
      g.pos=(zero+offset-period+b.length)%b.length;
      g.age=0;
      g.gain=this.norm*g.speed*.235;
      g.pan=j%2?-.48:.48;
      this.scatter=t+Math.round(.013*r);
    }
    let choir=0,wide=0;
    for(let i=0;i<16;i++) {
      const g=this.grains[i];
      if(g.age>=g.len) continue;
      const a=Math.floor(g.pos), f=g.pos-a;
      const y=(b[a]+f*(b[(a+1)%b.length]-b[a]))*g.gain*(1-Math.cos(tau*g.age++/g.len));
      choir+=y;
      wide+=y*g.pan;
      g.pos+=g.speed;
      if(g.pos>=b.length) g.pos-=b.length;
    }
    this.swell+=(limit(1.23-age)*this.arc-this.swell)*14/r;
    const air=this.swell*duck*.93;
    const base=this.gate*(.74-.26*this.arc);
    if(this.score){
      let line=0,side=0;
      this.bed+=(this.bedGoal-this.bed)*12/r;
      for(const v of this.strings){
        if(v.amp<.00001)continue;
        if(!c||!c.notes.includes(v.m%12)||(live&&(v.rest||Math.abs(d.note-v.m)<3||(Math.abs(d.note-v.m)%12===1||Math.abs(d.note-v.m)%12===11)))||age>1.12)v.off=true;
        v.age+=1/r;
        v.phase=(v.phase+v.speed)%1;
        const w=tau*v.phase;
        const attack=limit(v.age*(v.bright?160:14));
        const y=v.amp*attack*(Math.sin(w+v.amp*(v.bright?3.5:.75)*Math.sin(2*w))+
          .22*Math.sin(2*w+.19*v.age)+.15*Math.sin(3*w));
        v.amp*=1-(v.off?440:v.bright?7:3.5)/r;
        line+=y;
        side+=y*v.pan;
      }
      const front=this.gate*(.43+.57*duck);
      d.side=base*d.side+air*wide*this.bed+front*side;
      return base*mid+air*this.bed*.36*Math.tanh(choir/.36)+front*line+this.gate*duck*.03*this.env*this.low;
    }
    d.side=base*d.side+air*wide;
    return base*mid+air*.36*Math.tanh(choir/.36)+this.gate*duck*.139*this.env*this.low;
  }
}
