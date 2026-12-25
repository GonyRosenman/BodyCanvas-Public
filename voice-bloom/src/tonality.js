// Krumhansl–Kessler probe-tone weights, documented by the primary Humdrum tool:
// https://extras.humdrum.org/man/keycor/ . Correlation is evidence, not a key oracle.
const PROFILES = {major: [6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88], minor: [6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17]};
const mod = n => (n % 12 + 12) % 12;
export class TonalMemory {
  constructor() {this.hist = new Float64Array(12); this.total = 0; this.world = null; this.pending = null;}
  observe(pc, dt) {
    if (dt <= 0) return;
    for (let i = 0; i < 12; i++) this.hist[i] *= Math.exp(-dt / 24);
    this.hist[pc] += dt; this.total += dt;
    const ranked = this.rank(), best = ranked[0];
    const distinct = [...this.hist].filter(x => x > .18).length;
    const incumbent = this.world ? ranked.find(k => k.root === this.world.root && k.name === this.world.name) : null;
    const margin = best.score - ranked[1].score;
    // Uncertain evidence stays uncertain. Changing an established world needs
    // stronger, longer evidence than selecting the initial one.
    const eligible = this.total >= 2.5 && distinct >= 3 && best.score > .55 && margin > .055 && (!incumbent || best.score - incumbent.score > .16);
    if (!eligible) {this.pending = null; return;}
    if (!this.pending || this.pending.root !== best.root || this.pending.name !== best.name) this.pending = {...best, voiced: 0};
    this.pending.voiced += dt;
    if (this.pending.voiced >= (this.world ? 3 : .8)) {this.world = {...best, margin}; this.pending = null;}
  }
  rank() {
    const mean = this.hist.reduce((a,b) => a+b,0)/12, centered = [...this.hist].map(x=>x-mean), norm = Math.sqrt(centered.reduce((s,x)=>s+x*x,0));
    const result = [];
    for (let root=0;root<12;root++) for (const [name,profile] of Object.entries(PROFILES)) {
      const average=profile.reduce((a,b)=>a+b,0)/12;
      let product=0, square=0;
      for (let pc=0;pc<12;pc++) {const x=profile[mod(pc-root)]-average; product+=centered[pc]*x; square+=x*x;}
      result.push({root,name,score:norm>0?product/(norm*Math.sqrt(square)):0});
    }
    return result.sort((a,b)=>b.score-a.score);
  }
}
