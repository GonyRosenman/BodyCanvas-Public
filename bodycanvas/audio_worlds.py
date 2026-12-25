"""Original musical worlds over a shared source-clock instrument transport."""
from dataclasses import dataclass


@dataclass(frozen=True)
class World:
    id: str
    title: str
    description: str
    voice: str
    bpm: float
    beats: float
    tonic: int
    scale: tuple
    progression: tuple
    motif: tuple
    rhythm: str
    rate: float
    room: float
    gain: float
    pad: str = 'warm'
    swing: float = 0.


MAJOR=(0,2,4,5,7,9,11)
MINOR=(0,2,3,5,7,8,10)
DORIAN=(0,2,3,5,7,9,10)
LYDIAN=(0,2,4,6,7,9,11)
PHRYGIAN=(0,1,3,5,7,8,10)
PENTA=(0,2,4,7,9)

WORLDS=(
    World('glass-orchard','Glass orchard','Inharmonic glass bells, suspended chords and answering droplets.','glass',92,3,50,LYDIAN,(0,1,4,0),(0,4,2,6,1,4),'sparse',.5,.28,.8,'glass'),
    World('wooden-river','Wooden river','Picked waveguide strings with interlocking acoustic patterns.','guitar',108,3,50,DORIAN,(0,3,4,0),(0,2,4,1,3,5),'woven',.5,.14,2.8,'wood'),
    World('silver-breath','Silver breath','A modeled flute sings long lines through a five-beat landscape.','flute',86,5,52,MINOR,(0,5,3,4),(4,3,1,0,2,4),'air',1,.32,3.2,'breath'),
    World('bowed-horizon','Bowed horizon','Bowed-string pressure and evolving, closely voiced harmony.','violin',76,4,55,MINOR,(0,5,3,4),(0,1,4,3,2,0),'cinema',1,.26,.65,'strings'),
    World('earth-pulse','Earth pulse','Modeled membrane strikes, a low wooden voice and cross-rhythmic space.','djembe',112,6,48,PENTA,(0,3,1,0),(0,2,1,4,2,0),'tribal',.5,.14,3.0,'wood'),
    World('electric-nocturne','Electric nocturne','FM electric keys, softly voiced chords and a loose syncopated pocket.','epiano',102,4,46,MAJOR,(0,5,1,4),(2,4,6,3,1,0),'soul',.5,.18,.75,'warm',.16),
    World('acid-seedlings','Acid seedlings','A filtered bass sequence grows accents and answering sparks.','acid',132,4,41,MINOR,(0,0,5,4),(0,0,4,1,0,6,2,0),'acid',.25,.08,.8,'dark'),
    World('berlin-canopy','Berlin canopy','Two analog arpeggiators weave different cycles over a steady transport.','berlin',118,4,45,MINOR,(0,5,3,4),(0,2,4,6,4,2,1),'motor',.25,.23,.55,'warm'),
    World('spectral-choir','Spectral choir','A synthetic formant choir moves between vowels and seven-beat phrases.','choir',68,7,52,PHRYGIAN,(0,1,3,0),(0,4,3,1,2,0),'air',1,.34,1.3,'choir'),
    World('granular-tide','Granular tide','Hann-windowed grains scatter and gather into an iridescent cloud.','grain',88,4,50,MAJOR,(0,4,5,3),(0,2,4,6,3,1),'broken',.5,.32,.65,'glass'),
    World('orbital-drone','Orbital drone','Slow additive spectra, beating partials and a pulse that can stay unheard.','drone',60,4,48,LYDIAN,(0,1,4,0),(0,4,6,2),'air',2,.4,.55,'dark'),
    World('clockwork-loom','Clockwork loom','Wooden modal teeth and interlocking seven-note countercycles.','marimba',124,3.5,47,MINOR,(0,3,5,4),(0,2,4,1,5,3,6),'woven',.25,.12,3.2,'wood'),
    World('neon-metal','Neon metal','Inharmonic FM percussion, bright ratchets and a compact electronic bass.','metal',144,4,42,DORIAN,(0,3,0,4),(0,3,1,6,2,4),'broken',.25,.17,.7,'glass'),
    World('cinematic-chamber','Cinematic chamber','Recorded chamber strings answer a modeled reed above an evolving score.','chamber',78,4,48,MINOR,(0,5,3,4),(0,2,4,3,1,0),'cinema',1,.28,.72,'strings'),
    World('fracture-engine','Fracture engine','Waveshaped electronic stabs, broken drums and deliberately empty bars.','fracture',140,4,38,PHRYGIAN,(0,1,3,0),(0,0,3,1,4,2),'broken',.25,.11,.65,'dark'),
    World('tidal-piano','Tidal piano','Recorded piano attacks, spacious three-beat motifs and a deliberate return.','piano',84,3,45,MAJOR,(0,5,3,4),(0,2,4,1,3,2),'sparse',.5,.24,.78,'glass'),
)

BY_ID={w.id:w for w in WORLDS}


def validate_worlds():
    if len(BY_ID)!=len(WORLDS) or not 10<=len(WORLDS)<=20:
        raise ValueError('World catalogue needs 10–20 unique IDs')
    for w in WORLDS:
        if not 40<=w.bpm<=180 or not 2<=w.beats<=8 or not .125<=w.rate<=2:
            raise ValueError('Invalid musical clock for '+w.id)
        if not w.motif or not w.progression or not 0<=w.room<.6:
            raise ValueError('Incomplete world '+w.id)


validate_worlds()
