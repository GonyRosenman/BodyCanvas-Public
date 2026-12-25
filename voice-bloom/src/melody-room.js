import {VocalHall} from './chamber-vocal-fx.js';

/** One existing Hall; reset is deliberately incremental and only called muted. */
export class MutedHallReset {
  constructor(hall) {
    const keys=['rate','outL','outR','pre','diffusers','lines','grain','length','gain','v','damp','low','inLow','time','countdown','frozen','k','size','sway','grainLowPole','grainHighPole','grainPhase','grainLow','grainHigh'];
    const actual=Object.keys(hall).sort();
    if(actual.join('|')!==keys.sort().join('|'))throw new Error('Unsupported VocalHall reset layout');
    this.hall=hall;this.delays=[...hall.pre,...hall.diffusers,...hall.lines,hall.grain];
    this.small=[hall.length,hall.gain,hall.v,hall.damp,hall.low,hall.sway,hall.inLow];
    if(this.delays.length!==15||this.delays.some(d=>!(d.data instanceof Float64Array)||!Number.isInteger(d.index)))throw new Error('Unsupported Hall delays');
    this.cellCount=this.delays.reduce((n,d)=>n+d.data.length,0);this.begin();
  }
  begin(){this.buffer=0;this.offset=0;this.cleared=0;this.done=false;}
  step(){
    if(this.done)return true;
    for(let n=0;n<8&&this.buffer<this.delays.length;n++){
      const d=this.delays[this.buffer];d.data[this.offset++]=0;this.cleared++;
      if(this.offset===d.data.length){this.buffer++;this.offset=0;}
    }
    if(this.buffer!==this.delays.length)return false;
    for(let i=0;i<this.delays.length;i++)this.delays[i].index=0;
    for(let i=0;i<this.small.length;i++)this.small[i].fill(0);
    const h=this.hall;h.outL=h.outR=h.time=h.countdown=h.frozen=h.size=h.grainPhase=h.grainLow=h.grainHigh=0;h.k=1;
    this.done=true;return true;
  }
}

/** Experimental fixed observed-pitch corridor; never changes dry pitch trust/q. */
export class MelodyRoom {
  constructor(rate) {
    this.rate=rate;this.hall=new VocalHall(rate);this.resetter=new MutedHallReset(this.hall);
    this.profile={size:1.12,predelay:.028,damping:5200,shimmer:0};
    this.times=new Float64Array(64);this.cents=new Float64Array(64);this.count=0;this.head=0;
    this.state='qualify';this.enabled=false;this.r=0;this.epochId=0;this.epochLow=this.epochHigh=this.epochStart=null;
    this.firstSendSample=null;this.lastRawSample=-Infinity;this.lastTrustedSample=-Infinity;this.currentTrusted=false;
    this.generation=0;this.generationFloor=0;this.gapDeadline=Infinity;
    this.retireSample=null;this.retireFrom=0;this.reason=null;this.resetCompleteSample=null;
    this.fadeSamples=Math.ceil(rate*.02);this.inputL=this.inputR=this.hallL=this.hallR=this.outL=this.outR=0;this.sendAllowed=false;
  }
  clearHistory(sample){this.count=0;this.head=0;this.generation++;this.generationFloor=sample;}
  prepare(sample,enabled){
    if(enabled!==this.enabled){
      this.enabled=enabled;this.clearHistory(sample);this.currentTrusted=false;
      if(!enabled)this.retire(sample,'control');
    }
    // Expiry precedes a new observation at the exact gap deadline.
    if((this.state==='feed'||this.state==='gap')&&sample>=this.gapDeadline)this.retire(sample,'gap-expired');
  }
  retire(sample,reason){
    if(this.state!=='feed'&&this.state!=='gap')return;
    this.clearHistory(sample);this.state='retire';this.retireSample=sample;this.retireFrom=this.r;this.reason=reason;this.currentTrusted=false;
  }
  observe(frame,pitch){
    const sample=frame.inputThroughSample;
    if(!Number.isFinite(sample)||sample<=this.lastRawSample)return;
    if(Number.isFinite(this.lastRawSample)&&sample>=this.lastRawSample+2*pitch.hop){this.count=0;this.currentTrusted=false;}
    this.lastRawSample=sample;
    const valid=Number.isFinite(frame.hz)&&frame.hz>=65&&frame.hz<=1000&&frame.confidence>=.84;
    const c=valid?1200*Math.log2(frame.hz/220):NaN;
    if((this.state==='feed'||this.state==='gap')&&valid&&(pitch.suspectHz!==null||c<this.epochLow||c>this.epochHigh))this.retire(sample,'pitch-outside');
    const trusted=valid&&pitch.lastObservation===sample&&pitch.rawValid&&pitch.wanted===1&&pitch.suspectHz===null&&pitch.targetHz===frame.hz;
    this.currentTrusted=trusted&&this.enabled;
    if(!this.currentTrusted){
      this.count=0;
      if(this.state==='feed')this.state='gap';
      return;
    }
    this.lastTrustedSample=sample;
    if((this.state==='feed'||this.state==='gap')&&c>=this.epochLow&&c<=this.epochHigh){this.state='feed';this.gapDeadline=sample+this.rate*1.5;}
    if(sample<this.generationFloor)return;
    this.times[this.head]=sample;this.cents[this.head]=c;this.head=(this.head+1)%64;this.count=Math.min(64,this.count+1);
    if(this.state!=='qualify')return;
    let low=Infinity,high=-Infinity,span=0;
    for(let i=0;i<this.count;i++){
      const j=(this.head-1-i+64)%64;low=Math.min(low,this.cents[j]);high=Math.max(high,this.cents[j]);span=sample-this.times[j];
      if(span>=this.rate*.6)break;
    }
    if(span<this.rate*.6||high-low>90)return;
    this.epochLow=low-15;this.epochHigh=high+15;this.epochStart=sample;this.epochId++;this.firstSendSample=null;
    this.gapDeadline=sample+this.rate*1.5;this.state='feed';this.r=0;this.reason=null;
  }
  tick(left,right,controls,duck,sample,pitch){
    this.inputL=this.inputR=this.hallL=this.hallR=this.outL=this.outR=0;this.sendAllowed=false;
    if((this.state==='feed'||this.state==='gap')&&sample-this.lastRawSample>=2*pitch.hop){this.currentTrusted=false;this.count=0;this.state='gap';}
    if(this.state==='reset'){
      if(this.resetter.step()){this.state='qualify';this.epochLow=this.epochHigh=this.epochStart=null;this.resetCompleteSample=sample;}
      return;
    }
    if(this.state==='qualify')return;
    if(this.state==='retire')this.r=this.retireFrom*Math.max(0,1-(sample-this.retireSample+1)/this.fadeSamples);
    else if(this.state==='feed')this.r=Math.min(1,this.r+1/this.fadeSamples);
    this.sendAllowed=this.state==='feed'&&this.enabled&&this.currentTrusted&&pitch.rawValid&&pitch.wanted===1&&pitch.suspectHz===null&&pitch.lastObservation===this.lastTrustedSample&&sample-this.lastTrustedSample<2*pitch.hop;
    const on=controls.roomOn,amount=controls.room;
    this.inputL=this.sendAllowed?left*on:0;this.inputR=this.sendAllowed?right*on:0;
    if(this.firstSendSample===null&&(this.inputL!==0||this.inputR!==0))this.firstSendSample=sample;
    this.hall.tick(this.inputL,this.inputR,this.profile,1.5+3.2*amount,false);
    this.hallL=this.hall.outL;this.hallR=this.hall.outR;
    const gain=this.r*amount*(.38+.22*amount)*(.65+.35*duck)*on;
    this.outL=this.hallL*gain;this.outR=this.hallR*gain;
    if(this.state==='retire'&&this.r===0){this.state='reset';this.resetter.begin();}
  }
}
