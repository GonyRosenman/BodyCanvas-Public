"""Small pinned CC0 acoustic sample voices; body controls act during each note."""
import json
import math
from pathlib import Path
import hashlib
import numpy as np
from scipy import signal
import soundfile as sf
from .recording import native_path
from .audio_dsp import SR,hz,envelope,stereo,moving_lowpass


class Samples:
    def __init__(self,manifest):
        self.manifest=json.loads(native_path(manifest).read_text());self.bank={};self.audit=[]
        for row in self.manifest['samples']:
            path=native_path(row['file'])
            if hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:raise ValueError('Acoustic sample changed')
            audio,sr=sf.read(path,always_2d=True,dtype='float64')
            audio=audio.mean(axis=1)
            if sr!=SR:
                divisor=math.gcd(sr,SR);audio=signal.resample_poly(audio,SR//divisor,sr//divisor)
            # Static asset preparation is independent of all movement recordings.
            threshold=max(1e-6,float(np.max(abs(audio)))*.001)
            found=np.flatnonzero(abs(audio)>threshold)
            trim=max(0,int(found[0])-round(.003*SR))if len(found)else 0
            audio=audio[trim:]
            expected=hz(row['midi']);seg=audio[min(len(audio)//5,round(.15*SR)):min(len(audio),round(1.15*SR))]
            spectrum=abs(np.fft.rfft(seg*np.hanning(len(seg)),n=SR*4));freq=np.fft.rfftfreq(SR*4,1/SR)
            region=np.flatnonzero((freq>expected*.94)&(freq<expected*1.06))
            peak=float(freq[region[np.argmax(spectrum[region])]])
            row={**row,'sampleRate':SR,'trimmedLeadingFrames':trim,'nominalFundamentalHz':expected,
                 'localPeakNearNominalHz':peak,'peakCentsFromNominal':1200*math.log2(peak/expected)}
            if abs(row['peakCentsFromNominal'])>35:
                raise ValueError('Acoustic sample pitch needs investigation: '+str(path))
            self.audit.append(row);self.bank.setdefault(row['kind'],[]).append((row['midi'],audio))

    def render(self,kind,notes,body,n):
        out=np.zeros((n,2));bank=self.bank[kind]
        for note in notes:
            start=note['frame'];stop=min(n,start+note['frames']+round(.65*SR))
            if stop<=start:continue
            root,data=min(bank,key=lambda item:abs(item[0]-note['midi']))
            count=stop-start;ratio=2**((note['midi']-root)/12)
            positions=np.arange(count)*ratio
            x=np.interp(positions,np.arange(len(data)),data,left=0,right=0)
            b=body[start:stop];brightness=np.clip(.2+.45*b[:,1]+.4*b[:,0],0,1)
            x=moving_lowpass(x,1100+10000*brightness**2)
            x*=envelope(count,note['frames']/SR,.004 if kind=='piano'else .07,.28 if kind=='piano'else .4)
            x*=note['velocity']*(.48+.7*b[:,0])
            pan=np.clip(note['pan']+.38*b[:,4],-.9,.9)
            out[start:stop]+=.8*stereo(x,pan)
        return out
