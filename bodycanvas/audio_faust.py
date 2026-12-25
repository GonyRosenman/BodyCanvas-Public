"""Qualified installed DawDreamer 0.8.3 physical instruments; offline CPU only."""
import numpy as np
from .audio_dsp import SR,stereo

PHYSICAL={
    'guitar':'guitar_ui_MIDI',
    'flute':'flute_ui_MIDI',
    'violin':'violin_ui_MIDI',
    'marimba':'marimba_ui_MIDI',
    'djembe':'djembe_ui_MIDI',
    'choir':'SFFormantModelFofSmooth_ui_MIDI',
    'clarinet':'clarinet_ui_MIDI',
}


VOICE_BUDGET={'guitar':16,'flute':8,'violin':8,'marimba':24,'djembe':16,'choir':8,'clarinet':8}


def voice_budget(kind,notes):
    # Count the actual committed held/releasing notes; fast patterns exceed8.
    events=[]
    for note in notes:
        events.extend(((note['frame'],1),(note['frame']+note['frames']+2*SR,-1)))
    active=peak=0
    for _,change in sorted(events):active+=change;peak=max(peak,active)
    # Fixed per-instrument allocation: future notes cannot change earlier gain
    # or voice summation. Inspect the score only to reject budget overflow.
    voices=VOICE_BUDGET[kind]
    if peak>voices:raise ValueError('Physical score exceeds its declared voice budget')
    return voices


def physical(kind,notes,body,n):
    import dawdreamer as daw
    function=PHYSICAL[kind]
    engine=daw.RenderEngine(SR,128)
    proc=engine.make_faust_processor('body_'+kind)
    voices=voice_budget(kind,notes)
    proc.num_voices=voices;proc.group_voices=True;proc.release_length=2.
    code=f'declare name "BodyCanvas_{kind}"; process = pm.{function} <: _,_; effect = _,_;'
    proc.set_dsp_string(code)
    if not proc.compile():raise RuntimeError('Physical instrument did not compile: '+kind)
    desc=proc.get_parameters_description();applied=[]
    energy,opening,height,spread=body[:,:4].T
    for parameter in desc:
        label=parameter['label'];target=None
        if label=='outGain':target=.2*(.7+.6*energy)
        elif label=='vibratoGain':target=np.full(n,.11)
        elif kind=='marimba':
            if label=='strikeCutOff':target=1200+8200*(.4*opening+.6*energy)
            elif label=='strikeSharpness':target=.2+.8*spread
            elif label=='strikePosition':target=np.full(n,1.)
        elif kind=='guitar'and label=='pluckPosition':target=.22+.48*spread
        elif kind=='flute'and label=='mouthPosition':target=.28+.35*opening
        elif kind=='violin':
            if label=='pressure':target=.3+.29*energy
            elif label=='position':target=.48+.25*spread
        elif kind=='djembe':
            if label=='strikeSharpness':target=.2+1.2*energy
            elif label=='strikePosition':target=.15+.7*opening
        elif kind=='choir':
            if label=='vowel':target=np.clip(.2+2.8*opening+1.1*body[:,6],0,4)
            elif label=='voiceType':target=np.full(n,4.)
        elif kind=='clarinet'and label=='reedStiffness':target=.22+.35*opening
        if target is not None:
            target=np.asarray(np.clip(target,parameter['min'],parameter['max']),dtype=np.float32)
            if not np.isfinite(target).all():raise ValueError('Nonfinite instrument automation')
            if not proc.set_automation(parameter['name'],target):raise RuntimeError('Automation refused '+label)
            applied.append({'label':label,'min':float(target.min()),'max':float(target.max()),'address':parameter['name']})
    for note in notes:
        if not 0<=note['midi']<=127 or not 0<note['velocity']<=1:raise ValueError('Invalid MIDI event')
        proc.add_midi_note(note['midi'],max(1,min(127,round(note['velocity']*108))),
            note['frame']/SR,note['frames']/SR)
    if not engine.load_graph([(proc,[])]):raise RuntimeError('Physical graph rejected')
    if not engine.render(n/SR):raise RuntimeError('Physical render rejected')
    audio=engine.get_audio().T
    if audio.shape!=(n,2)or not np.isfinite(audio).all():raise RuntimeError('Invalid physical PCM')
    mono=audio.mean(axis=1)
    result=stereo(mono,np.clip(.42*body[:,4]+.1*body[:,7],-.9,.9))
    return result,{'kind':kind,'function':function,'code':code,'parameters':applied,
        'midiNotes':len(notes),'channels':2,'frames':n,'processingBlock':128,'sampleRate':SR,'polyphony':voices,
        'neuralModelsUsed':[],'backend':'DawDreamer0.8.3/Faust physical DSP; CPU offline'}
