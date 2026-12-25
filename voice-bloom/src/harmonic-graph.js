const mod=n=>(n%12+12)%12;
const NAMES=['C','C♯','D','E♭','E','F','F♯','G','A♭','A','B♭','B'];
export const CHORDS=Array.from({length:24},(_,id)=>{
  const root=Math.floor(id/2),minor=id%2===1;
  return {id,root,quality:minor?'m':'',label:NAMES[root]+(minor?'m':''),pcs:[root,mod(root+(minor?3:4)),mod(root+7)]};
});
export function relationship(a,b){
  if(a.id===b.id)return {kind:'same chord',commonPcs:[...a.pcs]};
  const commonPcs=a.pcs.filter(pc=>b.pcs.includes(pc));
  if(commonPcs.length!==2)return null;
  const kind=a.root===b.root?'parallel':a.quality!==b.quality&&mod((a.quality==='m'?a.root:b.root)-(a.quality==='m'?b.root:a.root))===9?'relative':'leading-tone exchange';
  return {kind,commonPcs,removedPc:a.pcs.find(pc=>!b.pcs.includes(pc)),addedPc:b.pcs.find(pc=>!a.pcs.includes(pc))};
}
export const EDGES=CHORDS.flatMap(a=>CHORDS.filter(b=>b.id>a.id).flatMap(b=>{const edge=relationship(a,b);return edge?[{from:a.id,to:b.id,...edge}]:[];}));
/** Two generated voices have identities through time; PC equality alone is not retention. */
export function voiceMotion(previous,notes){
  if(!previous.length)return {retained:[],moves:[],entered:[...notes],retired:[],cost:0};
  // The engine reuses exact nominal MIDI voices; match those first, even
  // when a positional assignment has the same summed distance.
  const retained=previous.filter(n=>notes.includes(n)),removed=previous.filter(n=>!retained.includes(n)),added=notes.filter(n=>!retained.includes(n));
  const count=Math.min(removed.length,added.length),moves=removed.slice(0,count).map((from,i)=>({from,to:added[i]}));
  return {retained,moves,entered:added.slice(count),retired:removed.slice(count),cost:moves.reduce((s,m)=>s+Math.abs(m.to-m.from),0)};
}
export function registeredVoicing(chord,singer,previous=[]){
  const pcs=chord.pcs.filter(pc=>pc!==mod(singer)),options=[];
  for(let a=Math.max(33,singer-24);a<=singer-3;a++)for(let b=a+3;b<=Math.min(76,singer-3);b++){
    if(b-a>16||a<48&&b-a<5||!pcs.includes(mod(a))||!pcs.includes(mod(b))||mod(a)===mod(b))continue;
    const notes=[a,b],motion=voiceMotion(previous,notes);
    const registerCost=previous.length?0:notes.reduce((s,n)=>s+Math.abs(n-(singer-10))*.2,0);
    options.push({notes,motion,cost:motion.cost+registerCost});
  }
  return options.sort((a,b)=>a.cost-b.cost||b.motion.retained.length-a.motion.retained.length||a.notes[0]-b.notes[0])[0]??null;
}
