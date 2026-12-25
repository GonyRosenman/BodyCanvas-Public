import {VocalHall} from './chamber-vocal-fx.js';

/** Existing clear-room Hall, fed by the audible foreground synth share only.
 * Returns wet signal: no dry carrier copy, pitch analysis, freeze or new gain control. */
export class VocoderRoom {
 constructor(rate){this.hall=new VocalHall(rate);this.profile={size:1.12,predelay:.028,damping:5200,shimmer:0};this.outL=this.outR=0;}
 tick(left,right,controls,duck){
  const amount=controls.room,on=controls.roomOn;
  this.hall.tick(left*on,right*on,this.profile,1.5+3.2*amount,false);
  const gain=amount*(.38+.22*amount)*(.65+.35*duck)*on;
  this.outL=this.hall.outL*gain;this.outR=this.hall.outR*gain;
 }
}
