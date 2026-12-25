"""Fresh continuous FM/string-like voices and a body-played delay/reverb rack."""
import math
import numpy as np
from numba import njit
from pedalboard import Pedalboard, Reverb

SR=48000
LAYERS=('harmony','focus','bass','material','drums','space','overlay')


def stereo(signal,pan):
    angle=(np.clip(pan,-1,1)+1)*math.pi/4
    return np.stack((signal*np.cos(angle),signal*np.sin(angle)),axis=1)


@njit(cache=False)
def continuous(frames, phases, frequencies, targets, controls, old):
    out=np.zeros((frames,2));cutoff,modulation,detune,pan,rate,depth,resonance=controls
    filt_l,filt_r=old[0],old[1]
    for i in range(frames):
        value=0.
        for j in range(len(frequencies)):
            target=targets[j]*2**((detune if j%2 else -detune)/1200.)
            frequencies[j]+=(target-frequencies[j])*(1-math.exp(-1/(.10*SR)))
            phases[j]=(phases[j]+frequencies[j]/SR)%1.
            p=2*math.pi*phases[j]
            carrier=math.sin(p+modulation*.22*math.sin(2*p))
            carrier+=.18*math.sin(2*p)+.08*math.sin(3*p)
            value+=carrier/len(frequencies)
        phases[-1]=(phases[-1]+rate/SR)%1.
        pulse=1-depth*.5+depth*.5*math.sin(2*math.pi*phases[-1])
        g=math.tan(math.pi*cutoff/SR);k=2*(1-.9*resonance)
        a=1/(1+g*(g+k));v1=a*(filt_l+g*(value*pulse-filt_r));v2=filt_r+g*v1
        filt_l=2*v1-filt_l;filt_r=2*v2-filt_r
        out[i,0]=v2*math.cos((pan+1)*math.pi/4)
        out[i,1]=v2*math.sin((pan+1)*math.pi/4)
    old[0]=filt_l;old[1]=filt_r
    return out


@njit(cache=False)
def delay_kernel(dry,ring,index,current,feedback,seconds):
    out=np.zeros_like(dry);capacity=len(ring)
    for i in range(len(dry)):
        current[0]+=(seconds-current[0])*(1-math.exp(-1/(.05*SR)))
        current[1]+=(feedback-current[1])*(1-math.exp(-1/(.025*SR)))
        read=(index-current[0]*SR)%capacity;at=int(read);u=read-at
        left=(1-u)*ring[at,0]+u*ring[(at+1)%capacity,0]
        right=(1-u)*ring[at,1]+u*ring[(at+1)%capacity,1]
        current[2]+=.12*(left-current[2]);current[3]+=.12*(right-current[3])
        out[i,0]=current[2];out[i,1]=current[3]
        ring[index,0]=dry[i,0]+current[1]*current[3]
        ring[index,1]=dry[i,1]+current[1]*current[2]
        index=(index+1)%capacity
    return out,index


class Synth:
    def __init__(self):
        self.pad_phases=np.array([.0,.13,.39,.61,.0]);self.pad_f=np.full(4,220.);self.pad_filter=np.zeros(2)
        self.hand_phases=np.array([.0,.23,.0]);self.hand_f=np.full(2,220.);self.hand_filter=np.zeros(2)
        self.bass_phase=np.zeros(2);self.bass_f=np.array([55.]);self.bass_filter=np.zeros(2)
        self.voices=[];self.ring=np.zeros((SR*3,2));self.delay_index=0;self.delay_state=np.array([.32,.25,0.,0.])
        self.reverb=Pedalboard([Reverb(room_size=.72,damping=.48,wet_level=1.,dry_level=0.,width=1.)])
        self.peak=0.;self.note_events=[];self.rendered=0
        # Warm native/JIT paths before the source/audio clock starts.
        dummy=np.zeros((16,2));delay_kernel(dummy,self.ring.copy(),0,self.delay_state.copy(),.2,.3)
        continuous(16,self.pad_phases.copy(),self.pad_f.copy(),np.full(4,220.),np.array([2000.,.2,4.,0.,2.,.1,.2]),np.zeros(2))
        self.reverb(np.zeros((2,1024),dtype=np.float32),SR,reset=False)

    def trigger(self,event,sample):
        receipt=dict(sample=sample,firstVoiceNonzeroSample=None,status='dispatched',**event)
        self.voices.append(dict(event=event.copy(),age=0,start=sample,receipt=receipt))
        self.note_events.append(receipt)
        if len(self.voices)>48:
            removed=self.voices.pop(0);removed['receipt'].update(status='evicted',evictedSample=sample)

    def process(self,n,targets,patch,chord,hands,events,sample):
        parts={k:np.zeros((n,2))for k in LAYERS}
        for e in events:self.trigger(e,sample)
        hz=lambda notes:440*np.power(2.,(np.asarray(notes)-69)/12)
        controls=np.array([targets['cutoff']*(1.1-.4*patch['warmth']),targets['fm']*(1-.4*patch['warmth']),targets['detune'],targets['pan'],targets['pulse_rate'],targets['pulse_depth'],targets['resonance']])
        parts['harmony']=continuous(n,self.pad_phases,self.pad_f,hz(chord),controls,self.pad_filter)*(.11 if hands else .065)
        hand_notes=[chord[0]+7+targets['register'],chord[2]+targets['register']*.5]
        parts['material']=continuous(n,self.hand_phases,self.hand_f,hz(hand_notes),controls*np.array([1.,1.3,1.,1.,1.,1.,1.]),self.hand_filter)*.04
        parts['bass']=continuous(n,self.bass_phase,self.bass_f,hz([chord[0]-24]),np.array([550.,.2,0.,-.15,1.,0.,.1]),self.bass_filter)*.10
        keep=[]
        for v in self.voices:
            e=v['event'];age=(v['age']+np.arange(n))/SR;freq=440*2**((e['midi']-69)/12)
            duration=e['duration'];kind=e['kind'];ratio=e.get('ratio',2.)
            gate=1-np.exp(-age/.0025)
            envelope=gate*np.exp(-age/max(.03,duration*.35))*np.clip((duration-age)/.035,0.,1.)
            if kind=='bell':
                wave=np.sin(2*np.pi*freq*age+2.5*np.exp(-age/.18)*np.sin(2*np.pi*freq*2.01*age))
                wave+=.25*np.sin(2*np.pi*freq*2.76*age)*np.exp(-age/.4)
            elif kind=='spark':
                wave=np.sin(2*np.pi*freq*age+3*np.exp(-age/.055)*np.sin(2*np.pi*freq*3.5*age))
            else:
                fm=(.6+targets['fm']*.5)*np.exp(-age/.13)
                wave=np.sin(2*np.pi*freq*age+fm*np.sin(2*np.pi*freq*ratio*age))
                wave+=.22*np.sin(2*np.pi*freq*2*age)*np.exp(-age/.12)
                wave+=.11*np.sin(2*np.pi*freq*3*age)*np.exp(-age/.055)
            trem=1-.15*targets['pulse_depth']+.15*targets['pulse_depth']*np.sin(2*np.pi*targets['pulse_rate']*age)
            contribution=wave*envelope*trem*e['gain']
            if v['receipt']['firstVoiceNonzeroSample']is None:
                audible=np.flatnonzero((contribution!=0)&((sample+np.arange(n))>0))
                if len(audible):v['receipt']['firstVoiceNonzeroSample']=sample+int(audible[0])
            parts[e['layer']]+=stereo(contribution,e['pan'])
            v['age']+=n
            if v['age']<duration*SR:keep.append(v)
            else:v['receipt'].update(status='finished',endedSample=sample+n)
        self.voices=keep
        dry=sum(parts[k]for k in LAYERS if k!='space')
        delayed,self.delay_index=delay_kernel(dry*.45,self.ring,self.delay_index,self.delay_state,targets['feedback'],.16+60/patch['tempo']*.35)
        room=self.reverb((dry*.3+delayed*.3).T.astype(np.float32),SR,reset=False).T.astype(np.float64)
        parts['space']=(delayed*.45+room*.55)*patch['space']
        mix=sum(parts.values());maximum=np.max(np.abs(mix),axis=1)
        gain=np.ones(n);mask=maximum>1e-12;gain[mask]=np.tanh(maximum[mask])/maximum[mask]
        fade=np.clip((sample+np.arange(n))/(SR*.03),0.,1.)
        for k in parts:parts[k]*=(gain*fade)[:,None]
        mix=sum(parts.values());self.peak=max(self.peak,float(np.max(np.abs(mix))));self.rendered+=n
        if not np.isfinite(mix).all():raise ValueError('nonfinite_instrument')
        return mix,parts

    def close(self):
        for v in self.voices:v['receipt'].update(status='cropped',croppedSample=self.rendered)
        self.voices.clear()
