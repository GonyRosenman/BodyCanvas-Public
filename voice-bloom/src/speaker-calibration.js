// Owned calibration recorder: no device access, inference, or live-mode admission.
function fft(real,imag,inverse=false){
 const n=real.length;
 for(let i=1,j=0;i<n;i++){let bit=n>>1;for(;j&bit;bit>>=1)j^=bit;j^=bit;if(i<j){[real[i],real[j]]=[real[j],real[i]];[imag[i],imag[j]]=[imag[j],imag[i]];}}
 for(let size=2;size<=n;size<<=1){const angle=(inverse?2:-2)*Math.PI/size,wr=Math.cos(angle),wi=Math.sin(angle);for(let start=0;start<n;start+=size){let ar=1,ai=0;for(let k=0;k<size/2;k++){const a=start+k,b=a+size/2,tr=ar*real[b]-ai*imag[b],ti=ar*imag[b]+ai*real[b];real[b]=real[a]-tr;imag[b]=imag[a]-ti;real[a]+=tr;imag[a]+=ti;const next=ar*wr-ai*wi;ai=ar*wi+ai*wr;ar=next;}}}
 if(inverse)for(let i=0;i<n;i++){real[i]/=n;imag[i]/=n;}
}
export function createCalibrationPlan(rate=48000,{peak=.025,spectrum='white'}={}){
 if(!Number.isFinite(peak)||peak<=0||peak>.1)throw Error('Probe peak must be finite, above zero and at most 0.1.');
 if(!['white','pink'].includes(spectrum))throw Error('Unknown probe spectrum.');
 if(rate!==48000)throw Error('This research probe requires an actual 48000 Hz context.');
 const frames=Math.ceil(10.9*rate/128)*128,left=new Float32Array(frames),right=new Float32Array(frames),slots=[['train',0,1,3],['train',1,3.3,5.3],['held-out',0,5.6,7.6],['held-out',1,7.9,9.9]];
 let seed=454;const random=()=>{seed^=seed<<13;seed^=seed>>>17;seed^=seed<<5;return(seed>>>0)/4294967296;};
 for(const [kind,channel,start,end]of slots){const count=Math.round((end-start)*rate);let n=1;while(n<count)n*=2;const re=new Float64Array(n),im=new Float64Array(n);for(let k=1;k<n/2;k++){const hz=k*rate/n;if(hz<80||hz>10000)continue;const phase=random()*Math.PI*2,amplitude=spectrum==='pink'?Math.sqrt(80/hz):1;re[k]=Math.cos(phase)*amplitude;im[k]=Math.sin(phase)*amplitude;re[n-k]=re[k];im[n-k]=-im[k];}fft(re,im,true);let maximum=0;const fade=Math.round(rate*.02);for(let i=0;i<count;i++){re[i]*=Math.min(1,i/fade,(count-1-i)/fade);maximum=Math.max(maximum,Math.abs(re[i]));}const out=channel?right:left,offset=Math.round(start*rate);for(let i=0;i<count;i++)out[offset+i]=re[i]*peak/maximum;}
 const metadata={frames,seconds:frames/rate,peak,seed:454,probeBandHz:[80,10000],bandLimit:'Intended excitation band before 20 ms boundary fades; not a perfect spectral brick wall.',slots:slots.map(([kind,channel,start,end])=>({kind,channel,start,end})),liveSingingAdmitted:false};
 if(spectrum==='pink'){
  metadata.spectrum='pink · intended equal energy per octave before boundary fades';
  metadata.slotEnergy=metadata.slots.map(slot=>{const x=(slot.channel?right:left).subarray(Math.round(slot.start*rate),Math.round(slot.end*rate));let square=0,actualPeak=0;for(const v of x){square+=v*v;actualPeak=Math.max(actualPeak,Math.abs(v));}return{...slot,rms:Math.sqrt(square/x.length),sampleSquareSum:square,actualPeak};});
 }
 return{rate,left,right,metadata};
}
export class CalibrationCapture{
 constructor({rate,plan,captureChannels}){
  if(rate!==48000||plan?.rate!==rate)throw Error('Unsupported calibration sample rate.');
  if(![1,2].includes(captureChannels))throw Error('Known one- or two-channel capture readback is required.');
  if(!(plan.left instanceof Float32Array)||!(plan.right instanceof Float32Array)||!plan.left.length||plan.left.length!==plan.right.length)throw Error('Invalid stereo probe.');
  const peak=plan.metadata?.peak;if(!Number.isFinite(peak)||peak<=0||peak>.1)throw Error('Missing or invalid declared probe peak.');
  for(const channel of[plan.left,plan.right])for(const x of channel)if(!Number.isFinite(x)||Math.abs(x)>peak+.000001)throw Error('Probe contains invalid or excessive samples.');
  this.rate=rate;this.plan=plan;this.captureChannels=captureChannels;this.capture=Array.from({length:captureChannels},()=>new Float32Array(plan.left.length));this.reference=[new Float32Array(plan.left.length),new Float32Array(plan.left.length)];this.position=0;this.state='idle';this.reason=null;this.startFrame=null;
 }
 arm(){if(this.state!=='idle')throw Error('Calibration attempt is already used.');this.state='armed';}
 stop(reason='stopped'){if(!['complete','aborted'].includes(this.state)){this.state='aborted';this.reason=reason;}}
 process(input,left,right,renderFrame){
  left.fill(0);right.fill(0);if(this.state!=='armed')return;
  const fail=reason=>this.stop(reason);
  if(left.length!==right.length||input.length!==this.captureChannels||input.some(x=>x.length!==left.length)){fail('Capture channel count/quantum changed or is unavailable.');return;}
  if(!Number.isSafeInteger(renderFrame)||renderFrame<0){fail('Unknown render sample position.');return;}
  if(this.startFrame===null)this.startFrame=renderFrame;
  if(renderFrame!==this.startFrame+this.position){fail('Render sample position is discontinuous.');return;}
  for(const channel of input)for(const x of channel)if(!Number.isFinite(x)||Math.abs(x)>=.9){fail('Nonfinite or clipping microphone sample.');return;}
  const n=Math.min(left.length,this.plan.left.length-this.position);
  for(let i=0;i<n;i++){const at=this.position+i;left[i]=this.plan.left[at];right[i]=this.plan.right[at];this.reference[0][at]=left[i];this.reference[1][at]=right[i];for(let c=0;c<input.length;c++)this.capture[c][at]=input[c][i];}
  this.position+=n;if(this.position===this.plan.left.length)this.state='complete';
 }
 snapshot(){
  return{state:this.state,reason:this.reason,sampleRate:this.rate,recordedFrames:this.position,renderStartFrame:this.startFrame,renderEndFrame:this.startFrame===null?null:this.startFrame+this.position,captureChannels:this.captureChannels,capture:this.capture.map(x=>x.slice(0,this.position)),reference:this.reference.map(x=>x.slice(0,this.position)),probe:this.plan.metadata,referenceMeaning:'Exact samples submitted by this AudioWorklet, not proven hardware DAC playback times.',liveSingingAdmitted:false};
 }
}
