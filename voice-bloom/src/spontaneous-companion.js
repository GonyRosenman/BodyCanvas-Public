import { SingingCompanion, clamp } from './singing-companion.js';
import { VocalEcho, VocalHall } from './chamber-vocal-fx.js';
import { VocalMemoryLog } from './vocal-memory-log.js';
import { VOCAL_FX_MODES } from './director-vocal-fx.js';
import { Cinema } from './cinema.js';

export const RHYTHM_PATTERNS = Object.freeze(['ambient', 'heartbeat', 'syncopated', 'double_time', 'halftime']);
const VALID_VOCAL_FX = new Set(VOCAL_FX_MODES);
const VALID_RHYTHMS = new Set(RHYTHM_PATTERNS);

const TAU = Math.PI * 2;
const NOTE_NAMES = ['C', 'C♯', 'D', 'E♭', 'E', 'F', 'F♯', 'G', 'A♭', 'A', 'B♭', 'B'];
const pc = x => ((x % 12) + 12) % 12;
const pcDist = (a, b) => Math.abs(pc(a - b + 6) - 6);

const SCALES = {
  major: [0, 2, 4, 5, 7, 9, 11],
  minor: [0, 2, 3, 5, 7, 8, 10],
  dorian: [0, 2, 3, 5, 7, 9, 10],
  mixolydian: [0, 2, 4, 5, 7, 9, 10],
  lydian: [0, 2, 4, 6, 7, 9, 11],
};
const SCALE_WEIGHTS = [1.60, 0.84, 1.18, 1.00, 1.30, 0.87, 0.80];
const STEP_GATES = [1, 0.14, 0.42, 1, 0.13, 0.72, 0.15, 0.44, 1, 0.13, 0.60, 0.16, 0.82, 0.22, 0.12, 0.63];

const WORLD_PRESETS = {
  drift: { cutoffHz: 960, resonance: 0.46, echoSend: 0.20, hallSend: 0.66, shimmer: 0.08, motion: 0.16, space: 0.78 },
  current: { cutoffHz: 1780, resonance: 0.66, echoSend: 0.34, hallSend: 0.28, shimmer: 0.0, motion: 0.88, space: 0.36 },
  prism: { cutoffHz: 2520, resonance: 0.44, echoSend: 0.54, hallSend: 0.50, shimmer: 0.24, motion: 0.58, space: 0.68 },
};

/**
 * Three-horizon causal singing companion (Owner705 + Owner708 + Owner711):
 * - Horizon 1 (Reflex, 10–40 ms): immediate pitch/loudness tracking, vibrato-safe
 *   tracker lock, semitone-rub retirement, unanchored open-5th start, smooth
 *   mono-compatible stereo guard, and psychoacoustic vocal-presence pocket.
 * - Horizon 2 (Phrase, 0.5–4 s): modal voice-leading chords with Plomp-Levelt
 *   close-interval avoidance, organic macro-coupled electronic pulse/percussion
 *   (tuned sub-pulse, modal resonator tick, pocketed air-hat), and rest answers.
 * - Horizon 3 (Scene / Director / Async Agent): breath-aligned world shifts
 *   driven by 4 orthogonal macros { energy, motion, space, color }.
 */
export class SpontaneousCompanion extends SingingCompanion {
  constructor(sampleRate, onDirectorEvent = null, { cinema = false, score = 'original' } = {}) {
    super(sampleRate);
    this.onDirectorEvent = typeof onDirectorEvent === 'function' ? onDirectorEvent : null;
    this.cinema = cinema === true ? new Cinema(sampleRate, score) : null;
    this.memory = new VocalMemoryLog(sampleRate);
    this.side = 0;

    // Layer-1 observation & unanchored modal harmony state
    this.chroma = new Float64Array(12);
    this.h = new Float64Array(12);
    this.track = [];
    this.confirmed = null;
    this.neighbor = 0;
    this.anchor = -Infinity;
    this.hitAt = -Infinity;
    this.sinceMove = false;
    this.lastVoice = -Infinity;
    this.bassAt = -Infinity;
    this.restAt = -Infinity;
    this.wasRest = true;
    this._obsRms = 0;
    this.chord = null;
    this.root = null;
    this.keyLocked = false;
    this.key = null;
    this.scaleMode = 'open';
    this.pulse = 0.255;
    this.attacks = new Float64Array(12);
    this.totalAttacks = 0;
    this.lastAccent = -Infinity;
    this.trough = 1;
    this.energy = 0;
    this.vocalPresence = 0;
    this.drive = 0.72;
    this.brightness = 0.25;
    this.level = null;
    this.tune = 0;
    this.next = Infinity;
    this.pattern = 0;
    this.turnIndex = 0;
    this.lastLine = 64;
    this.lastBass = 40;
    this.answering = false;
    this.phrase = [];

    // Single-pass multi-world synth bank (bounded <= 12 voices)
    this.bank = [];
    this.maxVoices = 12;
    this.clock = 0;
    this.lastStep = -1;
    this.lastBassClock = -Infinity;
    this.depth = 0;
    this.lfo = 0;
    this.mod = 0;
    this.duck = 1;
    this.echo = new VocalEcho(sampleRate);
    this.hall = new VocalHall(sampleRate);
    this.hallProfile = { size: 1.08, predelay: 0.032, damping: 4200, shimmer: 0.08 };

    // Organic macro-driven electronic pulse & synth-percussion state (deterministic)
    this.pulseActivity = 0;
    this.subEnv = 0;
    this.subSweep = 0;
    this.subPhase = 0;
    this.tickEnv = 0;
    this.tickF = 0;
    this.tickZ = 0;
    this.tickPan = 0.22;
    this.hatEnv = 0;
    this.hatF = 0;
    this.hatZ = 0;
    this.rngState = 0x6d2b79f5;

    // Smooth stereo mono-fold safety guard state
    this.midPow = 0;
    this.sidePow = 0;
    this.sideSafeGain = 1;

    // Smoothly slewed Layer-2/3 worlds, FX, and 4 orthogonal musical macros
    this.world = 'drift';
    this.worldMix = { drift: 1, current: 0, prism: 0 };
    this.worldTarget = { drift: 1, current: 0, prism: 0 };
    this.macros = { energy: 0.35, motion: 0.16, space: 0.78, color: 0.15 };
    this.macroTargets = { energy: 0.35, motion: 0.16, space: 0.78, color: 0.15 };
    this.cutoffHz = 960;
    this.targetCutoffHz = 960;
    this.resonance = 0.46;
    this.targetResonance = 0.46;
    this.echoSend = 0.20;
    this.targetEchoSend = 0.20;
    this.hallSend = 0.66;
    this.targetHallSend = 0.66;
    this.shimmer = 0.08;
    this.targetShimmer = 0.08;

    // Layer-3 scene governance, dynamic vocal FX, rhythm palette & breath-aligned hysteresis
    this.turnsInWorld = 0;
    this.lastDirectorAt = -Infinity;
    this.lastCheckpointAt = -Infinity;
    this.agentWorldHoldUntil = -Infinity;
    this.agentKeyHoldUntil = -Infinity;
    this.vocalFx = 'intimate';
    this.vocalFxIntensity = 0.65;
    this.lastVocalFxAt = -Infinity;
    this.recentVocalFx = ['intimate'];
    this.rhythmPattern = 'ambient';
    this.lastRhythmAt = -Infinity;
    this.recentWorlds = ['drift'];
    this.directorRationale = 'Listening openly — starting with neutral Drift fifths while key gathers.';
    this.directorSource = 'director';
    this.onNote = null;

    // Precomputed slew constants (zero per-sample exp calls)
    this.morphSlew = 1 - Math.exp(-1 / (sampleRate * 0.30));
    this.fxSlew = 1 - Math.exp(-1 / (sampleRate * 0.16));
    this.pocketAtk = 1 - Math.exp(-1 / (sampleRate * 0.018));
    this.pocketRel = 1 - Math.exp(-1 / (sampleRate * 0.260));
    this.pulseAtk = 1 - Math.exp(-1 / (sampleRate * 0.22));
    this.pulseRel = 1 - Math.exp(-1 / (sampleRate * 0.65));
    this.subBodyDec = Math.exp(-1 / (sampleRate * 0.135));
    this.subSweepDec = Math.exp(-1 / (sampleRate * 0.042));
    this.tickDec = Math.exp(-1 / (sampleRate * 0.075));
    this.hatDec = Math.exp(-1 / (sampleRate * 0.038));
    this.widthEnvSlew = 1 - Math.exp(-1 / (sampleRate * 0.030));
    this.widthGainSlew = 1 - Math.exp(-1 / (sampleRate * 0.015));
  }

  _nextNoise() {
    let x = this.rngState | 0;
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    this.rngState = x >>> 0;
    return (this.rngState / 2147483648.0) - 1.0;
  }

  accent(t) {
    const rate = this.rate;
    if (t - this.lastAccent > rate * 2) this.totalAttacks = 0;
    this.lastAccent = t;
    this.attacks[this.totalAttacks++ % 12] = t;
    if (this.totalAttacks < 3) return;
    let best = -Infinity;
    let period = this.pulse;
    for (let ms = 185; ms <= 335; ms += 5) {
      const step = rate * ms * 0.001;
      let score = -0.55 * Math.abs(ms * 0.001 - this.pulse) / 0.05;
      for (let i = 1; i < Math.min(12, this.totalAttacks); i++) {
        const dt = (t - this.attacks[(this.totalAttacks - 1 - i) % 12]) / step;
        const beats = Math.round(dt);
        const err = Math.abs(dt - beats);
        if (beats > 0) score += Math.max(0, 1 - err * 3) * (beats % 2 === 0 ? 1.12 : 1) / (1 + 0.15 * i);
      }
      if (score > best) { best = score; period = ms * 0.001; }
    }
    this.pulse += 0.32 * (period - this.pulse);
  }

  begin(t) {
    this.silenceAnswer();
    const curRms = this._obsRms || (this.memory.lastFrame ? this.memory.lastFrame.rms : 0);
    const frame = this.memory.lastFrame;
    this.memory.beginNote(
      t,
      this.note,
      curRms,
      frame && frame.centsFromNearest !== null ? Math.abs(frame.centsFromNearest) : null,
      frame ? frame.trackingLock : 0
    );
    const prev = this.phrase.at(-1);
    if (prev && t - this.last < 1.35 * this.rate) {
      prev.beats = clamp(Math.round((t - this.last) / (this.rate * this.pulse)), 1, 3);
    }
    if (this.phrase.length >= 6) this.phrase.shift();
    this.phrase.push({ m: this.note, beats: 1 });
    const reopen = this.wasRest;
    this.wasRest = false;
    this.evaluateDirector(t, reopen ? 'reopen' : 'onset');
  }

  hold(t) {
    super.hold(t);
    const curRms = this._obsRms || (this.memory.lastFrame ? this.memory.lastFrame.rms : 0);
    const frame = this.memory.lastFrame;
    this.memory.holdNote(
      t,
      curRms,
      frame && frame.centsFromNearest !== null ? Math.abs(frame.centsFromNearest) : null,
      frame ? frame.trackingLock : 0
    );
    if (t - this.lastCheckpointAt >= 0.75 * this.rate) {
      this.lastCheckpointAt = t;
      this.evaluateDirector(t, 'checkpoint');
    }
  }

  leave(t) {
    this.memory.endNote(t);
    this.restAt = t;
    this.wasRest = true;
    this.pattern = 0;
    this.next = (this.chord && this.phrase.length) ? t + Math.round(0.11 * this.rate) : Infinity;
    this.evaluateDirector(t, 'rest');
  }

  silenceAnswer() {
    if (!this.answering) return;
    this.answering = false;
    for (const o of this.bank) if (o.role === 'answer') o.off = true;
  }

  observe(t, raw, accepted, confidence, rms, refinedHz = null, refinedMidi = null) {
    this._obsRms = Number.isFinite(rms) && rms > 0 ? rms : 0;
    super.observe(t, raw, accepted, confidence, rms);
    for (let i = 0; i < 12; i++) this.h[i] *= 0.9982;

    const frame = this.memory.recordFrame({
      sample: t,
      rawMidi: raw,
      refinedHz,
      refinedMidi,
      settledMidi: this.note,
      confidence,
      rms,
    });

    if (raw == null || !Number.isFinite(raw) || raw < 35 || raw > 95 || confidence < 0.84 || rms < 0.006) {
      this.track.length = 0;
      if (this.note === null) { this.confirmed = null; this.neighbor = 0; }
      this.emitDirectorState(t, frame);
      return;
    }

    if (Number.isFinite(this.lastVoice) && t - this.lastVoice > this.rate * 4) {
      this.turnIndex = 0;
      this.turnsInWorld = 0;
      this.h.fill(0);
      this.chord = null;
      this.root = null;
      this.keyLocked = false;
      this.key = null;
      this.scaleMode = 'open';
      this.lastStep = -1;
      this.phrase.length = 0;
      this.confirmed = null;
      this.neighbor = 0;
      this.anchor = -Infinity;
      this.hitAt = -Infinity;
      this.agentWorldHoldUntil = -Infinity;
      this.agentKeyHoldUntil = -Infinity;
      this.world = 'drift';
      this.worldTarget = { drift: 1, current: 0, prism: 0 };
      this.vocalFx = 'intimate';
      this.vocalFxIntensity = 0.65;
      this.lastVocalFxAt = -Infinity;
      this.recentVocalFx = ['intimate'];
      this.rhythmPattern = 'ambient';
      this.lastRhythmAt = -Infinity;
      this.recentWorlds = ['drift'];
      this.directorSource = 'director';
      this.directorRationale = 'Fresh phrase after pause — listening openly with Drift fifths.';
    }
    this.lastVoice = t;

    const q = this.track;
    q.push(raw);
    if (q.length > 4) q.shift();
    const sorted = q.slice().sort((x, y) => x - y);
    const center = sorted[sorted.length >> 1];
    const m = Math.round(center);
    if (q.length >= 3 && this.note !== null) {
      if (Math.abs(m - this.note) === 1 && Math.abs(center - this.note) > 0.71 && Math.abs(raw - m) < 0.48) {
        if (++this.neighbor >= 2) {
          this.note = m;
          this.center = center;
          this.neighbor = 0;
          this.memory.beginNote(t, m, rms, frame.centsFromNearest !== null ? Math.abs(frame.centsFromNearest) : null, frame.trackingLock);
        }
      } else this.neighbor = 0;

      // Immediate semitone-rub and same-octave whole-tone critical-band rub retirement
      for (const o of this.bank) {
        if (!o.off && Math.abs(raw - this.note) < 0.55 && (pcDist(o.m, this.note) === 1 || (!o.bass && Math.abs(o.m - this.note) === 2))) o.off = true;
      }

      if (Math.abs(this.note - center) <= 0.65 && Math.abs(raw - center) <= 0.65) {
        const p = pc(this.note);
        this.h[p] += 0.022;
        if (this.confirmed !== this.note) {
          this.confirmed = this.note;
          this.anchor = t;
          this.sinceMove = false;
          this.h[p] += 0.04;
        }
        const stable = (t - this.anchor) / this.rate;
        const move = stable > 1.15 && !this.sinceMove;
        const needsChord = !this.chord
          || (stable >= 0.075 && move && t - this.hitAt >= 0.58 * this.rate)
          || (stable >= 0.075 && !this.chord.notes.includes(p) && t - this.hitAt >= 0.58 * this.rate)
          || (stable >= 0.075 && t - this.hitAt >= 1.50 * this.rate);
        if (needsChord) {
          const score = this.inferChord(p, move, stable);
          if (score) {
            if (move) this.sinceMove = true;
            for (const o of this.bank) if (!score.notes.includes(pc(o.m))) o.off = true;
            this.chord = score;
            this.root = score.root;
            this.hitAt = t;
            this.turnIndex++;
            this.turnsInWorld++;
            this.spawnVoice(t, 'bass', score.bass, 0.19);
            this.bassAt = t;
            for (const x of [score.low, score.top]) {
              if (!this.bank.some(o => o.m === x && !o.off && o.env > 0.25)) {
                this.spawnVoice(t, 'inner', x, 0.155);
              }
            }
            this.pattern = 0;
            this.next = t + Math.round(this.rate * this.pulse * 0.65);
            this.evaluateDirector(t, move ? 'reharmonize' : 'chord');
          }
        }
      }
    }

    this.emitDirectorState(t, frame);
  }

  _distinctHistogramPcs() {
    let count = 0;
    for (let i = 0; i < 12; i++) if (this.h[i] > 0.16) count++;
    return count;
  }

  inferKeyAndMode(atRest = false) {
    const hysteresis = atRest ? 0.48 : 0.85;
    let best = -Infinity;
    let bestKey = this.key ?? 0;
    let bestMode = this.scaleMode === 'open' ? 'minor' : this.scaleMode;
    for (let k = 0; k < 12; k++) {
      for (const [modeName, intervals] of Object.entries(SCALES)) {
        let value = 0;
        for (let j = 0; j < 7; j++) {
          value += Math.min(1.3, this.h[pc(k + intervals[j])]) * SCALE_WEIGHTS[j];
        }
        if (this.keyLocked && k === this.key && modeName === this.scaleMode) value += hysteresis;
        if (value > best) {
          best = value;
          bestKey = k;
          bestMode = modeName;
        }
      }
    }
    return { key: bestKey, mode: bestMode, weight: best };
  }

  inferChord(p, move, age) {
    const distinctPcs = this._distinctHistogramPcs();
    const curSample = this.memory.lastFrame?.sample ?? 0;

    // Unanchored opening: never guess major/minor from one pitch; support with pure open 5th.
    if (distinctPcs < 2 && !this.keyLocked) {
      const tones = [p, pc(p + 7)];
      const bass = p > 9 ? 24 + p : 36 + p;
      const fifth = 48 + pc(p + 7);
      const lo = fifth > 59 ? fifth - 12 : fifth;
      const hi = Math.min(65, lo + 5);
      return { notes: tones, root: p, bass, low: Math.max(46, lo), top: Math.max(Math.max(46, lo) + 3, hi) };
    }

    if (curSample >= this.agentKeyHoldUntil && distinctPcs >= 2) {
      const modeInfo = this.inferKeyAndMode(this.wasRest);
      this.key = modeInfo.key;
      this.scaleMode = modeInfo.mode;
      this.keyLocked = true;
    }

    const key = this.key ?? p;
    const mode = SCALES[this.scaleMode] ?? SCALES.minor;
    const degree = mode.indexOf(pc(p - key));
    if (degree < 0 && age < 0.25) return null;

    let win = -Infinity;
    let result = null;
    for (let i = 0; i < 8; i++) {
      const borrowed = i === 7;
      if (borrowed && degree >= 0) continue;
      const root = borrowed ? p : pc(key + mode[i]);
      let tones = borrowed ? [p, pc(p + 7)] : [0, 2, 4].map(d => pc(key + mode[(i + d) % 7]));
      if ((this.scaleMode === 'minor' || this.scaleMode === 'dorian') && i === 4 && p !== tones[1]) {
        tones[1] = pc(root + 4);
      }
      if (!tones.includes(p) || !tones.includes(pc(root + 7))) continue;
      if (move && root === this.root && distinctPcs >= 2) continue;
      const bass = root > 9 ? 24 + root : 36 + root;
      const old = this.chord;
      let value = [2.0, 0.2, 0.45, 1.15, 1.45, 0.85, 0.1, -1.0][i];
      if (old) {
        if (pc(root - old.root) === 5) value += 1.4;
        if (old.root === root) value -= 1.65;
        if (old.root === pc(key + 7) && i === 0) value += 3.5;
        if (old.root === key && [3, 5].includes(i)) value += 1.75;
        if ([pc(key + 5), pc(key + 2)].includes(old.root) && i === 4) value += 1.95;
        if (old.root === pc(key + mode[5]) && [1, 3].includes(i)) value += 1.35;
        value -= 0.095 * Math.abs(old.bass - bass);
      }
      for (let lo = 46; lo <= 59; lo++) {
        for (let hi = lo + 3; hi <= Math.min(lo + 12, 65); hi++) {
          if (!tones.includes(pc(lo)) || !tones.includes(pc(hi)) || pc(lo) === pc(hi) || lo - bass < 5) continue;
          if (!tones.every(n => [root, p, pc(lo), pc(hi)].includes(n))) continue;
          let merit = value - 0.08 * (Math.abs(hi - 61) + Math.abs(lo - 53));
          // Avoid placing inner chord voices within 1–2 semitones of the active sung note (Plomp-Levelt roughness guard).
          if (this.note !== null && (Math.abs(lo - this.note) <= 2 || Math.abs(hi - this.note) <= 2)) merit -= 0.95;
          if (old) merit -= 0.15 * (Math.abs(lo - old.low) + Math.abs(hi - old.top));
          if (old && (old.low === lo || old.top === hi)) merit += 0.52;
          if (pc(hi) === p || pc(lo) === p) merit -= 0.72;
          if (merit > win) {
            win = merit;
            result = { notes: tones, root, bass, low: lo, top: hi };
          }
        }
      }
    }
    return result;
  }

  evaluateDirector(t, trigger) {
    if (t < this.agentWorldHoldUntil) return;
    const ctx = this.memory.getAgentContext(t);
    const { dynamics, phraseStats, currentNote, previousNotes } = ctx;
    const prevNote = previousNotes.at(-1) ?? null;
    const curMidi = currentNote ? currentNote.midi : null;
    const interval = currentNote ? Math.abs(currentNote.intervalFromPrev) : 0;
    const holdDur = currentNote ? currentNote.durationSec : 0;
    const distinctRate = phraseStats.distinctNotesPerSec;
    const distinctCount = phraseStats.distinctPitchCount;
    const atBreath = trigger === 'rest' || trigger === 'reopen';
    const noteLbl = curMidi !== null ? `${NOTE_NAMES[pc(curMidi)]}${Math.floor(curMidi / 12) - 1}` : '—';

    let nextWorld = this.world;
    let rationale = this.directorRationale;

    // 3-horizon pacing: hold worlds >= 4.0 s during continuous singing, or >= 2.0 s at breath boundaries.
    const minHoldSec = atBreath ? 2.0 : 4.0;
    const canSwitch = !Number.isFinite(this.lastDirectorAt) || (t - this.lastDirectorAt) >= minHoldSec * this.rate;
    if (canSwitch) {
      if (this.turnsInWorld >= 6 && this.world === 'drift') {
        nextWorld = phraseStats.pitchSpanSemitones >= 6 ? 'prism' : 'current';
        rationale = `Phrase evolution after ${this.turnsInWorld} turns (${phraseStats.pitchSpanSemitones} st span) → ${nextWorld === 'prism' ? 'Prism' : 'Current'}.`;
      } else if (this.turnsInWorld >= 6 && this.world === 'current') {
        nextWorld = curMidi !== null && curMidi >= 63 ? 'prism' : 'drift';
        rationale = `Breathing out of Current after ${this.turnsInWorld} turns for dynamic contrast.`;
      } else if (this.turnsInWorld >= 6 && this.world === 'prism') {
        nextWorld = 'drift';
        rationale = `Grounding back into warm Drift after ${this.turnsInWorld} shimmering turns.`;
      } else if (distinctCount >= 3 && (distinctRate >= 1.35 || (dynamics.deltaDb >= 2.2 && distinctRate >= 0.9))) {
        nextWorld = 'current';
        rationale = `Moving melody (${distinctRate.toFixed(2)} distinct/s, ${distinctCount} pitches) → Current 16-step pulse.`;
      } else if (curMidi !== null && curMidi >= 65) {
        nextWorld = 'prism';
        rationale = `Upper register (${noteLbl}) → Prism octave FM + stereo shimmer.`;
      } else if (curMidi !== null && interval >= 6 && curMidi >= 58) {
        nextWorld = 'prism';
        rationale = `Expressive leap (${noteLbl}, Δ${interval} st) → Prism octave FM + shimmer.`;
      } else if (curMidi !== null && phraseStats.pitchSpanSemitones >= 8 && curMidi >= 60) {
        nextWorld = 'prism';
        rationale = `Wide phrase arch (${phraseStats.pitchSpanSemitones} st span, ${noteLbl}) → Prism shimmer.`;
      } else if (holdDur >= 1.25 || dynamics.deltaDb <= -2.0 || (prevNote && dynamics.trend === 'softening' && distinctRate < 1.1)) {
        nextWorld = 'drift';
        rationale = `Sustained or softening phrase (${holdDur.toFixed(2)} s, ${dynamics.deltaDb.toFixed(1)} dB) → Drift vibrato swell & open hall.`;
      } else if (!this.keyLocked && this.world !== 'drift') {
        nextWorld = 'drift';
        rationale = 'Gathering key — keeping neutral open-fifth Drift support.';
      }
    }

    const worldChanged = nextWorld !== this.world;
    if (worldChanged) {
      this.world = nextWorld;
      this.turnsInWorld = 0;
      this.lastDirectorAt = t;
      this.recentWorlds.push(this.world);
      if (this.recentWorlds.length > 6) this.recentWorlds.shift();
    }

    // Select coherent default vocal FX & rhythm groove when outside agent override
    const minFxHoldSec = atBreath ? 2.0 : 3.4;
    const canSwitchFx = !Number.isFinite(this.lastVocalFxAt) || (t - this.lastVocalFxAt) >= minFxHoldSec * this.rate;
    if (canSwitchFx) {
      let nextFx = this.vocalFx;
      let nextFxInt = this.vocalFxIntensity;
      if (!this.keyLocked) {
        nextFx = 'intimate';
        nextFxInt = 0.55;
      } else if (distinctRate >= 1.55) {
        nextFx = 'tunnel';
        nextFxInt = 0.68;
      } else if (this.world === 'current' && distinctRate >= 1.1) {
        nextFx = 'chop';
        nextFxInt = 0.72;
      } else if (this.world === 'prism' || (curMidi !== null && curMidi >= 64)) {
        nextFx = holdDur >= 1.0 ? 'cathedral' : 'shimmer_pulse';
        nextFxInt = 0.78;
      } else if (atBreath || holdDur >= 1.25 || dynamics.trend === 'softening') {
        nextFx = 'cathedral';
        nextFxInt = 0.74;
      } else {
        nextFx = 'tunnel';
        nextFxInt = 0.62;
      }
      if (nextFx !== this.vocalFx) {
        this.vocalFx = nextFx;
        this.lastVocalFxAt = t;
        this.recentVocalFx.push(nextFx);
        if (this.recentVocalFx.length > 6) this.recentVocalFx.shift();
      }
      this.vocalFxIntensity = nextFxInt;
    }

    const canSwitchRhythm = !Number.isFinite(this.lastRhythmAt) || (t - this.lastRhythmAt) >= minHoldSec * this.rate;
    if (canSwitchRhythm) {
      let nextRhythm = this.rhythmPattern;
      if (!this.keyLocked || (this.world === 'drift' && distinctRate < 0.7)) nextRhythm = 'ambient';
      else if (this.world === 'current' && distinctRate >= 1.45) nextRhythm = 'double_time';
      else if (this.world === 'current') nextRhythm = 'syncopated';
      else if (this.world === 'prism') nextRhythm = 'heartbeat';
      else nextRhythm = 'halftime';
      if (nextRhythm !== this.rhythmPattern) {
        this.rhythmPattern = nextRhythm;
        this.lastRhythmAt = t;
      }
    }

    const preset = WORLD_PRESETS[this.world];
    const dynEnergy = clamp((dynamics.currentDbfs + 36) / 22, 0, 1);
    const motionMacro = clamp(preset.motion + 0.14 * clamp(distinctRate / 2.2, 0, 1) - (this.world === 'drift' ? 0.05 : 0), 0, 1);
    const spaceMacro = clamp(preset.space + (trigger === 'rest' ? 0.12 : 0) + (dynamics.trend === 'softening' ? 0.08 : 0), 0.15, 0.96);
    const distinctPcs = this._distinctHistogramPcs();
    const colorMacro = this.keyLocked ? clamp(0.32 + 0.11 * distinctPcs + 0.15 * dynEnergy, 0.25, 0.95) : 0.15;

    this.macroTargets = {
      energy: dynEnergy,
      motion: motionMacro,
      space: spaceMacro,
      color: colorMacro,
    };

    const registerBright = curMidi !== null ? clamp((curMidi - 48) / 24, 0, 1) : 0.35;
    const cutoff = clamp(preset.cutoffHz * (0.64 + 0.48 * dynEnergy + 0.22 * colorMacro + 0.20 * registerBright), 420, 4400);
    const echo = clamp(preset.echoSend * (0.75 + 0.45 * spaceMacro) + (trigger === 'rest' ? 0.12 : 0), 0.08, 0.72);
    const hall = clamp(preset.hallSend * (0.75 + 0.45 * spaceMacro), 0.18, 0.80);
    const res = clamp(preset.resonance + 0.10 * dynEnergy, 0.34, 0.84);
    const shimmer = clamp(preset.shimmer * (0.65 + 0.55 * colorMacro) + (curMidi !== null && curMidi >= 66 ? 0.06 : 0), 0, 0.38);

    this.worldTarget = {
      drift: this.world === 'drift' ? 1 : 0,
      current: this.world === 'current' ? 1 : 0,
      prism: this.world === 'prism' ? 1 : 0,
    };
    this.targetCutoffHz = cutoff;
    this.targetResonance = res;
    this.targetEchoSend = echo;
    this.targetHallSend = hall;
    this.targetShimmer = shimmer;
    this.directorRationale = rationale;
    this.directorSource = 'director';

    if (worldChanged || trigger === 'chord' || trigger === 'reharmonize') {
      this.memory.recordDecision({
        sample: t,
        time: t / this.rate,
        world: this.world,
        keyRoot: this.key,
        scaleMode: this.scaleMode,
        chordRoot: this.chord?.root ?? null,
        chordNotes: this.chord?.notes ?? [],
        macros: {
          energy: Number(dynEnergy.toFixed(2)),
          motion: Number(motionMacro.toFixed(2)),
          space: Number(spaceMacro.toFixed(2)),
          color: Number(colorMacro.toFixed(2)),
        },
        filterCutoffHz: cutoff,
        filterResonance: res,
        echoSend: echo,
        hallSend: hall,
        shimmer,
        source: 'director',
        rationale,
      });
    }
  }

  applyAgentDecision(decision, sample) {
    if (!decision || typeof decision !== 'object') return false;
    const t = Number.isFinite(sample) ? sample : 0;
    const explicitWorld = typeof decision.world === 'string' && WORLD_PRESETS[decision.world];
    if (explicitWorld) {
      this.world = decision.world;
      this.turnsInWorld = 0;
      this.worldTarget = {
        drift: this.world === 'drift' ? 1 : 0,
        current: this.world === 'current' ? 1 : 0,
        prism: this.world === 'prism' ? 1 : 0,
      };
    }
    if (decision.macros && typeof decision.macros === 'object') {
      for (const k of ['energy', 'motion', 'space', 'color']) {
        if (Number.isFinite(decision.macros[k])) this.macroTargets[k] = clamp(decision.macros[k], 0, 1);
      }
      if (!Number.isFinite(decision.filterCutoffHz)) {
        this.targetCutoffHz = clamp(520 + 2800 * (0.55 * this.macroTargets.energy + 0.45 * this.macroTargets.color), 360, 4800);
      }
      if (!Number.isFinite(decision.hallSend)) {
        this.targetHallSend = clamp(0.18 + 0.62 * this.macroTargets.space, 0.12, 0.82);
      }
      if (!Number.isFinite(decision.echoSend)) {
        this.targetEchoSend = clamp(0.08 + 0.56 * this.macroTargets.space, 0.05, 0.72);
      }
      if (!explicitWorld) {
        const m = this.macroTargets.motion;
        if (m >= 0.66) this.world = 'current';
        else if (m >= 0.36) this.world = 'prism';
        else this.world = 'drift';
        this.worldTarget = {
          drift: this.world === 'drift' ? 1 : 0,
          current: this.world === 'current' ? 1 : 0,
          prism: this.world === 'prism' ? 1 : 0,
        };
      }
    }
    const hasExplicitKey = Number.isInteger(decision.keyRoot) || (typeof decision.scaleMode === 'string' && SCALES[decision.scaleMode]);
    if (Number.isInteger(decision.keyRoot)) { this.key = pc(decision.keyRoot); this.keyLocked = true; }
    if (typeof decision.scaleMode === 'string' && SCALES[decision.scaleMode]) { this.scaleMode = decision.scaleMode; this.keyLocked = true; }
    if (typeof decision.vocalFx === 'string' && VALID_VOCAL_FX.has(decision.vocalFx)) {
      if (decision.vocalFx !== this.vocalFx) {
        this.vocalFx = decision.vocalFx;
        this.lastVocalFxAt = t;
        this.recentVocalFx.push(decision.vocalFx);
        if (this.recentVocalFx.length > 6) this.recentVocalFx.shift();
      }
    }
    if (Number.isFinite(decision.vocalFxIntensity)) this.vocalFxIntensity = clamp(decision.vocalFxIntensity, 0, 1);
    if (typeof decision.rhythmPattern === 'string' && VALID_RHYTHMS.has(decision.rhythmPattern)) {
      if (decision.rhythmPattern !== this.rhythmPattern) {
        this.rhythmPattern = decision.rhythmPattern;
        this.lastRhythmAt = t;
      }
    }
    if (explicitWorld) {
      this.recentWorlds.push(this.world);
      if (this.recentWorlds.length > 6) this.recentWorlds.shift();
    }
    if (Number.isFinite(decision.filterCutoffHz)) this.targetCutoffHz = clamp(decision.filterCutoffHz, 280, 6200);
    if (Number.isFinite(decision.filterResonance)) this.targetResonance = clamp(decision.filterResonance, 0.25, 0.92);
    if (Number.isFinite(decision.echoSend)) this.targetEchoSend = clamp(decision.echoSend, 0, 0.85);
    if (Number.isFinite(decision.hallSend)) this.targetHallSend = clamp(decision.hallSend, 0, 0.85);
    if (Number.isFinite(decision.shimmer)) this.targetShimmer = clamp(decision.shimmer, 0, 0.5);
    const holdSec = Number.isFinite(decision.holdSeconds) ? clamp(decision.holdSeconds, 0.5, 16) : 2.4;
    this.agentWorldHoldUntil = t + Math.round(holdSec * this.rate);
    if (hasExplicitKey) this.agentKeyHoldUntil = this.agentWorldHoldUntil;
    this.lastDirectorAt = t;
    this.directorSource = 'agent';
    const keyLabel = this.keyLocked && this.key !== null ? `${NOTE_NAMES[this.key]} ${this.scaleMode}` : 'open 5th';
    this.directorRationale = typeof decision.rationale === 'string' && decision.rationale.trim()
      ? decision.rationale.trim().slice(0, 180)
      : `Agent directed ${this.world} (${keyLabel}).`;
    this.memory.recordDecision({
      sample: t,
      time: t / this.rate,
      world: this.world,
      keyRoot: this.key,
      scaleMode: this.scaleMode,
      chordRoot: this.chord?.root ?? null,
      chordNotes: this.chord?.notes ?? [],
      macros: { ...this.macroTargets },
      filterCutoffHz: this.targetCutoffHz,
      filterResonance: this.targetResonance,
      echoSend: this.targetEchoSend,
      hallSend: this.targetHallSend,
      shimmer: this.targetShimmer,
      source: 'agent',
      rationale: this.directorRationale,
    });
    return true;
  }

  getAgentContext(sample) {
    const base = this.memory.getAgentContext(sample);
    const keyName = this.keyLocked && this.key !== null ? NOTE_NAMES[this.key] : 'Open';
    const rhythmDrive = this.pulseActivity * clamp((0.58 * this.macros.motion + 0.42 * this.macros.energy - 0.18) / 0.72, 0, 1);
    const isSinging = this.vocalPresence > 0.35;
    const silenceSec = Number.isFinite(this.lastVoice) ? Math.max(0, (sample - this.lastVoice) / this.rate) : (sample / this.rate);
    const phraseHoldSec = base.currentNote ? Number(base.currentNote.durationSec.toFixed(2)) : 0;
    const isPostPhraseRest = !isSinging && silenceSec >= 0.35 && silenceSec <= 2.8;
    const distinctRate = Number(base.phraseStats?.distinctNotesPerSec ?? 0);
    const timeInWorldSec = Number.isFinite(this.lastDirectorAt) ? Number(Math.max(0, (sample - this.lastDirectorAt) / this.rate).toFixed(2)) : Number((sample / this.rate).toFixed(2));
    const timeInVocalFxSec = Number.isFinite(this.lastVocalFxAt) ? Number(Math.max(0, (sample - this.lastVocalFxAt) / this.rate).toFixed(2)) : Number((sample / this.rate).toFixed(2));
    const timeInRhythmSec = Number.isFinite(this.lastRhythmAt) ? Number(Math.max(0, (sample - this.lastRhythmAt) / this.rate).toFixed(2)) : Number((sample / this.rate).toFixed(2));
    const curDbfs = Number(base.dynamics?.currentDbfs ?? -140);
    const allowChop = this.keyLocked && isSinging && curDbfs >= -34 && silenceSec < 0.8;
    const allowCathedral = distinctRate < 1.55;
    const allowSwitchNow = isPostPhraseRest || timeInWorldSec >= 3.2;

    return {
      ...base,
      vocalState: {
        isSinging,
        vocalPresence: Number(this.vocalPresence.toFixed(2)),
        silenceSec: Number(silenceSec.toFixed(2)),
        phraseHoldSec,
        isPostPhraseRest,
        currentVocalFx: this.vocalFx,
        currentVocalFxIntensity: Number(this.vocalFxIntensity.toFixed(2)),
        timeInVocalFxSec,
        recentVocalFx: this.recentVocalFx.slice(-4),
      },
      rhythmState: {
        currentPattern: this.rhythmPattern,
        rhythmDrive: Number(rhythmDrive.toFixed(2)),
        estimatedBpm: Math.round(60 / Math.max(0.18, this.pulse * 2)),
        timeInRhythmSec,
      },
      mixHealth: {
        sideSafeGain: Number(this.sideSafeGain.toFixed(3)),
        pocketActive: isSinging,
        activeVoices: this.bank.length,
        recentWorlds: this.recentWorlds.slice(-4),
        timeInWorldSec,
      },
      guardrails: {
        allowChop,
        allowCathedral,
        allowSwitchNow,
      },
      director: {
        world: this.world,
        vocalFx: this.vocalFx,
        vocalFxIntensity: Number(this.vocalFxIntensity.toFixed(2)),
        rhythmPattern: this.rhythmPattern,
        keyLocked: this.keyLocked,
        keyRoot: this.key,
        keyName,
        scaleMode: this.scaleMode,
        chordRoot: this.chord?.root ?? null,
        chordNotes: this.chord?.notes ?? [],
        macros: {
          energy: Number(this.macroTargets.energy.toFixed(2)),
          motion: Number(this.macroTargets.motion.toFixed(2)),
          space: Number(this.macroTargets.space.toFixed(2)),
          color: Number(this.macroTargets.color.toFixed(2)),
        },
        rhythmDrive: Number(rhythmDrive.toFixed(2)),
        vocalPocketActive: isSinging,
        filterCutoffHz: Math.round(this.targetCutoffHz),
        filterResonance: Number(this.targetResonance.toFixed(2)),
        echoSend: Number(this.targetEchoSend.toFixed(3)),
        hallSend: Number(this.targetHallSend.toFixed(3)),
        shimmer: Number(this.targetShimmer.toFixed(3)),
        source: this.directorSource,
        rationale: this.directorRationale,
      },
    };
  }

  emitDirectorState(t, frame) {
    if (!this.onDirectorEvent) return;
    const ctx = this.getAgentContext(t);
    this.onDirectorEvent({
      type: 'director-state',
      time: t / this.rate,
      tracking: ctx.tracking,
      currentNote: ctx.currentNote,
      recentNotes: ctx.previousNotes.slice(-6).map(n => n.midi),
      dynamics: ctx.dynamics,
      director: ctx.director,
      voiced: frame.voiced,
    });
  }

  spawnVoice(t, role, midi, gain) {
    if (this.note !== null && pcDist(midi, this.note) === 1) {
      let bestCost = Infinity;
      let choice = midi;
      const prev = role === 'bass' ? this.lastBass : this.lastLine;
      for (let d = -7; d <= 7; d++) {
        const cand = midi + d;
        if (cand < 33 || cand > 78 || (this.chord && !this.chord.notes.includes(pc(cand)))) continue;
        const dist = pcDist(cand, this.note);
        if (dist === 1 || dist === 6) continue;
        const score = Math.abs(d) + 0.18 * Math.abs(prev - cand) + (dist === 0 && role !== 'bass' ? 2 : 0);
        if (score < bestCost) { bestCost = score; choice = cand; }
      }
      midi = choice;
    }
    const bass = role === 'bass';
    const line = role === 'line' || role === 'answer';
    if (bass) {
      this.lastBass = midi;
      if (!this.bank.length || t - this.lastBassClock > this.rate * 2.1) this.clock = 0;
      this.lastBassClock = t;
    } else if (line) {
      this.lastLine = midi;
    }
    for (const o of this.bank) {
      if (o.m === midi || (o.bass && bass)) o.off = true;
    }
    if (this.bank.length >= this.maxVoices) {
      let dropIdx = 0;
      for (let i = 1; i < this.bank.length; i++) {
        if (this.bank[i].env < this.bank[dropIdx].env) dropIdx = i;
      }
      this.bank.splice(dropIdx, 1);
    }
    const hz = 440 * 2 ** ((midi + this.tune - 69) / 12);
    this.bank.push({
      m: midi,
      role,
      bass,
      line,
      start: t,
      pan: bass ? 0 : line ? (midi % 2 ? 0.40 : -0.36) : (midi < 55 ? -0.42 : 0.36),
      p: 0,
      q: 0,
      s: 0,
      step: hz / this.rate,
      gain: gain * this.drive,
      life: (bass ? 1.37 : role === 'answer' ? 0.85 : line ? 0.72 : 1.88) * this.rate,
      env: 0,
      gate: 0,
      f: 0,
      z: 0,
      off: false,
    });
    if (this.onNote) this.onNote(t, role, midi, gain);
  }

  sequence(t) {
    const c = this.chord;
    if (!c) { this.next = Infinity; return; }
    if (this.note === null) {
      if (this.pattern >= 2 || t - this.restAt > 1.35 * this.rate) { this.next = Infinity; return; }
      const idx = this.pattern++;
      const target = idx === 0 ? c.top + 3 : this.lastLine - 2;
      let win = -Infinity;
      let m = c.top;
      for (let a = 53; a <= 74; a++) {
        if (!c.notes.includes(pc(a))) continue;
        const score = -Math.abs(a - target) - (a === this.lastLine ? 5 : 0);
        if (score > win) { win = score; m = a; }
      }
      this.answering = true;
      this.spawnVoice(t, 'answer', m, idx === 0 ? 0.128 : 0.098);
      this.next = t + Math.round(this.rate * this.pulse * 1.15);
      return;
    }

    if (this.pattern >= 3 || t - this.lastVoice > 0.09 * this.rate) { this.next = Infinity; return; }
    const idx = this.pattern++;
    const options = this.turnIndex % 2 ? [c.low, c.top, c.bass + 12] : [c.top, c.low, c.top];
    const m = options[idx];
    if (c.notes.includes(pc(this.note)) && pcDist(this.note, m) > 1 && Math.abs(this.note - m) > 3) {
      this.spawnVoice(t, 'line', m, [0.104, 0.123, 0.083][idx]);
    }
    this.next = t + Math.round(this.rate * this.pulse * (idx === 0 ? 1.45 : 0.86));
  }

  tick(t, input = 0) {
    this.ring[this.head] = input;
    if (++this.head === this.ring.length) this.head = 0;
    const r = this.rate;
    this.energy += (input * input - this.energy) * 500 / r;
    const voicedNow = this.energy > 0.00006 ? 1 : 0;
    this.vocalPresence += (voicedNow - this.vocalPresence) * (voicedNow ? this.pocketAtk : this.pocketRel);

    if (this.answering && this.energy > 0.000025) this.silenceAnswer();
    if (t >= this.next) this.sequence(t);

    // Smoothly slew Layer-2/3 worlds, macros, and FX parameters (click-free)
    this.worldMix.drift += (this.worldTarget.drift - this.worldMix.drift) * this.morphSlew;
    this.worldMix.current += (this.worldTarget.current - this.worldMix.current) * this.morphSlew;
    this.worldMix.prism += (this.worldTarget.prism - this.worldMix.prism) * this.morphSlew;
    this.macros.energy += (this.macroTargets.energy - this.macros.energy) * this.fxSlew;
    this.macros.motion += (this.macroTargets.motion - this.macros.motion) * this.fxSlew;
    this.macros.space += (this.macroTargets.space - this.macros.space) * this.fxSlew;
    this.macros.color += (this.macroTargets.color - this.macros.color) * this.fxSlew;
    this.cutoffHz += (this.targetCutoffHz - this.cutoffHz) * this.fxSlew;
    this.resonance += (this.targetResonance - this.resonance) * this.fxSlew;
    this.echoSend += (this.targetEchoSend - this.echoSend) * this.fxSlew;
    this.hallSend += (this.targetHallSend - this.hallSend) * this.fxSlew;
    this.shimmer += (this.targetShimmer - this.shimmer) * this.fxSlew;

    // Organic pulse activity tracks active harmony and breathes out after 1.65 s of silence.
    const pulseActive = (this.chord !== null && (t - this.lastVoice) < 1.65 * r) ? 1 : 0;
    this.pulseActivity += (pulseActive - this.pulseActivity) * (pulseActive ? this.pulseAtk : this.pulseRel);
    const rhythmDrive = this.pulseActivity * clamp((0.58 * this.macros.motion + 0.42 * this.macros.energy - 0.18) / 0.72, 0, 1);

    const mD = this.worldMix.drift;
    const mC = this.worldMix.current;
    const mP = this.worldMix.prism;
    const rPat = this.rhythmPattern;
    const grooveScale = rPat === 'double_time' ? 0.56 : rPat === 'halftime' ? 1.48 : rPat === 'heartbeat' ? 1.15 : 1.0;
    const pulseScale = (0.55 * mD + 0.50 * mC + 0.75 * mP) * grooveScale;
    this.clock = (this.clock + 1 / (r * Math.max(0.082, this.pulse * pulseScale))) % 16;
    const k = this.clock | 0;
    const u = this.clock - k;

    // Trigger organic electronic synth-percussion voices locked to the shared clock & rhythm pattern
    if (k !== this.lastStep) {
      this.lastStep = k;
      if (this.chord !== null && rhythmDrive > 0.04) {
        const subMult = rPat === 'ambient' ? 0.42 : rPat === 'heartbeat' ? 1.05 : 1.0;
        const hitSub =
          rPat === 'ambient' ? (k === 0)
            : rPat === 'heartbeat' ? (k === 0 || k === 3)
              : rPat === 'syncopated' ? (k === 0 || k === 6 || k === 10 || (k === 14 && this.macros.motion > 0.6))
                : rPat === 'double_time' ? (k === 0 || k === 4 || k === 8 || k === 12)
                  : (k === 0 || (k === 8 && this.macros.motion > 0.55));
        if (hitSub) {
          this.subEnv = Math.max(this.subEnv, clamp(rhythmDrive * subMult * (k === 0 ? 1.0 : 0.78), 0, 1));
          this.subSweep = 1.0;
        }
        const hitTick =
          rPat === 'ambient' ? (k === 8 && this.macros.color > 0.45)
            : rPat === 'heartbeat' ? (k === 8)
              : rPat === 'syncopated' ? (k === 2 || k === 5 || k === 9 || k === 13)
                : rPat === 'double_time' ? (k % 2 === 1 && (k === 3 || k === 7 || k === 11 || k === 15))
                  : (k === 4 || k === 12);
        if (hitTick) {
          this.tickEnv = Math.max(this.tickEnv, rhythmDrive * (0.45 + 0.45 * this.macros.color));
          this.tickPan = (k & 2) ? -0.24 : 0.24;
        }
        const hatMult = rPat === 'double_time' ? 1.25 : rPat === 'syncopated' ? 1.05 : rPat === 'ambient' ? 0.22 : 0.75;
        this.hatEnv = Math.max(this.hatEnv, clamp(rhythmDrive * hatMult * STEP_GATES[k] * (1 - 0.45 * this.vocalPresence), 0, 1));
      }
    }

    this.lfo = (this.lfo + (0.163 + 0.15 * this.brightness) / r) % 1;
    this.mod = (this.mod + 4.32 / r) % 1;
    const l = Math.sin(TAU * this.lfo);
    const flutter = Math.sin(TAU * this.mod);
    const open = STEP_GATES[k] * (u < 0.61 ? 1 : 0.07);
    this.depth += (open - this.depth) * (open > this.depth ? 440 : 64) / r;
    this.duck += ((this.energy > 0.000075 ? 0.43 : 1) - this.duck) * (this.energy > 0.000075 ? 85 : 5) / r;

    // Psychoacoustic vocal-presence pocket: tuck upper filter ceiling & Prism FM while singing.
    const pocketScale = 1 - 0.34 * this.vocalPresence;
    const prismFmIndex = (1.58 - 0.63 * this.vocalPresence) + 0.50 * l * (1 - 0.4 * this.vocalPresence);
    const cutBase = Math.min(4400, Math.max(260, (this.cutoffHz * 0.48 + 220 * (1 + l) + this.depth * this.cutoffHz * 0.88) * pocketScale));
    const svfH = 2 * Math.sin(Math.PI * Math.min(cutBase, r * 0.24) / r);
    const svfDamp = clamp(1.18 - this.resonance * 0.72, 0.26, 0.98);

    let mid = 0;
    let side = 0;
    let sub = 0;
    for (let i = this.bank.length - 1; i >= 0; i--) {
      const o = this.bank[i];
      const age = t - o.start;
      const sec = age / r;
      const conflict = this.chord && !this.chord.notes.includes(pc(o.m));
      const rub = this.note != null && (pcDist(o.m, this.note) === 1 || (!o.bass && Math.abs(o.m - this.note) === 2));
      if (conflict || rub || age > o.life) o.off = true;
      const atkRate = 13 * mD + 120 * mC + 34 * mP;
      const speed = o.off ? (rub || conflict ? 95 : 10) : (o.bass ? 28 : atkRate);
      o.env += ((o.off ? 0 : 1) - o.env) * speed / r;
      if (o.off && o.env < 0.00005) { this.bank.splice(i, 1); continue; }

      const vib = 1 + 0.0028 * flutter * (1 - Math.exp(-sec * 5)) + 0.0018 * l;
      o.p = (o.p + o.step * vib) % 1;
      o.q = (o.q + o.step * (1.004 - 0.001 * l)) % 1;
      o.s = (o.s + o.step * 0.995) % 1;
      const x = o.p * TAU;
      const y = o.q * TAU;
      const z = o.s * TAU;
      const g = o.env * o.gain * Math.exp(-sec * (o.line ? 1.3 : 0.55));

      if (o.bass) {
        const pulseAmt = 0.83 * (mD + mP) + (0.35 + 0.94 * this.depth) * mC;
        sub += g * (Math.sin(x + 0.12 * Math.sin(y)) + 0.22 * Math.sin(2 * x)) * pulseAmt;
        continue;
      }

      let a = 0;
      if (mD > 0.002) {
        const a1 = 0.57 + 0.35 * Math.sin(TAU * this.lfo + o.pan * 4);
        a += mD * (0.48 * Math.sin(x + a1 * Math.sin(y * 2)) + 0.42 * Math.sin(y) + 0.39 * Math.sin(z) + a1 * (0.27 * Math.sin(2 * x) + 0.17 * Math.sin(3 * y)));
      }
      if (mC > 0.002) {
        const val = 0.67 * (2 * o.p - 1) + 0.45 * (o.q < 0.42 + 0.17 * l ? 1 : -1);
        o.f += svfH * o.z;
        o.z += svfH * (val - o.f - svfDamp * o.z);
        a += mC * (1.50 * Math.tanh(o.f) * (0.24 + this.depth * 1.30));
      }
      if (mP > 0.002) {
        const select = (k + [0, 2, 1, 3][o.m % 4]) % 4;
        const goal = select === 0 ? 1 : (select === 1 ? 0.46 : 0.095);
        o.gate += (goal - o.gate) * (goal > o.gate ? 135 : 29) / r;
        const oct = select === 1 ? 2 : 1;
        const bell = Math.sin(oct * x + prismFmIndex * Math.sin(2 * y));
        a += mP * (0.42 * Math.sin(z) + o.gate * (0.98 * bell + 0.42 * Math.sin(2 * y) + 0.22 * Math.sin(3 * x)));
      }

      mid += g * a;
      side += g * (a * (o.pan + 0.11 * l) + 0.08 * (Math.sin(z) - Math.sin(y)));
    }

    // Advance organic electronic synth-percussion voices (tuned to active chord root)
    if (this.subEnv > 1e-5 || this.tickEnv > 1e-5 || this.hatEnv > 1e-5) {
      const rootMidi = this.chord ? this.chord.bass : 36;
      const rootHz = 440 * 2 ** ((rootMidi + this.tune - 69) / 12);
      if (this.subEnv > 1e-5) {
        const subHz = rootHz * (1 + 2.1 * this.subSweep);
        this.subPhase = (this.subPhase + subHz / r) % 1;
        sub += 0.105 * this.subEnv * Math.sin(TAU * this.subPhase);
        this.subEnv *= this.subBodyDec;
        this.subSweep *= this.subSweepDec;
      }
      if (this.tickEnv > 1e-5) {
        const tickHz = Math.min(2600, rootHz * (mP > 0.4 ? 6 : 4) * (1 + 0.008 * flutter));
        const th = 2 * Math.sin(Math.PI * Math.min(tickHz, r * 0.24) / r);
        const tDamp = clamp(0.45 - 0.22 * this.macros.color, 0.14, 0.55);
        const exc = this.tickEnv * (this.tickEnv > 0.4 ? 0.5 : 0.08);
        this.tickF += th * this.tickZ;
        this.tickZ += th * (exc + 0.12 * this._nextNoise() * this.tickEnv - this.tickF - tDamp * this.tickZ);
        const tSig = 0.22 * this.tickZ;
        mid += tSig;
        side += tSig * this.tickPan;
        this.tickEnv *= this.tickDec;
      }
      if (this.hatEnv > 1e-5) {
        const nSample = this._nextNoise();
        const hCut = Math.min(4800, 2400 + 1400 * this.macros.color);
        const hh = 2 * Math.sin(Math.PI * Math.min(hCut, r * 0.24) / r);
        this.hatF += hh * this.hatZ;
        this.hatZ += hh * (nSample - this.hatF - 0.55 * this.hatZ);
        const hp = nSample - this.hatF;
        const hSig = 0.026 * this.hatEnv * hp;
        mid += hSig;
        side += hSig * 0.18 * (k % 2 ? 1 : -1);
        this.hatEnv *= this.hatDec;
      }
    }

    const echoDelay = r * (0.414 * mD + 0.193 * mC + 0.311 * mP);
    const echoFb = clamp(0.27 * mD + 0.31 * mC + 0.49 * mP, 0.15, 0.56);
    this.echo.tick(mid, echoDelay, echoFb);
    const eL = this.echo.outL;
    const eR = this.echo.outR;

    this.hallProfile.size = 1.03 * (mD + mC) + 1.29 * mP;
    this.hallProfile.damping = clamp(this.cutoffHz * 2.1 * pocketScale, 2400, 6600);
    this.hallProfile.shimmer = this.shimmer;
    const hallDecay = 3.8 * mD + 1.57 * mC + 4.25 * mP;
    this.hall.tick(mid + side + 0.22 * eL, mid - side + 0.22 * eR, this.hallProfile, hallDecay, false);

    const wl = (this.echoSend * eL + this.hallSend * this.hall.outL) * this.duck;
    const wr = (this.echoSend * eR + this.hallSend * this.hall.outR) * this.duck;
    const outMid = 0.96 * (mid + sub + 0.56 * (wl + wr));
    const rawSide = 0.96 * (side + 0.30 * (wl - wr));

    // Smooth causal stereo-width guard: prevents quiet tail blocks from collapsing > 3 dB in mono.
    this.midPow += (outMid * outMid - this.midPow) * this.widthEnvSlew;
    this.sidePow += (rawSide * rawSide - this.sidePow) * this.widthEnvSlew;
    const targetSideGain = (this.sidePow > 1e-10 && this.sidePow > 0.32 * this.midPow)
      ? Math.sqrt((0.32 * Math.max(this.midPow, 1e-12)) / this.sidePow)
      : 1.0;
    this.sideSafeGain += (targetSideGain - this.sideSafeGain) * this.widthGainSlew;
    this.side = rawSide * this.sideSafeGain;
    return this.cinema ? this.cinema.process(this, t, input, outMid) : outMid;
  }
}
