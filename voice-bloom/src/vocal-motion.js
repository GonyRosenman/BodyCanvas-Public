import {Delay} from '../vendor/chamber/dsp.js';
/** Adapted from pinned vendor/chamber/fx.js Ensemble (859ede89c2b8ed54aa928d646daec299c5a5c71b).
 * Two slow taps per channel, quarter-cycle stereo phases, fixed nominal8-cent sweep.
 * Original coefficients include the immediate transformed signal: replace it, never sum a second copy.
 * Fixed cents removes the original optional1.7/2.6Hz flutter. No feedback or analysis connection.
 */
export class ForegroundMotion {
 constructor(rate){this.rate=rate;this.time=0;this.lines=[new Delay(Math.ceil(rate*.05)),new Delay(Math.ceil(rate*.05))];this.outL=this.outR=0;}
 tick(left,right,amount=0){
  this.time+=2*Math.PI/this.rate;let wetL=0,wetR=0;
  for(let k=0;k<2;k++){
   const hz=.29+.17*k,phase=this.time*hz+k*2.1,base=(.009+.006*k)*this.rate,swing=8*Math.LN2/1200/(2*Math.PI*hz)*this.rate;
   wetL+=this.lines[0].read(base+swing*Math.sin(phase));wetR+=this.lines[1].read(base+swing*Math.cos(phase));
  }
  this.lines[0].write(left);this.lines[1].write(right);
  if(amount===0){this.outL=left;this.outR=right;return;}
  this.outL=left+(left*.72+wetL*.42-left)*amount;this.outR=right+(right*.72+wetR*.42-right)*amount;
 }
}
