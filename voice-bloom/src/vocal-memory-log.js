const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const toDbfs = rms => 20 * Math.log10(Math.max(Number.isFinite(rms) ? rms : 0, 1e-7));

/**
 * Bounded causal rolling log of continuous tuner observations, human expression
 * state (steady/vibrato/glide/breath), loudness history, settled notes, and
 * Layer-2 musical director decisions.
 * All entries use only observations already delivered at or before `sample`.
 */
export class VocalMemoryLog {
  constructor(sampleRate, options = {}) {
    this.rate = sampleRate;
    this.frameCap = Math.max(16, options.frameCap ?? 240);      // 4.8 s at 20 ms hop
    this.noteCap = Math.max(4, options.noteCap ?? 24);
    this.decisionCap = Math.max(4, options.decisionCap ?? 16);
    this.reset();
  }

  reset() {
    this.frames = [];
    this.notes = [];
    this.decisions = [];
    this.activeNote = null;
    this.lastFrame = null;
    this.prevObservedMidi = null;
    this.wasVoiced = false;
    this.recentVoicedMidis = [];
    this.prevRms = 0;
    this.smoothedRms = 0;
    this.baselineRms = 0;
    this.voicedFrames = 0;
    this.lockedFrames = 0;
    this.absCentsSum = 0;
    this.centsCount = 0;
    this.lastLock = 0;
    this.lastExpression = 'breath';
    this.lastCentsFromNearest = null;
    this.lastCentsFromSettled = null;
  }

  _classifyExpression(voiced, observedMidi) {
    if (!voiced || observedMidi === null) {
      this.recentVoicedMidis.length = 0;
      return { state: 'breath', meanObs: null, span: 0 };
    }
    const buf = this.recentVoicedMidis;
    buf.push(observedMidi);
    if (buf.length > 14) buf.shift(); // ~280 ms window at 20 ms hop

    let lo = Infinity;
    let hi = -Infinity;
    let sum = 0;
    let signFlips = 0;
    let lastDir = 0;
    for (let i = 0; i < buf.length; i++) {
      const m = buf[i];
      if (m < lo) lo = m;
      if (m > hi) hi = m;
      sum += m;
      if (i > 0) {
        const d = m - buf[i - 1];
        if (Math.abs(d) > 0.04) {
          const dir = d > 0 ? 1 : -1;
          if (lastDir !== 0 && dir !== lastDir) signFlips++;
          lastDir = dir;
        }
      }
    }
    const span = hi - lo;
    const meanObs = sum / buf.length;
    let state = 'steady';
    if (buf.length >= 6 && span >= 0.28 && span <= 1.6 && signFlips >= 2) {
      state = 'vibrato';
    } else if (buf.length >= 4 && span > 0.45 && signFlips <= 1) {
      state = 'glide';
    }
    return { state, meanObs, span };
  }

  recordFrame({ sample, rawMidi = null, refinedHz = null, refinedMidi = null, settledMidi = null, confidence = 0, rms = 0 }) {
    const safeRms = Number.isFinite(rms) && rms > 0 ? rms : 0;
    const safeConf = Number.isFinite(confidence) ? confidence : 0;
    const observedMidi = Number.isFinite(refinedMidi)
      ? refinedMidi
      : (Number.isFinite(rawMidi) ? rawMidi : null);
    const voiced = observedMidi !== null && observedMidi >= 35 && observedMidi <= 95 && safeConf >= 0.84 && safeRms >= 0.006;

    const prevRms = this.prevRms;
    const dbfs = toDbfs(safeRms);
    const prevDbfs = toDbfs(prevRms);
    const levelDeltaDb = dbfs - prevDbfs;
    const expr = this._classifyExpression(voiced, observedMidi);

    let nearestMidi = null;
    let centsFromNearest = null;
    let centsFromSettled = null;
    let lock = 0;

    if (voiced) {
      nearestMidi = Math.round(observedMidi);
      centsFromNearest = (observedMidi - nearestMidi) * 100;
      centsFromSettled = Number.isInteger(settledMidi) ? (observedMidi - settledMidi) * 100 : null;

      // Decouple expressive vibrato from system tracking breakup: measure center error
      // against the local 280 ms pitch mean when vibrating, not raw instantaneous peak.
      const centerErr = expr.state === 'vibrato'
        ? Math.abs(expr.meanObs - (Number.isInteger(settledMidi) ? settledMidi : Math.round(expr.meanObs)))
        : (Number.isInteger(settledMidi) ? Math.abs(observedMidi - settledMidi) : 0.45);
      const confScore = clamp((safeConf - 0.80) / 0.16, 0, 1);
      const centerScore = 1 - clamp(centerErr / 0.65, 0, 1);
      const continuityScore = expr.state === 'vibrato'
        ? 0.92
        : (this.prevObservedMidi !== null
          ? 1 - clamp(Math.abs(observedMidi - this.prevObservedMidi) / 0.95, 0, 1)
          : 0.65);
      lock = clamp(0.45 * confScore + 0.35 * centerScore + 0.20 * continuityScore, 0, 1);

      this.voicedFrames++;
      if (lock >= 0.72) this.lockedFrames++;
      const centsRef = expr.state === 'vibrato' && Number.isInteger(settledMidi)
        ? Math.abs((expr.meanObs - settledMidi) * 100)
        : Math.abs(centsFromNearest);
      this.absCentsSum += centsRef;
      this.centsCount++;
      this.smoothedRms = (!this.wasVoiced || this.smoothedRms < 0.003)
        ? safeRms
        : this.smoothedRms + 0.24 * (safeRms - this.smoothedRms);
      this.baselineRms = this.baselineRms === 0
        ? safeRms
        : this.baselineRms + 0.035 * (safeRms - this.baselineRms);
      this.prevObservedMidi = observedMidi;
    } else {
      this.prevObservedMidi = null;
      this.smoothedRms *= 0.90;
    }
    this.wasVoiced = voiced;

    const entry = {
      sample,
      time: sample / this.rate,
      voiced,
      expressionState: expr.state,
      rawMidi: Number.isFinite(rawMidi) ? rawMidi : null,
      refinedHz: Number.isFinite(refinedHz) ? refinedHz : null,
      refinedMidi: Number.isFinite(refinedMidi) ? refinedMidi : null,
      observedMidi,
      nearestMidi,
      settledMidi: Number.isInteger(settledMidi) ? settledMidi : null,
      centsFromNearest,
      centsFromSettled,
      confidence: safeConf,
      rms: safeRms,
      dbfs,
      prevRms,
      prevDbfs,
      levelDeltaDb,
      trackingLock: lock,
    };

    this.frames.push(entry);
    if (this.frames.length > this.frameCap) this.frames.shift();
    this.lastFrame = entry;
    this.prevRms = safeRms;
    this.lastLock = lock;
    this.lastExpression = expr.state;
    this.lastCentsFromNearest = centsFromNearest;
    this.lastCentsFromSettled = centsFromSettled;
    return entry;
  }

  beginNote(sample, midi, rms, centsAbs = null, lock = null) {
    if (!Number.isInteger(midi)) return null;
    if (this.activeNote) this.endNote(sample);
    const prev = this.notes.at(-1) ?? null;
    const isFreshPhrase = prev && (sample - prev.endSample) > 4 * this.rate;
    const safeRms = Number.isFinite(rms) && rms > 0 ? rms : 0;
    if (safeRms >= 0.006 && this.smoothedRms < safeRms * 0.5) {
      this.smoothedRms = safeRms;
      if (this.baselineRms === 0) this.baselineRms = safeRms;
    }
    const prevNoteRms = prev && !isFreshPhrase ? prev.meanRms : null;
    const deltaRmsDb = prevNoteRms !== null ? toDbfs(safeRms) - toDbfs(prevNoteRms) : 0;
    const note = {
      midi,
      startSample: sample,
      endSample: sample,
      startTime: sample / this.rate,
      durationSec: 0,
      startRms: safeRms,
      meanRms: safeRms,
      peakRms: safeRms,
      prevNoteRms,
      deltaRmsDb,
      intervalFromPrev: prev && !isFreshPhrase ? midi - prev.midi : 0,
      meanAbsCents: Number.isFinite(centsAbs) ? centsAbs : 0,
      lockScore: Number.isFinite(lock) ? lock : 0,
      frames: 1,
    };
    this.notes.push(note);
    if (this.notes.length > this.noteCap) this.notes.shift();
    this.activeNote = note;
    return note;
  }

  holdNote(sample, rms, centsAbs = null, lock = null) {
    const note = this.activeNote;
    if (!note) return null;
    const safeRms = Number.isFinite(rms) && rms > 0 ? rms : 0;
    const n = note.frames + 1;
    note.frames = n;
    note.endSample = sample;
    note.durationSec = Math.max(0, (sample - note.startSample) / this.rate);
    note.meanRms += (safeRms - note.meanRms) / n;
    if (safeRms > note.peakRms) note.peakRms = safeRms;
    if (Number.isFinite(centsAbs)) note.meanAbsCents += (centsAbs - note.meanAbsCents) / n;
    if (Number.isFinite(lock)) note.lockScore += (lock - note.lockScore) / n;
    return note;
  }

  endNote(sample) {
    if (!this.activeNote) return;
    this.activeNote.endSample = Math.max(this.activeNote.startSample, sample);
    this.activeNote.durationSec = Math.max(0, (this.activeNote.endSample - this.activeNote.startSample) / this.rate);
    this.activeNote = null;
  }

  recordDecision(decision) {
    const entry = {
      sample: decision.sample ?? 0,
      time: decision.time ?? ((decision.sample ?? 0) / this.rate),
      world: decision.world,
      keyRoot: decision.keyRoot ?? null,
      scaleMode: decision.scaleMode ?? 'open',
      chordRoot: decision.chordRoot ?? null,
      chordNotes: Array.isArray(decision.chordNotes) ? decision.chordNotes.slice(0, 4) : [],
      macros: decision.macros ? { ...decision.macros } : null,
      filterCutoffHz: Math.round(decision.filterCutoffHz ?? 1200),
      filterResonance: Number((decision.filterResonance ?? 0.55).toFixed(2)),
      echoSend: Number((decision.echoSend ?? 0.25).toFixed(3)),
      hallSend: Number((decision.hallSend ?? 0.35).toFixed(3)),
      shimmer: Number((decision.shimmer ?? 0).toFixed(3)),
      source: decision.source ?? 'director',
      rationale: String(decision.rationale ?? ''),
    };
    this.decisions.push(entry);
    if (this.decisions.length > this.decisionCap) this.decisions.shift();
    return entry;
  }

  getAgentContext(sample) {
    const now = sample / this.rate;
    const recentNotes = this.notes.slice(-8);
    const prevNotes = this.activeNote ? recentNotes.slice(0, -1) : recentNotes;
    const recentWindow = this.notes.filter(n => now - n.startTime <= 4.0);

    // Filter out micro-retriggers (< 120 ms) and same-note repeats when estimating true melodic motion.
    let distinctMoves = 0;
    let prevCountedMidi = null;
    const distinctPitchSet = new Set();
    for (const n of recentWindow) {
      if (n.durationSec >= 0.12 || n === this.activeNote) {
        distinctPitchSet.add(n.midi);
        if (prevCountedMidi === null || n.midi !== prevCountedMidi) {
          distinctMoves++;
          prevCountedMidi = n.midi;
        }
      }
    }
    const windowSpan = recentWindow.length
      ? clamp(now - recentWindow[0].startTime, 1.5, 4.0)
      : 4.0;
    const distinctNotesPerSec = distinctMoves / windowSpan;

    let pitchSpanSemitones = 0;
    let meanMidi = null;
    let risingMoves = 0;
    let totalMoves = 0;
    if (recentWindow.length) {
      let lo = Infinity, hi = -Infinity, sum = 0;
      for (let i = 0; i < recentWindow.length; i++) {
        const m = recentWindow[i].midi;
        if (m < lo) lo = m;
        if (m > hi) hi = m;
        sum += m;
        if (i > 0) {
          const d = m - recentWindow[i - 1].midi;
          if (d !== 0) { totalMoves++; if (d > 0) risingMoves++; }
        }
      }
      pitchSpanSemitones = hi - lo;
      meanMidi = sum / recentWindow.length;
    }

    const curDbfs = toDbfs(this.smoothedRms);
    const baseDbfs = toDbfs(this.baselineRms);
    const deltaDb = this.baselineRms > 0 ? curDbfs - baseDbfs : 0;
    const trend = deltaDb >= 1.5 ? 'rising' : (deltaDb <= -1.5 ? 'softening' : 'steady');

    const hist = new Array(12).fill(0);
    for (const f of this.frames) {
      if (f.voiced && Number.isInteger(f.settledMidi)) hist[(f.settledMidi % 12 + 12) % 12]++;
    }

    return {
      time: Number(now.toFixed(3)),
      sample,
      tracking: {
        lock: Number(this.lastLock.toFixed(3)),
        expressionState: this.lastExpression,
        sessionLockRatio: this.voicedFrames > 0 ? Number((this.lockedFrames / this.voicedFrames).toFixed(3)) : 0,
        meanAbsCents: this.centsCount > 0 ? Number((this.absCentsSum / this.centsCount).toFixed(1)) : null,
        centsFromNearest: this.lastCentsFromNearest !== null ? Number(this.lastCentsFromNearest.toFixed(1)) : null,
        centsFromSettled: this.lastCentsFromSettled !== null ? Number(this.lastCentsFromSettled.toFixed(1)) : null,
        voicedFrames: this.voicedFrames,
      },
      currentFrame: this.lastFrame ? {
        voiced: this.lastFrame.voiced,
        expressionState: this.lastFrame.expressionState,
        refinedHz: this.lastFrame.refinedHz !== null ? Number(this.lastFrame.refinedHz.toFixed(2)) : null,
        observedMidi: this.lastFrame.observedMidi !== null ? Number(this.lastFrame.observedMidi.toFixed(3)) : null,
        nearestMidi: this.lastFrame.nearestMidi,
        settledMidi: this.lastFrame.settledMidi,
        dbfs: Number(this.lastFrame.dbfs.toFixed(1)),
        prevDbfs: Number(this.lastFrame.prevDbfs.toFixed(1)),
        levelDeltaDb: Number(this.lastFrame.levelDeltaDb.toFixed(1)),
        confidence: Number(this.lastFrame.confidence.toFixed(3)),
      } : null,
      currentNote: this.activeNote ? { ...this.activeNote } : null,
      previousNotes: prevNotes.slice(-6).map(n => ({
        midi: n.midi,
        durationSec: Number(n.durationSec.toFixed(3)),
        meanRms: Number(n.meanRms.toFixed(5)),
        deltaRmsDb: Number(n.deltaRmsDb.toFixed(1)),
        intervalFromPrev: n.intervalFromPrev,
        lockScore: Number(n.lockScore.toFixed(2)),
      })),
      dynamics: {
        currentRms: Number(this.smoothedRms.toFixed(5)),
        prevRms: Number(this.baselineRms.toFixed(5)),
        currentDbfs: Number(curDbfs.toFixed(1)),
        prevDbfs: Number(baseDbfs.toFixed(1)),
        deltaDb: Number(deltaDb.toFixed(1)),
        trend,
      },
      phraseStats: {
        notesPerSec: Number((recentWindow.length / 4.0).toFixed(2)),
        distinctNotesPerSec: Number(distinctNotesPerSec.toFixed(2)),
        distinctPitchCount: distinctPitchSet.size,
        pitchSpanSemitones,
        meanMidi: meanMidi !== null ? Number(meanMidi.toFixed(2)) : null,
        risingRatio: totalMoves > 0 ? Number((risingMoves / totalMoves).toFixed(2)) : 0.5,
      },
      pitchHistogram12: hist,
      recentDecisions: this.decisions.slice(-6),
    };
  }
}
