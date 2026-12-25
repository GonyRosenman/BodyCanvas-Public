"""Sixteen original starting worlds, developed by the shared musical actors.

These are authored demo cues, never participant speech or inferred emotion.
All six original 90-second source tapes recur across the sixteen trajectories.
"""
from __future__ import annotations

from copy import deepcopy
from .contract import PALETTES, STEMS
from .journeys import initial_phrase, narrative
from .phrase import validate_phrase


def _cell(degrees, beats, accents):
    return [dict(degree=d, beats=float(b), accent=i in accents)
            for i, (d, b) in enumerate(zip(degrees, beats))]


def _piece(identity, title, source, bpm, meter, tonic, mode, node, texture,
           upper, bass, a, b, palette, seed, gains):
    # Global role calibration after the first actual90s pilot: the original
    # authored ratios compounded the synth's own trims and buried material/FX.
    # These fixed gains are selected before each performance, never measured
    # from future samples or normalized separately per recording.
    reference=(.52,.16,.24,.07,.16,.17,.12)
    calibration=(1.,1.,.8,1.8,.75,2.2,2.8)
    bounds=((.65,1.2),(.7,1.3),(.5,1.05),(.9,2.6),(.4,1.15),(1.,2.8),(1.6,3.4))
    gains=[max(lo,min(hi,g/r*c))for g,r,c,(lo,hi)in zip(gains,reference,calibration,bounds)]
    return dict(id=identity, title=title, sourceId=source, duration=90,
                bpm=float(bpm), beatsPerBar=meter, tonicMidi=tonic, mode=mode,
                initialNode=node, initialTexture=list(texture), upperRange=list(upper),
                bassRange=list(bass), motifA=_cell(*a), motifB=_cell(*b),
                palette=list(palette),
                phraseInitial=initial_phrase(identity), narrative=narrative(identity),
                seed=seed, baseGains=dict(zip(STEMS, gains)))


_PIECES = [
    _piece('tidal-glass', 'Tidal Glass', 1, 72, 4, 48, 'major', 'home',
           (.24, .52, .72, .15, .18, .36), (48, 79), (29, 45),
           ((0, 2, 4, 3, 1), (.5, .5, 1, .5, 1.5), (0, 2)),
           ((4, 3, 1, 2, 0), (1, .5, .5, 1, 1), (0, 4)),
           ('warm', 'glass', 'bowed'),
           1001, (.52, .16, .24, .07, .16, .17, .12)),
    _piece('copper-orbit', 'Copper Orbit', 2, 112, 7, 50, 'dorian', 'lift',
           (.63, .63, .28, .54, .37, .71), (50, 82), (31, 47),
           ((0, 0, 3, 4, 2, 1, 4), (.5, .5, .5, 1, .5, .5, 1), (0, 3, 6)),
           ((4, 5, 3, 1, 2, 0), (.5, .5, 1, .5, .5, 1.5), (0, 2, 5)),
           ('metal', 'electric', 'plucked'),
           1002, (.45, .20, .27, .13, .23, .10, .12)),
    _piece('reed-lantern', 'Reed Lantern', 3, 61, 3, 53, 'minor', 'home',
           (.18, .31, .54, .34, .44, .18), (45, 74), (29, 44),
           ((0, 1, 4, 2), (1, .5, .5, 1), (0, 3)),
           ((2, 4, 3, 1, 0), (.5, .5, 1, .5, .5), (2, 4)),
           ('reed', 'bowed', 'warm'),
           1003, (.57, .14, .23, .08, .10, .16, .10)),
    _piece('paper-constellation', 'Paper Constellation', 4, 94, 5, 55, 'lydian', 'orbit',
           (.37, .78, .65, .19, .26, .52), (55, 86), (31, 48),
           ((0, 3, 4, 6, 2, 1), (.5, 1, .5, .5, 1, 1.5), (0, 3, 5)),
           ((6, 4, 3, 1, 2), (1, .5, 1, 1, 1.5), (0, 2, 4)),
           ('glass', 'plucked', 'choir'),
           1004, (.49, .17, .20, .09, .15, .18, .12)),
    _piece('velvet-faultline', 'Velvet Faultline', 5, 82, 4, 49, 'phrygian', 'relative',
           (.42, .27, .42, .58, .69, .33), (45, 77), (25, 42),
           ((0, 1, 0, 4, 3), (1, .5, .5, 1.5, .5), (0, 3)),
           ((3, 4, 1, 0), (1.5, .5, 1, 1), (0, 2)),
           ('bowed', 'electric', 'reed'),
           1005, (.56, .15, .27, .11, .18, .13, .11)),
    _piece('rain-clock', 'Rain Clock', 6, 126, 3.5, 52, 'mixolydian', 'suspension',
           (.74, .60, .31, .33, .30, .83), (52, 84), (28, 45),
           ((0, 2, 1, 4, 2, 0), (.25, .25, .5, .5, .75, 1.25), (0, 3, 5)),
           ((4, 2, 5, 3, 1, 0, 2), (.5, .25, .25, .5, .5, .5, 1), (0, 3, 6)),
           ('plucked', 'glass', 'electric'),
           1006, (.43, .19, .26, .09, .26, .11, .13)),
    _piece('blue-rooms', 'Blue Rooms', 1, 58, 6, 46, 'dorian', 'home',
           (.12, .25, .84, .22, .29, .16), (46, 76), (22, 39),
           ((0, 4, 3), (2, 1, 3), (0, 2)),
           ((3, 2, 4, 1), (1, 2, 1, 2), (0, 3)),
           ('choir', 'bowed', 'warm'),
           1007, (.60, .12, .25, .06, .08, .20, .09)),
    _piece('kinetic-moss', 'Kinetic Moss', 2, 103, 5, 57, 'minor', 'preparation',
           (.58, .42, .39, .70, .55, .64), (48, 80), (29, 46),
           ((0, 2, 3, 2, 5, 1), (.5, .5, .5, .5, 1, 2), (0, 4)),
           ((5, 3, 4, 2, 0), (.75, .25, 1, 1, 2), (0, 2, 4)),
           ('plucked', 'reed', 'bowed'),
           1008, (.50, .18, .27, .13, .21, .12, .12)),
    _piece('silver-estuary', 'Silver Estuary', 3, 76, 7, 51, 'major', 'lift',
           (.28, .71, .73, .25, .21, .40), (51, 83), (27, 44),
           ((0, 4, 2, 5, 3, 1, 0), (1, .5, 1, .5, 1, 1, 2), (0, 3, 6)),
           ((4, 3, 5, 2, 1, 0), (1.5, .5, 1, 1, 1, 2), (0, 2, 5)),
           ('glass', 'choir', 'warm'),
           1009, (.54, .14, .24, .07, .13, .19, .11)),
    _piece('ember-telegraph', 'Ember Telegraph', 4, 138, 4, 54, 'mixolydian', 'arrival',
           (.82, .58, .24, .48, .41, .91), (54, 86), (30, 47),
           ((0, 0, 4, 2, 1, 2, 0), (.25, .25, .5, .5, .5, .5, 1.5), (0, 2, 6)),
           ((4, 5, 2, 4, 1, 0), (.5, .5, .25, .25, 1, 1.5), (0, 3, 5)),
           ('electric', 'metal', 'plucked'),
           1010, (.43, .20, .28, .12, .27, .09, .14)),
    _piece('hollow-cedar', 'Hollow Cedar', 5, 66, 3, 47, 'phrygian', 'home',
           (.21, .22, .57, .64, .60, .25), (43, 73), (23, 40),
           ((0, 1, 3, 1), (1, .5, .5, 1), (0, 2)),
           ((3, 4, 2, 1, 0), (.5, .5, .5, .5, 1), (0, 4)),
           ('reed', 'bowed', 'plucked'),
           1011, (.59, .14, .25, .10, .12, .16, .10)),
    _piece('aurora-thread', 'Aurora Thread', 6, 88, 6, 59, 'lydian', 'home',
           (.34, .86, .80, .14, .22, .49), (57, 88), (35, 52),
           ((0, 3, 6, 4, 2), (1, .5, .5, 2, 2), (0, 2, 4)),
           ((6, 4, 5, 3, 1, 2), (1, 1, .5, .5, 1, 2), (0, 3, 5)),
           ('choir', 'glass', 'bowed'),
           1012, (.53, .14, .22, .06, .13, .21, .12)),
    _piece('amber-stair', 'Amber Stair', 1, 118, 3.5, 56, 'dorian', 'relative',
           (.66, .51, .35, .42, .31, .76), (52, 83), (32, 49),
           ((0, 1, 3, 4, 2), (.5, .5, .75, .75, 1), (0, 3)),
           ((4, 2, 3, 1, 0, 2), (.5, .25, .25, 1, 1, .5), (0, 3, 5)),
           ('warm', 'plucked', 'electric'),
           1013, (.49, .18, .26, .09, .23, .12, .12)),
    _piece('night-ferry', 'Night Ferry', 2, 54, 4, 45, 'minor', 'shadow',
           (.10, .29, .88, .27, .48, .14), (43, 74), (21, 38),
           ((0, 2, 1, 4), (1.5, .5, 1, 1), (0, 3)),
           ((4, 3, 1), (2, 1, 1), (0, 2)),
           ('bowed', 'choir', 'warm'),
           1014, (.61, .12, .26, .06, .07, .21, .10)),
    _piece('ceramic-weather', 'Ceramic Weather', 3, 99, 5, 58, 'mixolydian', 'preparation',
           (.49, .67, .48, .61, .36, .58), (53, 85), (29, 46),
           ((0, 4, 1, 3, 2, 0), (.75, .25, 1, .5, .5, 2), (0, 2, 5)),
           ((3, 5, 4, 2, 1), (.5, .5, 1, 1, 2), (0, 2, 4)),
           ('plucked', 'glass', 'reed'),
           1015, (.51, .17, .25, .12, .19, .15, .12)),
    _piece('violet-engine', 'Violet Engine', 4, 146, 7, 48, 'minor', 'suspension',
           (.87, .48, .32, .59, .73, .94), (48, 80), (24, 41),
           ((0, 3, 2, 4, 1, 2, 0), (.5, .5, 1, .5, .5, 1, 3), (0, 3, 6)),
           ((4, 6, 3, 5, 2, 1, 0), (.5, .5, .5, .5, 1, 1, 3), (0, 4, 6)),
           ('electric', 'bowed', 'metal'),
           1016, (.48, .19, .28, .12, .26, .11, .14)),
]


def _validate(piece):
    """Fail early on authored data errors before launching any native instrument."""
    if (piece['mode'] not in ('major', 'lydian', 'minor', 'dorian', 'phrygian', 'mixolydian')
            or not 50 <= piece['bpm'] <= 150
            or piece['beatsPerBar'] not in (3, 3.5, 4, 5, 6, 7)
            or piece['sourceId'] not in range(1, 7) or piece['duration'] != 90):
        raise ValueError('invalid authored piece transport')
    if len(piece['palette']) not in (2, 3) or any(p not in PALETTES for p in piece['palette']):
        raise ValueError('invalid authored palette')
    if len(piece['initialTexture']) != 6 or any(not 0 <= x <= 1 for x in piece['initialTexture']):
        raise ValueError('invalid authored texture')
    for key in ('motifA', 'motifB'):
        if not 3 <= len(piece[key]) <= 7 or any(s['beats'] <= 0 for s in piece[key]):
            raise ValueError('invalid authored motif')
    if set(piece['baseGains']) != set(STEMS):
        raise ValueError('invalid authored stem gains')
    validate_phrase(piece['phraseInitial'])
    if (len(piece['narrative']) != 4
            or [cue['atSeconds'] for cue in piece['narrative']] != [0., 22.5, 45., 67.5]
            or any(cue['origin'] != 'authored-demo' or not cue['text'] or not cue['stageGoal']
                   for cue in piece['narrative'])):
        raise ValueError('invalid authored journey cues')
    return piece


PIECES = {piece['id']: _validate(piece) for piece in _PIECES}


def get_piece(identity):
    """Return an independent JSON-compatible spec; no caller mutates the bank."""
    if identity not in PIECES:
        raise ValueError(f'unknown soundscape piece: {identity}')
    return deepcopy(PIECES[identity])


def list_pieces():
    return [get_piece(identity) for identity in PIECES]
