import {MelodyPitchController} from './melody-vocoder.js';

const SAW_FUNDAMENTAL = 2 / Math.PI;
const ROUNDED_SECOND = .26, ROUNDED_THIRD = .12, ROUNDED_FOURTH = .055;

function partialGain(cyclesPerSample) {
  const fade = Math.max(0, Math.min(1, (cyclesPerSample - .4) / .1));
  return 1 - fade * fade * (3 - 2 * fade);
}

function roundedWave(angle, brightness, step) {
  const fundamental = 1 - brightness + SAW_FUNDAMENTAL * brightness;
  return -(fundamental * partialGain(step) * Math.sin(angle) + brightness * (
    ROUNDED_SECOND * partialGain(2 * step) * Math.sin(2 * angle) +
    ROUNDED_THIRD * partialGain(3 * step) * Math.sin(3 * angle) +
    ROUNDED_FOURTH * partialGain(4 * step) * Math.sin(4 * angle)
  ));
}

/** Experimental mono envelope synth: one existing phase, no formant/synthesis bank. */
export class EnvelopeMelodyVocoder{
  constructor(rate,{expressive=false,profile='classic'}={}){
    this.rate=rate;this.pitch=new MelodyPitchController(rate,{frequencyResponse:'observed-hold'});this.power=0;this.outL=this.outR=0;
    this.brightness=this.brightnessTarget=.5;this.smooth=1-Math.exp(-1/(rate*.025));
    this.attack=1-Math.exp(-1/(rate*.005));this.release=1-Math.exp(-1/(rate*.08));
    this.expressive=expressive;
    this.rounded=profile==='rounded';
    if(expressive){
      this.referencePower=0;
      this.referenceSmoothing=1-Math.exp(-1/(rate*.30));
      this.brightnessLift=0;
    }
  }
  observe(frame){this.pitch.observe(frame);}
  confirmRegister(frame){this.pitch.confirmRegister(frame);}
  setChord(){} setTuning(){} setVocalPc(){}
  setControls(values){
    if(Number.isFinite(values.vocoderBrightness))this.brightnessTarget=Math.max(0,Math.min(1,values.vocoderBrightness));
    if(Number.isFinite(values.vocoderArticulation)){const a=Math.max(0,Math.min(1,values.vocoderArticulation));this.release=1-Math.exp(-1/(this.rate*(.03+.10*(1-a))));}
  }
  clearTails(){this.power=0;if(this.expressive){this.referencePower=0;this.brightnessLift=0;}this.outL=this.outR=0;}
  tick(input,sample,backed=false){
    const saw=this.pitch.tick(sample)/.42;
    if(this.pitch.resetReady)this.clearTails();
    const x=Number.isFinite(input)?input:0,instant=x*x;
    this.power+=(instant>this.power?this.attack:this.release)*(instant-this.power);
    this.brightness+=this.smooth*(this.brightnessTarget-this.brightness);
    let brightness=this.brightness;
    if(this.expressive){
      this.referencePower+=this.referenceSmoothing*(this.power-this.referencePower);
      // Colour follows both sides of a vocal gesture, independently of pitch
      // and output level. Keep the same smoothing through bypass.
      const contrast=backed&&this.pitch.wanted>0
        ? (this.power-this.referencePower)/(this.power+this.referencePower+.0004)
        : 0;
      const lift=Math.max(-.32,Math.min(.32,.75*contrast));
      this.brightnessLift+=this.smooth*(lift-this.brightnessLift);
      if (!lift&&Math.abs(this.brightnessLift)<1e-9) this.brightnessLift=0;
      brightness=Math.max(0,Math.min(1,brightness+this.brightnessLift));
    }
    // Rising saw's fundamental is negative sine: align signs instead of canceling.
    let wave=0;
    if(this.pitch.excitation){
      const angle=2*Math.PI*this.pitch.phase;
      if(this.rounded){
        // Even the fourth partial of the trusted 1 kHz limit is below the
        // taper at ordinary audio rates. The controller advances phase once.
        const step=this.rate<10000?Math.exp(this.pitch.logHz)/this.rate:0;
        wave=roundedWave(angle,brightness,step);
      }else{
        wave=(1-brightness)*(-Math.sin(angle))+brightness*saw;
      }
    }
    const value=.72*Math.sqrt(2*Math.max(0,this.power))*wave;
    this.outL=this.outR=.45*Math.tanh(value/.45);
  }
}
