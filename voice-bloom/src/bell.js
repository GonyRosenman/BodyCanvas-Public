import {hz, TAU} from '../vendor/chamber/dsp.js';
const AMPLITUDES=[.72,.19,.065,.025], DECAYS=[1.3,.65,.35,.2];
/** Tuned harmonic chime: clear fundamental, faster-decaying integer partials.
 * No pitch wobble, glide or inharmonic FM; the motif carries the movement. */
export class HarmonicBell {
  constructor(midi,start,duration,velocity,pan=0) {
    Object.assign(this,{midi,start,duration,velocity,pan});this.lane='bell';this.finished=false;this.releasedAt=Infinity;
    this.phases=new Float64Array(4);this.frequency=hz(midi);
  }
  release(time){this.releasedAt=Math.min(this.releasedAt,time);}
  tick(time,rate) {
    const age=time-this.start;if(age<0)return 0;
    const end=Math.min(this.start+this.duration,this.releasedAt),tail=Math.min(1,Math.max(0,1-(time-end)/.12));
    if(time>=end+.12){this.finished=true;return 0;}
    let sample=0;
    for(let i=0;i<4;i++){
      const f=this.frequency*(i+1);if(f>rate*.43)continue;
      this.phases[i]=(this.phases[i]+f/rate)%1;
      sample+=Math.sin(TAU*this.phases[i])*AMPLITUDES[i]*Math.exp(-age/DECAYS[i]);
    }
    return sample*(1-Math.exp(-age/.003))*tail*this.velocity;
  }
}
