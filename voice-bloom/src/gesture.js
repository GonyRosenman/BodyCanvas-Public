const mod=n=>(n%12+12)%12;
const median=values=>{if(!values.length)return null;const sorted=[...values].sort((a,b)=>a-b),i=sorted.length>>1;return sorted.length%2?sorted[i]:(sorted[i-1]+sorted[i])*.5;};
/** Trailing vocal facts only. observe() consumes the public analyzer's pitch events,
 * never generated audio, scene state, a whole input block or a source chart. */
export class GestureAnalyzer {
  constructor(sampleRate){
    if(!Number.isFinite(sampleRate)||sampleRate<=0)throw RangeError('Positive sample rate required');
    this.rate=sampleRate;this.generation=0;this.reset();
  }
  reset(){
    this.generation++;this.lastSample=-1;this.levels=[];this.fastLevel=0;this.slowLevel=0;this.clearEncounter();
  }
  clearEncounter(){
    this.frames=[];this.changes=[];this.motif=[];this.lastAcceptedSample=-Infinity;
    this.lastMidi=null;this.previousFresh=false;this.held=0;this.encounter=0;this.voicedLevel=null;
  }
  observe(frame){
    const sample=frame.inputThroughSample;
    if(!Number.isSafeInteger(sample)||sample<0||sample<=this.lastSample)throw RangeError('Strictly increasing input sample required');
    const dt=this.lastSample<0?0:(sample-this.lastSample)/this.rate,time=sample/this.rate;
    let contextReset=false;
    if(this.lastMidi!==null&&sample-this.lastAcceptedSample>3*this.rate){this.clearEncounter();this.generation++;contextReset=true;}
    const level=Number.isFinite(frame.rms)?Math.max(0,frame.rms):0;
    this.levels.push(level);if(this.levels.length>5)this.levels.shift();
    const inputLevel=median(this.levels);
    this.fastLevel+=(1-Math.exp(-dt/.03))*(inputLevel-this.fastLevel);
    this.slowLevel+=(1-Math.exp(-dt/.3))*(inputLevel-this.slowLevel);
    const fresh=frame.voiced===true&&Number.isFinite(frame.acceptedMidi);
    const age=(sample-this.lastAcceptedSample)/this.rate;
    let pcChanged=false,registeredChanged=false,reentry=false;
    if(fresh){
      const midi=frame.acceptedMidi,pc=mod(midi),oldMidi=this.lastMidi;
      reentry=oldMidi===null||age>.18;
      registeredChanged=oldMidi!==null&&midi!==oldMidi;
      pcChanged=oldMidi!==null&&pc!==mod(oldMidi);
      const covered=this.previousFresh?Math.min(.02,dt):0;
      this.held=registeredChanged||reentry?0:this.held+covered;
      if(reentry)this.encounter++;
      if(reentry||registeredChanged){
        const previous=this.motif.at(-1);
        this.motif.push({sample,midi,interval:previous?midi-previous.midi:0,duration:0,gapSeconds:previous?(sample-previous.sample)/this.rate:null});
        if(this.motif.length>6)this.motif.shift();
      }
      if(this.motif.length)this.motif.at(-1).duration+=covered;
      this.frames.push({sample,midi,covered});
      if(pcChanged||registeredChanged||reentry)this.changes.push({sample,pcChanged,registeredChanged,reentry});
      if(this.voicedLevel===null)this.voicedLevel=inputLevel;
      else this.voicedLevel+=(1-Math.exp(-covered/8))*(inputLevel-this.voicedLevel);
      this.lastAcceptedSample=sample;this.lastMidi=midi;
    }
    const cutoff=sample-3*this.rate;
    while(this.frames.length&&this.frames[0].sample<=cutoff)this.frames.shift();
    while(this.changes.length&&this.changes[0].sample<=cutoff)this.changes.shift();
    const acceptedSeconds3s=this.frames.reduce((s,f)=>s+f.covered,0);
    const changeCount3s=this.changes.filter(c=>c.pcChanged).length;
    const registeredChangeCount3s=this.changes.filter(c=>c.registeredChanged).length;
    const encounterCount3s=this.changes.filter(c=>c.reentry).length;
    const restAge=(sample-this.lastAcceptedSample)/this.rate;
    const voicePhase=fresh?'singing':restAge<.18?'breath':restAge<2.6?'answer':'idle';
    const state={type:'vocal-context',time,inputThroughSample:sample,generation:this.generation,contextReset,
      freshAccepted:fresh,acceptedMidi:fresh?frame.acceptedMidi:null,acceptedPc:fresh?mod(frame.acceptedMidi):null,
      lastAcceptedMidi:this.lastMidi,voicePhase,rawVoiced:frame.voiced===true,unacceptedVoiced:frame.voiced===true&&!fresh,
      restAge:Number.isFinite(restAge)?restAge:null,encounter:this.encounter,reentry,pcChanged,registeredChanged,
      heldAcceptedSeconds:this.held,acceptedSeconds3s,changeCount3s,registeredChangeCount3s,encounterCount3s,changeRateHz:changeCount3s/3,
      contourSemitones:this.motif.slice(-3).reduce((s,n)=>s+n.interval,0),registerMidi:median(this.frames.map(f=>f.midi)),
      inputLevel,inputLevelBand:'pitch-band RMS, five-frame median',inputLevelFast:this.fastLevel,inputLevelSlow:this.slowLevel,
      voicedLevel:this.voicedLevel,relativeLevel:this.voicedLevel>0?inputLevel/this.voicedLevel:null,
      motif:this.motif.map(n=>({...n}))};
    this.lastSample=sample;this.previousFresh=fresh;return state;
  }
}
