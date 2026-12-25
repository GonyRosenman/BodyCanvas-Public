import {CalibrationCapture} from './speaker-calibration.js';
import {SingingSession} from './session.js';
class SingingProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    if(options.processorOptions?.calibration){
      if(options.processorOptions.calibration.rate!==sampleRate)throw Error('Calibration request differs from actual worklet sample rate.');
      this.calibration=new CalibrationCapture(options.processorOptions.calibration);this.calibrationReported=false;
      const publish=()=>{if(this.calibrationReported)return;this.calibrationReported=true;const result=this.calibration.snapshot();this.port.postMessage({type:'calibration-result',result},[...result.capture,...result.reference].map(x=>x.buffer));};
      this.calibrationPublish=publish;
      this.port.onmessage=({data})=>{if(data.type==='calibration-arm'){this.calibration.arm();this.port.postMessage({type:'calibration-state',state:'armed'});}if(data.type==='calibration-stop'){this.calibration.stop('Stopped by controller.');publish();}};
      return;
    }
    this.quantum = 0; this.monitor = options.processorOptions?.monitor !== false; this.solo = false; this.gain = .28; this.timings = [];
    const texture = options.processorOptions?.texture ?? 'voice';
    this.session = new SingingSession(sampleRate, {texture,monitor:this.monitor,layers:options.processorOptions?.layers,...options.processorOptions?.vocal, onEvent: event => {
      // The tracker already emits at a regular 20ms hop. Render-quantum modulo
      // sampling aliases that cadence and creates 300ms holes in the needle.
      this.port.postMessage({type: 'event', event});
    }});
    this.engine=this.session.backing;
    this.port.onmessage = ({data}) => {
      if(data.type==='stop')this.stopped=true;
      if(this.stopped)return;
      if(data.type==='solo'){this.solo=this.monitor&&!!data.value;this.session.setControls({solo:this.solo});}
      if(data.type==='gain')this.session.setControls({music:data.value});
      if(data.type==='monitor'){this.monitor=!!data.value;this.session.setControls({monitor:this.monitor});if(!this.monitor)this.solo=false;}
      if(data.type==='vocal')this.session.setControls(data.values);
      if(data.type==='layers')this.engine.setLayers(data.values);
      if(data.type==='director-decision')this.engine.companion?.applyAgentDecision?.(data.decision,this.session.samples);
      if(data.type==='director-context')this.port.postMessage({type:'director-context',context:this.engine.companion?.getAgentContext?.(this.session.samples)??null});
    };
    this.inputSquare=0;this.cleanedSquare=0;this.outputSquare=0;this.vocoderSquare=0;this.meterSamples=0;
  }
  process(inputs, outputs) {
    const left = outputs[0][0], right = outputs[0][1] ?? left;
    if(this.calibration){
      try{this.calibration.process(inputs[0]??[],left,right,currentFrame);}
      catch(error){left.fill(0);right.fill(0);this.calibration.stop(String(error));}
      if(['complete','aborted'].includes(this.calibration.state))this.calibrationPublish();
      return true;
    }
    if(this.stopped){left.fill(0);right.fill(0);return false;}
    const input = inputs[0]?.[0] ?? new Float32Array(left.length);
    const start = Date.now();
    try {
      this.session.process(input, left, right);
      this.vocoderSquare+=this.session.blockCarrierSquare;this.cleanedSquare+=this.session.inputCleanup.square;
      for (let i = 0; i < left.length; i++) {
        this.inputSquare+=input[i]*input[i];
        this.outputSquare+=(left[i]*left[i]+right[i]*right[i])*.5;
      }
      this.meterSamples+=left.length;
      if(this.meterSamples>=4096){
        const bank=this.session.vocal.styles.active,lab=bank.foreground?.lab?{style:bank.style,step:bank.foreground.stepIndex,cycle:bank.foreground.pulseCycle,variationStep:bank.foreground.variationStep,rate:this.session.vocal.current.pulseRate}:null;
        this.port.postMessage({type:'meters',lab,inputRms:Math.sqrt(this.inputSquare/this.meterSamples),cleanedInputRms:Math.sqrt(this.cleanedSquare/this.meterSamples),outputRms:Math.sqrt(this.outputSquare/this.meterSamples),vocoderRms:Math.sqrt(this.vocoderSquare/this.meterSamples)});
        this.inputSquare=this.cleanedSquare=this.outputSquare=this.vocoderSquare=this.meterSamples=0;
      }
      this.timings.push(Date.now() - start);
      if (++this.quantum % 128 === 0) {this.port.postMessage({type: 'timing', maxMs: Math.max(...this.timings), resolutionMs: 1, renderedFrames: this.engine.samples}); this.timings = [];}
      return true;
    } catch (error) {
      left.fill(0); right.fill(0); this.port.postMessage({type: 'error', message: String(error)}); return false;
    }
  }
}
registerProcessor('singing-accompanist', SingingProcessor);
