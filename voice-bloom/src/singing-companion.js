export const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

// Shared causal singer observation, independent of the arrangement.
export class SingingCompanion {
  constructor(sampleRate) {
    this.rate=sampleRate;
    this.note=this.raw=this.center=this.previous=null;
    this.run=this.gap=0;
    this.contour=new Float64Array(21);
    this.count=0;
    this.bandHit=-Infinity;
    this.ring=new Float32Array(Math.ceil(sampleRate*.08));
    this.head=0;
    this.last=-Infinity;
  }

  // Test octave alternatives on the same past waveform. Only an established
  // lower note can challenge a proposed octave jump. Odd partials break
  // repetition at the short period but recur at the full period.
  lowerPeriod(raw,t) {
    const lag=this.rate/(440*2**((raw-69)/12));
    const buf=this.ring, len=buf.length;
    const span=Math.round(.04*this.rate);
    let one=0,two=0,total=0;
    for(let i=1;i<=span;i+=4){
      const j=this.head-i+len;
      const x=buf[j%len];
      const p=j-lag,q=j-2*lag;
      const a=Math.floor(p),b=Math.floor(q);
      const y=buf[a%len]+(p-a)*(buf[(a+1)%len]-buf[a%len]);
      const z=buf[b%len]+(q-b)*(buf[(b+1)%len]-buf[b%len]);
      one+=(x-y)**2;
      two+=(x-z)**2;
      total+=x*x;
    }
    if(one>.002*total&&two<.35*one)return true;
    // Nearby uncorrelated noise can mask both lag differences. Check the
    // first and third partial of the established lower note independently.
    const omega=Math.PI/lag;
    const size=Math.floor(this.rate*.048);
    if(omega*size<2*Math.PI*5)return false;
    const low=this.band(omega,size),third=this.band(3*omega,size);
    const main=this.band(2*omega,size);
    const match=Math.min(low,third)>.00014*main && low+third>.00085*main;
    const confirmed=match&&t-this.bandHit<.03*this.rate;
    this.bandHit=match?t:-Infinity;
    return confirmed;
  }

  band(omega,size){
    const c=2*Math.cos(omega),w=2*Math.cos(2*Math.PI/size);
    let x=0,y=0,p=1,q=w/2;
    const buf=this.ring;
    for(let i=0;i<size;i++){
      const value=buf[(this.head+buf.length-1-i)%buf.length];
      const next=(1-p)*value+c*x-y;
      y=x;x=next;
      const f=w*p-q;
      q=p;p=f;
    }
    return x*x+y*y-c*x*y;
  }

  observe(t,raw,accepted,confidence,rms) {
    this.raw=raw;
    this.trough=Math.min(rms,this.trough+.0004);
    if(rms>.008&&rms>this.trough*1.8&&t-this.lastAccent>.155*this.rate){
      this.accent(t);
      this.trough=rms;
    }
    if (!Number.isFinite(raw)||raw<35||raw>95||!(confidence>=.84&&rms>=.006)) {
      this.count=this.run=0;
      if (++this.gap===4 && this.note!==null) {
        this.leave(t);
        this.note=this.center=null;
      }
      return;
    }
    this.silenceAnswer(t);
    this.gap=0;
    this.power=rms;
    this.level=this.level==null?rms:this.level+(rms-this.level)*(rms>this.level?.12:.028);
    this.drive=clamp(this.level/.068,.29,1.35);
    this.brightness=clamp((rms-.008)*7,0,1);
    const start=this.note===null;
    if(!start&&Math.abs(raw-this.center-12)<.65&&this.lowerPeriod(raw,t))raw-=12;
    // A stable neighboring plateau is different from the crest of a bend.
    // Preserve the instantaneous raw pitch; use the range only for note identity.
    const history=this.contour;
    history[this.count++%history.length]=raw;
    let lo=raw,hi=raw,sum=0;
    const step=start?0:Math.abs(raw-this.center);
    const near=!start&&step<2.05;
    const width=start?2:near?5:step>10?5:3;
    for(let i=1;i<=Math.min(width,this.count);i++){
      const x=history[(this.count-i)%history.length];
      lo=Math.min(lo,x);
      hi=Math.max(hi,x);
      sum+=x;
    }
    let oscillating=false;
    let pitch=sum/width;
    if(this.count<width||hi-lo>(near ? .18 : .62)){
      if(!near||this.count<11){
        this.run=1;
        return;
      }
      // A transition between plateaus also has a midpoint. Require motion
      // in both directions before treating extrema as an oscillation.
      const size=Math.min(this.count,history.length);
      let rising=0,falling=0,previous=raw;
      for(let i=1;i<size;i++){
        const x=history[(this.count-1-i)%history.length];
        if(previous-x>.08)rising++;
        if(x-previous>.08)falling++;
        previous=x;
        lo=Math.min(lo,x);
        hi=Math.max(hi,x);
      }
      if(hi-lo>3.1||Math.min(rising,falling)<2||rising+falling<size*.5){
        this.run=1;
        return;
      }
      oscillating=this.count>=18&&hi-lo>1.3;
      pitch=(lo+hi)/2;
      if(Math.abs(pitch-this.center)>.68 && (this.center>hi||this.center<lo))return;
    }
    this.run=0;
    if(!start&&((!oscillating&&Math.abs(pitch-this.center)<.66)||Math.round(pitch)===this.note)){
      this.center+=.15*clamp(pitch-this.center,-.18,.18);
      this.hold(t);
      return;
    }
    this.note=Math.round(pitch);
    this.center=pitch;
    this.begin(t);
    this.previous=this.note;
    this.last=t;
  }

  hold(t) {
    this.chroma[this.note%12]+=.035;
    const drift=this.center-this.note;
    if(Math.abs(drift)<.39&&t-this.last>.09*this.rate)this.tune+=.09*(drift-this.tune);
    this.until=t+this.rate*1.35;
  }
  silenceAnswer(t) {
    if(!this.answering)return;
    this.answering=false;
    for(const v of this.voices)if(v.role==='answer')v.goal=0;
  }
}
