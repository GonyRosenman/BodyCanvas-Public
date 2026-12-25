"""A causal symbolic musical director; no language-model calls or audio devices."""
from dataclasses import dataclass,asdict
import hashlib
import math


def chance(seed,*parts):
    data='|'.join(map(str,(seed,*parts))).encode()
    return int.from_bytes(hashlib.blake2s(data,digest_size=8).digest(),'big')/2**64


def degree(w,k):
    octave,i=divmod(int(k),len(w.scale))
    return w.tonic+w.scale[i]+12*octave


def fold(note,low,high):
    while note<low:note+=12
    while note>high:note-=12
    return note


def voiced(pitches,previous,low=48,high=78):
    """Nearest legal octave for each voice; deterministic, explicit pitch classes."""
    result=[]
    for i,pc in enumerate(pitches):
        aim=previous[i]if previous is not None else low+5+i*5
        choices=[x for x in range(low,high+1)if x%12==pc%12 and x not in result]
        if not choices:choices=[fold(pc,low,high)]
        result.append(min(choices,key=lambda x:(abs(x-aim),x)))
    return tuple(result)


@dataclass(frozen=True)
class Note:
    frame:int
    frames:int
    midi:int
    velocity:float
    role:str
    voice:str
    pan:float
    bar:int
    decided_frame:int

    def validate(self,sr=48000):
        if type(self.frame)is not int or self.frame<0 or type(self.frames)is not int or self.frames<1:
            raise ValueError('Note needs nonnegative integer onset and positive duration')
        if type(self.midi)is not int or not 0<=self.midi<=127:
            raise ValueError('Invalid MIDI pitch')
        if not all(math.isfinite(x)for x in (self.velocity,self.pan))or not 0<self.velocity<=1 or not -1<=self.pan<=1:
            raise ValueError('Invalid note expression')
        if not 0<=self.decided_frame<=self.frame:raise ValueError('Future musical decision')


def make_score(world,motion,duration=45.,sr=48000,seed=72,director=True):
    """Commit each bar from past observations; continuous expression stays separate."""
    notes=[];bars=[];t=0.;beat=0.;bar=0;previous=None;state='air';active_bars=0
    motif=tuple(world.motif);variation=0;chord_cursor=0
    def note(at,seconds,midi,velocity,role,voice,pan,decision):
        if at>=duration-.45:return
        frame=round(at*sr)
        n=Note(frame,max(1,round(seconds*sr)),int(midi),float(velocity),role,voice,float(pan),bar,round(decision*sr))
        n.validate(sr);notes.append(n)
    while t<duration-.45:
        body=motion.mean(t,2.5);energy=body['energy'];opening=body['opening']
        supported=bool(motion.available[min(len(motion.available)-1,int(t*motion.rate)),0])
        old=state
        if director:
            if bar==0:state='air';reason='introduce the home motif and leave percussion space'
            elif active_bars>=3 or (bar%7==5):
                state='air';reason='subtract percussion after accumulated activity; keep transport and melodic memory'
            elif not supported:
                state='pulse'if state!='air'else'air';reason='movement unavailable: maintain musical continuity without a stillness inference'
            elif energy>.53 or (energy>.34 and body['height']>.6):
                state='lift';reason='observed movement supports a denser response'
            elif energy<.16 and opening<.45 and state!='air':
                state='air';reason='measured small movement: leave space for sustained expression'
            elif state=='air':
                state='pulse';reason='answer with a restrained pulse after space'
            else:
                state='weave';reason='develop the established motif with a countervoice'
            active_bars=0 if state=='air'else active_bars+1
            if bar and bar%2==0:
                chord_cursor+=1
                variation=(variation+1+(energy>.55))%5
            if bar%8==0:variation=0
        else:
            state='pulse';reason='director-held comparison: repeat the original motif and harmony'
        bpm=world.bpm*(1+(max(-.06,min(.06,(energy-.3)*.14))if director else 0))
        seconds_per_beat=60/bpm;span=world.beats*seconds_per_beat
        root=world.progression[chord_cursor%len(world.progression)]if director else world.progression[0]
        chord=[degree(world,root+d)for d in (0,2,4,6)]
        chord=voiced(chord,previous,48,78);previous=chord
        # Recognizable operations on a home cell; no unrelated random note cloud.
        cell=motif
        action=('return','sequence','reverse','invert','stretch')[variation]
        if variation==1:cell=tuple(x+1 for x in motif)
        elif variation==2:cell=tuple(reversed(motif))
        elif variation==3:cell=tuple(motif[0]-(x-motif[0])for x in motif)
        elif variation==4:cell=tuple(x for x in motif for _ in (0,1))
        density={'air':.32,'pulse':.53,'weave':.76,'lift':.94}[state]
        bars.append({'bar':bar,'start':t,'end':t+span,'beatStart':beat,'beats':world.beats,'bpm':bpm,
            'state':state,'previousState':old,'percussion':state!='air','motifAction':action,
            'motif':list(cell),'harmony':list(chord),'reason':reason,'body':body,'movementAvailable':supported,
            'decisionSourceTimeCutoff':motion.source.get('sourceOrigin',0)+t,'directorKind':'stateful symbolic policy'if director else'held',
            'note':'clock continues independently of percussion; decisions use past movement only'})
        for i,p in enumerate(chord[:3]):
            note(t,.92*span,p,.21 if world.voice not in('drone','choir')else .13,'harmony',world.pad,(-.58,0,.58)[i],t)
        # Bass can be sparse, syncopated, or absent; the transport never depends on it.
        if state!='air' or world.rhythm in('motor','acid'):
            for b in (0.,world.beats/2):
                note(t+b*seconds_per_beat,.52*seconds_per_beat,fold(degree(world,root),29,47),.48,'bass','bass',-.08,t)
        steps=math.ceil(world.beats/world.rate)
        for step in range(steps):
            b=step*world.rate
            if b>=world.beats:continue
            # Stable position ranks: increasing density adds notes without moving retained ones.
            rank=0. if step%4==0 else .28 if step%2==0 else .57+.34*chance(seed,world.id,'density',bar,step)
            if rank>density:continue
            swing=world.swing*world.rate/3 if step%2 else 0
            at=t+(b+swing)*seconds_per_beat
            value=cell[(bar*steps+step)%len(cell)]+root
            midi=degree(world,value)
            if world.voice in('guitar','flute','violin','choir','marimba','chamber'):midi=fold(midi+12,52,81)
            elif world.voice=='djembe':midi=36+(step%3)*2
            elif world.voice in('acid','fracture'):midi=fold(midi,33,60)
            else:midi=fold(midi+12,48,88)
            length=world.rate*seconds_per_beat*(1.5 if world.rhythm in('air','cinema')else .72)
            if world.voice in('flute','violin','choir','chamber','drone'):length=max(length,.65*seconds_per_beat)
            velocity=(.55+.2*(step%4==0))*(.91+.15*chance(seed,world.id,'vel',bar,step))
            pan=-.3 if step%2==0 else .3
            note(at,length,midi,velocity,'melody',world.voice,pan,t)
            if state in('weave','lift') and world.id in('berlin-canopy','clockwork-loom'):
                # Independent ordered subset and rate; does not restart when drum state changes.
                p=fold(degree(world,root+motif[(bar*5+step*2)%len(motif)])+24,60,88)
                note(at+world.rate*seconds_per_beat*.48,length*.65,p,.42,'counter',
                     'berlin'if world.voice=='berlin'else'glass',-pan*.9,t)
            if state=='lift'and world.rhythm in('acid','broken')and step%4==3:
                note(at+min(.065,world.rate*seconds_per_beat/3),length*.38,midi,.46,'ornament',world.voice,-pan,t)
        if state!='air':
            subdivisions=round(world.beats*4)
            for k in range(subdivisions):
                b=k/4;at=t+b*seconds_per_beat
                if world.rhythm in('motor','acid'):
                    kick=k%4==0;snare=k%8==4;hat=k%2==1
                elif world.rhythm=='broken':
                    kick=k%16 in(0,6,11);snare=k%16 in(4,12);hat=k%2==0
                elif world.rhythm=='tribal':
                    kick=k%6==0;snare=k%12==8;hat=k%3==2
                elif world.rhythm=='soul':
                    kick=k%16 in(0,7,10);snare=k%8==4;hat=k%2==0
                else:
                    kick=k==0;snare=k==round(world.beats*2);hat=k%4==2
                if state=='pulse':snare=False;hat=hat and k%4==2
                if kick:note(at,.32,36,.7,'percussion','kick',0.,t)
                if snare:note(at,.18,38,.45,'percussion','snare',.12,t)
                if hat:note(at,.075,42,.18 if state=='pulse'else .27,'percussion','hat',-.32,t)
        # Time advances even when the bar creates no percussion events.
        t+=span;beat+=world.beats;bar+=1
    notes.sort(key=lambda n:(n.frame,n.role,n.midi))
    return {'schema':'bodycanvas.audio-score/1','world':world.id,'duration':duration,'sampleRate':sr,
        'seed':seed,'director':director,'directorKind':'stateful symbolic policy; not a running language model',
        'bars':bars,'notes':[asdict(n)for n in notes]}
