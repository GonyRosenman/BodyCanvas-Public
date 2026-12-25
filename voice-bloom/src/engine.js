import {Companion as LiveCompanion} from './companion.js';
import {DialogueCompanion} from './dialogue-companion.js';
import {SpontaneousCompanion} from './spontaneous-companion.js';
import {VOCAL_FX_MODES} from './director-vocal-fx.js';
import {isCompanionMode} from './companion-mode.js';

const VOCAL_FX_INDEX = Object.fromEntries(VOCAL_FX_MODES.map((m, idx) => [m, idx]));
import {MotionBridge} from './motion-bridge.js';
import {PitchTracker} from './pitch.js';
import {HarmonyFollower} from './harmony.js';
import {Tone, Random, Master} from '../vendor/chamber/dsp.js';
import {FxChain, PATCHES} from '../vendor/chamber/fx.js';
import {SustainComposer} from './arrangement.js';
import {HarmonicBell} from './bell.js';
import {SingerDuet} from './duet.js';
import {GeometryComposer} from './geometry.js';
import {LocalGeometryComposer} from './local-geometry.js';
import {InstrumentComposer} from './instrument.js';
import {MelodicPartner} from './partner.js';
import {SceneComposer} from './scene-composer.js';
import {BloomComposer} from './bloom-composer.js';
import {SceneVoiceBank} from './scene-voices.js';
import {PhraseReturnComposer} from './phrase-return.js';

const PAD_RELIEF_SECONDS = .035;
const PARTNER_FM = {wave:'fm',attack:.018,decay:.28,sustain:.45,release:.10,level:.85,color:.08,glide:.008};
const PARTNER_PLUCK = {...PARTNER_FM,wave:'mallet',attack:.008,decay:.11,sustain:0,release:.055};

/** Shared streaming engine: replay, microphone and exported WAV use this exact path. */
export class Accompanist {
  constructor(sampleRate, {onEvent = () => {}, texture = 'flow', arrangement = 'evolving', stem = 'all', layers = {}, scene = 'weave',rhythmMemory=false,restOnly=false,scenePatch=null,labBranch=false,musicalPolicy,partnerReplyProfile,cinema=false,score} = {}) {
    if(musicalPolicy!==undefined&&(!['geometry-reference','phrase-return-v1'].includes(musicalPolicy)||arrangement!=='geometry'))throw new RangeError('Musical policy requires geometry arrangement');
    this.decisionMode=musicalPolicy==='phrase-return-v1';
    if(partnerReplyProfile!==undefined&&(!this.decisionMode||partnerReplyProfile!=='pluck'))throw new RangeError('Pluck requires the phrase-return policy');
    const replyTimbre=partnerReplyProfile==='pluck'?PARTNER_PLUCK:PARTNER_FM;
    this.sampleRate = sampleRate; this.onEvent = onEvent; this.texture = texture;
    this.stem = stem; this.padVoices = []; this.reliefPc = null;
    this.lab=arrangement==='lab';this.bloom=arrangement==='bloom'||this.lab;this.bridge=this.bloom?new MotionBridge(sampleRate,e=>this.onEvent({...e,inputThroughSample:this.samples})):null;this.bridgeScoreGains=new Float64Array(128);this.sceneMode=arrangement==='scene'||this.bloom;this.sceneVoices=this.sceneMode?new SceneVoiceBank(sampleRate,scenePatch):null;
    this.partner=arrangement==='partner';this.instrument=arrangement==='instrument'||this.partner||this.sceneMode;
    this.duet=['duet','geometry','local','instrument','partner','scene','bloom','lab'].includes(arrangement);this.tuningOffset=0;
    const useCompanion = isCompanionMode(arrangement);
    this.pitch = new PitchTracker(sampleRate, {profile: useCompanion ? 'continuous' : 'legacy', refineObservation: useCompanion});
    this.harmony = new HarmonyFollower({estimateOnly: arrangement !== 'follow', relativeNotes: this.bloom});
    this.samples = 0; this.level = 0; this.target = 0; this.lastVoiced = -Infinity;
    this.nextPulse = 0; this.step = 0; this.tones = []; this.random = new Random(266);
    this.layerRandom = new Random(287); // Additional colors never consume the baseline's oscillator phases.
    this.layerTargets = {body:.75,arps:.65,air:.45}; this.setLayers(layers); this.layerMix={...this.layerTargets};
    this.stats = {pitchFrames: 0, voicedFrames: 0, chordChanges: 0, arrangedNotes: 0};
    this.lastVocalPc = null;
    if (useCompanion) {
      if (arrangement === 'director') {
        this.isDirector = true;
        this.directorFxIdx = new Uint8Array(128);
        this.directorFxInt = new Float64Array(128);
        this.directorClock = new Float64Array(128);
        this.directorPulse = new Float64Array(128);
        this.directorPresence = new Float64Array(128);
        this.companion = new SpontaneousCompanion(sampleRate, event => this.onEvent({...event, inputThroughSample: this.samples}), {cinema,score});
      } else {
        const Arrangement = arrangement === 'dialogue' ? DialogueCompanion : LiveCompanion;
        this.companion = new Arrangement(sampleRate);
      }
      return;
    }
    this.padScale=1;this.padScaleTarget=1;
    // Pad oscillators are constructed only at actual committed pitches.
    this.fx = new FxChain(sampleRate, {...PATCHES.velvet.fx, chorus: .03, chorusCents: 1, echo: {beats: .75, feedback: .08, mix: .04}, hall: {...PATCHES.velvet.fx.hall, mix: .12, decay: 1.3, shimmer: 0}, tilt: 0, glue: 0});
    this.fx.setTempo(arrangement === 'evolving' ? 64 : 72); this.fx.setControls({space: .22, freeze: 0});
    this.master = new Master(sampleRate);
    this.controls = {cutoff: 2100, color: .15, detune: 0, drive: 0, chorus: 0, upper: 0, modulation: 0, glide: .01, resonance: 0};
    this.timbre = {wave: 'mallet', attack: .008, decay: .28, sustain: .05, release: .55, level: .26, color: .1, glide: .01};
    this.padTimbre = {wave: 'bow', attack: .3, decay: .9, sustain: .75, release: .35, level: .32, color: .16, glide: .025};
    if(this.duet)this.padTimbre={...this.padTimbre,wave:'fm',attack:.12,release:.16,level:.48,color:.035,glide:.01};
    if(this.instrument)this.padTimbre={...this.padTimbre,attack:.03,release:.10};
    if(this.partner||this.sceneMode)this.padTimbre={...this.padTimbre,level:.26};
    if(this.bloom){this.padTimbre={...this.padTimbre,attack:.09,decay:.8,sustain:.86,release:.14,level:.52,color:.08};this.controls={...this.controls,cutoff:2600,color:.1,upper:.08};}
    this.partnerControls={...this.controls,cutoff:5000,color:.12,upper:.12};
    this.roughTimbre={...this.padTimbre,wave:'acid',attack:.4,level:.26,color:.48};
    this.roughControls={...this.controls,cutoff:1500,color:.42,drive:1.1,resonance:.1};
    this.rippleControls={...this.controls,cutoff:2600,color:.5,drive:.7,resonance:.12};
    this.haloControls={...this.controls,cutoff:5200,color:.65,upper:.2,modulation:.3};
    this.composer = arrangement === 'evolving' ? new SustainComposer({layered:texture==='layered',
      onHarmony: event => this.applyHarmony(event),
      onNote: event => {
        if (texture === 'pad' && event.lane !== 'bass') return;
        const bass = event.lane === 'bass',extra=['ripple','halo'].includes(event.lane);
        if (stem !== 'all' && stem !== (event.lane==='bell'?'bells':event.lane)) return;
        if(extra&&!this.composer.fresh(event.time))return;
        if (bass) {
          const d=this.reliefPc===null?0:Math.abs(((event.midi-this.reliefPc+6)%12+12)%12-6),gain=[1,6].includes(d)?0:1;
          this.tones.push(Object.assign(new Tone('bass',0,event.midi,event.time,event.time+event.duration,{...this.timbre,wave:'fm',attack:.025,decay:.6,sustain:.35,release:.3,level:.34,color:.03},event.velocity,0,this.random),{reliefGain:gain,reliefWant:gain}));
        }
        else if(extra){
          const high=event.lane==='halo';
          this.tones.push(new Tone(event.lane,0,event.midi,event.time,event.time+event.duration,{...this.timbre,wave:high?'fm':'acid',attack:high?.018:.009,decay:high?.27:.16,sustain:high?.18:.08,release:high?.16:.12,level:high?.6:.62,color:high?.72:.5},event.velocity,high?.32:-.28,this.layerRandom));
        }
        else this.tones.push(new HarmonicBell(event.midi,event.time,event.duration,event.velocity,-.12));
        this.stats.arrangedNotes++; this.onEvent({...event, inputThroughSample: this.samples});
      }, onEvent: event => this.onEvent({...event, inputThroughSample: this.samples})}) : null;
    const Companion=this.decisionMode?PhraseReturnComposer:this.bloom?BloomComposer:this.sceneMode?SceneComposer:this.partner?MelodicPartner:this.instrument?InstrumentComposer:arrangement==='local'?LocalGeometryComposer:arrangement==='geometry'?GeometryComposer:SingerDuet;
    if(this.duet)this.composer=new Companion({sampleRate,scene,rhythmMemory,restOnly,lab:this.lab,branching:labBranch,canAnswer:()=>!this.bridge||(!this.bridge.active&&!this.bridge.silenced&&this.bridge.scoreGain>.95),onBundle:events=>{const admitted=this.sceneVoices.admitBloomBundle(events);for(const e of admitted){this.stats.arrangedNotes++;this.onEvent({...e,inputThroughSample:this.samples});}return admitted;},padPitches:()=>[...this.intendedPadPitches(),...this.sceneVoices.soundingPitches(this.samples/this.sampleRate)],onHarmony:e=>this.applyHarmony(e),onInterrupt:time=>{
      for(const tone of this.tones)if(['response','partner'].includes(tone.lane))tone.release(time);
      this.sceneVoices?.interrupt(time,this.composer?.interruptCause);
    },onNote:e=>{
      if(this.sceneMode){if(this.lab)e={...e,labOwned:true};if(!this.sceneVoices.admit(e))return false;this.stats.arrangedNotes++;this.onEvent({...e,inputThroughSample:this.samples});return true;}
      if(this.stem!=='all'&&this.stem!==e.lane)return;
      const tone=e.lane==='partner'?new Tone('partner',0,e.soundingMidi,e.time,e.time+e.duration,{...replyTimbre},e.velocity,-.22,this.layerRandom):new HarmonicBell(e.soundingMidi,e.time,e.duration,e.velocity,e.step%2?.18:-.18);
      tone.lane=e.lane;tone.baseMidi=e.midi;this.tones.push(tone);this.stats.arrangedNotes++;
      this.onEvent({...e,inputThroughSample:this.samples,triggerAcceptedSample:Math.round(e.triggerAcceptedTime*this.sampleRate)});
    },onTune:e=>{
      this.tuningOffset=e.semitones;
      if(!e.newNote)for(const voice of this.padVoices)if(voice.tone.gateEnd===Infinity)voice.tone.retune(voice.baseMidi+e.semitones);
      if(!e.newNote)for(const tone of this.tones)if(tone.lane==='partner'&&e.time<tone.gateEnd)tone.retune(tone.baseMidi+e.semitones);
      if(!e.newNote)this.sceneVoices?.retune(e.semitones,e.time);
      this.onEvent({...e,inputThroughSample:this.samples});
    },onEvent:e=>this.onEvent({...e,inputThroughSample:this.samples})});
    this.setLayers(layers);
  }
  intendedPadPitches(){return this.padVoices.filter(v=>v.want>0&&v.tone.gateEnd===Infinity).map(v=>v.baseMidi??v.tone.midi);}
  setScene(scene){this.composer?.setScene?.(scene,this.samples/this.sampleRate);}
  setLayers(values={}) {
    for(const key of ['body','arps','air'])if(Number.isFinite(values[key]))this.layerTargets[key]=Math.max(0,Math.min(1,values[key]));
    if(this.composer){this.composer.activity=this.layerTargets.arps;this.composer.air=this.layerTargets.air;}
  }
  applyHarmony(change) {
    // Balance follows the committed voicing, never the count of fading slots.
    this.padScaleTarget=1/Math.sqrt(Math.max(1,change.notes.length));
    for (const voice of this.padVoices) {
      const note = voice.baseMidi ?? voice.tone.midi;
      if (change.notes.includes(note)) continue;
      const retiring = voice.tone;
      // Give an adjacent replacement room to enter. Keep the fade on this
      // newly retiring voice, leaving shared timbre and older tails intact.
      if (this.decisionMode && retiring.gateEnd===Infinity &&
          change.geometry?.moves.some(move=>move.from===note&&Math.abs(move.to-note)===1)) {
        retiring.timbre={...retiring.timbre,release:PAD_RELIEF_SECONDS};
      }
      retiring.release(change.time);
      voice.rough?.release(change.time);
    }
    for(const note of change.notes)if(!this.padVoices.some(v=>(v.baseMidi??v.tone.midi)===note&&v.tone.gateEnd===Infinity)) {
      const distance=this.reliefPc===null?0:Math.abs(((note-this.reliefPc+6)%12+12)%12-6),want=[1,6].includes(distance)?0:1;
      const tone=new Tone('pad',0,note,change.time,Infinity,this.padTimbre,.42,0,this.random,true);
      if(this.duet)tone.retune(note+this.tuningOffset);
      this.padVoices.push({baseMidi:note,tone,rough:this.texture==='layered'?new Tone('pad',0,note,change.time,Infinity,this.roughTimbre,.42,0,this.layerRandom,true):null,gain:want,want});
    }
    if(this.duet)for(const voice of this.padVoices)if(voice.tone.gateEnd===Infinity)voice.tone.retune(voice.baseMidi+this.tuningOffset);
    if (change.supportPcs) for (const tone of this.tones) if (!change.supportPcs.includes(((tone.baseMidi??tone.midi) % 12 + 12) % 12)) tone.release(change.time);
    this.stats.chordChanges++;
    this.onEvent({...change, inputThroughSample: this.samples, outputDecisionSample: this.samples});
  }
  consume(frame) {
    const time = this.samples / this.sampleRate;
    this.stats.pitchFrames++;
    const voiced = frame.midi !== null && frame.confidence >= .84;
    if (voiced) {this.lastVoiced = time; this.stats.voicedFrames++;}
    const change = this.harmony.update(frame, time);
    if (change) this.applyHarmony(change);
    const vocal = this.harmony.vocal;
    const acceptedMidi = vocal && Math.abs(time - vocal.time) < .001 ? vocal.midi : null;
    this.companion?.observe(this.samples, frame.midi, acceptedMidi, frame.confidence, frame.rms, frame.refinedHz ?? null, frame.refinedMidi ?? null);
    if(this.bloom&&this.harmony.referenceAcquired){
      // Provisional labels are not melodic evidence. Begin the confirmed frame
      // with empty tonal/local/motif memory; the raw voice never changes.
      this.composer.reset();this.composer.gesture.reset();this.lastVocalPc=null;
      this.onEvent({type:'note-reference',time,...this.harmony.referenceChange,offset:this.harmony.noteReference,reason:'settled sung frame acquired',inputThroughSample:this.samples});
    }
    if(vocal&&Math.abs(time-vocal.time)<.001){
      this.reliefPc=vocal.pc;
      for(const voice of this.padVoices){const d=Math.abs((((voice.baseMidi??voice.tone.midi)-vocal.pc+6)%12+12)%12-6);voice.want=[1,6].includes(d)?0:1;}
      for(const tone of this.tones){
        const d=Math.abs(((tone.midi-vocal.pc+6)%12+12)%12-6);
        if(tone.lane==='bass')tone.reliefWant=[1,6].includes(d)?0:1;
        else if(['bell','ripple','halo'].includes(tone.lane)&&[1,6].includes(d))tone.release(time);
      }
    }
    if (vocal && vocal.pc !== this.lastVocalPc) {
      this.lastVocalPc = vocal.pc;
      this.onEvent({type: 'vocal-note', time, ...vocal, inputThroughSample: this.samples});
    }
    if(this.sceneMode||this.partner||this.decisionMode)this.composer.prepareContext({inputThroughSample:this.samples,voiced,acceptedMidi:vocal&&Math.abs(time-vocal.time)<.001?vocal.midi:null,rms:frame.rms});
    this.composer?.hear(vocal, time, voiced, this.duet?this.harmony.centerMidi:this.harmony.key);
    if(this.sceneMode&&vocal&&Math.abs(time-vocal.time)<.001)this.sceneVoices.relieve(vocal.midi,this.intendedPadPitches(),time);
    if(this.bridge){
      const weight=t=>{const a=time-t.start,p=t.timbre,normal=z=>z<p.attack?t.attackFrom+(1-t.attackFrom)*z/Math.max(.001,p.attack):p.sustain+(1-p.sustain)*Math.exp(-(z-p.attack)/Math.max(.015,p.decay));let env=normal(a);if(t.releasedAt!==Infinity)env=t.releaseLevel*Math.max(0,1-(time-t.releasedAt)/Math.max(.008,p.release))**2;else if(time>=t.gateEnd)env=normal(t.gateEnd-t.start)*Math.max(0,1-(time-t.gateEnd)/Math.max(.008,p.release))**2;return env*t.velocity*p.level;};
      const tones=[...this.padVoices.filter(v=>v.gain>.05&&weight(v.tone)*v.gain>.01).map(v=>v.tone),...this.sceneVoices.voices.filter(v=>!v.tone.finished&&weight(v.tone)>.01).map(v=>v.tone)];
      const pitches=tones.map(t=>69+12*Math.log2(t.frequency/440));for(const n of this.composer.current?.notes??[])pitches.push(n+this.tuningOffset);
      this.bridge.observe({time,voiced,center:this.harmony.centerMidi,rawMidi:frame.midi,rms:frame.rms,accepted:vocal&&Math.abs(time-vocal.time)<.001?vocal.midi:null,scoreCenter:this.composer?.vocal?this.composer.vocal.midi+this.tuningOffset:null,soundingPitches:pitches,rebase:!!this.harmony.referenceAcquired});
    }
    const current = this.composer ? this.composer.current : this.harmony.chord;
    const supported = this.composer ? this.composer.live(time) : time - this.lastVoiced < .18;
    this.target = current && supported ? Math.min(.8, .24 + frame.rms * 2.2) : 0;
    this.onEvent({type: 'pitch', time, ...frame, voiced, acceptedMidi,
      centerMidi:this.harmony.centerMidi, tuningSemitones:this.duet?this.tuningOffset:0,
      ...(this.bloom?{referenceOffset:this.harmony.noteReference,referenceReady:this.harmony.referenceReady,outputOwner:this.bridge.active?'bridge':this.bridge.silenced?'muted':'score'}:{}),
      ...(this.companion?{companionMidi:this.companion.note,refinedHz:frame.refinedHz??null,refinedMidi:frame.refinedMidi??null}:{}),
      supported: this.target > 0, heldVoicedSeconds: this.composer?.hold ?? null, inputThroughSample: this.samples});
  }
  process(input, left, right) {
    if (input.length !== left.length || input.length !== right.length) throw Error('Input/output lengths differ');
    if (this.companion) {
      if (this.isDirector && this.directorClock.length < input.length) {
        this.directorFxIdx = new Uint8Array(input.length);
        this.directorFxInt = new Float64Array(input.length);
        this.directorClock = new Float64Array(input.length);
        this.directorPulse = new Float64Array(input.length);
        this.directorPresence = new Float64Array(input.length);
      }
      for (let i = 0; i < input.length; i++) {
        const x = Number.isFinite(input[i]) ? input[i] : 0;
        const frame = this.pitch.push(x);
        if (frame) this.consume(frame);
        const value = this.companion.tick(this.samples, x);
        if (this.isDirector) {
          this.directorFxIdx[i] = VOCAL_FX_INDEX[this.companion.vocalFx] ?? 0;
          this.directorFxInt[i] = this.companion.vocalFxIntensity;
          this.directorClock[i] = this.companion.clock;
          this.directorPulse[i] = this.companion.pulse;
          this.directorPresence[i] = this.companion.vocalPresence;
        }
        const valid = this.stem === 'all' && Number.isFinite(value);
        const side = this.companion.side;
        if (valid && Number.isFinite(side) && side !== 0 && left !== right) {
          left[i] = value + side;
          right[i] = value - side;
        } else left[i] = right[i] = valid ? value : 0;
        this.samples++;
      }
      return;
    }
    if(this.bridge&&this.bridgeScoreGains.length<input.length)this.bridgeScoreGains=new Float64Array(input.length);
    for (let i = 0; i < input.length; i++) {
      const x = Number.isFinite(input[i]) ? input[i] : 0;
      const frame = this.pitch.push(x);
      if (frame) this.consume(frame);
      const time = this.samples / this.sampleRate;
      this.composer?.tick(time);this.bridge?.tick(time);if(this.bridge)this.bridgeScoreGains[i]=this.bridge.scoreGain;
      if(this.texture==='layered'){
        const smoothing=1-Math.exp(-1/(this.sampleRate*.04));
        for(const key of ['body','arps','air'])this.layerMix[key]+=smoothing*(this.layerTargets[key]-this.layerMix[key]);
        if(this.samples%128===0){
          const air=this.layerMix.air,beat=time*64/60;
          this.roughControls.cutoff=1000+air*(1000+700*Math.sin(2*Math.PI*beat/4));
          this.roughControls.drive=.5+this.layerMix.body;
          this.rippleControls.cutoff=1500+air*(1900+1100*Math.sin(2*Math.PI*beat/2));
          this.haloControls.cutoff=2800+air*(3200+1600*Math.sin(2*Math.PI*beat));
          this.haloControls.color=.3+air*.6;
        }
      }
      if(this.instrument||this.decisionMode)this.target=Math.min(.8,.24+this.composer.lastRms*2.2)*this.composer.responseGain(time);
      else if (time - this.lastVoiced > .22) this.target = 0;
      const tau = this.target > this.level ? this.instrument?.04:.22 : this.duet?.24:.65;
      this.level += (1 - Math.exp(-1 / (this.sampleRate * tau))) * (this.target - this.level);
      // This is a quiet authored pulse, explicitly NOT estimated singer tempo.
      if (!this.composer && this.texture === 'flow' && time >= this.nextPulse && this.level > .08 && this.harmony.chord) {
        const notes = this.harmony.chord.notes;
        if (notes.length >= 3) {
          const order = [0, 2, 1, 2];
          this.tones.push(new Tone('bells', 0, notes[order[this.step++ % 4]] + 12, time, time + .16, this.timbre, .13, this.step % 2 ? -.3 : .3, this.random));
        }
        this.nextPulse = time + 60 / 72 / 2;
      }
      let pad=0;
      for(const voice of this.padVoices){
        voice.gain+=(1-Math.exp(-1/(this.sampleRate*(voice.want<voice.gain ? PAD_RELIEF_SECONDS : .16))))*(voice.want-voice.gain);
        const soft=voice.tone.tick(time,this.sampleRate,this.controls);
        const rough=voice.rough?.tick(time,this.sampleRate,this.roughControls)??0;
        pad+=(this.texture==='layered'?(soft*.8+rough*.85)*this.layerMix.body*1.6:soft)*voice.gain;
      }
      this.padScale+=(1-Math.exp(-1/(this.sampleRate*.08)))*(this.padScaleTarget-this.padScale);
      pad*=this.level*(this.bloom?.85:.5)*this.padScale;
      let l = this.stem==='all'||this.stem==='pad'?pad:0, r=l,responseL=0,responseR=0;
      if(this.bloom){responseL=l;responseR=r;l=r=0;} // Owned body bypasses shared reverb memory.
      for (const tone of this.tones) {
        const controls=tone.lane==='partner'?this.partnerControls:tone.lane==='ripple'?this.rippleControls:tone.lane==='halo'?this.haloControls:this.controls;
        const layerGain=this.texture!=='layered'?1:tone.lane==='ripple'?this.layerMix.arps:tone.lane==='halo'?this.layerMix.arps*this.layerMix.air:tone.lane==='bell'?.8:1;
        if(tone.lane==='bass')tone.reliefGain+=(1-Math.exp(-1/(this.sampleRate*(tone.reliefWant<tone.reliefGain?.035:.16))))*(tone.reliefWant-tone.reliefGain);
        const value=tone.tick(time,this.sampleRate,controls)*this.level*layerGain*(tone.reliefGain??1);
        if(['response','partner'].includes(tone.lane)){responseL+=value*Math.sqrt((1-tone.pan)/2);responseR+=value*Math.sqrt((1+tone.pan)/2);continue;}
        l+=value*Math.sqrt((1-tone.pan)/2);r+=value*Math.sqrt((1+tone.pan)/2);
      }
      if (this.samples % 128 === 0) {this.tones = this.tones.filter(t => !t.finished);this.padVoices=this.padVoices.filter(v=>!v.tone.finished);}
      if(this.sceneVoices){this.sceneVoices.tick(time,this.stem);responseL+=this.sceneVoices.outL*this.level;responseR+=this.sceneVoices.outR*this.level;}
      this.fx.tick(l, r);
      // Response bells bypass shared music reverb: a reentry can retire the
      // actual old notes promptly instead of leaving a stale echo schedule.
      if(this.bridge){const include=this.stem==='all'||this.stem==='bridge';this.master.tick((this.fx.outL+responseL)*this.bridge.scoreGain+(include?this.bridge.outL:0),(this.fx.outR+responseR)*this.bridge.scoreGain+(include?this.bridge.outR:0));}else this.master.tick(this.fx.outL+responseL, this.fx.outR+responseR);
      left[i] = this.master.outL; right[i] = this.master.outR;
      this.samples++;
    }
  }
}
