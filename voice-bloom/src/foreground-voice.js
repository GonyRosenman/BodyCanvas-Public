import{Delay,Biquad}from'../vendor/chamber/dsp.js';
const CHOIR=[.5,1.5,2],REVERSE=[-1,-1];
const STEPS=[1,.35,.7,.2,1,.2,.65,.4];
/** Past-only overlapping grains. These are audible transformations, not pitch correction. */
class GrainVoice{
 constructor(rate,ratio,phase=0){this.rate=rate;this.ratio=ratio;this.phase=phase;this.line=new Delay(Math.ceil(rate*.3));this.span=rate*.08;}
 tick(x){const speed=this.ratio-1;this.phase=(this.phase+Math.abs(speed)/this.span)%1;const other=(this.phase+.5)%1,delay=p=>this.rate*.012+(speed>0?1-p:p)*this.span,w=p=>.5-.5*Math.cos(2*Math.PI*p),a=this.line.read(delay(this.phase)),b=this.line.read(delay(other));this.line.write(x);return a*w(this.phase)+b*w(other);}
}
export class ForegroundVoice{
 constructor(rate,kind,{lab=false}={}){this.lab=lab;this.pulsePhase=0;this.pulseCycle=0;this.variationStep=0;this.pulseGain=1;this.stepIndex=0;this.shift=lab&&kind==='circuit'?new GrainVoice(rate,1):null;this.rate=rate;this.kind=kind;this.samples=0;this.outL=this.outR=0;this.grains=kind==='choir'?[new GrainVoice(rate,.5),new GrainVoice(rate,1.5,.17),new GrainVoice(rate,2,.31)]:kind==='ghost'?[new GrainVoice(rate,-1),new GrainVoice(rate,-1,.25)]:[];this.low=new Biquad();this.low.set('highpass',90,.707,0,rate);}
 tick(input,c={}){if(this.lab){const size=Math.max(.04,Math.min(.16,c.grainSize??.08)),shift=2**((c.pitchShift??0)/12),ratios=this.kind==='choir'?CHOIR:REVERSE;for(let i=0;i<this.grains.length;i++){this.grains[i].span=this.rate*size;this.grains[i].ratio=ratios[i]*shift;}if(this.shift){this.shift.span=this.rate*size;this.shift.ratio=shift;}}
 const x=this.low.tick(input),t=this.samples++/this.rate;if(this.kind==='choir'){const a=this.grains[0].tick(x),b=this.grains[1].tick(x),c=this.grains[2].tick(x);this.outL=1.5*(a*.5+b*.35+c*.15);this.outR=1.5*(a*.35+b*.45+c*.2);}
  else if(this.kind==='circuit'){const ring=.15+.85*Math.sin(2*Math.PI*75*t),shaped=Math.tanh(x*8*ring)/8*1.6;this.outL=shaped;this.outR=Math.tanh(x*8*(.15+.85*Math.sin(2*Math.PI*75*t+.35)))/8*1.6;}
  else{this.outL=this.grains[0].tick(x)*1.3;this.outR=this.grains[1].tick(x)*1.3;}
 if(this.lab){if(this.shift){const shifted=this.shift.tick((this.outL+this.outR)*.5);this.outL=shifted;this.outR=shifted;}
 const nextPhase=this.pulsePhase+Math.max(.5,Math.min(4,c.pulseRate??1))/this.rate;if(nextPhase>=8)this.pulseCycle++;this.pulsePhase=nextPhase%8;this.stepIndex=Math.floor(this.pulsePhase);const depth=Math.max(0,Math.min(1,c.pulseDepth??0)),evolution=Math.max(0,Math.min(1,c.evolution??0));this.variationStep=this.stepIndex^((this.pulseCycle^(this.pulseCycle>>1))&7);const pattern=STEPS[this.stepIndex]*(1-evolution)+STEPS[this.variationStep]*evolution,want=1-depth+depth*pattern;this.pulseGain+=(1-Math.exp(-1/(this.rate*.008)))*(want-this.pulseGain);const pan=depth*.45*Math.sin(this.pulsePhase*Math.PI/4+evolution*Math.sin(this.pulseCycle*.61));this.outL*=this.pulseGain*Math.sqrt(1-pan);this.outR*=this.pulseGain*Math.sqrt(1+pan);}
 }
}
