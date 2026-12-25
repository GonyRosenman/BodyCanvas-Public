import {Biquad,hz,TAU} from '../vendor/chamber/dsp.js';
// RBJ constant-0dB-peak bandpass, primary formula:
// https://webaudio.github.io/Audio-EQ-Cookbook/audio-eq-cookbook.html
function bandpass(rate,frequency){
  const f=new Biquad(),w=TAU*frequency/rate,alpha=Math.sin(w)/(2*2.3),a=1+alpha;
  Object.assign(f,{b0:alpha/a,b1:0,b2:-alpha/a,a1:-2*Math.cos(w)/a,a2:(1-alpha)/a});return f;
}
// Same PolyBLEP law as the pinned Chamber oscillator, at a fixed carrier pitch.
function blep(phase,step){if(phase<step){const x=phase/step;return 2*x-x*x-1;}if(phase>1-step){const x=(phase-1)/step;return x*x+2*x+1;}return 0;}
const distance=(a,b)=>Math.abs(((a-b+6)%12+12)%12-6);
/** Twelve separate vocal-band envelopes shape a chord carrier, not a global pad level. */
export class HarmonyVocoder {
  constructor(rate,{maxTuningOffset=.75}={}){
    this.maxTuningOffset=maxTuningOffset;
    this.rate=rate;this.voices=[];this.vocalPc=null;this.outL=this.outR=0;this.count=0;this.scale=.42;this.scaleTarget=.42;this.tuning=0;this.brightness=.5;this.articulation=.5;
    this.centers=Array.from({length:12},(_,i)=>100*(Math.min(6500,rate*.4)/100)**(i/11));
    this.bands=this.centers.map(f=>({analysis:bandpass(rate,f),synthesis:bandpass(rate,f),power:0,carrierPower:0,tilt:1,tiltTarget:1}));
    this.controlSmooth=1-Math.exp(-1/(rate*.025));this.tuningSmooth=1-Math.exp(-1/(rate*.015));
    this.attack=1-Math.exp(-1/(rate*.005));this.release=1-Math.exp(-1/(rate*.08));this.carrierSmooth=1-Math.exp(-1/(rate*.04));
  }
  setControls(values){
    if(Number.isFinite(values.vocoderBrightness)){
      this.brightness=Math.max(0,Math.min(1,values.vocoderBrightness));
      for(let i=0;i<this.bands.length;i++)this.bands[i].tiltTarget=Math.exp((this.brightness-.5)*(i/11-.5)*2);
    }
    if(Number.isFinite(values.vocoderArticulation)){
      this.articulation=Math.max(0,Math.min(1,values.vocoderArticulation));
      this.release=1-Math.exp(-1/(this.rate*(.03+.10*(1-this.articulation))));
    }
  }
  setTuning(semitones,retuneHeld=true){
    if(!Number.isFinite(semitones))return;
    this.tuning=Math.max(-this.maxTuningOffset,Math.min(this.maxTuningOffset,semitones));
    if(retuneHeld)for(const v of this.voices)if(v.held)v.targetStep=hz(v.midi+this.tuning)/this.rate;
  }
  setChord(notes){
    const pitches=[...new Set(notes.slice(0,4).map(m=>{while(m<48)m+=12;while(m>72)m-=12;return m;}))];
    this.scaleTarget=.42/Math.sqrt(Math.max(1,pitches.length));
    for(const v of this.voices){v.held=pitches.includes(v.midi);if(v.held)v.targetStep=hz(v.midi+this.tuning)/this.rate;}
    this.voices=this.voices.filter(v=>v.held||v.gain>1e-5);
    for(const midi of pitches)if(!this.voices.some(v=>v.midi===midi&&v.held))this.voices.push({midi,phase:(midi*.137)%1,step:hz(midi+this.tuning)/this.rate,targetStep:hz(midi+this.tuning)/this.rate,gain:0,held:true});
  }
  setVocalPc(pc){this.vocalPc=pc;}
  clearTails(){
    for(const b of this.bands){b.analysis.z1=b.analysis.z2=b.synthesis.z1=b.synthesis.z2=b.power=b.carrierPower=0;}
    this.voices=this.voices.filter(v=>v.held);for(const v of this.voices)v.gain=0;this.outL=this.outR=0;
  }
  tick(input,active=true){
    const x=Number.isFinite(input)?input:0;let carrier=0;
    for(const v of this.voices){
      const wanted=v.held&&active&&(this.vocalPc===null||![1,6].includes(distance(v.midi,this.vocalPc)))?1:0;
      v.gain+=(1-Math.exp(-1/(this.rate*(wanted<v.gain?.035:.06))))*(wanted-v.gain);
      v.step+=this.tuningSmooth*(v.targetStep-v.step);
      v.phase=(v.phase+v.step)%1;carrier+=(2*v.phase-1-blep(v.phase,v.step))*v.gain;
    }
    if(++this.count%128===0)this.voices=this.voices.filter(v=>v.held||v.gain>1e-5);
    this.scale+=(1-Math.exp(-1/(this.rate*.06)))*(this.scaleTarget-this.scale);carrier*=this.scale;
    this.tickCarrier(x,carrier);
  }
  // Shared existing band/envelope/output law; caller supplies oscillator excitation.
  tickCarrier(x,carrier){
    let left=0,right=0;
    for(let i=0;i<this.bands.length;i++){
      const band=this.bands[i],analysis=band.analysis.tick(x),power=analysis*analysis;
      band.power+=(power>band.power?this.attack:this.release)*(power-band.power);
      const synthesis=band.synthesis.tick(carrier);
      band.carrierPower+=this.carrierSmooth*(synthesis*synthesis-band.carrierPower);
      band.tilt+=this.controlSmooth*(band.tiltTarget-band.tilt);
      const value=band.tilt*synthesis/Math.max(.03,Math.sqrt(band.carrierPower))*Math.sqrt(Math.max(0,band.power));
      const pan=(i%3-1)*.18;left+=value*Math.sqrt((1-pan)/2);right+=value*Math.sqrt((1+pan)/2);
    }
    this.outL=.45*Math.tanh(left*1.4);this.outR=.45*Math.tanh(right*1.4);
  }
}

export {blep};
