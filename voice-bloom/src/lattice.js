export const pc=n=>(n%12+12)%12;
export const clashes=(a,b)=>[1,6].includes(Math.abs(pc(a-b+6)-6));
/** Conservative A/B/C material; no inferred scale or unearned passing tones. */
export function admissibleLattice({singerMidi,chord,heard,lastSung,time=0,padPitches=[]}){
  const found=new Map(),add=(n,tier)=>{const p=pc(n);if(!found.has(p)||tier>found.get(p))found.set(p,tier);};
  add(singerMidi,'A');add(singerMidi+7,'A');
  if(heard)for(let p=0;p<12;p++){const age=lastSung?time-lastSung[p]:0;if(heard[p]>=.12&&age<=4)add(p,'B');}
  if(chord?.nodeId!==undefined)for(const p of chord.pcs)add(p,'C');
  const eligible=[...found].filter(([p])=>!clashes(p,singerMidi)&&padPitches.every(n=>!clashes(p,n))).sort((a,b)=>b[1].localeCompare(a[1])||((lastSung?.[b[0]]??0)-(lastSung?.[a[0]]??0))||a[0]-b[0]),chosen=[];
  for(const [p,tier]of eligible)if(chosen.every(n=>!clashes(p,n.pc)))chosen.push({pc:p,tier});return chosen;
}
export function resolveStep(step,lattice,{singerMidi,lastMidi=null,band=[-5,14],maxLeap=9,relative=false,floorMidi=43,anchorMidi=singerMidi+7}){
  const candidates=[];for(let n=Math.max(floorMidi,singerMidi+band[0]);n<=Math.min(88,singerMidi+band[1]);n++)if(n!==singerMidi&&lattice.some(p=>p.pc===pc(n)))candidates.push(n);
  if(!candidates.length)return null;
  const nearby=lastMidi===null?candidates:candidates.filter(n=>Math.abs(n-lastMidi)<=maxLeap),pool=nearby.length?nearby:candidates;
  if(relative&&lastMidi!==null){const direction=Math.sign(step),directed=pool.filter(n=>direction>0?n>lastMidi:n<lastMidi);if(directed.length){directed.sort((a,b)=>Math.abs(a-lastMidi)-Math.abs(b-lastMidi));return directed[Math.min(directed.length-1,Math.max(0,Math.abs(step)-1))];}}
  if(lastMidi===null){let start=0;for(let i=1;i<pool.length;i++)if(Math.abs(pool[i]-anchorMidi)<Math.abs(pool[start]-anchorMidi))start=i;return pool[((start+Math.trunc(step))%pool.length+pool.length)%pool.length];}
  const other=pool.filter(n=>n!==lastMidi),notes=other.length?other:pool;
  return notes[((Math.trunc(step)%notes.length)+notes.length)%notes.length];
}
