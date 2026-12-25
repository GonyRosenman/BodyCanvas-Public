/* Faithful scalar/gate counterpart of instrument190/features.py + motion.py.
 * Default mode retains recorded visibility/quality semantics. The regional live
 * adapter explicitly selects unreported hand/face confidence support; raw rows
 * are never rewritten and no confidence, intent or emotion is manufactured.
 */
globalThis.BodyCanvasFeatures=(()=>{
 const finite=x=>typeof x==='number'&&Number.isFinite(x),clip=(x,a=0,b=1)=>Math.max(a,Math.min(b,x)),clone=x=>JSON.parse(JSON.stringify(x));
 const sub=(a,b)=>a.map((x,i)=>x-b[i]),norm=a=>Math.hypot(...a),distance=(a,b)=>norm(sub(a,b)),midpoint=(a,b)=>a.map((x,i)=>(x+b[i])/2);
 const group=(row,name)=>{const v=row[name]||[];return Array.isArray(v)&&v.length&&Array.isArray(v[0])?v[0]:v;};
 function point(points,i,aspect=1,world=false,allowUnreported=false){
  if(!Array.isArray(points)||i>=points.length||!points[i]||typeof points[i]!=='object')return null;
  const p=points[i],{x,y,z}=p,v=p.visibility;
  if(![x,y,z].every(finite))return null;
  if(v===undefined||v===null){if(!allowUnreported)return null;}
  else if(!finite(v)||v<.5||v>1)return null;
  if(allowUnreported&&p.presence!==undefined&&p.presence!==null&&(!finite(p.presence)||p.presence<.5||p.presence>1))return null;
  if(world)return [x,y,z];if(!(0<=x&&x<=1&&0<=y&&y<=1))return null;return [x*aspect,y,z*aspect];
 }
 function sha256(bytes){
  const k=[0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2];
  const h=[0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19],n=Math.ceil((bytes.length+9)/64)*64,b=new Uint8Array(n);b.set(bytes);b[bytes.length]=128;new DataView(b.buffer).setUint32(n-4,bytes.length*8);const r=(x,n)=>(x>>>n)|(x<<(32-n));
  for(let offset=0;offset<n;offset+=64){const w=new Int32Array(64),v=new DataView(b.buffer,offset,64);for(let i=0;i<16;i++)w[i]=v.getInt32(i*4);for(let i=16;i<64;i++){const a=w[i-15],c=w[i-2];w[i]=(w[i-16]+(r(a,7)^r(a,18)^(a>>>3))+w[i-7]+(r(c,17)^r(c,19)^(c>>>10)))|0;}
   let [a,c,d,e,f,g,j,l]=h;for(let i=0;i<64;i++){const t=(l+(r(f,6)^r(f,11)^r(f,25))+((f&g)^(~f&j))+k[i]+w[i])|0,u=((r(a,2)^r(a,13)^r(a,22))+((a&c)^(a&d)^(c&d)))|0;l=j;j=g;g=f;f=(e+t)|0;e=d;d=c;c=a;a=(t+u)|0;}
   [a,c,d,e,f,g,j,l].forEach((v,i)=>h[i]=(h[i]+v)|0);
  }return h.map(v=>(v>>>0).toString(16).padStart(8,'0')).join('');
 }
 function principalAxes(z){
  const n=6,a=Array.from({length:n},(_,i)=>Array.from({length:n},(_,j)=>z.reduce((s,row)=>s+row[i]*row[j],0))),v=Array.from({length:n},(_,i)=>Array.from({length:n},(_,j)=>+(i===j)));
  for(let step=0;step<1024;step++){let p=0,q=1,max=0;for(let i=0;i<n;i++)for(let j=i+1;j<n;j++)if(Math.abs(a[i][j])>max){max=Math.abs(a[i][j]);p=i;q=j;}
   if(max<=Number.EPSILON*Math.max(1,...a.map((row,i)=>Math.abs(row[i])))*8)break;
   const angle=.5*Math.atan2(2*a[p][q],a[q][q]-a[p][p]),c=Math.cos(angle),s=Math.sin(angle),pp=a[p][p],qq=a[q][q],pq=a[p][q];
   a[p][p]=c*c*pp-2*s*c*pq+s*s*qq;a[q][q]=s*s*pp+2*s*c*pq+c*c*qq;a[p][q]=a[q][p]=0;
   for(let i=0;i<n;i++){if(i!==p&&i!==q){const ip=a[i][p],iq=a[i][q];a[i][p]=a[p][i]=c*ip-s*iq;a[i][q]=a[q][i]=s*ip+c*iq;}const ip=v[i][p],iq=v[i][q];v[i][p]=c*ip-s*iq;v[i][q]=s*ip+c*iq;}
  }
  const eig=a.map((row,i)=>({value:Math.max(0,row[i]),axis:v.map(row=>row[i])})).sort((a,b)=>b.value-a.value),threshold=Math.max(1e-16,eig[0].value*1e-12),rank=eig.filter(e=>e.value>threshold).length;
  const basis=eig.slice(0,Math.min(3,rank)).map(e=>{const axis=e.axis;let i=0;axis.forEach((x,j)=>{if(Math.abs(x)>Math.abs(axis[i]))i=j;});return axis[i]<0?axis.map(x=>-x):axis;});return {rank,basis};
 }
 class TemporalNovelty{
  static FEATURES=['torso_lean','torso_pitch','torso_twist','left_height','right_height','hand_gap'];
  constructor(){Object.assign(this,{last:null,samples:[],sample_times:[],seconds:0,basis:null,mean:null,scale:null,rank:null,frozen_at:null,basis_id:null,total:0,qualified:0,reason:'warming_up',previous_supported:false,loadings:[],frozen_samples:0,frozen_seconds:0});}
  update(values,t){
   this.total++;const vector=TemporalNovelty.FEATURES.map(k=>values[k]),supported=vector.every(finite),dt=this.last===null?null:t-this.last,continuous=this.previous_supported&&dt!==null&&dt>0&&dt<=.22;this.last=t;this.previous_supported=supported;
   if(!supported){if(!this.basis){this.samples=[];this.sample_times=[];this.seconds=0;}this.reason='missing_vector';return null;}this.qualified++;
   if(!this.basis){if(!continuous){this.samples=[];this.sample_times=[];this.seconds=0;}else this.seconds+=dt;this.samples.push(vector);this.sample_times.push(t);while(this.sample_times.length>2&&this.sample_times[1]<t-10){this.sample_times.shift();this.samples.shift();}
    if(this.seconds<10||this.samples.length<12){this.reason='warming_up';return null;}
    const mean=vector.map((_,i)=>this.samples.reduce((s,row)=>s+row[i],0)/this.samples.length),std=mean.map((m,i)=>Math.sqrt(this.samples.reduce((s,row)=>s+(row[i]-m)**2,0)/this.samples.length));
    if(Math.max(...std)<.015){this.reason='insufficient_variation';return null;}const scale=std.map(s=>Math.max(s,.02)),z=this.samples.map(row=>row.map((x,i)=>(x-mean[i])/scale[i])),{rank,basis}=principalAxes(z);
    if(rank<2){this.reason='insufficient_rank';return null;}Object.assign(this,{basis,mean,scale,rank,frozen_at:t,frozen_samples:this.samples.length,frozen_seconds:this.seconds});this.basis_id=sha256(new Uint8Array(new Float64Array([...mean,...scale,...basis.flat()]).buffer));
    this.loadings=basis.map(axis=>axis.map((x,i)=>({x,i})).sort((a,b)=>Math.abs(b.x)-Math.abs(a.x)).slice(0,2).map(({x,i})=>[TemporalNovelty.FEATURES[i],x]));this.samples=[];this.sample_times=[];this.reason='frozen_basis_arrival';return null;
   }
   if(!continuous){this.reason='reacquired_vector';return null;}const z=vector.map((x,i)=>(x-this.mean[i])/this.scale[i]),denom=z.reduce((s,x)=>s+x*x,0),project=this.basis.map(axis=>axis.reduce((s,x,i)=>s+x*z[i],0)),residual=z.map((x,i)=>x-this.basis.reduce((s,axis,j)=>s+project[j]*axis[i],0));this.reason='available';return denom<1e-6?0:clip(residual.reduce((s,x)=>s+x*x,0)/denom);
  }
  status(){return {status:this.reason,warmupSeconds:this.basis?this.frozen_seconds:this.seconds,requiredSeconds:10,samples:this.basis?this.frozen_samples:this.samples.length,supportedFrames:this.qualified,observedFrames:this.total,features:TemporalNovelty.FEATURES.slice(),frozen:!!this.basis,frozenAt:this.frozen_at,basisId:this.basis_id,components:this.basis?this.basis.length:null,rank:this.rank,topLoadings:clone(this.loadings),standardDeviationFloor:.02,refits:false,recurrence:'deferred',basisBackend:'javascript_symmetric_jacobi'};}
  calibration(){return this.basis?{mean:this.mean.slice(),scale:this.scale.slice(),axes:clone(this.basis),basisId:this.basis_id}:null;}
 }
 class Motion{
  constructor(aspect,{liveGeometry=false}={}){Object.assign(this,{aspect,liveGeometry,last:null,previous_hands:{},previous_torso:null,hand_count:null,temporal:new TemporalNovelty(),metadata:{},counts:{pose:0,hands:0,torso:0,face:0},frames:0});}
  _face(row){
   const status={status:'unavailable',space:'normalized_face_mesh'};this.metadata.face=status;const quality=row.mp_quality,face=group(row,'face');
   if(!this.liveGeometry&&quality?.face_ok!==true){status.reason='tracking_quality';return {};}
   if(!Array.isArray(face)||face.length<468){status.reason='no_face_mesh';return {};}
   const ids=[13,14,78,308,33,160,158,133,153,144,362,385,387,263,373,380,105,334],pts=Object.fromEntries(ids.map(i=>[i,point(face,i,this.aspect,false,this.liveGeometry)]));if(Object.values(pts).some(p=>!p)){status.reason='invalid_face_geometry';return {};}
   const mouthWidth=distance(pts[78],pts[308]),values={},brows=[];
   for(const [side,idx,brow]of [['left',[362,385,387,263,373,380],334],['right',[33,160,158,133,153,144],105]]){const p=idx.map(i=>pts[i]),width=distance(p[0],p[3]);if(width<.008){status.reason='degenerate_eye';return {};}const ear=(distance(p[1],p[5])+distance(p[2],p[4]))/(2*width);values[side+'_eye_open']=clip((ear-.13)/.47);brows.push(distance(pts[brow],midpoint(p[0],p[3]))/width);}
   if(mouthWidth<.01){status.reason='degenerate_mouth';return {};}values.mouth_open=clip(distance(pts[13],pts[14])/mouthWidth/.6);values.brow_height=clip((brows[0]+brows[1])/2/1.5);Object.assign(status,{status:'available',reason:null});return values;
  }
  _hand_shape(hand){
   if(!Array.isArray(hand)||hand.length!==21)return null;const p=hand.map((_,i)=>point(hand,i,this.aspect,false,this.liveGeometry));if(p.some(p=>!p))return null;
   const width=distance(p[5],p[17]),length=distance(p[0],p[9]),pw=distance(p[5].slice(0,2),p[17].slice(0,2)),pl=distance(p[0].slice(0,2),p[9].slice(0,2));if(![width,length,pw,pl].every(finite)||Math.min(width,length,pl)<.015||pw/pl<.25)return null;
   const a=sub(p[5],p[0]),b=sub(p[17],p[0]),area=norm([a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]);if(!finite(area)||area/(width*length)<.05)return null;
   const scale=(width+length)/2,shape=[4,8,12,16,20].flatMap(t=>[0,5,9,17].map(a=>distance(p[t],p[a])/scale)),spread=[[8,12],[12,16],[16,20]].reduce((s,[a,b])=>s+distance(p[a],p[b]),0)/3/width,pinch=distance(p[4],p[8])/width;
   return [...shape,spread,pinch].every(finite)?{shape,spread:clip((spread-.3)/.6),pinch:clip(1-pinch/1.5),wrist:p[0]}:null;
  }
  _hands(row,fresh,dt){
   const hands=row.hands||[],pose=group(row,'pose'),status={status:'unavailable',detected:Array.isArray(hands)?hands.length:0,matchedSides:[]};this.metadata.hands=status;
   const absent=reason=>{status.reason=reason;this.previous_hands={};this.hand_count=null;return {};};
   if(!this.liveGeometry&&(row.mp_quality?.hands_ok!==true||row.mp_quality?.pose_ok!==true))return absent('tracking_quality');if(!Array.isArray(hands)||hands.length<1||hands.length>2)return absent('no_hand_mesh');
   const wrists=[15,16].map(i=>point(pose,i,this.aspect)),shoulders=[11,12].map(i=>point(pose,i,this.aspect));if([...wrists,...shoulders].some(p=>!p))return absent('pose_association_unavailable');const scale=distance(shoulders[0].slice(0,2),shoulders[1].slice(0,2));if(scale<.055)return absent('degenerate_shoulders');
   const extracted=hands.map(h=>this._hand_shape(h));if(extracted.some(h=>!h))return absent('invalid_or_edge_on_palm');const assignments=hands.length===1?[[0],[1]]:[[0,1],[1,0]],candidates=[];
   for(const assignment of assignments){const ds=extracted.map((h,i)=>distance(h.wrist.slice(0,2),wrists[assignment[i]].slice(0,2))/scale);if(Math.max(...ds)<=.65)candidates.push({cost:ds.reduce((a,b)=>a+b,0),assignment});}candidates.sort((a,b)=>a.cost-b.cost||a.assignment[0]-b.assignment[0]);
   if(!candidates.length)return absent('wrist_distance');if(candidates.length>1&&candidates[1].cost-candidates[0].cost<.15)return absent('ambiguous_wrist_assignment');const matched=Object.fromEntries(extracted.map((h,i)=>[['left','right'][candidates[0].assignment[i]],h]));
   const continuity=!!(fresh&&hands.length===this.hand_count&&Object.keys(matched).sort().join()===Object.keys(this.previous_hands).sort().join()),values={finger_spread:Math.max(...Object.values(matched).map(h=>h.spread)),finger_pinch:Math.max(...Object.values(matched).map(h=>h.pinch))};
   if(continuity)values.finger_flicker=clip(Math.max(...Object.entries(matched).map(([side,h])=>Math.sqrt(h.shape.reduce((s,v,i)=>s+(v-this.previous_hands[side][i])**2,0)/h.shape.length)/dt/3)));
   this.previous_hands=Object.fromEntries(Object.entries(matched).map(([s,h])=>[s,h.shape]));this.hand_count=hands.length;Object.assign(status,{status:'available',matchedSides:Object.keys(matched).sort(),derivativeReady:continuity,reason:null});return values;
  }
  _torso(row,fresh,dt){
   const world=group(row,'pose_world'),pose=group(row,'pose'),status={status:'unavailable',space:'metric_pose_world'};this.metadata.torso=status;const pts=[11,12,23,24].map(i=>point(world,i,1,true)),image=[11,12,23,24].map(i=>point(pose,i,this.aspect));
   if((!this.liveGeometry&&row.mp_quality?.pose_ok!==true)||[...pts,...image].some(p=>!p)){this.previous_torso=null;status.reason='tracking_quality_or_geometry';return {};}
   const [ls,rs,lh,rh]=pts,up=sub(midpoint(ls,rs),midpoint(lh,rh)),shoulder=sub(rs,ls),hips=sub(rh,lh);if(Math.min(norm(up),norm(shoulder),norm(hips))<.05||-up[1]<.05){this.previous_torso=null;status.reason='degenerate_torso';return {};}
   let twist=Math.atan2(shoulder[2],shoulder[0])-Math.atan2(hips[2],hips[0]);twist=((twist+Math.PI)%(2*Math.PI)+2*Math.PI)%(2*Math.PI)-Math.PI;const normalized=[clip(Math.atan2(up[0],-up[1])/(Math.PI/4),-1,1),clip(Math.atan2(up[2],-up[1])/(Math.PI/4),-1,1),clip(twist/(Math.PI/3),-1,1)],values=Object.fromEntries(['torso_lean','torso_pitch','torso_twist'].map((k,i)=>[k,normalized[i]]));
   if(fresh&&this.previous_torso)values.torso_speed=clip(Math.sqrt(normalized.reduce((s,a,i)=>s+(a-this.previous_torso[i])**2,0)/3)/dt/3);this.previous_torso=normalized;Object.assign(status,{status:'available',reason:null});return values;
  }
  observe(row,t,base){
   const dt=this.last===null?null:t-this.last,fresh=dt!==null&&dt>0&&dt<=.22,values={...this._hands(row,fresh,dt),...this._torso(row,fresh,dt),...this._face(row)},novelty=this.temporal.update({...base,...values},t);if(novelty!==null)values.posture_novelty=novelty;this.last=t;this.metadata.temporal=this.temporal.status();this.frames++;
   const poseAvailable=(this.liveGeometry||row.mp_quality?.pose_ok===true)&&Object.values(base).some(v=>v!==null&&v!==undefined);for(const family of Object.keys(this.counts)){const available=family==='pose'?poseAvailable:this.metadata[family].status==='available';if(available)this.counts[family]++;}
   this.metadata.families=Object.fromEntries(Object.entries(this.counts).map(([name,count])=>[name,{availableFrames:count,observedFrames:this.frames,current:name==='pose'?poseAvailable:this.metadata[name].status==='available'}]));return values;
  }
 }
 class Features{
  constructor(aspect=1920/1080,{liveGeometry=false,retainHistory=true}={}){Object.assign(this,{aspect,retainHistory,last_time:null,previous:{},cv:{},gates:{},candidates:{},events:[],history:[],last_frame:null,head_direction:0,turn_time:-99,still_since:null,serial:0,motion:new Motion(aspect,{liveGeometry})});}
  _event(kind,phase,t,strength,frame){const e={id:'gesture-'+(++this.serial),kind,phase,time:t,strength:clip(strength),frame};this.events.push(e);return e;}
  _gate(name,value,t,frame,on,off,dwell){const active=this.gates[name]||false;if(value===null||value===undefined){delete this.candidates[name];if(active)this._event(name,'lost',t,0,frame);this.gates[name]=false;return;}if(active&&value<off){this.gates[name]=false;delete this.candidates[name];this._event(name,'release',t,value,frame);}else if(!active){if(value>=on){this.candidates[name]??=t;if(t-this.candidates[name]>=dwell){this.gates[name]=true;this._event(name,'onset',t,value,frame);}}else delete this.candidates[name];}}
  observe(row,elapsed){
   if(this.last_time!==null&&elapsed<=this.last_time)throw Error('observation_clock');const before=this.events.length,frame=row.frame;this.last_frame=frame;const dt=this.last_time===null?null:elapsed-this.last_time,fresh=dt!==null&&dt>0&&dt<=.22;
   if(!fresh){this.previous={};this.candidates={};for(const [name,active]of Object.entries(this.gates))if(active)this._event(name,'lost',elapsed,0,frame);this.gates={};}
   const pose=group(row,'pose'),p=i=>{const q=pose?.[i];if(!q||![q.x,q.y,q.visibility].every(finite)||q.x<0||q.x>1||q.y<0||q.y>1||q.visibility<.5)return null;return [q.x*this.aspect,q.y];},sl=p(11),sr=p(12);let origin=null,scale=null;if(sl&&sr){origin=midpoint(sl,sr);scale=distance(sl,sr);if(scale<.055)scale=null;}const raw={},geometry={};
   if(scale){for(const [name,i]of [['left',15],['right',16],['head',0]]){const value=p(i);if(value){const q=sub(value,origin).map(v=>v/scale);geometry[name]=q;raw[name+'_height']=clip(.5-q[1]/3);raw[name+'_x']=clip(q[0]/2.5,-1,1);const previous=this.previous[name];if(fresh&&previous){const [dx,dy]=sub(q,previous).map(v=>v/dt);raw[name+'_speed']=clip(Math.hypot(dx,dy)/7);raw[name+'_vx']=clip(dx/6,-1,1);raw[name+'_vy']=clip(dy/6,-1,1);}this.previous[name]=q;}else delete this.previous[name];}
    raw.shoulder_tilt=clip((sl[1]-sr[1])/scale/.5,-1,1);const beforeOrigin=this.previous.shoulder;if(fresh&&beforeOrigin)raw.shoulder_speed=clip(distance(origin,beforeOrigin)/scale/dt/2);this.previous.shoulder=origin;
    if(geometry.left&&geometry.right){const [a,b]=[geometry.left,geometry.right],d=distance(a,b);raw.hand_gap=clip(d/3);raw.hand_nearness=clip(1-d/.9);raw.hand_balance=clip((a[1]-b[1])/2,-1,1);}
    const el=p(7),er=p(8);if(el&&er){raw.shoulder_lift=clip((.6-(origin[1]-(el[1]+er[1])/2)/scale)/.4);let roll=Math.atan2(er[1]-el[1],er[0]-el[0]);if(roll>Math.PI/2)roll-=Math.PI;if(roll<-Math.PI/2)roll+=Math.PI;raw.head_roll=clip(roll/(Math.PI/3),-1,1);const old=this.previous.head_roll;if(fresh&&old!==undefined)raw.head_turn_speed=clip(Math.abs(raw.head_roll-old)/dt/3);this.previous.head_roll=raw.head_roll;}else delete this.previous.head_roll;
   }else this.previous={};
   const hand=['left_speed','right_speed'].filter(k=>Object.hasOwn(raw,k)).map(k=>raw[k]),head=['head_speed','head_turn_speed'].filter(k=>Object.hasOwn(raw,k)).map(k=>raw[k]);raw.hand_speed=hand.length?Math.max(...hand):null;raw.head_motion=head.length?Math.max(...head):null;Object.assign(raw,this.motion.observe(row,elapsed,raw));
   const alpha=fresh?-Math.expm1(-dt/.02):1;for(const k of Object.keys(this.cv))if(raw[k]===undefined||raw[k]===null)delete this.cv[k];for(const [k,v]of Object.entries(raw))if(v!==null&&v!==undefined)this.cv[k]=Object.hasOwn(this.cv,k)?this.cv[k]+alpha*(v-this.cv[k]):v;
   this._gate('hands_together',raw.hand_nearness,elapsed,frame,.48,.28,.12);this._gate('head_motion',raw.head_motion,elapsed,frame,.30,.13,.055);this._gate('hand_motion',raw.hand_speed,elapsed,frame,.40,.16,.055);this._gate('finger_motion',raw.finger_flicker,elapsed,frame,.22,.08,.055);
   const velocity=raw.head_vy,direction=velocity===undefined||velocity===null||Math.abs(velocity)<.16?0:velocity>0?1:-1;if(direction&&this.head_direction&&direction!==this.head_direction&&elapsed-this.turn_time>.12){this._event('head_turn','onset',elapsed,Math.abs(velocity),frame);this.turn_time=elapsed;}if(direction)this.head_direction=direction;if(velocity===null||velocity===undefined)this.head_direction=0;
   const supported=['left_speed','right_speed','head_motion'].map(k=>raw[k]);if(supported.every(finite)&&Math.max(...supported)<.06){if(this.still_since===null)this.still_since=elapsed;this.cv.stillness=clip((elapsed-this.still_since-1)/4);}else{this.still_since=null;delete this.cv.stillness;}this.last_time=elapsed;
   const record={time:elapsed,frame,values:{...this.cv},available:Object.keys(this.cv),gates:{...this.gates},events:this.events.slice(before),geometry,motion:clone(this.motion.metadata),source:'fresh original pose; image-plane shoulder-normalized geometry'};this.history.push(record);if(this.history.length>160)this.history.shift();if(!this.retainHistory)this.events=this.events.filter(e=>e.time>=elapsed-8);return record;
  }
  snapshot(now){const fresh=this.last_time!==null&&0<=now-this.last_time&&now-this.last_time<=.22;return {time:now,lastObservationTime:this.last_time,lastFrame:this.last_frame,fresh,values:fresh?{...this.cv}:{},gates:fresh?{...this.gates}:{},recentEvents:this.events.filter(e=>now-8<=e.time&&e.time<=now),motion:fresh?clone(this.motion.metadata):{status:'stale'}};}
 }
 return {Features,Motion,TemporalNovelty,point,sha256};
})();
