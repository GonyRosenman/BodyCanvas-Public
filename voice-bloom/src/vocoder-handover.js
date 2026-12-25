const unit=x=>Math.max(0,Math.min(1,x));
/** Physical, past-only carrier availability; no pitch/key/voice-label inference or output gain boost. */
export class VocoderHandover{
 constructor(rate){this.voicePower=0;this.carrierPower=0;this.available=0;this.power=1-Math.exp(-1/(rate*.01));this.acquire=1-Math.exp(-1/(rate*.035));this.lose=1-Math.exp(-1/(rate*.006));}
 tick(direct,left,right){this.voicePower+=this.power*(direct*direct-this.voicePower);this.carrierPower+=this.power*((left*left+right*right)*.5-this.carrierPower);const ratio=Math.sqrt(Math.max(0,this.carrierPower)/(Math.max(0,this.voicePower)+1e-12)),wanted=unit((ratio-.15)/.5);this.available+=(wanted<this.available?this.lose:this.acquire)*(wanted-this.available);return this.available;}
}
