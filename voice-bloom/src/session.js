import {EnvelopeMelodyVocoder} from './melody-envelope.js';
import {MelodyRoom} from './melody-room.js';
import {PitchTracker} from './pitch.js';
import {MelodyVocoder} from './melody-vocoder.js';
import {VocoderRoom} from './vocoder-room.js';
import {VocoderHandover} from './vocoder-handover.js';
import {labPreset} from './voice-lab.js';
import {Accompanist} from './engine.js';
import {VocalProcessor,vocalCeiling} from './vocal.js';
import {HarmonyVocoder} from './vocoder.js';
import {InputCleanup} from './input-cleanup.js';
import {isCompanionMode} from './companion-mode.js';
import {DirectorVocalFx,VOCAL_FX_MODES} from './director-vocal-fx.js';

// Explicit caller aliases outrank combination defaults, just as live pedal controls do.
const presetControls=(values,defaults)=>{const result={...defaults,...values};if(Number.isFinite(values.space)){for(const key of ['room','echo'])if(!Number.isFinite(values[key]))result[key]=values.space;}return result;};
// This experimental route is deliberately Session-only and dry. Reject before mutation.
function validateMelody(values,wet=false,policy=false){
  const v=presetControls(values,{}),required={texture:'geometry',vocalStyle:'clear',music:0,vocoder:0,room:0,echo:0,pitchShift:0,pulseDepth:0,voiceMotion:0,spaceSource:0};
  for(const [key,wanted] of Object.entries(required))if(!(wet&&key==='room')&&!(policy&&key==='music')&&v[key]!==undefined&&v[key]!==wanted)throw new RangeError(`Dry melody carrier requires ${key}=${wanted}`);
  if(policy&&v.music!==undefined&&(!Number.isFinite(v.music)||v.music<0||v.music>1))throw new RangeError('Policy Music must be finite in [0,1]');
  if(wet&&v.room!==undefined&&(!Number.isFinite(v.room)||v.room<0||v.room>1))throw new RangeError('Melody Room requires finite room in [0,1]');
  if(v.labScene!==undefined||v.branching===true||v.evolution>0)throw new RangeError('Dry melody carrier does not support Lab controls');
  if(v.vocoderCarrier!==undefined&&!['melody','melody-envelope'].includes(v.vocoderCarrier))throw new RangeError('Carrier mode is initial-only');
}
/** Raw input feeds both branches; effects can never become the analyzer's input. */
export class SingingSession {
  constructor(rate,options={}){
    if(options.vocoderCarrier!==undefined&&!['harmony','melody','melody-envelope'].includes(options.vocoderCarrier))throw new RangeError('Unknown vocoder carrier');
    this.vocoderCarrier=options.vocoderCarrier??'harmony';this.melodyMode=['melody','melody-envelope'].includes(this.vocoderCarrier);
    if(options.melodyRoom!==undefined&&typeof options.melodyRoom!=='boolean')throw new RangeError('melodyRoom must be boolean');
    this.melodyRoomEnabled=options.melodyRoom===true;
    this.melodyEnvelopeProfile=options.melodyEnvelopeProfile??'classic';
    if(options.melodyEnvelopeProfile!==undefined&&
      (this.vocoderCarrier!=='melody-envelope'||!['classic','rounded'].includes(options.melodyEnvelopeProfile)))throw new RangeError('Envelope profile requires melody-envelope and a known profile');
    if(this.melodyEnvelopeProfile==='rounded'&&this.melodyRoomEnabled)throw new RangeError('Rounded profile requires dry melody-envelope');
    this.musicalPolicy=options.musicalPolicy;
    this.partnerReplyProfile=options.partnerReplyProfile;
    if(this.musicalPolicy!==undefined&&!['geometry-reference','phrase-return-v1'].includes(this.musicalPolicy))throw new RangeError('Unknown musical policy');
    if(this.musicalPolicy!==undefined&&(this.vocoderCarrier!=='melody-envelope'||this.melodyRoomEnabled))throw new RangeError('Policy requires dry envelope without melodyRoom');
    if(this.melodyRoomEnabled&&this.vocoderCarrier!=='melody-envelope')throw new RangeError('Melody Room requires envelope carrier');
    const {vocoderStem='mix',vocoderVoice=0,voiceMotion=0,spaceSource=0,branching=false,evolution=0,labScene='halo',grainSize=.08,pitchShift=0,pulseDepth=0,pulseRate=1,vocalStyle='clear',voiceBlend=.85,transformEnabled=true,texture='voice',scene='weave',rhythmMemory=false,restOnly=false,scenePatch=null,stem='all',layers={},color=.4,space=.55,music=.4,vocoder=0,vocoderBrightness=.5,vocoderArticulation=.5,room=space,echo=space,warmthEnabled=true,roomEnabled=true,echoEnabled=true,rumbleCleanup=false,monitor=true,onEvent=()=>{}}=presetControls(options,options.texture==='lab'?labPreset(options.labScene):{});
    this.companionMode=isCompanionMode(texture);
    this.directorVocalFx=texture==='director'?new DirectorVocalFx(rate):null;
    if(this.companionMode&&(this.melodyMode||vocoderStem==='carrier'))throw new RangeError('Live companion requires the processed human voice');
    if(this.melodyMode)validateMelody({texture,vocalStyle,music,vocoder,room,echo,pitchShift,pulseDepth,voiceMotion,spaceSource,evolution,branching,labScene:options.labScene},this.melodyRoomEnabled,this.musicalPolicy!==undefined);
    if(this.musicalPolicy!==undefined&&vocoderStem==='carrier'&&music!==0)throw new RangeError('Pure carrier diagnostic requires Music0');
    this.melodyRoom=this.melodyRoomEnabled?new MelodyRoom(rate):null;
    this.vocoderStem=vocoderStem==='carrier'?'carrier':'mix';this.vocoderHandover=new VocoderHandover(rate);this.rate=rate;this.inputCleanup=new InputCleanup(rate,rumbleCleanup);this.texture=texture;this.labScene=labScene;this.stem=stem;this.monitor=monitor;this.monitorGain=monitor?1:0;
    this.solo=false;this.enhanced=1;this.music=music;this.musicGain=music;
    this.vocal=new VocalProcessor(rate,{vocalStyle,voiceMotion,spaceSource,evolution,grainSize,pitchShift,pulseDepth,pulseRate,voiceBlend,transformEnabled,color,space,room,echo,warmthEnabled,roomEnabled,echoEnabled});
    this.vocoder=this.vocoderCarrier==='melody-envelope'?new EnvelopeMelodyVocoder(rate,{expressive:this.musicalPolicy==='phrase-return-v1',profile:this.melodyEnvelopeProfile}):this.melodyMode?new MelodyVocoder(rate):new HarmonyVocoder(rate,{maxTuningOffset:['bloom','lab'].includes(texture)?1.25:.75});
    this.vocoderTarget=this.vocoderMix=this.companionMode?0:vocoder;
    this.vocoderVoiceTarget=this.vocoderVoiceMix=!this.companionMode&&Number.isFinite(vocoderVoice)?Math.max(0,Math.min(1,vocoderVoice)):0;
    this.vocoder.setControls({vocoderBrightness,vocoderArticulation});
    this.melodyTracker=this.melodyMode?new PitchTracker(rate,{profile:'continuous'}):null;this.melodyPending=[];this.onEvent=onEvent;
    this.samples=0;this.lastAccepted=-Infinity;this.pending=[];this.vocoderWasActive=false;
    const isArrangement=this.companionMode||['duet','geometry','local','instrument','partner','scene','bloom','lab','follow'].includes(texture);
    this.backing=new Accompanist(rate,{musicalPolicy:this.musicalPolicy,partnerReplyProfile:this.partnerReplyProfile,texture:texture==='voice'?'flow':texture,stem,arrangement:isArrangement?texture:'evolving',layers,scene,rhythmMemory,restOnly,scenePatch,labBranch:branching,cinema:options.cinema===true,score:options.score,onEvent:event=>{
      if(this.melodyMode)this.pending.push(event);
      else{if(event.type==='harmony'||event.type==='tuning'||event.type==='pitch'&&event.acceptedMidi!==null)this.pending.push(event);onEvent(event);}
    }});
    if(texture==='lab')this.backing.composer.setLabRate(pulseRate);
    if(this.backing.decisionMode)this.backing.composer.setOutputEnabled(this.monitor&&this.music>0,0);
  }
  setControls(values){
    if(values.musicalPolicy!==undefined&&values.musicalPolicy!==this.musicalPolicy)throw new RangeError('Musical policy is initial-only');
    if(values.partnerReplyProfile!==undefined&&values.partnerReplyProfile!==this.partnerReplyProfile)throw new RangeError('Partner reply profile is initial-only');
    if(values.melodyRoom!==undefined&&values.melodyRoom!==this.melodyRoomEnabled)throw new RangeError('Melody Room is initial-only');
    if(values.vocoderCarrier!==undefined&&values.vocoderCarrier!==this.vocoderCarrier)throw new RangeError('Carrier mode is initial-only');
    if(values.melodyEnvelopeProfile!==undefined&&values.melodyEnvelopeProfile!==this.melodyEnvelopeProfile)throw new RangeError('Envelope profile is initial-only');
    if(this.melodyMode)validateMelody(values,this.melodyRoomEnabled,this.musicalPolicy!==undefined);
    if(this.musicalPolicy!==undefined&&this.vocoderStem==='carrier'&&values.music!==undefined&&values.music!==0)throw new RangeError('Pure carrier diagnostic requires Music0');
    if(this.backing.decisionMode){const monitor=typeof values.monitor==='boolean'?values.monitor:this.monitor,solo=monitor&&(typeof values.solo==='boolean'?values.solo:this.solo),music=Number.isFinite(values.music)?values.music:this.music;this.backing.composer.setOutputEnabled(monitor&&!solo&&music>0,this.samples/this.rate);}
    if(this.texture==='lab'&&typeof values.labScene==='string'){values=presetControls(values,labPreset(values.labScene));this.labScene=values.labScene;}
    if(this.texture==='lab'&&typeof values.branching==='boolean')this.backing.composer.setBranching(values.branching,this.samples/this.rate);
    if(typeof values.scene==='string')this.backing.setScene(values.scene);
    this.vocal.setControls(values);
    if(this.texture==='lab'&&Number.isFinite(values.pulseRate))this.backing.composer.setLabRate(values.pulseRate);
    this.vocoder.setControls(values);
    if(typeof values.rumbleCleanup==='boolean')this.inputCleanup.setEnabled(values.rumbleCleanup);
    if(Number.isFinite(values.music))this.music=Math.max(0,Math.min(1,values.music));
    if(!this.companionMode&&Number.isFinite(values.vocoderVoice))this.vocoderVoiceTarget=Math.max(0,Math.min(1,values.vocoderVoice));
    if(!this.companionMode&&Number.isFinite(values.vocoder))this.vocoderTarget=Math.max(0,Math.min(1,values.vocoder));
    if(typeof values.monitor==='boolean'){this.monitor=values.monitor;if(!this.monitor)this.solo=false;}
    if(typeof values.solo==='boolean')this.solo=this.monitor&&values.solo;
  }
  process(input,left,right){
    input=this.inputCleanup.process(input);
    if(this.melodyTracker)for(let i=0;i<input.length;i++){const frame=this.melodyTracker.push(Number.isFinite(input[i])?input[i]:0);if(frame)this.melodyPending.push({...frame,type:'melody-pitch',inputThroughSample:this.samples+i,time:(this.samples+i)/this.rate});}
    this.backing.process(input,left,right);
    this.blockSynthRoomSquare=0;this.blockForegroundFallbackSquare=0;this.blockSynthAvailableSamples=0;this.blockCarrierSquare=0;this.blockForegroundCarrierSquare=0;this.blockLegacyCarrierSquare=0;
    const fast=1-Math.exp(-1/(this.rate*.008)),smooth=1-Math.exp(-1/(this.rate*.025));
    for(let i=0;i<input.length;i++){
      const sample=this.samples+i;
      if(this.melodyRoom)this.melodyRoom.prepare(sample,!this.solo&&this.monitor&&this.vocoderVoiceTarget>0&&this.vocal.targets.room>0&&this.vocal.targets.roomOn>0&&this.vocoderStem!=='carrier');
      let melodyFrame=null;
      // Tie order: current continuous raw, then current fresh legacy admission, then audio.
      while(this.melodyPending.length&&this.melodyPending[0].inputThroughSample<=sample){const frame=this.melodyPending.shift();this.vocoder.observe(frame);this.onEvent(frame);melodyFrame=frame;}
      // Backing renders a block first. Apply its confirmed input events only at
      // their actual sample, so the carrier cannot see later input in the block.
      while(this.pending.length&&this.pending[0].inputThroughSample<=sample){
        const event=this.pending.shift();
        if(this.melodyMode){if(event.type==='pitch'&&event.acceptedMidi!==null)this.vocoder.confirmRegister(event);this.onEvent(event);}
        else if(event.type==='harmony')this.vocoder.setChord(event.notes);
        else if(event.type==='tuning')this.vocoder.setTuning(event.semitones,!event.newNote);
        else{this.lastAccepted=event.inputThroughSample;this.vocoder.setVocalPc((event.acceptedMidi%12+12)%12);}
      }
      if(this.melodyRoom&&melodyFrame)this.melodyRoom.observe(melodyFrame,this.vocoder.pitch);
      const x=Number.isFinite(input[i])?input[i]:0;this.vocal.tick(x);
      this.vocoderMix+=smooth*(this.vocoderTarget-this.vocoderMix);this.vocoderVoiceMix+=smooth*(this.vocoderVoiceTarget-this.vocoderVoiceMix);
      if(this.vocoderMix>1e-5||this.vocoderTarget>0||this.vocoderVoiceMix>1e-5||this.vocoderVoiceTarget>0||this.vocoderStem==='carrier'){this.vocoder.tick(x,this.melodyMode?sample:sample-this.lastAccepted<this.rate*.5,this.music>0);this.vocoderWasActive=true;}
      else if(this.vocoderWasActive){this.vocoder.clearTails();this.vocoderWasActive=false;}
      this.monitorGain+=fast*((this.monitor?1:0)-this.monitorGain);
      this.enhanced+=smooth*((this.solo?0:1)-this.enhanced);
      this.musicGain+=smooth*((this.solo?0:this.music)-this.musicGain);
      const dry=.72*x,enhance=this.enhanced;
      const blend=this.vocoderVoiceMix,scoreGain=this.backing.bridge?this.backing.bridgeScoreGains[i]:1;
      const readiness=this.vocoderHandover.tick(this.vocal.directVoice,this.vocoder.outL*scoreGain,this.vocoder.outR*scoreGain),usable=Math.min(readiness,this.melodyMode?this.vocoder.pitch.q:scoreGain),diagnostic=this.vocoderStem==='carrier';
      this.vocoderVoiceAvailable=usable;this.vocoderVoiceEffective=blend*usable;
      let processedL=this.vocal.outL,processedR=this.vocal.outR;
      const diagnosticGain=this.melodyMode?this.vocoder.pitch.q:scoreGain;
      if(diagnostic){processedL=this.vocoder.outL*diagnosticGain;processedR=this.vocoder.outR*diagnosticGain;}
      else if(blend>0){processedL=processedL*(1-blend)+blend*((1-usable)*this.vocal.directVoice+usable*this.vocoder.outL);processedR=processedR*(1-blend)+blend*((1-usable)*this.vocal.directVoice+usable*this.vocoder.outR);}
      // The ordinary voice's spatial FX precede carrier replacement. Give only
      // the actual available synth its own wet return, without reprocessing dry
      // voice or multiplying old natural-voice room memory during fallback.
      if(!this.melodyMode&&!diagnostic&&blend>1e-5&&!this.vocoderRoom)this.vocoderRoom=new VocoderRoom(this.rate);
      if(this.vocoderRoom){
        const send=diagnostic?0:blend*usable*enhance;
        this.vocoderRoom.tick(this.vocoder.outL*send,this.vocoder.outR*send,this.vocal.current,this.vocal.duck);
        if(!diagnostic){
          const wetL=this.vocoderRoom.outL,wetR=this.vocoderRoom.outR,g=this.monitorGain*enhance;
          if(wetL!==0||wetR!==0){processedL+=wetL;processedR+=wetR;}
          this.blockSynthRoomSquare+=g*g*(wetL*wetL+wetR*wetR)*.5;
        }
      }
      if(this.melodyRoom){
        const send=diagnostic?0:blend*usable*enhance;
        this.melodyRoom.tick(this.vocoder.outL*send,this.vocoder.outR*send,this.vocal.current,this.vocal.duck,sample,this.vocoder.pitch);
        if(!diagnostic){const wetL=this.melodyRoom.outL,wetR=this.melodyRoom.outR,g=this.monitorGain*enhance;processedL+=wetL;processedR+=wetR;this.blockSynthRoomSquare+=g*g*(wetL*wetL+wetR*wetR)*.5;}
      }
      if(!diagnostic&&blend>0){const fallback=this.monitorGain*enhance*blend*(1-usable)*this.vocal.directVoice;this.blockForegroundFallbackSquare+=fallback*fallback;if(usable>.7)this.blockSynthAvailableSamples++;}
      let voiceL=dry+(processedL-dry)*enhance,voiceR=dry+(processedR-dry)*enhance;
      if(this.directorVocalFx&&this.backing.isDirector){
        this.directorVocalFx.setEffect(VOCAL_FX_MODES[this.backing.directorFxIdx[i]],this.backing.directorFxInt[i]);
        const fxActive=Math.min(1,this.musicGain/0.25)*enhance;
        this.directorVocalFx.tick(voiceL,voiceR,this.vocal.directVoice,sample,this.backing.directorClock[i],this.backing.directorPulse[i],this.backing.directorPresence[i],fxActive);
        voiceL=this.directorVocalFx.outL;voiceR=this.directorVocalFx.outR;
      }
      // Adaptive music sits under the singer, and breath gaps let it forward.
      const musicGain=this.musicGain*.65*(.75+.25*this.vocal.duck);
      let carrierGain=this.stem==='all'?this.vocoderMix*Math.sqrt(Math.max(0,this.musicGain))*.6*(this.backing.bridge?this.backing.bridgeScoreGains[i]:1):0;
      if(blend>0)carrierGain*=1-blend;
      const carrierL=carrierGain*this.vocoder.outL,carrierR=carrierGain*this.vocoder.outR;
      const legacySquare=(carrierL*carrierL+carrierR*carrierR)*.5;this.blockLegacyCarrierSquare+=legacySquare;
      if(blend>0||diagnostic){const g=this.monitorGain*enhance*(diagnostic?diagnosticGain:blend*usable),a=g*this.vocoder.outL,b=g*this.vocoder.outR;this.blockForegroundCarrierSquare+=(a*a+b*b)*.5;this.blockCarrierSquare+=((carrierL+a)**2+(carrierR+b)**2)*.5;}else this.blockCarrierSquare+=legacySquare;
      left[i]=vocalCeiling(this.monitorGain*voiceL+musicGain*(1-.5*this.vocoderMix)*left[i]+carrierL);
      right[i]=vocalCeiling(this.monitorGain*voiceR+musicGain*(1-.5*this.vocoderMix)*right[i]+carrierR);
    }
    this.samples+=input.length;
  }
}
