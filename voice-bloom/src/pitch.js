// Polish the existing valley on the most recent waveform. This observation
// does not choose a period, update confidence or change the admitted pitch.
function refinePeriod(window, initialPeriod) {
  let period = initialPeriod;
  for (let pass = 0; pass < 2; pass++) {
    const lag = Math.floor(period), fraction = period - lag;
    let dot = 0, power = 0;
    for (let i = window.length - 1; i >= window.length - 224; i--) {
      const j = i - lag;
      const a = window[j + 1], b = window[j], c = window[j - 1], d = window[j - 2];
      const linear = (c - a) * .5, quadratic = a - 2.5 * b + 2 * c - .5 * d;
      const cubic = 1.5 * (b - c) + .5 * (d - a);
      const error = window[i] - (b + fraction * (linear + fraction * (quadratic + fraction * cubic)));
      const slope = linear + fraction * (2 * quadratic + 3 * fraction * cubic);
      dot += error * slope;
      power += slope * slope;
    }
    period += Math.max(-.32, Math.min(.32, dot / (power + 1e-15)));
  }
  return period;
}

/** Causal monophonic YIN-style tracker. Only push() can supply audio.
 * Legacy trailing768 / opt-in continuous512 decimated samples;20ms updates. No file, future frame or key hint. */
export class PitchTracker {
  constructor(sampleRate, {profile='legacy', refineObservation=false}={}) {
    if(!['legacy','continuous'].includes(profile))throw new RangeError('Unknown pitch profile');
    this.continuous=profile==='continuous';
    this.refineObservation=this.continuous&&refineObservation;
    this.sampleRate = sampleRate;
    this.divisor = Math.max(1, Math.floor(sampleRate / 8000));
    this.rate = sampleRate / this.divisor;
    this.size = this.continuous ? 512 : 768;
    this.hop = Math.round(this.rate * .02);
    this.ring = new Float64Array(this.size);
    this.window = new Float64Array(this.size);
    this.maxLag = this.continuous ? Math.ceil(this.rate / 65)+1 : Math.floor(this.rate / 65);
    this.cmnd = new Float64Array(this.maxLag + 1);
    this.index = this.count = this.phase = this.until = 0;
    this.filter1 = this.filter2 = 0;
    this.pole = 1 - Math.exp(-2 * Math.PI * 1800 / sampleRate);
  }
  push(value) {
    this.filter1 += this.pole * (value - this.filter1);
    this.filter2 += this.pole * (this.filter1 - this.filter2);
    if (++this.phase < this.divisor) return null;
    this.phase = 0;
    this.ring[this.index] = this.filter2;
    this.index = (this.index + 1) % this.size;
    this.count++;
    if (this.count < this.size || --this.until > 0) return null;
    this.until = this.hop;
    return this.analyze();
  }
  analyze() {
    let energy = 0, mean = 0;
    for (let i = 0; i < this.size; i++) {const x = this.ring[(this.index + i) % this.size]; this.window[i] = x; mean += x;}
    mean /= this.size;
    for (let i = 0; i < this.size; i++) {this.window[i] -= mean; energy += this.window[i] ** 2;}
    const rms = Math.sqrt(energy / this.size);
    if (rms < .006) return {hz: null, midi: null, confidence: 0, rms};
    const length = this.size - this.maxLag;
    let sum = 0;
    this.cmnd[0] = 1;
    for (let lag = 1; lag <= this.maxLag; lag++) {
      let difference = 0;
      for (let i = 0; i < length; i++) difference += (this.window[i] - this.window[i + lag]) ** 2;
      sum += difference;
      this.cmnd[lag] = sum > 0 ? difference * lag / sum : 1;
    }
    let best = -1;
    for (let lag = Math.ceil(this.rate / 1000); lag < this.maxLag - (this.continuous ? 0 : 1); lag++) {
      if (this.cmnd[lag] < .16 && this.cmnd[lag] <= this.cmnd[lag - 1] && this.cmnd[lag] < this.cmnd[lag + 1]) {best = lag; break;}
    }
    if (best < 0) return {hz: null, midi: null, confidence: 0, rms};
    const a = this.cmnd[best - 1], b = this.cmnd[best], c = this.cmnd[best + 1];
    const delta = .5 * (a - c) / (a - 2 * b + c || 1);
    const period = best + Math.max(-.5, Math.min(.5, delta));
    const hz = this.rate / period;
    if(this.continuous&&(!Number.isFinite(hz)||hz<65||hz>1000))return {hz:null,midi:null,confidence:0,rms};
    const frame = {hz, midi: 69 + 12 * Math.log2(hz / 440), confidence: 1 - b, rms};
    if (this.refineObservation) {
      const refinedHz = this.rate / refinePeriod(this.window, period);
      if (Number.isFinite(refinedHz) && refinedHz >= 65 && refinedHz <= 1000) {
        frame.refinedHz = refinedHz;
        frame.refinedMidi = 69 + 12 * Math.log2(refinedHz / 440);
      }
    }
    return frame;
  }
}
