import {HarmonyVocoder,blep} from './vocoder.js';
const semitones=(a,b)=>12*Math.log2(a/b);
/** Source evidence/register are independent of audible validity and bank memory. */
export class MelodyPitchController{
  constructor(rate,{frequencyResponse='smoothed'}={}){
    if(!['smoothed','observed-hold'].includes(frequencyResponse))throw new RangeError('Unknown frequency response');
    this.frequencyResponse=frequencyResponse;
    this.rate=rate;const divisor=Math.max(1,Math.floor(rate/8000));this.hop=Math.round(rate/divisor*.02)*divisor;
    this.lastObservation=-Infinity;this.invalidSince=null;this.anchorHz=null;this.suspectHz=null;this.suspectSince=null;this.candidateSample=-Infinity;this.rawValid=false;this.previousHz=null;this.consecutive=0;
    this.targetHz=null;this.logHz=null;this.phase=0;this.q=0;this.wanted=0;this.excitation=false;this.deadline=Infinity;this.resetRequested=false;this.resetReady=false;
    this.slew=1-Math.exp(-1/(rate*.008));this.acquire=1-Math.exp(-1/(rate*.035));this.release=1-Math.exp(-1/(rate*.006));
  }
  invalidate(sample){
    if(this.invalidSince===null)this.invalidSince=sample;
    this.consecutive=0;this.previousHz=null;this.rawValid=false;this.suppress(sample);
  }
  suppress(sample){this.wanted=0;this.deadline=Math.min(this.deadline,sample+2*this.hop);this.resetRequested=true;}
  expireEncounter(sample){
    if(this.invalidSince!==null&&sample-this.invalidSince>=this.rate*.18){this.anchorHz=this.suspectHz=null;this.suspectSince=null;}
  }
  observe(frame){
    const sample=frame.inputThroughSample;
    if(!Number.isFinite(sample)||sample<=this.lastObservation)return;
    // A missing observation is evidence loss, not a frame-count clock.
    if(Number.isFinite(this.lastObservation)&&sample>=this.lastObservation+2*this.hop&&this.invalidSince===null)this.invalidate(this.lastObservation+this.hop);
    this.expireEncounter(sample);this.lastObservation=sample;
    const f=frame.hz,valid=Number.isFinite(f)&&f>=65&&f<=1000&&frame.confidence>=.84;
    if(!valid){this.invalidate(sample);return;}
    this.invalidSince=null;this.rawValid=true;
    const pair=this.previousHz!==null&&Math.abs(semitones(f,this.previousHz))<1.5;
    this.consecutive=pair?this.consecutive+1:1;this.previousHz=f;
    if(this.anchorHz!==null){
      const delta=semitones(f,this.anchorHz),octave=Math.round(delta/12);
      const suspect=octave!==0&&Math.abs(delta-12*octave)<=.75;
      if(suspect){
        if(this.suspectHz===null||Math.abs(semitones(f,this.suspectHz))>.75)this.suspectSince=sample;
        this.suspectHz=f;this.candidateSample=sample;this.suppress(sample);return;
      }
    }
    // A valid contradictory raw frame retires the old suspect immediately,
    // even when ordinary reacquisition still needs its second observation.
    this.suspectHz=null;this.suspectSince=null;this.candidateSample=-Infinity;
    if(this.consecutive<2&&this.wanted===0)return;
    this.trust(f);
  }
  trust(f){
    this.anchorHz=f;this.suspectHz=null;this.suspectSince=null;this.targetHz=f;if(this.logHz===null)this.logHz=Math.log(f);
    this.wanted=1;this.excitation=true;this.deadline=Infinity;this.resetRequested=false;
  }
  confirmRegister(frame){
    const sample=frame.inputThroughSample,midi=frame.acceptedMidi;
    if(!this.rawValid||this.suspectHz===null||!Number.isFinite(sample)||!Number.isFinite(midi))return;
    if(sample<this.suspectSince||sample<this.candidateSample||sample-this.candidateSample>this.hop)return;
    if(Math.abs(69+12*Math.log2(this.suspectHz/440)-midi)>.75)return;
    this.trust(this.suspectHz);
  }
  tick(sample){
    if(Number.isFinite(this.lastObservation)&&sample>=this.lastObservation+2*this.hop&&this.invalidSince===null)this.invalidate(this.lastObservation+this.hop);
    this.expireEncounter(sample);
    if(sample>=this.deadline)this.excitation=false;
    this.q+=(this.wanted<this.q?this.release:this.acquire)*(this.wanted-this.q);
    if(this.targetHz!==null){
      if(this.frequencyResponse==='observed-hold')this.logHz=Math.log(this.targetHz);
      else this.logHz+=this.slew*(Math.log(this.targetHz)-this.logHz);
    }
    this.resetReady=this.resetRequested&&!this.excitation&&this.q<=1e-5;
    if(this.resetReady)this.resetRequested=false;
    if(!this.excitation||this.logHz===null)return 0;
    const step=Math.exp(this.logHz)/this.rate;this.phase=(this.phase+step)%1;
    return .42*(2*this.phase-1-blep(this.phase,step));
  }
}
/** Exactly one oscillator and the existing twelve-band bank. q is NOT in latent output U. */
export class MelodyVocoder extends HarmonyVocoder{
  constructor(rate){super(rate);this.pitch=new MelodyPitchController(rate);}
  observe(frame){this.pitch.observe(frame);}
  confirmRegister(frame){this.pitch.confirmRegister(frame);}
  // Harmonic context must never retune or mask the continuous melody.
  setChord(){} setTuning(){} setVocalPc(){}
  tick(input,sample){
    const carrier=this.pitch.tick(sample);
    if(this.pitch.resetReady)this.clearTails();
    this.tickCarrier(Number.isFinite(input)?input:0,carrier);
  }
}
