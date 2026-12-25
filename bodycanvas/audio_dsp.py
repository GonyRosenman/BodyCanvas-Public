"""CPU instruments and source-clock expression. No microphone, service or GPU."""
import math
import numpy as np
from scipy import signal

SR=48000


def hz(midi):return 440*2**((midi-69)/12)


def envelope(n,hold,attack=.008,release=.15,decay=None):
    t=np.arange(n)/SR
    if decay is None:
        e=np.minimum(1,t/max(attack,1/SR))*np.exp(-np.maximum(0,t-hold)/release)
    else:e=(1-np.exp(-t/max(attack,1/SR)))*np.exp(-t/decay)*np.exp(-np.maximum(0,t-hold)/release)
    tail=min(n,round(.02*SR))
    if tail:e[-tail:]*=np.linspace(1,0,tail)
    return e


def stereo(x,pan):
    theta=(np.clip(pan,-1,1)+1)*np.pi/4
    return np.stack((x*np.cos(theta),x*np.sin(theta)),axis=1)


def oscillator(f,t,shape='saw',phase=.0):
    p=(f*t+phase)%1;dt=f/SR
    def blep(x):
        a=np.where(x<dt,2*(x/dt)-(x/dt)**2-1,0.)
        q=(x-1)/dt
        return a+np.where(x>1-dt,q*q+2*q+1,0.)
    if shape=='saw':return 2*p-1-blep(p)
    if shape=='pulse':return np.where(p<.42,1.,-1.)+blep(p)-blep((p-.42)%1)
    return np.sin(2*np.pi*p)


def moving_lowpass(x,cutoff):
    """Stable time-varying one-pole, compiled on the existing CPU path."""
    return _moving_lowpass(x,np.asarray(cutoff,dtype=np.float64))


from numba import njit


@njit(cache=True)
def _moving_lowpass(x,cutoff):
    y=np.empty(len(x));state=0.
    for i in range(len(x)):
        a=-math.expm1(-2*math.pi*min(16000.,max(25.,cutoff[i]))/SR)
        state+=a*(x[i]-state);y[i]=state
    return y


def electronic(note,body,seed):
    """A per-note voice with actual continuous body-dependent spectra."""
    n=len(body);t=np.arange(n)/SR;f=hz(note['midi']);kind=note['voice']
    energy,opening,height,spread=body[:,:4].T
    bright=np.clip(.12+.5*opening+.24*spread+.27*energy,0,1)
    hold=note['frames']/SR
    rng=np.random.default_rng(seed)
    phase=float(rng.uniform(0,1));detune=2**(rng.uniform(-2,2)/1200)
    if kind in('kick','snare','hat'):
        noise=rng.standard_normal(n)
        if kind=='kick':
            freq=47+115*np.exp(-t/.019);p=np.cumsum(freq)/SR
            x=np.sin(2*np.pi*p)*np.exp(-t/.11)+.12*noise*np.exp(-t/.004)
            x=np.tanh(1.3*x)*envelope(n,hold,.001,.02)
        elif kind=='snare':
            b,a=signal.butter(2,1400,fs=SR,btype='highpass');noise=signal.lfilter(b,a,noise)
            x=(.52*noise+.32*np.sin(2*np.pi*182*t))*np.exp(-t/.047)*envelope(n,hold,.001,.025)
        else:
            b,a=signal.butter(2,6500,fs=SR,btype='highpass');noise=signal.lfilter(b,a,noise)
            metal=sum(np.sign(np.sin(2*np.pi*q*t))for q in(3181,4367,5939))/3
            x=(.5*noise+.17*metal)*np.exp(-t/.022)*envelope(n,hold,.0007,.014)
    elif kind in('epiano','metal'):
        ratio=2. if kind=='epiano'else 2.713
        index=(1.1+4.2*bright)*np.exp(-t/(.12 if kind=='epiano'else .26))
        # Upper-register notes get a bounded modulation bandwidth.
        index=np.minimum(index,max(.2,(SR*.42/f-1)/ratio))
        x=np.sin(2*np.pi*f*t+index*np.sin(2*np.pi*f*ratio*t))
        x+=.17*np.sin(2*np.pi*f*detune*t+1.2*np.exp(-t/.05)*np.sin(2*np.pi*f*7*t))
        x*=envelope(n,hold,.003,.28,1.4 if kind=='epiano'else .6)
    elif kind in('glass','wood'):
        ratios=(1,2.756,5.404,8.933)if kind=='glass'else(1,3.92,9.8)
        x=np.zeros(n)
        for j,ratio in enumerate(ratios):
            if f*ratio>=SR*.43:continue
            amp=(.32+.68*bright)**j/(1+j*1.8)
            x+=amp*np.sin(2*np.pi*f*ratio*t+phase*j)*np.exp(-t/(1.8/(ratio**.75)if kind=='glass'else .42/(ratio**.5)))
        x*=envelope(n,hold,.002,.18)
    elif kind=='grain':
        # A computed tonal source; overlapping, individually windowed grains.
        bank_t=np.arange(round(.8*SR))/SR
        bank=sum(np.sin(2*np.pi*f*r*bank_t)/k for k,r in enumerate((1,1.5,2,3),1))/2
        x=np.zeros(n);at=0.;ordinal=0
        while at<n/SR:
            i=round(at*SR);j=min(i,n-1)
            length=round((.035+.11*(1-spread[j]))*SR)
            if i>=n:break
            length=min(length,n-i);start=rng.integers(0,max(1,len(bank)-length-1))
            grain=bank[start:start+length]*np.hanning(length)
            if ordinal%5==3:grain=grain[::-1]
            x[i:i+length]+=grain
            at+=1/(18+38*energy[j]+16*opening[j]);ordinal+=1
        x*=envelope(n,hold,.04,.4)*.75
    elif kind in('drone','warm','dark','breath','strings','choir'):
        x=np.zeros(n)
        for h in range(1,10):
            if f*h>=SR*.43:break
            amp=(.35+.65*bright)**(h*.6)/h**1.5
            x+=amp*np.sin(2*np.pi*f*h*t+phase+.11*h*np.sin(2*np.pi*(.13+h*.011)*t))
        x+=.24*np.sin(2*np.pi*f*1.003*t+phase)
        if kind=='breath':x+=.045*rng.standard_normal(n)
        x*=envelope(n,hold,.11 if kind!='drone'else .35,.55)
    elif kind in('acid','berlin','fracture','bass'):
        x=oscillator(f*detune,t,'pulse'if kind=='fracture'else'saw',phase)
        if kind=='berlin':x=.53*x+.47*oscillator(f/1.003,t,'pulse',phase+.2)
        if kind=='bass':
            x=.65*np.sin(2*np.pi*f*t)+.2*np.sin(2*np.pi*f*2*t)+.12*np.sin(2*np.pi*f*3*t)
        cutoff=180+7000*bright**2
        if kind=='acid':cutoff=150+5300*bright**2+2400*np.exp(-t/.13)
        x=moving_lowpass(x,cutoff)
        if kind=='acid':x+=.27*np.sin(2*np.pi*(f*2)*t)*np.exp(-t/.16)*bright
        if kind=='fracture':x=np.sin((1.5+2*energy)*x)
        x*=envelope(n,hold,.004,.12,.42 if kind=='acid'else None)
    else:raise ValueError('Unknown electronic voice '+kind)
    if kind not in('kick','snare','hat'):
        x*=.6+.55*energy
    x*=note['velocity']
    pan=np.clip(note['pan']+.38*body[:,4]+.08*body[:,7],-.93,.93)
    return stereo(x,pan)


def render_electronic(notes,body,n,seed):
    out=np.zeros((n,2),dtype=np.float64)
    for ordinal,note in enumerate(notes):
        start=note['frame']
        tail=.5 if note['voice']not in('drone','warm','dark','strings','breath','choir')else .9
        stop=min(n,start+note['frames']+round(tail*SR))
        if start>=stop:continue
        # Keying by stable event identity, not branch-dependent random consumption.
        from .audio_score import chance
        event_seed=int(chance(seed,note['role'],note['bar'],note['frame'],note['midi'],note['voice'])*2**32)
        gain=.13 if note['role']=='harmony'else .18 if note['role']=='bass'else .26
        if note['role']=='percussion':gain=.5
        out[start:stop]+=gain*electronic(note,body[start:stop],event_seed)
    return out


def finish(stereo_audio,room,bpm):
    """Fixed causal mix finishing. No full-track gain normalization or lookahead."""
    x=stereo_audio.astype(np.float64)
    sos=signal.butter(2,25,fs=SR,btype='highpass',output='sos')
    x=signal.sosfilt(sos,x,axis=0)
    wet=np.zeros_like(x)
    # Sparse early reflections and stable decaying echoes retain distinct attacks.
    for delay,gain,swap in ((.037,.28,True),(.059,.21,False),(60/bpm*.75,.23,True),(60/bpm*1.5,.13,False)):
        d=round(delay*SR)
        if d<len(x):wet[d:]+=gain*x[:-d,::-1]if swap else gain*x[:-d]
    # Additional tapped reflections; fixed kernel, independent of future input.
    taps=((.071,.19),(.089,.16),(.113,.13),(.149,.1),(.197,.07),(.251,.05),(.313,.035),(.409,.02))
    for delay,gain in taps:
        d=round(delay*SR)
        if d<len(x):wet[d:]+=gain*x[:-d,::-1]
    y=x+room*wet
    # A bounded memoryless knee preserves causality and body dynamics.
    y=.86*np.tanh(y/.86)
    fade=min(len(y),round(.55*SR));y[-fade:]*=np.linspace(1,0,fade)[:,None]
    fadein=min(len(y),round(.012*SR));y[:fadein]*=np.linspace(0,1,fadein)[:,None]
    if not np.isfinite(y).all():raise ValueError('Nonfinite rendered PCM')
    return y.astype(np.float32)
