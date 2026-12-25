const clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
export const SCENES=['weave','shadow','current'];
export const SCENE_LIMITS={maxVoices:6,movingRateHz:1.2,heldSeconds:.9,routePersistenceSeconds:.3,routeResidenceSeconds:2.5};
export function classifyGesture(s,previous='phrased'){return s.heldAcceptedSeconds>=SCENE_LIMITS.heldSeconds?'held':s.registeredChangeCount3s>=3||previous==='moving'&&s.registeredChangeCount3s>1?'moving':'phrased';}
const base={detune:0,drive:0,chorus:0,upper:0,modulation:0,glide:.01,resonance:0};
export const SCENE_PATCHES={
 weave:{timbre:{wave:'mallet',attack:.008,decay:.34,sustain:.15,release:.14,level:.80,color:.30,glide:.01},controls:{...base,cutoff:5800,color:.30,upper:.10},pan:-.18},
 shadow:{timbre:{wave:'bow',attack:.065,decay:.55,sustain:.65,release:.10,level:.63,color:.10,glide:.01},controls:{...base,cutoff:2600,color:.12},pan:.12},
 current:{timbre:{wave:'acid',attack:.012,decay:.18,sustain:.20,release:.09,level:.58,color:.40,glide:.01},controls:{...base,cutoff:640,color:.40,drive:.35,resonance:.12},pan:-.12}
};
export function scenePolicy(scene,s,gesture=classifyGesture(s)){
 const energy=clamp(s.relativeLevel??1,.35,1.6),gaps=s.motif.map(n=>n.gapSeconds).filter(n=>n!==null&&n>.08&&n<1.5).sort((a,b)=>a-b),ioi=gaps.length?gaps[gaps.length>>1]:.64;
 const held=gesture==='held',moving=gesture==='moving';
 if(scene==='shadow')return {gesture,energy,interval:moving?.9:held?.62:.76,duration:moving?.72:.54,band:[-5,12],figure:[0,1,0,-1],brightness:energy*.65,reason:moving?'sustain around moving voice':'contrary lyrical steps'};
 if(scene==='current')return {gesture,energy,interval:moving?.72:held?.23:.38,duration:moving?.32:held?.14:.21,band:[-12,7],figure:[0,0,2,1,3,1],brightness:energy*(held?1.2:.8),reason:held?'held filter sequence':'sparse rotating accents'};
 return {gesture,energy,interval:moving?.72:held?.20:clamp(ioi*.5,.24,.42),duration:moving?.43:held?.16:.24,band:[-5,14],figure:held?[0,2,1,3]:[0,1,2,1],brightness:energy,reason:moving?'thin under moving voice':held?'grow broken figure under held voice':'gesture-rate broken figure'};
}
