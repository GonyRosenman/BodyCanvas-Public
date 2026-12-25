import {SCENES,SCENE_LIMITS,classifyGesture} from './scene-policies.js';
/** Authored scene routing from trailing accepted coverage, never genre truth. */
export class SceneRouter {
 constructor(choice='weave'){
  if(choice!=='auto'&&!SCENES.includes(choice))throw RangeError('Unknown scene');
  this.choice=choice;this.active=choice==='auto'?'weave':choice;this.clear();this.generation=null;
 }
 clear(){this.candidate=null;this.evidence=0;this.residence=0;this.lastSample=null;this.previousFresh=false;this.window=[];this.kind='phrased';}
 setChoice(choice){if(choice!=='auto'&&!SCENES.includes(choice))throw RangeError('Unknown scene');const from=this.active;this.choice=choice;this.clear();if(choice!=='auto')this.active=choice;return from===this.active?null:{from,to:this.active};}
 observe(s,rate,gesture){
  if(this.generation!==s.generation){this.clear();this.generation=s.generation;}
  const dt=s.freshAccepted&&this.previousFresh&&this.lastSample!==null?Math.min(.02,(s.inputThroughSample-this.lastSample)/rate):0;
  this.lastSample=s.inputThroughSample;this.previousFresh=s.freshAccepted;this.residence+=dt;
  if(this.choice!=='auto'||!s.freshAccepted)return;
  this.kind=gesture??classifyGesture(s,this.kind);const token=s.motif.at(-1)?.sample;
  if(this.kind==='held')for(const f of this.window)if(f.token===token)f.gesture='held';
  if(dt>0)this.window.push({dt,gesture:this.kind,token});
  let coverage=this.window.reduce((n,f)=>n+f.dt,0);while(this.window.length&&coverage-this.window[0].dt>=2){coverage-=this.window.shift().dt;}
  if(coverage<1.2)return;
  const moving=this.window.filter(f=>f.gesture==='moving').reduce((n,f)=>n+f.dt,0)/coverage,held=this.window.filter(f=>f.gesture==='held').reduce((n,f)=>n+f.dt,0)/coverage;
  const target=moving>=.5?'shadow':held>=.5?'weave':this.active;
  if(target===this.active){this.candidate=null;this.evidence=0;return;}
  if(target!==this.candidate){this.candidate=target;this.evidence=0;}else this.evidence+=dt;
 }
 execute(s,time,boundary){
  if(!this.candidate||!s.freshAccepted||this.evidence<SCENE_LIMITS.routePersistenceSeconds||this.residence<SCENE_LIMITS.routeResidenceSeconds)return null;
  const from=this.active;this.active=this.candidate;this.candidate=null;this.evidence=0;this.residence=0;
  return {type:'scene-transition',time,from,to:this.active,boundary,descriptorSample:s.inputThroughSample,reason:'persistent accepted gesture policy'};
 }
}
