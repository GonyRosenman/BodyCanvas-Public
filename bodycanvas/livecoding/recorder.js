class PrivateRecorder extends AudioWorkletProcessor {
 constructor(options){super();const p=options.processorOptions;this.start=p.start;this.total=p.total;this.written=0;this.parts=[[],[]];this.count=0;this.done=false;}
 process(inputs){
  if(this.done)return false;
  const input=inputs[0];const size=input[0]?.length||128;
  const lo=Math.max(0,this.start-currentFrame),hi=Math.min(size,this.start+this.total-currentFrame);
  if(hi>lo){
   for(let c=0;c<2;c++)this.parts[c].push(input[c]?.slice(lo,hi)||new Float32Array(hi-lo));
   this.count+=hi-lo;this.written+=hi-lo;
  }
  if(this.count>=8192||this.written>=this.total){
   const channels=this.parts.map(ps=>{let a=new Float32Array(this.count),i=0;for(let p of ps){a.set(p,i);i+=p.length;}return a;});
   this.port.postMessage({channels,done:this.written>=this.total,frames:this.written},channels.map(a=>a.buffer));this.parts=[[],[]];this.count=0;
  }
  if(this.written>=this.total){this.done=true;return false;}
  return true;
 }
}
registerProcessor('bodycanvas-private-recorder',PrivateRecorder);
