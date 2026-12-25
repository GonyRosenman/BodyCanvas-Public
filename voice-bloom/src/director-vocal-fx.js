import { Biquad, Delay, clamp, TAU } from '../vendor/chamber/dsp.js';
import { VocalHall } from './chamber-vocal-fx.js';
import { vocalCeiling } from './vocal.js';

export const VOCAL_FX_MODES = Object.freeze(['intimate', 'tunnel', 'cathedral', 'chop', 'shimmer_pulse']);
const VALID_MODES = new Set(VOCAL_FX_MODES);

// 16-step musical chop envelope (clock-locked to SpontaneousCompanion.clock).
const CHOP_STEPS = [
  1.00, 0.10, 0.92, 0.12,
  0.98, 0.10, 0.86, 0.38,
  1.00, 0.10, 0.90, 0.12,
  0.96, 0.15, 0.88, 0.10,
];

// Gentle stereo offset (35 deg) keeps mono fold safe (< 0.6 dB loss).
const SHIMMER_PHASE_OFFSET = 35 / 360;

/**
 * Dynamic vocal filter & spatial FX engine (Owner719) for Spontaneous director.
 * Inserts click-free morphable treatments directly on the processed voice:
 *   - intimate:      clean studio anchor
 *   - tunnel:        swept resonant bandpass + axial cylindrical reflections
 *   - cathedral:     vast high-passed VocalHall with shimmer & breath-bloom
 *   - chop:          tempo-locked raised-cosine rhythmic slice + consonant guard
 *                    + micro-stutter + continuous warm hall cushion underneath
 *   - shimmer_pulse: 9.5 Hz raised-cosine halo flutter + shimmering vault tail
 *
 * Strictly bit-exact bypass when activeAmount <= 1e-6 (e.g. music === 0 or solo).
 */
export class DirectorVocalFx {
  constructor(rate) {
    this.rate = rate;
    this.mode = 'intimate';
    this.intensity = 0.65;
    this.targetIntensity = 0.65;
    this.weights = { intimate: 1, tunnel: 0, cathedral: 0, chop: 0, shimmer_pulse: 0 };
    this.targets = { intimate: 1, tunnel: 0, cathedral: 0, chop: 0, shimmer_pulse: 0 };
    this.outL = 0;
    this.outR = 0;

    // Precomputed causal slew constants
    this.morphSlew = 1 - Math.exp(-1 / (rate * 0.18));
    this.fxSlew = 1 - Math.exp(-1 / (rate * 0.12));
    this.chopPole = 1 - Math.exp(-1 / (rate * 0.0055));
    this.consPole = 1 - Math.exp(-TAU * 4100 / rate);
    this.fbLpPole = 1 - Math.exp(-TAU * 2800 / rate);
    this.widthEnvSlew = 1 - Math.exp(-1 / (rate * 0.030));
    this.widthGainSlew = 1 - Math.exp(-1 / (rate * 0.015));

    // Tunnel filter bank & axial reflection delays
    this.tunHp = new Biquad();
    this.tunHp.set('highpass', 330, 0.82, 0, rate);
    this.tunPeak = new Biquad();
    this.tunPeak.set('peaking', 980, 1.55, 4.5, rate);
    this.tunLp = new Biquad();
    this.tunLp.set('lowpass', 2200, 0.88, 0, rate);
    this.tunPhase = 0;
    this.tunCountdown = 0;
    this.tunnelL = new Delay(Math.ceil(rate * 0.06) + 8);
    this.tunnelR = new Delay(Math.ceil(rate * 0.06) + 8);
    this.tunFbLpL = 0;
    this.tunFbLpR = 0;

    // Shared vault hall (cathedral, chop cushion, shimmer_pulse)
    this.catHp = new Biquad();
    this.catHp.set('highpass', 220, 0.707, 0, rate);
    this.hall = new VocalHall(rate);
    this.hallProfile = { size: 1.50, predelay: 0.048, damping: 4600, shimmer: 0.24 };
    this.hallTailKeep = 0;

    // Chop & micro-stutter state
    this.chopEnv = 1;
    this.lowCons = 0;
    this.stutterDelay = new Delay(Math.ceil(rate * 0.35) + 8);
    this.stutterPan = 0.18;
    this.lastChopStep = -1;

    // Shimmer pulse LFO (9.5 Hz halo flutter)
    this.shimPhase = 0;
    this.shimStep = 9.5 / rate;

    // Smooth causal stereo mono-fold guard
    this.midPow = 0;
    this.sidePow = 0;
    this.sideSafeGain = 1;
  }

  setEffect(mode, intensity = 0.65) {
    if (typeof mode === 'string' && VALID_MODES.has(mode)) {
      this.mode = mode;
      for (const key of VOCAL_FX_MODES) this.targets[key] = key === mode ? 1 : 0;
    }
    if (Number.isFinite(intensity)) {
      this.targetIntensity = clamp(intensity, 0, 1);
    }
  }

  tick(voiceL, voiceR, directVoice, sample, clock16, pulseSec, vocalPresence, activeAmount) {
    const active = Number.isFinite(activeAmount) ? clamp(activeAmount, 0, 1) : 0;
    if (active <= 1e-6) {
      this.outL = voiceL;
      this.outR = voiceR;
      return;
    }

    const r = this.rate;
    const vL = Number.isFinite(voiceL) ? voiceL : 0;
    const vR = Number.isFinite(voiceR) ? voiceR : 0;
    const dry = Number.isFinite(directVoice) ? directVoice : 0.5 * (vL + vR);
    const vp = Number.isFinite(vocalPresence) ? clamp(vocalPresence, 0, 1) : 0;
    const monoIn = 0.5 * (vL + vR);

    // Slew 5-way morph weights & intensity without clicks
    const w = this.weights;
    const tg = this.targets;
    w.intimate += (tg.intimate - w.intimate) * this.morphSlew;
    w.tunnel += (tg.tunnel - w.tunnel) * this.morphSlew;
    w.cathedral += (tg.cathedral - w.cathedral) * this.morphSlew;
    w.chop += (tg.chop - w.chop) * this.morphSlew;
    w.shimmer_pulse += (tg.shimmer_pulse - w.shimmer_pulse) * this.morphSlew;
    this.intensity += (this.targetIntensity - this.intensity) * this.fxSlew;
    const wSum = w.intimate + w.tunnel + w.cathedral + w.chop + w.shimmer_pulse || 1;

    // 1. Intimate anchor
    let accL = vL * w.intimate;
    let accR = vR * w.intimate;

    // 2. Tunnel: swept resonant bandpass + axial cylindrical reflections
    if (w.tunnel > 0.001) {
      this.tunPhase = (this.tunPhase + 0.26 / r) % 1;
      if (this.tunCountdown-- <= 0) {
        this.tunCountdown = 31;
        const centerHz = 980 + 240 * Math.sin(TAU * this.tunPhase);
        this.tunPeak.set('peaking', centerHz, 1.55, 4.5, r);
      }
      const filtered = this.tunLp.tick(this.tunPeak.tick(this.tunHp.tick(monoIn)));
      const core = Math.tanh(filtered * 1.45) * 0.90 + 0.24 * dry;
      const tapL = this.tunnelL.read(r * 0.0185);
      const tapR = this.tunnelR.read(r * 0.0285);
      this.tunFbLpL += (tapL - this.tunFbLpL) * this.fbLpPole;
      this.tunFbLpR += (tapR - this.tunFbLpR) * this.fbLpPole;
      this.tunnelL.write(core + 0.28 * this.tunFbLpR);
      this.tunnelR.write(core + 0.28 * this.tunFbLpL);
      const mixAmt = 0.45 + 0.55 * this.intensity;
      const tL = vL + mixAmt * (core + 0.34 * tapL - vL);
      const tR = vR + mixAmt * (core + 0.34 * tapR - vR);
      accL += tL * w.tunnel;
      accR += tR * w.tunnel;
    }

    // Shared VocalHall feed (un-chopped high-passed vocal keeps chop gaps glowing)
    const needHall = w.cathedral > 0.001 || w.chop > 0.001 || w.shimmer_pulse > 0.001;
    if (needHall) this.hallTailKeep = 1;
    else if (this.hallTailKeep > 0.0005) this.hallTailKeep *= 0.9999;

    let hL = 0;
    let hR = 0;
    if (needHall || this.hallTailKeep > 0.001) {
      const catSend = needHall ? this.catHp.tick(monoIn) : 0;
      const hallW = (w.cathedral + w.chop + w.shimmer_pulse) || 1;
      const decay = (w.cathedral * 4.9 + w.chop * 3.2 + w.shimmer_pulse * 4.2) / hallW;
      this.hallProfile.size = (w.cathedral * 1.50 + w.chop * 1.24 + w.shimmer_pulse * 1.42) / hallW;
      this.hallProfile.shimmer = (w.cathedral * 0.24 + w.chop * 0.14 + w.shimmer_pulse * 0.22) / hallW;
      this.hallProfile.damping = (w.cathedral * 4600 + w.chop * 3800 + w.shimmer_pulse * 4400) / hallW;
      this.hall.tick(catSend, catSend, this.hallProfile, Math.max(1.5, decay), false);
      hL = this.hall.outL;
      hR = this.hall.outR;
    }

    // 3. Cathedral: lush high-passed shimmer vault with breath-bloom
    if (w.cathedral > 0.001) {
      const bloom = (0.44 + 0.38 * (1 - vp)) * (0.45 + 0.55 * this.intensity);
      accL += (vL * 0.94 + hL * bloom) * w.cathedral;
      accR += (vR * 0.94 + hR * bloom) * w.cathedral;
    }

    // 4. Chop: clock-locked raised-cosine slice + consonant protection + micro-stutter + hall cushion
    if (w.chop > 0.001) {
      const clk = Number.isFinite(clock16) ? ((clock16 % 16) + 16) % 16 : 0;
      const stepIdx = clk | 0;
      const u = clk - stepIdx;
      const stepVal = CHOP_STEPS[stepIdx];
      let targetGate;
      if (stepVal > 0.5) {
        if (u < 0.08) targetGate = 0.11 + (stepVal - 0.11) * (0.5 - 0.5 * Math.cos(Math.PI * (u / 0.08)));
        else if (u < 0.54) targetGate = stepVal;
        else if (u < 0.84) targetGate = 0.11 + (stepVal - 0.11) * (0.5 + 0.5 * Math.cos(Math.PI * ((u - 0.54) / 0.30)));
        else targetGate = 0.11;
      } else {
        targetGate = 0.11 + 0.22 * stepVal;
      }
      this.chopEnv += (targetGate - this.chopEnv) * this.chopPole;
      const effDepth = clamp(this.intensity * clamp(vp * 1.6, 0.15, 1), 0, 1);
      const gate = (1 - effDepth) + effDepth * this.chopEnv;

      // Protect high-frequency consonants from harsh chopping
      this.lowCons += (dry - this.lowCons) * this.consPole;
      const highCons = dry - this.lowCons;
      const choppedDry = this.lowCons * gate + highCons * (0.34 + 0.66 * gate);

      // Causal micro-stutter echo on accent steps
      if (stepIdx !== this.lastChopStep) {
        this.lastChopStep = stepIdx;
        if (stepIdx === 6 || stepIdx === 14) this.stutterPan = -this.stutterPan;
      }
      const pSec = Number.isFinite(pulseSec) ? pulseSec : 0.255;
      const stutterSamples = clamp(pSec * 0.5 * r, 128, r * 0.32);
      const stutterTap = this.stutterDelay.read(stutterSamples);
      this.stutterDelay.write(choppedDry);
      const stutterAmt = (stepIdx === 6 || stepIdx === 14) ? 0.36 * effDepth : 0.08 * effDepth;
      const stL = stutterTap * stutterAmt * (1 - this.stutterPan);
      const stR = stutterTap * stutterAmt * (1 + this.stutterPan);

      const cushion = 0.30 * (0.5 + 0.5 * this.intensity);
      accL += (choppedDry + stL + hL * cushion) * w.chop;
      accR += (choppedDry + stR + hR * cushion) * w.chop;
    }

    // 5. Shimmer pulse: 9.5 Hz Sonarise-inspired halo flutter + vault shimmer
    if (w.shimmer_pulse > 0.001) {
      this.shimPhase = (this.shimPhase + this.shimStep) % 1;
      const pL = this.shimPhase;
      const pR = (this.shimPhase + SHIMMER_PHASE_OFFSET) % 1;
      const modL = 0.34 + 0.66 * (0.5 - 0.5 * Math.cos(TAU * pL));
      const modR = 0.34 + 0.66 * (0.5 - 0.5 * Math.cos(TAU * pR));
      const depth = 0.45 + 0.55 * this.intensity;
      const gL = (1 - depth) + depth * modL;
      const gR = (1 - depth) + depth * modR;
      const sTail = 0.48 * (0.45 + 0.55 * this.intensity);
      accL += (vL * gL + hL * sTail) * w.shimmer_pulse;
      accR += (vR * gR + hR * sTail) * w.shimmer_pulse;
    }

    // Normalize morph blend & mix with dry vocal by activeAmount
    const blendL = accL / wSum;
    const blendR = accR / wSum;
    const rawL = vL + active * (blendL - vL);
    const rawR = vR + active * (blendR - vR);

    // Smooth causal mono-fold safety guard (keeps sidePow <= 0.30 * midPow)
    const mid = 0.5 * (rawL + rawR);
    const rawSide = 0.5 * (rawL - rawR);
    this.midPow += (mid * mid - this.midPow) * this.widthEnvSlew;
    this.sidePow += (rawSide * rawSide - this.sidePow) * this.widthEnvSlew;
    const targetSideGain = (this.sidePow > 1e-10 && this.sidePow > 0.30 * this.midPow)
      ? Math.sqrt((0.30 * Math.max(this.midPow, 1e-12)) / this.sidePow)
      : 1.0;
    this.sideSafeGain += (targetSideGain - this.sideSafeGain) * this.widthGainSlew;
    const safeSide = rawSide * this.sideSafeGain;

    this.outL = vocalCeiling(mid + safeSide);
    this.outR = vocalCeiling(mid - safeSide);
  }
}
