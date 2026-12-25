/* Owned foreground synthesis. No score, body policy or pattern clock lives here. */
window.BodyCanvasInstrument = (() => {
 const legacy={voice:'legacy',articulation:'pluck',color:.45,index:.5,drive:.15,glide:0,release:.4};
 const hz=n=>440*Math.pow(2,(n-69)/12),copy=x=>JSON.parse(JSON.stringify(x));
 const spectrum=s=>({carrier:s.spectrum?.carrier??'custom',ratio:s.spectrum?.ratio??2});
 function create({ac,origin,elapsed,controller,output,legacyTrigger,receipt,allocateOrbit,retainHistory=true}){
  const epochs={keys:[],arp:[]},voices=[],blocks=[];let serial=0,orbitSerial=10000,wave=null;
  const curve=new Float32Array(4097);for(let i=0;i<curve.length;i++)curve[i]=Math.tanh(4*(2*i/(curve.length-1)-1))/Math.tanh(4);
  const epochAt=(lane,time)=>epochs[lane].filter(e=>e.at<=time+1e-9).at(-1)||{settings:legacy,generation:0,at:0};
  const at=(lane,time)=>epochAt(lane,time).settings;
  const effective=s=>diagnostic==='legacy_instrument'?'legacy':s.voice;
  let diagnostic='none';
  function nominal(v,time){let p=v.initialMidi;for(const c of v.curves){if(time<c.start)break;p=c.end>c.start?c.from+(c.to-c.from)*Math.max(0,Math.min(1,(time-c.start)/(c.end-c.start))):c.to;}return p;}
  function envelope(v,time){const points=v.envelope;if(time<=points[0].at)return points[0].value;for(let i=1;i<points.length;i++)if(time<=points[i].at){const a=points[i-1],b=points[i];return b.at===a.at?b.value:a.value+(b.value-a.value)*(time-a.at)/(b.at-a.at);}return points.at(-1).value;}
  function setEnvelope(v,onset,end,settings,legato){
   const level=legato?envelope(v,onset):0,attack=settings.articulation==='pluck'?.004:.025,sustain=settings.articulation==='pluck'?.025:.6;
   const points=legato?[{at:onset,value:level},{at:Math.min(end,onset+.025),value:sustain},{at:end,value:sustain},{at:end+settings.release,value:0}]:[{at:onset,value:0},{at:Math.min(end,onset+attack),value:1},{at:Math.min(end,onset+attack+.22),value:sustain},{at:end,value:sustain},{at:end+settings.release,value:0}];
   v.envelope=[...v.envelope.filter(p=>p.at<onset),...points];
   v.env.gain.cancelAndHoldAtTime(origin()+onset);if(!legato)v.env.gain.setValueAtTime(0,origin()+onset);for(const p of points.slice(1))v.env.gain.linearRampToValueAtTime(p.value,origin()+p.at);
   v.gateEnd=end;v.stopAt=end+settings.release+.01;for(const o of v.osc)o.stop(origin()+v.stopAt);
  }
  function retire(v,time,release,reason){
   if((v.retiredAt!==undefined&&v.retiredAt<=time)||v.ended===2||time>=v.stopAt)return;const level=envelope(v,time);release=Math.min(release,Math.max(0,v.stopAt-time-.01));v.retiredAt=time;v.gateEnd=Math.min(v.gateEnd,time);v.stopAt=time+release+.01;
   v.env.gain.cancelAndHoldAtTime(origin()+time);v.env.gain.linearRampToValueAtTime(0,origin()+time+release);v.envelope=[...v.envelope.filter(p=>p.at<time),{at:time,value:level},{at:time+release,value:0}];
   for(const o of v.osc)o.stop(origin()+v.stopAt);receipt({kind:'instrument.released',at:time,voiceId:v.id,stream:v.stream,lane:v.lane,reason,release,stopRequestedAt:v.stopAt});
  }
  function retireBlock(e,time){
   if(e.retiredAt!==undefined&&e.retiredAt<=time)return;e.retiredAt=time;e.fadeEnd=time+.06;e.gate.gain.cancelAndHoldAtTime(origin()+time);e.gate.gain.linearRampToValueAtTime(0,origin()+e.fadeEnd);
   const lane=e.lane;
   receipt({kind:'instrument.epoch_retired',at:time,lane,epoch:e.id,fadeEnd:e.fadeEnd,naturalSourceStopDeadline:e.sourceEnd,sourceEvidence:'No SuperDough stop handles; permanently isolated epoch expires naturally.'});
  }
  function nextGeneration(lane,generation){return epochs[lane].find(e=>e.generation>generation);}
  function limitGeneration(v){const next=nextGeneration(v.lane,v.generation);if(next)retire(v,next.at,.06,'instrument_change');}
  function block(lane,generation){
   const existing=blocks.find(e=>e.lane===lane&&e.generation===generation&&!e.cleaned);if(existing)return existing;const allocated=allocateOrbit?.(),id=allocated?.id??++orbitSerial,o=allocated?.orbit??controller().getOrbit(id,[0,1]),gate=new GainNode(ac,{gain:1});o.output.disconnect();o.output.connect(gate).connect(output(lane));const e={id,lane,generation,orbit:o,gate,sourceEnd:0};blocks.push(e);return e;
  }
  function admit(instruments,time,requestId){
   for(const lane of ['keys','arp']){const s=instruments?.[lane]||legacy,previous=epochs[lane].at(-1);if(!previous&&!instruments?.[lane])continue;if(previous&&JSON.stringify(previous.settings)===JSON.stringify(s))continue;
    const old=previous?.settings||legacy,changed=effective(old)!==effective(s)||old.articulation!==s.articulation||JSON.stringify(spectrum(old))!==JSON.stringify(spectrum(s)),generation=(previous?.generation||0)+(changed?1:0);
    epochs[lane].push({at:time,settings:copy(s),requestId,generation});if(changed){for(const e of blocks)if(e.lane===lane&&e.generation<generation)retireBlock(e,time);for(const v of voices)if(v.lane===lane&&v.generation<generation)retire(v,time,.06,'instrument_change');}
    receipt({kind:'instrument.applied',at:time,lane,settings:copy(s),effectiveVoice:effective(s),requestId,generation,diagnostic});
   }
  }
  function authoredTargets(time){const targets={};for(const lane of ['keys','arp']){const s=at(lane,time);targets[lane+'.index']=s.index;targets[lane+'.bend']=0;targets[lane+'.drive']=s.drive;}return targets;}
  function expression(v,values,time,slew){
   const s=at(v.lane,time),held=diagnostic==='instrument_expression_held',index=held?s.index:values[v.lane+'.index']??s.index,bend=held?0:values[v.lane+'.bend']??0,drive=held?s.drive:values[v.lane+'.drive']??s.drive;
   const base=hz(nominal(v,time)),g=.7+3.3*drive,state={index,bend,drive,color:s.color,baseHz:base};if(v.expression&&Object.keys(state).every(k=>Math.abs(state[k]-v.expression[k])<1e-6))return;
   const t=origin()+time,tc=k=>typeof slew==='function'?slew(v.lane+'.'+k):slew;
   v.fm.gain.setTargetAtTime(base*index,t,tc('index'));
   for(const o of v.osc)o.detune.setTargetAtTime(bend*100,t,tc('bend'));
   v.filter.frequency.setTargetAtTime(400*Math.pow(17.5,s.color),t,.03);v.filter.Q.setTargetAtTime(.8+1.2*s.color,t,.03);
   v.pre.gain.setTargetAtTime(g/4,t,tc('drive'));v.comp.gain.setTargetAtTime(Math.tanh(4)/Math.tanh(g),t,tc('drive'));v.expression=state;
   receipt({kind:'instrument.expression',at:time,voiceId:v.id,lane:v.lane,stream:v.stream,targets:copy(state),slew:{index:tc('index'),bend:tc('bend'),drive:tc('drive')},diagnostic});
  }
  function cleanup(time){
   for(const e of blocks)if(e.retiredAt!==undefined){if(!e.disconnected&&time>=e.fadeEnd){e.orbit.output.disconnect();e.gate.disconnect();e.disconnected=true;receipt({kind:'instrument.epoch_disconnected',at:time,lane:e.lane,epoch:e.id});}if(e.disconnected&&!e.cleaned&&time>=e.sourceEnd+.1){e.orbit.disconnect();if(controller().nodes[e.id]===e.orbit)delete controller().nodes[e.id];e.orbit=null;e.gate=null;e.cleaned=true;receipt({kind:'instrument.epoch_reclaimed',at:time,lane:e.lane,epoch:e.id});}}
   for(let i=voices.length-1;i>=0;i--)if(voices[i].ended===2)voices.splice(i,1);
  }
  function control(values,time,slew){if(!retainHistory){for(const rows of Object.values(epochs)){let i=rows.findLastIndex(e=>e.at<=time);if(i>0)rows.splice(0,i);}for(let i=blocks.length-1;i>=0;i--)if(blocks[i].cleaned)blocks.splice(i,1);}for(const v of voices)if(v.start<=time&&time<v.stopAt)expression(v,values,time,slew);cleanup(time);}
  async function play(value,lane,onset,duration,context){
   const selected=epochAt(lane,onset),s=selected.settings,generation=selected.generation;if(effective(s)==='legacy'){
    const e=block(lane,generation),v={...value,orbit:e.id};e.sourceEnd=Math.max(e.sourceEnd,onset+duration+(Number(value.release)||.5)+.02);const next=nextGeneration(lane,generation);if(next)retireBlock(e,next.at);receipt({kind:'instrument.legacy_source',at:onset,lane,epoch:e.id,generation,naturalSourceStopDeadline:e.sourceEnd});await legacyTrigger(v,onset,duration);
    return {value:v,instrument:{voice:'legacy',authoredVoice:s.voice,epoch:e.id,generation,naturalSourceStopDeadline:e.sourceEnd,diagnostic}};
   }
   const stream=context.stream,note=Number(value.note),end=onset+duration;
   let v=s.articulation==='sustain'?voices.filter(v=>v.stream===stream&&v.lane===lane&&v.generation===generation&&v.articulation==='sustain'&&v.retiredAt===undefined&&v.lastOnset<=onset&&onset<=v.gateEnd+1e-9&&v.ended===0).sort((a,b)=>b.lastOnset-a.lastOnset)[0]:null;
   const legato=!!v;
   if(!v){
    const id='reed-'+(++serial),carrier=ac.createOscillator(),mod=ac.createOscillator();
    if(!wave){const re=new Float32Array(5),im=new Float32Array(5);[1,.25,.08,.02].forEach((x,i)=>im[i+1]=x);wave=ac.createPeriodicWave(re,im);}if(s.spectrum)carrier.type=s.spectrum.carrier;else carrier.setPeriodicWave(wave);mod.type='sine';
    v={id,lane,stream,generation,spectrum:spectrum(s),start:onset,lastOnset:onset,initialMidi:note,targetMidi:note,curves:[],articulation:s.articulation,envelope:[{at:onset,value:0}],gateEnd:end,ended:0,osc:[carrier,mod],oscillatorIds:[id+'-carrier',id+'-fm']};
    v.fm=new GainNode(ac,{gain:hz(note)*s.index});v.filter=new BiquadFilterNode(ac,{type:'lowpass',frequency:400*Math.pow(17.5,s.color),Q:.8+1.2*s.color});v.pre=new GainNode(ac,{gain:(.7+3.3*s.drive)/4});v.shape=new WaveShaperNode(ac,{curve,oversample:'2x'});v.comp=new GainNode(ac,{gain:Math.tanh(4)/Math.tanh(.7+3.3*s.drive)});v.env=new GainNode(ac,{gain:0});v.level=new GainNode(ac,{gain:.3*Number(value.gain)});
    mod.connect(v.fm).connect(carrier.frequency);carrier.connect(v.filter).connect(v.pre).connect(v.shape).connect(v.comp).connect(v.env).connect(v.level).connect(output(lane));
    carrier.frequency.setValueAtTime(hz(note),origin()+onset);mod.frequency.setValueAtTime(v.spectrum.ratio*hz(note),origin()+onset);
    v.osc.forEach((o,i)=>{o.addEventListener('ended',()=>{o.disconnect();v.ended++;receipt({kind:'instrument.oscillator_ended',at:elapsed(),voiceId:v.id,oscillatorId:v.oscillatorIds[i],stopRequestedAt:v.stopAt});if(v.ended===2)for(const n of [v.fm,v.filter,v.pre,v.shape,v.comp,v.env,v.level])n.disconnect();});o.start(origin()+onset);});voices.push(v);
    receipt({kind:'instrument.voice_started',at:onset,voiceId:v.id,lane,stream,generation,note,oscillatorIds:v.oscillatorIds,articulation:s.articulation,spectrum:copy(v.spectrum)});
   }else{
    const from=nominal(v,onset),t=origin()+onset,priorCurve=v.curves.filter(c=>c.start<=onset).at(-1),crossing=priorCurve&&onset<priorCurve.end;
    v.curves.push({start:onset,end:onset+s.glide,from,to:note});for(let i=0;i<2;i++){const o=v.osc[i],ratio=i===0?1:v.spectrum.ratio;if(crossing)o.frequency.cancelAndHoldAtTime(t);else{o.frequency.cancelScheduledValues(t);o.frequency.setValueAtTime(ratio*hz(from),t);}if(s.glide>0)o.frequency.exponentialRampToValueAtTime(ratio*hz(note),t+s.glide);else o.frequency.setValueAtTime(ratio*hz(note),t);}
    v.level.gain.setTargetAtTime(.3*Number(value.gain),t,.01);receipt({kind:'instrument.legato',at:onset,voiceId:v.id,lane,stream,fromMidi:from,toMidi:note,glide:s.glide,gate:'continued'});
   }
   v.lastOnset=onset;v.targetMidi=note;setEnvelope(v,onset,end,s,legato);limitGeneration(v);
   receipt({kind:'instrument.gate',at:onset,voiceId:v.id,lane,stream,gateEnd:v.gateEnd,stopRequestedAt:v.stopAt,envelope:copy(v.envelope),legato,settings:copy(s)});
   return {value:{...value,s:'bodycanvas-reed'},instrument:{voice:'reed',voiceId:v.id,stream,generation,spectrum:copy(v.spectrum),oscillatorIds:v.oscillatorIds,legato,nominalMidi:note,gateEnd:v.gateEnd,stopRequestedAt:v.stopAt,settings:copy(s),diagnostic}};
  }
  function retirePitches(allowedPitchClasses,time){for(const v of voices)if(v.lastOnset<=time+1e-9&&time<v.stopAt&&!allowedPitchClasses.includes(((v.targetMidi%12)+12)%12))retire(v,time,.12,'harmonic_handover');}
  function state(){const time=elapsed();return {current:{keys:copy(epochAt('keys',time)),arp:copy(epochAt('arp',time))},authored:{keys:copy(at('keys',time)),arp:copy(at('arp',time))},submitted:{keys:copy(epochs.keys.at(-1)||null),arp:copy(epochs.arp.at(-1)||null)},voices:voices.map(v=>({id:v.id,lane:v.lane,stream:v.stream,generation:v.generation,spectrum:copy(v.spectrum),start:v.start,lastOnset:v.lastOnset,targetMidi:v.targetMidi,currentNominalMidi:nominal(v,time),curves:copy(v.curves),gateEnd:v.gateEnd,stopRequestedAt:v.stopAt,observedEnds:v.ended,retiredAt:v.retiredAt??null,expression:copy(v.expression||null)})),legacyEpochs:blocks.filter(e=>!e.cleaned).map(e=>({id:e.id,lane:e.lane,generation:e.generation,retiredAt:e.retiredAt??null,disconnected:!!e.disconnected,naturalSourceStopDeadline:e.sourceEnd})),basis:'Submitted node/gate/parameter requests and AudioContext time; observed ends are separate from requested stop times.'};}
  function close(){const time=Math.max(0,elapsed());for(const v of voices)retire(v,time,0,'capture_closed');for(const e of blocks)if(!e.cleaned)retireBlock(e,time);cleanup(time);}
  return {admit,authoredTargets,control,play,retirePitches,state,close,setDiagnostic:value=>diagnostic=value};
 }
 return {create};
})();
