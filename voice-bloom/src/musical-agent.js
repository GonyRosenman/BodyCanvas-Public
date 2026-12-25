import { VOCAL_FX_MODES } from './director-vocal-fx.js';
import { RHYTHM_PATTERNS } from './spontaneous-companion.js';

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const VALID_WORLDS = new Set(['drift', 'current', 'prism']);
const VALID_MODES = new Set(['major', 'minor', 'dorian', 'mixolydian', 'lydian']);
const VALID_VOCAL_FX = new Set(VOCAL_FX_MODES);
const VALID_RHYTHMS = new Set(RHYTHM_PATTERNS);

/**
 * Clamp, validate, and apply anti-stupidity guardrails to any agent decision
 * so a compact/fast or future LLM agent can never jump DSP macros abruptly,
 * chop fragile unanchored entrances, smear rapid-fire lyrics in cathedral reverb,
 * or flicker vocal FX erratically.
 */
export function sanitizeAgentDecision(raw, prevMacros = null, maxStep = 0.38, context = null) {
  if (!raw || typeof raw !== 'object') return null;
  const out = {};
  if (typeof raw.world === 'string' && VALID_WORLDS.has(raw.world)) out.world = raw.world;
  if (Number.isInteger(raw.keyRoot)) out.keyRoot = ((raw.keyRoot % 12) + 12) % 12;
  if (typeof raw.scaleMode === 'string' && VALID_MODES.has(raw.scaleMode)) out.scaleMode = raw.scaleMode;
  if (typeof raw.vocalFx === 'string' && VALID_VOCAL_FX.has(raw.vocalFx)) out.vocalFx = raw.vocalFx;
  if (Number.isFinite(raw.vocalFxIntensity)) out.vocalFxIntensity = Number(clamp(raw.vocalFxIntensity, 0.2, 1.0).toFixed(2));
  if (typeof raw.rhythmPattern === 'string' && VALID_RHYTHMS.has(raw.rhythmPattern)) out.rhythmPattern = raw.rhythmPattern;

  if (context && typeof context === 'object') {
    const keyLocked = Boolean(context.director?.keyLocked);
    const guardrails = context.guardrails ?? {};
    const vState = context.vocalState ?? {};
    const curFx = vState.currentVocalFx ?? context.director?.vocalFx ?? 'intimate';
    const timeInFx = Number(vState.timeInVocalFxSec ?? 10);
    const silenceSec = Number(vState.silenceSec ?? 0);
    const isRest = Boolean(vState.isPostPhraseRest);

    if (out.vocalFx) {
      // Rule 1: Never chop unanchored, silent, or very quiet entrances.
      if (out.vocalFx === 'chop' && (!keyLocked || guardrails.allowChop === false)) {
        out.vocalFx = guardrails.allowCathedral !== false ? 'tunnel' : 'intimate';
      }
      // Rule 2: Never drown rapid-fire dense diction in cathedral wash.
      if (out.vocalFx === 'cathedral' && guardrails.allowCathedral === false) {
        out.vocalFx = (keyLocked && guardrails.allowChop !== false) ? 'chop' : 'tunnel';
      }
      // Rule 3: FX stability — hold active FX >= 2.4 s unless releasing chop after > 1.1 s silence or post-phrase rest.
      const releaseChopOnSilence = curFx === 'chop' && silenceSec > 1.1;
      if (!releaseChopOnSilence && !isRest && timeInFx < 2.4 && out.vocalFx !== curFx) {
        out.vocalFx = curFx;
      }
    }
  }

  if (raw.macros && typeof raw.macros === 'object') {
    const m = {};
    for (const key of ['energy', 'motion', 'space', 'color']) {
      if (!Number.isFinite(raw.macros[key])) continue;
      const target = clamp(raw.macros[key], 0, 1);
      if (prevMacros && Number.isFinite(prevMacros[key])) {
        m[key] = Number((prevMacros[key] + clamp(target - prevMacros[key], -maxStep, maxStep)).toFixed(3));
      } else {
        m[key] = Number(target.toFixed(3));
      }
    }
    if (Object.keys(m).length) out.macros = m;
  }
  if (Number.isFinite(raw.filterCutoffHz)) out.filterCutoffHz = Math.round(clamp(raw.filterCutoffHz, 320, 4800));
  if (Number.isFinite(raw.echoSend)) out.echoSend = Number(clamp(raw.echoSend, 0, 0.78).toFixed(3));
  if (Number.isFinite(raw.hallSend)) out.hallSend = Number(clamp(raw.hallSend, 0, 0.82).toFixed(3));
  if (Number.isFinite(raw.shimmer)) out.shimmer = Number(clamp(raw.shimmer, 0, 0.42).toFixed(3));
  out.holdSeconds = Number.isFinite(raw.holdSeconds) ? clamp(raw.holdSeconds, 1.0, 10) : 1.65;
  out.rationale = typeof raw.rationale === 'string' && raw.rationale.trim()
    ? raw.rationale.trim().slice(0, 180)
    : 'Async arc refinement.';
  return out;
}

/**
 * Compact, fast off-audio-thread Musical Agent (Owner711 + Owner719).
 * Runs every ~2.5 s in O(1) time (< 0.05 ms CPU), reads the expanded situational
 * awareness context (vocalState, rhythmState, mixHealth, guardrails), and posts
 * compact (< 10-field) directives covering world, dynamic vocal FX, rhythm groove,
 * and 4 orthogonal macros back to the AudioWorklet.
 */
export class MusicalAgent {
  constructor(options = {}) {
    this.planner = typeof options.planner === 'function' ? options.planner : null;
    this.intervalMs = Math.max(500, options.intervalMs ?? 2500);
    this.onDecision = typeof options.onDecision === 'function' ? options.onDecision : null;
    this.reset();
  }

  reset() {
    this.arcPhase = 'opening';
    this.highEnergyCycles = 0;
    this.stepCount = 0;
    this.history = [];
    this.usedVocalFx = [];
    this.lastMacros = { energy: 0.35, motion: 0.16, space: 0.78, color: 0.15 };
  }

  getArcState() {
    return {
      arcPhase: this.arcPhase,
      stepCount: this.stepCount,
      highEnergyCycles: this.highEnergyCycles,
      lastMacros: { ...this.lastMacros },
      usedVocalFx: this.usedVocalFx.slice(-6),
      historyCount: this.history.length,
    };
  }

  async evaluate(context) {
    if (!context || typeof context !== 'object' || !context.director) return null;
    this.stepCount++;

    const t = Number(context.time ?? 0);
    const lockRatio = Number(context.tracking?.sessionLockRatio ?? 0);
    const keyLocked = Boolean(context.director.keyLocked);
    const distinctRate = Number(context.phraseStats?.distinctNotesPerSec ?? 0);
    const span = Number(context.phraseStats?.pitchSpanSemitones ?? 0);
    const meanMidi = context.phraseStats?.meanMidi ?? null;
    const dynTrend = context.dynamics?.trend ?? 'steady';
    const curMacros = context.director.macros ?? this.lastMacros;
    const vState = context.vocalState ?? {};
    const guardrails = context.guardrails ?? { allowChop: true, allowCathedral: true, allowSwitchNow: true };
    const phraseHold = Number(vState.phraseHoldSec ?? 0);
    const isSinging = vState.isSinging ?? true;
    const isRest = Boolean(vState.isPostPhraseRest);
    const curFx = vState.currentVocalFx ?? context.director.vocalFx ?? 'intimate';
    const usedSet = new Set(this.usedVocalFx.slice(-4));

    let proposal = null;
    if (this.planner) {
      try {
        proposal = await this.planner(context, this.getArcState());
      } catch {
        proposal = null; // Fail safe to deterministic arc policy
      }
    }

    if (!proposal) {
      let nextPhase = this.arcPhase;
      let world = context.director.world;
      let vocalFx = curFx;
      let vocalFxIntensity = 0.72;
      let rhythmPattern = context.rhythmState?.currentPattern ?? context.director.rhythmPattern ?? 'ambient';
      let macros;
      let rationale;

      if (!keyLocked || t < 3.5) {
        nextPhase = 'opening';
        this.highEnergyCycles = 0;
        if (!keyLocked && t >= 4.0) {
          this.lastMacros = {
            energy: this.lastMacros.energy + 0.5 * (0.35 - this.lastMacros.energy),
            motion: this.lastMacros.motion + 0.5 * (0.16 - this.lastMacros.motion),
            space: this.lastMacros.space + 0.5 * (0.78 - this.lastMacros.space),
            color: this.lastMacros.color + 0.5 * (0.15 - this.lastMacros.color),
          };
        }
        world = 'drift';
        vocalFx = keyLocked && t >= 2.2 ? 'tunnel' : 'intimate';
        vocalFxIntensity = vocalFx === 'tunnel' ? 0.68 : 0.52;
        rhythmPattern = keyLocked ? 'halftime' : 'ambient';
        macros = { energy: 0.32, motion: 0.18, space: 0.78, color: 0.18 };
        rationale = `Arc [opening]: ${vocalFx} voice & ${rhythmPattern} pulse while key settles.`;
      } else if (this.highEnergyCycles >= 2 || (dynTrend === 'softening' && distinctRate < 1.1)) {
        nextPhase = 'breathing';
        this.highEnergyCycles = 0;
        world = 'drift';
        vocalFx = guardrails.allowCathedral ? (usedSet.has('cathedral') && !usedSet.has('shimmer_pulse') ? 'shimmer_pulse' : 'cathedral') : 'tunnel';
        vocalFxIntensity = 0.80;
        rhythmPattern = isRest ? 'ambient' : 'halftime';
        macros = { energy: 0.34, motion: 0.22, space: 0.84, color: 0.56 };
        rationale = `Arc [breathing]: opening ${vocalFx} space with ${rhythmPattern} feel.`;
      } else if ((meanMidi !== null && meanMidi >= 63) || span >= 8 || (curMacros.energy >= 0.72 && this.highEnergyCycles >= 1)) {
        nextPhase = 'climax';
        this.highEnergyCycles++;
        world = span >= 8 && meanMidi !== null && meanMidi >= 61 ? 'prism' : 'current';
        if (world === 'prism') {
          vocalFx = phraseHold >= 0.9 && guardrails.allowCathedral ? 'cathedral' : 'shimmer_pulse';
          vocalFxIntensity = 0.86;
          rhythmPattern = 'heartbeat';
        } else {
          vocalFx = guardrails.allowChop && isSinging ? 'chop' : 'tunnel';
          vocalFxIntensity = 0.82;
          rhythmPattern = distinctRate >= 1.35 ? 'double_time' : 'syncopated';
        }
        macros = {
          energy: clamp(Math.max(curMacros.energy, 0.74), 0, 1),
          motion: world === 'current' ? 0.86 : 0.62,
          space: world === 'prism' ? 0.70 : 0.42,
          color: 0.84,
        };
        rationale = `Arc [climax]: ${vocalFx} + ${rhythmPattern} groove over ${span} st arch.`;
      } else if (lockRatio >= 0.45 && (distinctRate >= 0.9 || dynTrend === 'rising')) {
        nextPhase = 'building';
        this.highEnergyCycles++;
        world = distinctRate >= 1.25 ? 'current' : 'prism';
        if (isSinging && guardrails.allowChop && (distinctRate >= 1.15 || !usedSet.has('chop'))) {
          vocalFx = 'chop';
          vocalFxIntensity = 0.78;
          rhythmPattern = distinctRate >= 1.45 ? 'double_time' : 'syncopated';
        } else if (world === 'prism') {
          vocalFx = usedSet.has('shimmer_pulse') && guardrails.allowCathedral ? 'cathedral' : 'shimmer_pulse';
          vocalFxIntensity = 0.76;
          rhythmPattern = 'heartbeat';
        } else {
          vocalFx = 'tunnel';
          vocalFxIntensity = 0.74;
          rhythmPattern = 'syncopated';
        }
        macros = {
          energy: clamp(Math.max(0.54, curMacros.energy + 0.12), 0, 0.82),
          motion: world === 'current' ? 0.78 : 0.52,
          space: world === 'current' ? 0.44 : 0.66,
          color: clamp(Math.max(0.55, curMacros.color + 0.14), 0, 0.88),
        };
        rationale = `Arc [building]: ${Math.round(lockRatio * 100)}% lock — ${vocalFx} voice & ${rhythmPattern} pulse.`;
      } else {
        // Explore tunnel / cathedral / shimmer_pulse gracefully during calmer locked passages
        nextPhase = 'opening';
        this.highEnergyCycles = 0;
        world = 'drift';
        if (!usedSet.has('tunnel')) {
          vocalFx = 'tunnel';
          vocalFxIntensity = 0.72;
          rhythmPattern = 'halftime';
        } else if (!usedSet.has('cathedral') && guardrails.allowCathedral) {
          vocalFx = 'cathedral';
          vocalFxIntensity = 0.78;
          rhythmPattern = 'ambient';
        } else {
          vocalFx = 'shimmer_pulse';
          vocalFxIntensity = 0.74;
          rhythmPattern = 'heartbeat';
        }
        macros = { energy: 0.38, motion: 0.24, space: 0.74, color: 0.45 };
        rationale = `Arc [opening]: coloring calm phrase with ${vocalFx} & ${rhythmPattern}.`;
      }
      this.arcPhase = nextPhase;
      const holdSeconds = Math.min(2.4, Math.max(1.2, (this.intervalMs / 1000) * 0.66));
      proposal = { world, vocalFx, vocalFxIntensity, rhythmPattern, macros, holdSeconds, rationale };
    }

    const sanitized = sanitizeAgentDecision(proposal, this.lastMacros, 0.38, context);
    if (!sanitized) return null;
    if (sanitized.macros) this.lastMacros = { ...this.lastMacros, ...sanitized.macros };
    if (sanitized.vocalFx) {
      this.usedVocalFx.push(sanitized.vocalFx);
      if (this.usedVocalFx.length > 12) this.usedVocalFx.shift();
    }
    const record = {
      time: t,
      arcPhase: this.arcPhase,
      decision: sanitized,
    };
    this.history.push(record);
    if (this.history.length > 24) this.history.shift();
    if (this.onDecision) this.onDecision(record);
    return record;
  }

  connectWorkletPort(port, options = {}) {
    if (!port || typeof port.postMessage !== 'function') {
      return { handleContext() {}, dispose() {} };
    }
    let active = true;
    let inFlight = false;
    const interval = Math.max(500, options.intervalMs ?? this.intervalMs);
    const timer = setInterval(() => {
      if (!active || inFlight) return;
      port.postMessage({ type: 'director-context' });
    }, interval);
    if (typeof timer.unref === 'function') timer.unref();

    const handleContext = async context => {
      if (!active || inFlight || !context) return;
      inFlight = true;
      try {
        const res = await this.evaluate(context);
        if (active && res) port.postMessage({ type: 'director-decision', decision: res.decision });
      } finally {
        inFlight = false;
      }
    };

    const dispose = () => {
      active = false;
      clearInterval(timer);
    };
    return { handleContext, dispose };
  }
}
