// Portable score interpreter. No imports, timer, model, audio or transport dependency.
// Model-authored phrase intentions. Each field is an enum, never executable text.
const plans = {
  lantern: ['spark','climb','answer','clear'],
  tide: ['breathe','suspend','bloom','answer']
};
const scenes = {
  spark:   [1,0b101101,  60, .28, .65],
  climb:   [1,0b111011,  64, .36, .73],
  answer:  [1,0b001001,  62, .42, .82],
  clear:   [0,0,         55, .08, .82],
  breathe: [0,0b000001,  49, .33, .62],
  suspend: [0,0b001001,  55, .46, .53],
  bloom:   [0,0b010101,  57, .54, .47]
};
const pc=n=>(n%12+12)%12;
export function requestPlan(epoch,phrase,sample,rate) {
  return Object.freeze({epoch,phrase,sample,expires:sample+Math.floor(2*rate),
    prompt:'Return JSON only: {"scenes":[four scene names]}. Choose spark, climb, answer, clear, breathe, suspend or bloom. Write a four-phrase arc with space for the singer.'});
}
export function rhythm(scene,step,rest,held,dense) {
  if(scene==='clear')return false;
  if(rest)return step<3;
  if(scene==='answer'&&!held)return false;
  if(dense && step%3!==0)return false;
  return Boolean(scenes[scene][1] & (1<<(step%6)));
}
export function harmony(chord,singer,previous,target,direction,rest) {
  if(!chord || !Array.isArray(chord.notes) || !chord.notes.length ||
    !chord.notes.every(p=>Number.isInteger(p)&&p>=0&&p<12))return null;
  if(!rest&&(!Number.isInteger(singer)||singer<0||singer>127||!chord.notes.includes(pc(singer))))return null;
  let win=Infinity, choice=null;
  for(let m=41;m<=74;m++){
    if(!chord.notes.includes(pc(m)))continue;
    const gap=pc(m-singer);
    if(!rest && (Math.abs(m-singer)<=3||gap===1||gap===11))continue;
    const leap=previous===null?0:m-previous;
    if(Math.abs(leap)>7)continue;
    const cost=Math.abs(m-target)+.42*Math.abs(leap)+(previous===m?5:0)+
      (leap*direction<0?4:0)+(rest&&pc(m)===chord.root?-2:0);
    if(cost<win){choice=m;win=cost;}
  }
  return choice;
}
export class Score {
  constructor(style,rate,epoch) {
    if(!Object.hasOwn(plans,style)||!Number.isSafeInteger(epoch)||epoch<0||!Number.isFinite(rate)||rate<=0)throw Error('invalid take');
    this.baseStyle=style;this.rate=rate;this.epoch=epoch;this.base=plans[style];
    this.at=-1;this.phrase=-1;this.pending=null;this.active=null;
    this.previous=null;this.lastSinger=null;this.direction=0;this.scene='clear';
    this.restSteps=0;this.count=0;this.started=-1;
  }
  // One outstanding capability per local session. The host retains the ticket.
  request(){
    if(this.at<0)return null;
    this.ticket=requestPlan(this.epoch,this.phrase+1,this.at,this.rate);
    return this.ticket;
  }
  accept(ticket,json,now){
    if(!ticket||ticket!==this.ticket||!Number.isSafeInteger(now)||now<this.at||now>=ticket.expires||
       this.phrase+1!==ticket.phrase||typeof json!=='string'||json.length>256)return false;
    let p;
    try{p=JSON.parse(json);}catch{return false;}
    if(!p||Object.keys(p).length!==1||!Array.isArray(p.scenes)||p.scenes.length!==4||
       !p.scenes.every(s=>typeof s==='string'&&Object.hasOwn(scenes,s)))return false;
    this.pending={plan:p.scenes,now,ticket};this.ticket=null;
    return true;
  }
  decide(t,phrase,chord,singer,rest,held,dense){
    if(!Number.isSafeInteger(t)||t<=this.at||!Number.isSafeInteger(phrase)||phrase<1)return null;
    if(phrase<this.phrase)return null;
    this.at=t;
    if(phrase!==this.phrase){
      const p=this.pending;
      if(p&&phrase===p.ticket.phrase&&p.now<=t&&t<p.ticket.expires){
        this.active=p.plan;this.startPhrase=phrase;
      }
      if(this.active&&(phrase<this.startPhrase||phrase>=this.startPhrase+4))this.active=null;
      this.ticket=this.pending=null;this.phrase=phrase;
      this.count=0;this.lastSinger=this.previous=null;
      this.direction=0;this.started=t;
    }
    const plan=this.active||this.base;
    const origin=this.active?this.startPhrase:1;
    const chapter=Math.floor((t-this.started)/(this.rate*3.6));
    this.scene=plan[(phrase-origin+chapter)%4];
    const [bright,,center,level,bed]=scenes[this.scene];
    if(!rest&&Number.isInteger(singer)&&singer!==this.lastSinger){
      if(this.lastSinger!==null)this.direction=Math.sign(singer-this.lastSinger);
      this.lastSinger=singer;
    }
    if(!rest)this.restSteps=0;
    const k=rest?this.restSteps++:this.count++;
    const contour=rest?this.direction:-this.direction;
    const shape=[0,4,7,2,5,0][k%6];
    const target=center+(contour||1)*shape+(rest?4:0);
    const midi=rhythm(this.scene,k,rest,held,dense)?
      harmony(chord,singer,this.previous,target,contour,rest):null;
    if(midi!==null)this.previous=midi;
    return {t,phrase,scene:this.scene,midi,bright,level,bed,rest,step:k};
  }
}

// Host side only. A late planner never holds up decide() or gets access to audio.
export async function suggest(score,planner,clock){
  const ticket=score.request();
  if(!ticket)return false;
  try{
    const text=await planner(ticket.prompt,{phrase:ticket.phrase,scene:score.scene,direction:score.direction});
    return score.accept(ticket,text,clock());
  }catch{return false;}
}
