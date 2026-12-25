import {ForegroundMotion} from './vocal-motion.js';
import {ForegroundVoice} from './foreground-voice.js';
import {Delay} from '../vendor/chamber/dsp.js';
import {VocalEcho,VocalHall} from './chamber-vocal-fx.js';
export const VOCAL_STYLES=Object.freeze({clear:{label:'Current',tailSeconds:8},veil:{label:'Veil · diffuse bloom',tailSeconds:14},orbit:{label:'Orbit · interlocking echoes',tailSeconds:14},ember:{label:'Ember · grain shimmer',tailSeconds:14},choir:{label:'Choir · shifted vocal layers',tailSeconds:14},circuit:{label:'Circuit · metallic voice',tailSeconds:14},ghost:{label:'Ghost · reverse fragments',tailSeconds:14},'lab-halo':{label:'Halo · choral drift',tailSeconds:14},'lab-pulse':{label:'Pulse · metallic figures',tailSeconds:14},'lab-mirage':{label:'Mirage · reverse orbit',tailSeconds:14}});
const profiles={
 clear:{size:1.12,predelay:.028,damping:5200,shimmer:0,echoTime:.36},
 veil:{size:1.48,predelay:.045,damping:3300,shimmer:0,echoTime:.47},
 orbit:{size:.95,predelay:.022,damping:4000,shimmer:0,echoTime:.29,secondTime:.435},
 ember:{size:1.30,predelay:.035,damping:3600,shimmer:.18,echoTime:.18},
 choir:{base:'veil',size:1.4,predelay:.04,damping:3400,shimmer:0,echoTime:.34},
 circuit:{base:'orbit',size:.8,predelay:.015,damping:4200,shimmer:0,echoTime:.24,secondTime:.36},
 ghost:{base:'ember',size:1.2,predelay:.03,damping:3000,shimmer:0,echoTime:.31},
 'lab-halo':{foreground:'choir',base:'veil',size:1.4,predelay:.04,damping:3400,shimmer:0,echoTime:.34},
 'lab-pulse':{foreground:'circuit',base:'orbit',size:.8,predelay:.015,damping:4200,shimmer:0,echoTime:.24,secondTime:.36},
 'lab-mirage':{foreground:'ghost',base:'ember',size:1.2,predelay:.03,damping:3000,shimmer:0,echoTime:.31}
};
/** Foreground coefficient and spatial returns share one explicitly mixed direct voice. */
class VocalStyleBank {
 constructor(rate,style){this.rate=rate;this.style=style;this.profile=profiles[style];this.foreground=this.profile.foreground?new ForegroundVoice(rate,this.profile.foreground,{lab:true}):['choir','circuit','ghost'].includes(style)?new ForegroundVoice(rate,style):null;this.motion=this.foreground?new ForegroundMotion(rate):null;this.dryGain=1;this.room={...this.profile};this.early=new Delay(Math.ceil(rate*.06)+4);this.echo=new VocalEcho(rate);this.second=this.profile.secondTime?new VocalEcho(rate):null;this.hall=new VocalHall(rate);this.samples=0;this.wetL=this.wetR=0;}
 tickForeground(voice,c){this.foreground.tick(voice,c);this.motion.tick(this.foreground.outL,this.foreground.outR,c.voiceMotion);this.foreground.outL=this.motion.outL;this.foreground.outR=this.motion.outR;}
 tick(input,voice,duck,c,sendGain=1){
  const {rate,profile:p}=this,style=p.base??this.style,space=c.room,echo=c.echo;
  // The electric color belongs to the send; it never replaces the direct vocal.
  const routed=!!this.foreground&&c.spaceSource>0&&c.transformOn>0;
  if(routed)this.tickForeground(voice,c);
  const amount=routed?c.spaceSource*c.transformOn:0;
  const sourceL=routed?input*(1-amount)+this.foreground.outL*sendGain*amount:input,sourceR=routed?input*(1-amount)+this.foreground.outR*sendGain*amount:input;
  const sendL=style==='ember'?Math.tanh(sourceL*3.2)/3.2:sourceL,sendR=style==='ember'?Math.tanh(sourceR*3.2)/3.2:sourceR;
  // Preserve the old mono operation order when no transformed send is requested.
  const send=routed?(sendL+sendR)*.5:sendL;
  this.earlyL=this.early.read(rate*.019);this.earlyR=this.early.read(rate*.033);this.early.write(send*c.roomOn);
  const orbit=style==='orbit';this.echo.tick(send*c.echoOn*(orbit?.62:1),rate*p.echoTime,style==='clear'?.28+.12*echo:style==='orbit'?.42+.12*echo:.34+.08*echo);
  this.second?.tick(send*c.echoOn*.38,rate*p.secondTime,.36+.12*echo);
  const decay=style==='clear'?1.5+3.2*space:style==='veil'?4+5*space:style==='orbit'?1.2+2*space:3.4+3.2*space;
  const echoSend=style==='orbit'?.12:0;
  this.hall.tick((sendL+echoSend*this.echo.outL)*c.roomOn,(sendR+echoSend*this.echo.outR)*c.roomOn,this.room,decay,false);
  this.roomGain=style==='clear'?space*(.38+.22*space)*(.65+.35*duck)*c.roomOn:space*(style==='veil'?(.62+.18*space)*(.48+.52*duck):style==='orbit'?.32*(.5+.5*duck):(.46+.2*space)*(.45+.55*duck))*c.roomOn;
  this.echoGain=(style==='orbit'?echo*.65*(.2+.8*duck):echo*echo*(style==='clear'?.4:style==='veil'?.18:.24)*(style==='clear'?(.22+.78*duck):(.25+.75*duck)))*c.echoOn;
  this.earlyGain=space*(style==='ember'?.20:.13)*c.roomOn;
  const motion=style==='ember'?.18*Math.sin(2*Math.PI*.11*this.samples/rate):0;this.samples++;
  this.hallL=this.hall.outL*(motion?Math.sqrt(1-motion):1);this.hallR=this.hall.outR*(motion?Math.sqrt(1+motion):1);
  this.wetL=this.earlyL*this.earlyGain+this.hallL*this.roomGain+(this.echo.outL+(this.second?.outR??0))*this.echoGain;
  this.wetR=this.earlyR*this.earlyGain+this.hallR*this.roomGain+(this.echo.outR+(this.second?.outL??0))*this.echoGain;
  this.dryGain=1;if(this.foreground){if(!routed)this.tickForeground(voice,c);const blend=c.voiceBlend*c.transformOn;this.dryGain=1-blend;this.wetL+=this.foreground.outL*blend;this.wetR+=this.foreground.outR*blend;}
 }
 withVoice(voice,ch){
  // Preserve the original clear expression's floating-point operation order.
  if(this.style==='clear')return voice+(ch?this.earlyR:this.earlyL)*this.earlyGain+(ch?this.hall.outR:this.hall.outL)*this.roomGain+(ch?this.echo.outR:this.echo.outL)*this.echoGain;
  return voice*this.dryGain+(ch?this.wetR:this.wetL);
 }
}
/** At most two active wet banks. Rapid choices queue the latest intent until the current fade ends. */
export class VocalStyles {
 constructor(rate,style='clear'){this.rate=rate;this.current=VOCAL_STYLES[style]?style:'clear';this.requested=this.current;this.active=new VocalStyleBank(rate,this.current);this.incoming=null;this.fadeSample=0;this.fadeLength=Math.ceil(rate*.12);this.outL=this.outR=0;}
 setStyle(style){if(VOCAL_STYLES[style])this.requested=style;}
 get bankCount(){return this.incoming?2:1;}
 tick(input,voice,duck,controls,sendGain=1){
  if(!this.incoming&&this.requested!==this.current){this.incoming=new VocalStyleBank(this.rate,this.requested);this.fadeSample=0;}
  this.active.tick(this.incoming?0:input,this.incoming?0:voice,duck,controls,sendGain);
  if(!this.incoming){this.outL=this.active.withVoice(voice,0);this.outR=this.active.withVoice(voice,1);return;}
  this.incoming.tick(input,voice,duck,controls,sendGain);
  const u=Math.min(1,++this.fadeSample/this.fadeLength),a=.5-.5*Math.cos(Math.PI*u);
  const dry=(1-a)*this.active.dryGain+a*this.incoming.dryGain;this.outL=voice*dry+(1-a)*this.active.wetL+a*this.incoming.wetL;this.outR=voice*dry+(1-a)*this.active.wetR+a*this.incoming.wetR;
  if(u===1){this.active=this.incoming;this.current=this.active.style;this.incoming=null;}
 }
}
