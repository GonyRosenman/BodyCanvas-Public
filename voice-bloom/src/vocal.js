import {Biquad} from '../vendor/chamber/dsp.js';
import {VocalStyles} from './vocal-styles.js';

export const vocalCeiling=x=>Math.abs(x)<=.85?x:Math.sign(x)*(.85+.1*Math.tanh((Math.abs(x)-.85)/.1));
const clamp=x=>Math.max(0,Math.min(1,x));
const CONTROL_KEYS=['color','space','room','echo','warmthOn','roomOn','echoOn','voiceBlend','transformOn','grainSize','pitchShift','pulseDepth','pulseRate','evolution','spaceSource','voiceMotion'];
/** Immediate vocal plus isolated wet returns. No pitch/key detector belongs here. */
export class VocalProcessor {
  constructor(rate,{vocalStyle='clear',voiceMotion=0,spaceSource=0,evolution=0,grainSize=.08,pitchShift=0,pulseDepth=0,pulseRate=1,voiceBlend=.85,transformEnabled=true,color=.4,space=.55,room=space,echo=space,warmthEnabled=true,roomEnabled=true,echoEnabled=true}={}){
    this.rate=rate;this.targets={color:clamp(color),space:clamp(space),room:clamp(room),echo:clamp(echo),warmthOn:warmthEnabled?1:0,roomOn:roomEnabled?1:0,echoOn:echoEnabled?1:0,voiceBlend:clamp(voiceBlend),transformOn:transformEnabled?1:0};this.targets={...this.targets,voiceMotion:clamp(voiceMotion),spaceSource:clamp(spaceSource),evolution,grainSize,pitchShift,pulseDepth,pulseRate};this.current={...this.targets};
    this.outL=this.outR=0;this.directVoice=0;this.envelope=0;this.compression=1;this.duck=1;
    this.phraseLevel=0;this.send=0;this.activityEnvelope=0;
    this.detector=new Biquad();this.detector.set('highpass',120,.707,0,rate);
    this.highpass=new Biquad();this.highpass.set('highpass',75,.707,0,rate);
    this.styles=new VocalStyles(rate,vocalStyle);
    this.smoothing=1-Math.exp(-1/(rate*.045));
  }
  setControls(values){
    for(const [key,lo,hi]of [['voiceMotion',0,1],['spaceSource',0,1],['evolution',0,1],['grainSize',.04,.16],['pitchShift',-12,12],['pulseDepth',0,1],['pulseRate',.5,4]])if(Number.isFinite(values[key]))this.targets[key]=Math.max(lo,Math.min(hi,values[key]));
    if(typeof values.vocalStyle==='string')this.styles.setStyle(values.vocalStyle);
    if(Number.isFinite(values.voiceBlend))this.targets.voiceBlend=clamp(values.voiceBlend);
    if(typeof values.transformEnabled==='boolean')this.targets.transformOn=values.transformEnabled?1:0;
    for(const key of ['color','space','room','echo'])if(Number.isFinite(values[key]))this.targets[key]=clamp(values[key]);
    // Retain the existing Space macro for callers; explicit pedal values win.
    if(Number.isFinite(values.space))for(const key of ['room','echo'])if(!Number.isFinite(values[key]))this.targets[key]=clamp(values.space);
    for(const key of ['warmth','room','echo'])if(typeof values[key+'Enabled']==='boolean')this.targets[key+'On']=values[key+'Enabled']?1:0;
  }
  tick(input){
    const x=Number.isFinite(input)?Math.max(-4,Math.min(4,input)):0,rate=this.rate;
    for(const key of CONTROL_KEYS)this.current[key]+=this.smoothing*(this.targets[key]-this.current[key]);
    const color=this.current.color*this.current.warmthOn,space=this.current.room,echo=this.current.echo,absolute=Math.abs(x);
    this.envelope+=(1-Math.exp(-1/(rate*(absolute>this.envelope?.008:.18))))*(absolute-this.envelope);
    // Downward leveling only: fixed small color makeup, no upward AGC/noise gate.
    const wanted=Math.max(.3,Math.pow(Math.max(1,this.envelope/.12),-.55*color));
    this.compression+=(1-Math.exp(-1/(rate*(wanted<this.compression?.012:.2))))*(wanted-this.compression);
    const clean=this.highpass.tick(x),drive=1+3*color;
    const warm=Math.tanh(clean*drive)/drive*(1+.75*color)*this.compression;
    const voice=.72*(x+color*(warm-x));this.directVoice=voice;
    // Relative wet ducking follows the phrase, not a particular mic gain.
    // This is a level reference, NOT an adaptive noise-floor estimate: a long
    // quiet vowel can never be learned as noise. No gain is added to the dry.
    const detected=Math.abs(this.detector.tick(x));
    this.activityEnvelope+=(1-Math.exp(-1/(rate*(detected>this.activityEnvelope?.008:.06))))*(detected-this.activityEnvelope);
    if(this.phraseLevel===0&&this.activityEnvelope>.00012)this.phraseLevel=this.activityEnvelope;
    const referenceTime=this.activityEnvelope>this.phraseLevel?.25:.5;
    const referenceTarget=Math.min(this.activityEnvelope,Math.max(.00012,this.phraseLevel)*2);
    this.phraseLevel+=(1-Math.exp(-1/(rate*referenceTime)))*(referenceTarget-this.phraseLevel);
    const relative=this.activityEnvelope/Math.max(.00012,this.phraseLevel*.8);
    const duckTarget=1/(1+relative*relative);
    this.duck+=(1-Math.exp(-1/(rate*(duckTarget<this.duck?.015:.28))))*(duckTarget-this.duck);
    // Suppress only very low-level wet sends; dry breath/quiet voice remains
    // immediate. This level control does not claim semantic noise recognition.
    const sendTarget=clamp((this.envelope-.00004)/.00035);
    this.send+=(1-Math.exp(-1/(rate*(sendTarget>this.send?.004:.18))))*(sendTarget-this.send);
    const wetVoice=voice*this.send;
    this.styles.tick(wetVoice,voice,this.duck,this.current,this.send);
    this.outL=vocalCeiling(this.styles.outL);this.outR=vocalCeiling(this.styles.outR);
  }
}
