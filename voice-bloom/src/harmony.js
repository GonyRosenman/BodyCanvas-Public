const mod = n => (n % 12 + 12) % 12;
const distance = (a, b) => Math.abs(mod(a - b + 6) - 6);
export const NOTE_NAMES = ['C', 'C♯', 'D', 'E♭', 'E', 'F', 'F♯', 'G', 'A♭', 'A', 'B♭', 'B'];
const MAJOR = [0, 2, 4, 5, 7, 9, 11], MINOR = [0, 2, 3, 5, 7, 8, 10];
const TYPES = [{name: '', notes: [0, 4, 7]}, {name: 'm', notes: [0, 3, 7]}, {name: 'sus2', notes: [0, 2, 7]}, {name: 'sus4', notes: [0, 5, 7]}];
/** A provisional harmonization, not recovery of the singer's intended chords. */
export class HarmonyFollower {
  constructor({estimateOnly = false, relativeNotes = false} = {}) {this.estimateOnly = estimateOnly; this.relativeNotes = relativeNotes; this.reset();}
  reset() {
    this.chroma = new Float64Array(12);
    this.recent = new Float64Array(12);
    this.voiced = 0; this.lastVoiced = -Infinity; this.lastChange = -Infinity;
    this.previousMidi = null; this.noteSince = 0; this.history = [];
    this.registerCandidate = null; this.registerSince = 0;
    this.centerMidi = null; this.centerTime = 0; this.noteReference = null; this.referenceReady=false; this.referenceWindow=[]; this.referenceEvidence=[];
    this.chord = null; this.key = null;
    this.vocal = null;
  }
  update(frame, time) {
    this.referenceAcquired = false; this.referenceChange=null;
    if (time - this.lastVoiced > 3 && (this.voiced > 0 || this.relativeNotes && this.previousMidi !== null)) this.reset();
    for (let i = 0; i < 12; i++) {this.chroma[i] *= Math.exp(-.02 / 9); this.recent[i] *= Math.exp(-.02 / 1.6);}
    if (frame.midi === null || frame.confidence < .84) {this.history = []; this.registerCandidate=null; if(this.relativeNotes&&!this.referenceReady)this.referenceWindow=[]; return null;}
    this.lastVoiced = time;
    this.history.push(frame.midi); if (this.history.length > 3) this.history.shift();
    if (this.history.length < 3) return null;
    const observed = [...this.history].sort((a, b) => a - b)[1];
    // A sung note has a center: vibrato must not restart semitone dwell on each
    // excursion. This low-pass uses elapsed past time only; hysteresis retains
    // a settled note without blocking a sustained semitone change.
    if (this.centerMidi === null) this.centerMidi = observed;
    else {
      // Harmonic pitch is circular: an octave tracker flip is the SAME class,
      // not twelve intermediate chromatic notes. Real larger note changes
      // start a new center instead of filling chroma with a synthetic glide.
      const aligned = observed + 12 * Math.round((this.centerMidi - observed) / 12), change = aligned - this.centerMidi;
      this.centerMidi = Math.abs(change) > 1.5 ? aligned : this.centerMidi + (1 - Math.exp(-(time - this.centerTime) / .12)) * change;
      this.centerMidi += 12 * Math.round((observed - this.centerMidi) / 12);
    }
    this.centerTime = time;
    // First sound is provisional. A short attack plateau cannot establish
    // the encounter frame; use sustained past centers before collecting key evidence.
    if(this.relativeNotes){
      if(this.noteReference===null)this.noteReference=observed-Math.round(observed);
      if(!this.referenceReady){
        this.referenceWindow.push({time,midi:this.centerMidi});
        while(this.referenceWindow.length&&time-this.referenceWindow[0].time>.6)this.referenceWindow.shift();
        this.referenceEvidence.push({time,phase:2*Math.PI*this.centerMidi});
        while(this.referenceEvidence.length&&time-this.referenceEvidence[0].time>4)this.referenceEvidence.shift();
        const evidenceSeconds=this.referenceEvidence.length*.02;
        const re=this.referenceEvidence.reduce((s,p)=>s+Math.cos(p.phase),0),im=this.referenceEvidence.reduce((s,p)=>s+Math.sin(p.phase),0);
        const coherence=Math.hypot(re,im)/this.referenceEvidence.length;
        const values=this.referenceWindow.map(p=>p.midi),span=time-this.referenceWindow[0].time;
        const stableVowel=span>=.5&&Math.max(...values)-Math.min(...values)<.2;
        const consensus=evidenceSeconds>=.6&&coherence>=.7;
        if(this.vocal&&time-this.vocal.time<.04&&(stableVowel||consensus)){
          const median=[...values].sort((a,b)=>a-b)[Math.floor(values.length/2)];
          const estimate=stableVowel?median-Math.round(median):Math.atan2(im,re)/(2*Math.PI);
          const nominal=Math.round(this.centerMidi-estimate);
          this.referenceChange={oldNominal:this.vocal.midi,newNominal:nominal,oldReference:this.noteReference,referenceOffset:estimate,method:stableVowel?'sustained vowel':'fractional-pitch consensus',coherence,voicedEvidenceSeconds:evidenceSeconds};
          this.noteReference=estimate;this.referenceReady=true;this.referenceAcquired=true;
          this.chroma.fill(0);this.recent.fill(0);this.voiced=0;
          this.previousMidi=nominal;this.noteSince=time-.10;this.vocal=null;
        }
      }
    }
    const reference=this.relativeNotes?this.noteReference:0;
    // A provisional onset candidate is not yet a settled note. Latching it can
    // freeze a vibrato extreme into the first chord (including after reset).
    const settled = this.previousMidi === null ? null : this.previousMidi + 12 * Math.round((observed - this.previousMidi) / 12);
    const midi = this.vocal !== null && settled !== null && distance(this.centerMidi-reference, settled) < .65 ? settled : Math.round(this.centerMidi-reference), pc = mod(midi);
    if (this.previousMidi === null || pc !== mod(this.previousMidi)) this.noteSince = time;
    this.previousMidi = midi;
    // Octave-equivalent labels share harmonic evidence, not note-on evidence.
    // A mixed trailing window can briefly return a subharmonic of the old note;
    // it must not inherit the old pitch-class dwell as a new registered note.
    if(this.registerCandidate!==midi){this.registerCandidate=midi;this.registerSince=time;}
    // Other pitch classes already earn noteSince dwell. Do not duplicate it
    // across a brief raw gap or when acquiring the relative singing reference.
    const octaveChange=this.vocal!==null&&midi!==this.vocal.midi&&pc===this.vocal.pc;
    const registerReady=!octaveChange||time-this.registerSince>=.10;
    // Do not admit a new harmonic decision or accumulate chroma from an EMA
    // crossing unsupported by the actual current singer. Broad vibrato has
    // room around its center; octave changes agree modulo twelve.
    if (distance(frame.midi-reference, midi) > .75 || distance(observed-reference, midi) > .75) return null;
    const weight = (this.relativeNotes&&!this.referenceReady?0:.02) * Math.min(1.5, frame.rms / .05) * frame.confidence;
    this.chroma[pc] += weight; this.recent[pc] += weight; this.voiced += (this.relativeNotes&&!this.referenceReady?0:.02);
    if (time - this.noteSince >= .10 && registerReady) this.vocal = {midi, pc, since: this.noteSince, time, confidence: frame.confidence, rms: frame.rms,...(this.relativeNotes?{evidenceReady:this.referenceReady,referenceOffset:this.noteReference}:{})};
    const distinct = [...this.chroma].filter(v => v > .075).length;
    if (this.estimateOnly) {
      return null;
    }
    if (!this.chord) return time - this.noteSince < .10 ? null : this.support(midi, time, frame);
    if (time - this.noteSince < .12 || time - this.lastChange < .75) return null;
    if (this.voiced < 1 || distinct < 3) {
      // Lack of key evidence must not freeze a wrong first note under the singer.
      if (!this.chord.pcs.includes(pc) && time - this.noteSince >= .18) return this.support(midi, time, frame);
      return null;
    }
    this.estimateKey();
    const candidates = [];
    for (let root = 0; root < 12; root++) for (const type of TYPES) {
      const pcs = type.notes.map(p => mod(root + p));
      if (!pcs.includes(pc)) continue;
      let score = 1.4;
      score += pcs.reduce((s, p) => s + this.recent[p], 0) * 1.4;
      score -= pcs.filter(p => !this.key.pcs.includes(p)).length * .35;
      score += this.chroma[root] * .3;
      if (this.chord.root === root && this.chord.type === type.name) score += .35;
      if (type.name.startsWith('sus')) score -= .18;
      candidates.push({root, type: type.name, pcs, score, label: NOTE_NAMES[root] + type.name});
    }
    candidates.sort((a, b) => b.score - a.score);
    const next = candidates[0];
    if (next.root === this.chord.root && next.type === this.chord.type) return null;
    next.notes = this.voice(next.pcs, midi);
    return this.commit(next, time, frame);
  }
  estimateKey() {
    const total = this.chroma.reduce((a, b) => a + b, 0);
    const keys = [];
    for (let root = 0; root < 12; root++) for (const [name, scale] of [['major', MAJOR], ['minor', MINOR]]) {
      const pcs = scale.map(p => mod(p + root));
      const inside = pcs.reduce((s, p) => s + this.chroma[p], 0);
      const score = (inside - 1.8 * (total - inside) + .22 * this.chroma[root] + .1 * this.chroma[mod(root + 7)]) / Math.max(.001, total);
      keys.push({root, name, pcs, score});
    }
    keys.sort((a, b) => b.score - a.score);
    this.key = keys[0];
  }
  support(midi, time, frame) {
    let top = midi - 12;
    while (top > 60) top -= 12;
    const pc = mod(midi), notes = top - 12 >= 40 ? [top - 12, top] : [top];
    return this.commit({root: pc, type: 'octave', pcs: [pc], label: NOTE_NAMES[pc] + ' · listening', notes}, time, frame);
  }
  voice(pcs, singerMidi) {
    const previous = this.chord?.notes ?? [48, 55, 60];
    // Search close inversions; keep the accompaniment beneath the singer where possible.
    const options = [];
    for (let low = 43; low <= 60; low++) {
      if (!pcs.includes(mod(low))) continue;
      const notes = [low];
      for (let n = low + 1; n < low + 17 && notes.length < 3; n++) if (pcs.includes(mod(n)) && !notes.some(x => mod(x) === mod(n))) notes.push(n);
      if (notes.length < 3) continue;
      const cost = notes.reduce((sum, n, i) => sum + Math.abs(n - (previous[i] ?? previous.at(-1))) + Math.max(0, n - singerMidi + 3) * 1.1, 0);
      options.push({notes, cost});
    }
    options.sort((a, b) => a.cost - b.cost);
    return options[0].notes;
  }
  commit(chord, time, frame) {
    const initial = this.chord === null;
    this.chord = chord; this.lastChange = time;
    return {type: 'harmony', time, initial, label: chord.label, root: chord.root, quality: chord.type, notes: chord.notes, midi: frame.midi, centerMidi: this.centerMidi,
      key: this.key ? NOTE_NAMES[this.key.root] + ' ' + this.key.name + ' (estimate)' : null};
  }
}
