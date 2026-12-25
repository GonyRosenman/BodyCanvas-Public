import {Biquad} from '../vendor/chamber/dsp.js';
/** Optional fixed rumble reduction. No gate, gain riding or room dereverb. */
export class InputCleanup {
  constructor(rate,enabled=false){
    this.enabled=!!enabled;this.mix=this.enabled?1:0;this.smooth=1-Math.exp(-1/(rate*.03));
    this.filter=new Biquad();this.filter.set('highpass',45,Math.SQRT1_2,0,rate);
    this.buffer=new Float32Array(128);this.square=0;
  }
  setEnabled(value){this.enabled=!!value;}
  process(input){
    if(this.buffer.length<input.length)this.buffer=new Float32Array(input.length);
    const bypass=!this.enabled&&this.mix===0;let square=0;
    for(let i=0;i<input.length;i++){
      const x=Number.isFinite(input[i])?input[i]:0,filtered=this.filter.tick(x);
      this.mix+=this.smooth*((this.enabled?1:0)-this.mix);
      if(!this.enabled&&this.mix<1e-9)this.mix=0;
      const y=this.mix===0?x:x+this.mix*(filtered-x);this.buffer[i]=y;square+=y*y;
    }
    this.square=square;
    // Preserve the caller's original finite samples exactly when bypassed.
    return bypass?input:this.buffer.length===input.length?this.buffer:this.buffer.subarray(0,input.length);
  }
}
