import {BLOOM_PATCHES} from './bloom-patches.js';
import {Tone,Random} from '../vendor/chamber/dsp.js';import {clashes} from './lattice.js';import {SCENE_PATCHES,SCENE_LIMITS} from './scene-policies.js';
/** One lifecycle for every new-scene role. Old partner uses its original path. */
export class SceneVoiceBank {
 constructor(rate,patch=null){if(patch!==null&&!SCENE_PATCHES[patch])throw RangeError('Unknown scene voice patch');this.patch=patch;this.rate=rate;this.voices=[];this.random=new Map();this.outL=this.outR=0;}
 retire(v,time){if(v.retired)return;if(v.scene==='bloom')v.frozenPan=this.bloomPan(v,time);const level=v.tone.envelope(time);v.tone.timbre={...v.tone.timbre,release:.04};v.tone.releasedAt=time;v.tone.releaseLevel=level;v.tone.gateEnd=Math.min(v.tone.gateEnd,time);v.retired=true;}
 interrupt(time,cause={}){for(const v of this.voices)if(time<v.tone.gateEnd||(v.scene==='bloom'||v.labOwned)&&!v.tone.finished){if(v.scene==='shadow'&&cause.changed&&!cause.reentry&&!cause.sceneSwitch&&!clashes(v.baseMidi,cause.singerMidi))continue;this.retire(v,time);}}
 soundingPitches(time){return this.voices.filter(v=>!v.retired&&time<v.tone.gateEnd).map(v=>v.baseMidi);}
 retune(offset,time){for(const v of this.voices)if(!v.retired&&time<v.tone.gateEnd)v.tone.retune(v.baseMidi+offset);}
 relieve(singer,pads,time){for(const v of this.voices)if(!v.retired&&(clashes(v.baseMidi,singer)||pads.some(n=>clashes(v.baseMidi,n))))this.retire(v,time);}
 admit(e){
  if(e.scene==='bloom')return this.admitBloomBundle([e]).length===1;
  this.voices=this.voices.filter(v=>!v.tone.finished);if(this.voices.length>=SCENE_LIMITS.maxVoices)return false;const cap=e.scene==='weave'?3:e.scene==='shadow'?1:2;if(this.voices.filter(v=>v.scene===e.scene&&v.role===e.role&&!v.retired&&e.time<v.tone.gateEnd).length>=cap)return false;
  const patchName=this.patch??e.scene,patch=SCENE_PATCHES[patchName],timbre={...patch.timbre},controls={...patch.controls};controls.cutoff*=Math.max(.5,Math.min(1.5,e.brightness));if(patchName==='current')controls.cutoff=Math.min(e.phase==='voice'?640:1500,controls.cutoff);timbre.color=Math.min(1,timbre.color*(.7+.3*e.brightness));
  const used=this.voices.reduce((s,v)=>s+v.tone.envelope(e.time)*v.tone.velocity*v.tone.timbre.level,0),requested=e.velocity*timbre.level,available=Math.max(0,.90-used);if(available<requested*.5)return false;const velocity=Math.min(e.velocity,available/timbre.level);
  const key=e.scene+':'+e.role;if(!this.random.has(key))this.random.set(key,new Random(379+[...key].reduce((s,c)=>s+c.charCodeAt(0),0)));
  const tone=new Tone('scene-'+e.role,0,e.soundingMidi,e.time,e.time+e.duration,timbre,velocity,patch.pan,this.random.get(key));
  this.voices.push({tone,baseMidi:e.midi,scene:e.scene,role:e.role,controls,labOwned:!!e.labOwned,retired:false});return true;
 }
 bloomPan(v,time){return v.frozenPan??Math.max(-.85,Math.min(.85,v.tone.pan+(v.orbitDepth??0)*Math.sin(2*Math.PI*(v.orbitRate??.22)*(time-v.tone.start)+(v.orbitPhase??0))));}
 admitBloomBundle(events){
  if(!events.length)return [];this.voices=this.voices.filter(v=>!v.tone.finished);
  if(this.voices.length+events.length>SCENE_LIMITS.maxVoices)return [];
  const time=events[0].time,role=events[0].role,cap=role==='answer'?3:3;
  if(this.voices.filter(v=>v.scene==='bloom'&&v.role===role&&!v.retired&&time<v.tone.gateEnd).length+events.length>cap)return [];
  const used=this.voices.reduce((s,v)=>s+v.tone.envelope(time)*v.tone.velocity*v.tone.timbre.level,0),wanted=events.reduce((s,e)=>s+e.velocity*BLOOM_PATCHES[e.role].timbre.level,0),scale=Math.min(1,Math.max(0,.9-used)/Math.max(1e-9,wanted));
  if(scale<.35)return [];
  const admitted=[];
  for(const e of events){
   const patch=BLOOM_PATCHES[e.role],key='bloom:'+e.role;if(!this.random.has(key))this.random.set(key,new Random(389+[...key].reduce((s,c)=>s+c.charCodeAt(0),0)));
   const timbre={...patch.timbre},controls={...patch.controls},velocity=e.velocity*scale,pan=e.pan??patch.pan;
   const tone=new Tone('scene-'+e.role,0,e.soundingMidi,e.time,e.time+e.duration,timbre,velocity,pan,this.random.get(key));
   this.voices.push({tone,baseMidi:e.midi,scene:'bloom',role:e.role,controls,baseCutoff:controls.cutoff,orbitPhase:e.orbitPhase??0,orbitRate:e.orbitRate??.22,orbitDepth:e.orbitDepth??.12,retired:false});admitted.push({...e,velocity});
  }
  return admitted;
 }
 tick(time,stem='all'){
  this.outL=this.outR=0;
  for(const v of this.voices){if(v.scene==='bloom'&&!v.retired)v.controls.cutoff=v.baseCutoff*Math.exp(.12*Math.sin(2*Math.PI*.18*(time-v.tone.start)+v.orbitPhase));const value=v.tone.tick(time,this.rate,v.controls);if(stem==='all'||stem==='scene-'+v.role){const pan=v.scene==='bloom'?this.bloomPan(v,time):v.tone.pan;this.outL+=value*Math.sqrt((1-pan)/2);this.outR+=value*Math.sqrt((1+pan)/2);}}
  if(Math.round(time*this.rate)%128===0)this.voices=this.voices.filter(v=>!v.tone.finished);
 }
}
