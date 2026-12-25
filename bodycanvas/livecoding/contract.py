"""An optional score and optional, removable director-authored relationships."""
from copy import deepcopy
import re
from ..instrument190.patch import SOURCES,SOURCE_MEANINGS
from ..instrument190.features import EVENT_PHASES,EVENT_MEANINGS
from ..soundscape.delta import check

CHORDS=('Dm9','Bb^7','F^7','Cadd9','Gm9','Am7','Dsus2')
LANES=('pad','keys','bass','arp')
TARGETS={f'{lane}.{name}': bounds for lane in LANES for name,bounds in {
 'cutoff':(250.,6500.,1800.),'pan':(-.75,.75,0.),'resonance':(.35,5.,.6),
 'ripple_rate':(.25,18.,2.),'ripple_depth':(0.,.8,0.),'gain':(.1,1.,1.)}.items()}
for _lane in LANES:TARGETS[f'{_lane}.echo_send']=(0.,1.,1. if _lane in ('keys','arp')else 0.)
TARGETS.update({'fx.echo_feedback':(0.,.55,.27),'fx.echo_tone':(500.,7000.,2600.)})
TARGETS.update({'arp.speed':(.5,4.,1.),'keys.degree':(0.,3.,0.)})
TARGETS.update({'pad.glide':(0.,1.2,.3),'pad.detune':(0.,8.,0.)})
TARGETS.update({'pad.center':(48.,72.,60.),'pad.spread':(12.,30.,18.)})
TARGETS['coupling.depth']=(0.,1.,0.)
for _lane in ('keys','arp'):
 TARGETS.update({f'{_lane}.index':(0.,2.,.5),f'{_lane}.bend':(-2.,2.,0.),f'{_lane}.drive':(0.,1.,.15)})
TRAJECTORY_TARGETS=tuple(f'{lane}.{name}'for lane in LANES for name in ('cutoff','pan','resonance','echo_send','ripple_rate','ripple_depth','gain'))+('fx.echo_feedback','fx.echo_tone','pad.detune')+tuple(f'{lane}.{name}'for lane in ('keys','arp')for name in ('index','bend','drive'))
VOICING_REGISTERS={'low':[36,72],'middle':[43,79],'high':[48,84]}
VOICING_WEIGHTS={'retain':dict(movement=1.,center=.8,spread=.4,crowding=.6,crossings=6.,lostCommon=2.),
                 'reshape':dict(movement=.25,center=2.,spread=1.,crowding=.6,crossings=6.,lostCommon=0.)}
CONDITIONS={kind:[p for p in phases if p!='lost']for kind,phases in EVENT_PHASES.items()}
def obj(p):return dict(type='object',properties=p,required=list(p),additionalProperties=False)
def num(a,b):return dict(type='number',minimum=a,maximum=b)
def enum(xs):
 values=list(xs)
 return dict(type='integer'if all(type(x)is int for x in values)else'string',enum=values)
def text(n=160):return dict(type='string',maxLength=n)
def score_schema():
 base=dict(tempo=num(64,104),chords=dict(type='array',items=enum(CHORDS),minItems=4,maxItems=8),
  chordCycles=enum([1,2,4]),motif=text(),arp=text(),bass=text(),variation=enum(['reverse','rotate','answer']),
  padLevel=num(.01,.08),keysLevel=num(.015,.16),bassLevel=num(.025,.18),arpLevel=num(0,.10))
 rate=dict(keysRate=dict(type='number',enum=[.5,1,2,4]));center=dict(keysCenter=num(60,78))
 return dict(anyOf=[obj(base),obj(dict(**base,**rate)),obj(dict(**base,**center)),obj(dict(**base,**rate,**center))])
def instrument_schema():
 base=dict(voice=enum(['legacy','reed']),articulation=enum(['sustain','pluck']),color=num(0,1),index=num(0,2),drive=num(0,1),glide=num(0,.3),release=num(.08,1.2))
 return dict(anyOf=[obj(base),obj(dict(**base,spectrum=obj(dict(carrier=enum(['sine','triangle','sawtooth']),ratio=dict(type='number',enum=[.5,1,2,3,4])))))])
def binding_schema():
 lo=min(v[0]for v in TARGETS.values());hi=max(v[1]for v in TARGETS.values())
 return obj(dict(id=text(48),source=enum(SOURCES),target=enum(TARGETS),low=num(lo,hi),high=num(lo,hi),
                 curve=enum(['linear','square','sqrt']),slew=num(.008,.25)))
def event_schema():
 base=dict(id=text(48),condition=enum(CONDITIONS),phase=enum(sorted({p for ps in CONDITIONS.values()for p in ps})),
                 lane=enum(LANES),pattern=text(80),duration=num(.12,1.2),strength=num(.1,1.))
 placed=dict(base,lane=enum(['keys','arp']),placement=obj(dict(center=num(48,84),low=num(48,84),high=num(60,89),stream=text(48))))
 return dict(anyOf=[obj(base),obj(placed)])
def voicing_schema():return obj(dict(kind=enum(['adaptive']),center=num(48,72),spread=num(12,30),register=enum(VOICING_REGISTERS),continuity=enum(VOICING_WEIGHTS)))
def coupling_schema():return obj(dict(enabled=dict(type='boolean'),lane=enum(['keys','arp']),degrees=dict(type='array',items=enum([0,1,2,3]),minItems=2,maxItems=7),stepCycles=dict(type='number',enum=[.25,.5,1,2]),depth=num(0,1)))
def trajectory_schema():return obj(dict(id=text(48),durationSeconds=num(2,20),tracks=dict(type='array',minItems=1,maxItems=4,items=obj(dict(target=enum(TRAJECTORY_TARGETS),knots=dict(type='array',minItems=2,maxItems=5,items=obj(dict(atFraction=num(0,1),low=num(0,1),high=num(0,1)))))))))
def arm_schema():return obj(dict(id=text(48),condition=enum(CONDITIONS),phase=enum(sorted({p for ps in CONDITIONS.values()for p in ps})),expiresAfterSeconds=num(2,20),trajectory=trajectory_schema()))
def trajectory_check(settings):
 check(settings,trajectory_schema())
 if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,47}',settings['id']):raise ValueError('trajectory_id')
 if len({t['target']for t in settings['tracks']})!=len(settings['tracks']):raise ValueError('duplicate_trajectory_target')
 for track in settings['tracks']:
  knots=track['knots']
  if knots[0]!=dict(atFraction=0,low=0,high=1)or knots[-1]!=dict(atFraction=1,low=0,high=1):raise ValueError('trajectory_identity_endpoints')
  if any(a['atFraction']>=b['atFraction']for a,b in zip(knots,knots[1:]))or any(k['low']>k['high']for k in knots):raise ValueError('trajectory_knot_order')
def pad_schema():
 base=dict(mode=enum(['block','ensemble','silent']),glide=num(0,1.2),detune=num(0,8))
 return dict(anyOf=[obj(base),obj(dict(**base,voicing=voicing_schema()))])
def schema(snapshot):
 ops=[obj(dict(op=enum(['score']),score=score_schema())),obj(dict(op=enum(['bind']),binding=binding_schema())),
      obj(dict(op=enum(['unbind']),id=text(48))),obj(dict(op=enum(['event']),binding=event_schema())),
      obj(dict(op=enum(['remove_event']),id=text(48))),obj(dict(op=enum(['pad']),settings=pad_schema())),obj(dict(op=enum(['couple']),settings=coupling_schema())),obj(dict(op=enum(['instrument']),lane=enum(['keys','arp']),settings=instrument_schema())),obj(dict(op=enum(['trajectory']),settings=trajectory_schema())),obj(dict(op=enum(['cancel_trajectory']),id=text(48))),obj(dict(op=enum(['arm_trajectory']),binding=arm_schema())),obj(dict(op=enum(['cancel_arm']),id=text(48)))]
 return obj(dict(schema=enum(['bodycanvas.livecoding-decision/1']),sessionId=text(120),requestId=text(80),
  cutoffSample=dict(type='integer',minimum=0),sceneRevision=text(80),
  edits=dict(type='array',maxItems=16,items=dict(anyOf=ops)),rationale=text(700),nextMemory=text(700)))
def pattern(value):
 # This is notation data, never JavaScript. The actual Strudel parser still
 # compiles and bounds its expansion before a transaction can become active.
 if not value or not re.fullmatch(r'[0-6~\s\[\]<>]+',value):raise ValueError('invalid_degree_notation')
 if re.search(r'[0-6][0-6]',value):raise ValueError('single_digit_degrees')
 depth=0
 for c in value:
  depth+=1 if c in '[<' else -1 if c in ']>' else 0
  if depth<0 or depth>3:raise ValueError('notation_depth')
 if depth or len(re.findall(r'[0-6~]',value))>48:raise ValueError('notation_size')
 return value
def compile_edits(edits,current):
 state=deepcopy(current);actions=[]
 for edit in edits:
  op=edit['op']
  if op=='score':
   score=deepcopy(edit['score'])
   for key in ('motif','arp','bass'):pattern(score[key])
   if state['score']is not None and score['tempo']!=state['score']['tempo']:raise ValueError('keep_session_tempo')
   state['score']=score
  elif op in ('bind','event'):
   b=deepcopy(edit['binding'])
   if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,47}',b['id']):raise ValueError('binding_id')
   if op=='bind':
    lo,hi,_=TARGETS[b['target']]
    if not(lo<=b['low']<=hi and lo<=b['high']<=hi):raise ValueError('binding_range')
    state['bindings']=[x for x in state['bindings']if x['id']!=b['id'] and x['target']!=b['target']]+[b]
   else:
    if b['phase']not in CONDITIONS[b['condition']]:raise ValueError('condition_phase')
    check(b,event_schema())
    if 'placement'in b:
     p=b['placement']
     if not(p['low']<p['high']and p['low']<=p['center']<=p['high'])or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,47}',p['stream']):raise ValueError('event_placement')
    pattern(b['pattern']);state['events']=[x for x in state['events']if x['id']!=b['id']]+[b]
  elif op=='unbind':state['bindings']=[x for x in state['bindings']if x['id']!=edit['id']]
  elif op=='remove_event':state['events']=[x for x in state['events']if x['id']!=edit['id']]
  elif op=='pad':
   check(edit['settings'],pad_schema());state['pad']=deepcopy(edit['settings'])
  elif op=='couple':
   check(edit['settings'],coupling_schema());state['coupling']=deepcopy(edit['settings'])
  elif op=='instrument':
   check(edit['settings'],instrument_schema());state.setdefault('instruments',{})[edit['lane']]=deepcopy(edit['settings'])
  elif op in ('trajectory','arm_trajectory','cancel_trajectory','cancel_arm'):
   if op=='trajectory':trajectory_check(edit['settings'])
   elif op=='arm_trajectory':
    b=edit['binding'];check(b,arm_schema());trajectory_check(b['trajectory'])
    if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,47}',b['id'])or b['phase']not in CONDITIONS[b['condition']]:raise ValueError('arm_identity_or_phase')
   actions.append(deepcopy(edit))
 if actions:state['trajectoryBatch']=dict(serial=current.get('trajectoryBatch',{}).get('serial',0)+1,commands=actions)
 if len(state['bindings'])>12 or len(state['events'])>8:raise ValueError('patch_capacity')
 return state
def validate(value,snapshot):
 check(value,schema(snapshot))
 for key in ('sessionId','requestId','cutoffSample','sceneRevision'):
  if value[key]!=snapshot[key]:raise ValueError(key+'_mismatch')
 compile_edits(value['edits'],snapshot['music']['program'])
 return deepcopy(value)
def empty():return dict(score=None,bindings=[],events=[])
def capabilities():
 return dict(eventPlacementMeaning='Optional keys/arp event placement {center,low,high,stream} chooses a legal root octave by whole literal phrase midpoint distance to authored MIDI center inside hard low/high bounds. Ordered current-chord degrees/intervals and full pattern extent are preserved; impossible geometry rejects the entire admission before mutation. Same-chord/same-pattern/placement committed anchors remain; new chord/phrase centers do not inherit an accidental last high note. Named stream intentionally shares pitch history and owned instrument legato only among events on the SAME lane; event occurrence cursors remain per binding. A distinct stream separates roles; continuing patterns never share it. No placement preserves old register/history/identity exactly. The lane selects its existing optional instrument, not a new sound or binding.',
  effectsMeaning='Existing bus resonance (Biquad Q .35..5, default .6) and echo_send0..1 are continuous live targets. Echo sends default1 for keys/arp and0 for pad/bass. fx.echo_feedback0...55 (default .27) and fx.echo_tone500..7000Hz (default2600) modulate the existing .375s delay/.14 return loop, including already ringing tails. Send0 stops new feed, not existing tails. Fresh body routes and normalized trajectories may choose any of these; stale/unbound returns to defaults through existing smoothing. No mappings, extra effects engine, delay-time changes or new notes are installed.',
  sources=SOURCES,sourceMeanings=SOURCE_MEANINGS,targets=TARGETS,conditions=CONDITIONS,conditionMeanings=EVENT_MEANINGS,chords=CHORDS,
  trajectory=trajectory_schema(),armTrajectory=arm_schema(),trajectoryTargets=TRAJECTORY_TARGETS,
  trajectoryMeaning='Optional trajectory runs one finite2..20s path over1..4 existing continuous targets. Knots are normalized low/high bands, strictly ordered0→1 with identity[0,1] at both ends. Resolve fresh body/authored base b first, then compose low(t)+b*(high(t)-low(t)) and map through the target registry physical bounds with existing smoothing. Body direction remains; narrow bands reduce bodily leverage deliberately. Completion/cancel restores CURRENT body/default, never a stored value. New path replaces the old; identical ID/content reissue never restarts, changed content under the same ID rejects. Runtime instance/lifecycle receipts distinguish applied/completed/cancelled. arm_trajectory prepares one fresh occurrence-triggered instance, expires byTTL or shared-scene deadline, firesonce without a model call, and remains terminal on identical reissue. A fresh armID explicitly rearms the same immutable trajectory template. Stale/duplicate/pre-arm/lost qualifications never fire; matching tracking loss and sourceend cancel pending arms. cancel_arm and cancel_trajectory are explicit. These operations do not alter recurring note events, scores, instruments or pad settings. All commands in an admission preflight atomically. No trajectory, arm or target assignment exists unless authored.',
  keysCenterMeaning='Optional score.keysCenter60..78 chooses a keys PATTERN legal root octave by minimum distance between whole reserved phrase midpoint and this authored MIDI center. Includes the complete degree/body/coupling extent; no clipping/folding. Retain an already committed same-chord/same-phrase anchor; on a new chord/phrase choose from center rather than last note, preventing accidental ratchet. Explicit center edits define a new phrase-anchor identity at the admitted score boundary. Gesture note placement is unchanged. Absent keysCenter retains old placement exactly. Pitch receipts expose center, midpoint, candidates and costs.',
  instrument=instrument_schema(),instrumentMeaning='Optional instrument edit selects keys or arp voice: legacy preserves existing DSP; reed is the compatible enum for an owned two-oscillator FM/subtractive voice through the existing lane bus. Optional spectrum {carrier:sine|triangle|sawtooth,ratio:.5|1|2|3|4} selects actual carrier shape and FM-operator/carrier frequency ratio. Absent spectrum preserves the exact existing custom harmonic carrier and ratio2. Ratios are discrete harmonic/suboctave families, not arbitrary inharmonic tuning; nominal chord MIDI is unchanged, though the strongest partial can differ. Shape/ratio edits create a new source generation at the admission boundary, finitely releasing old held voices; new notes use the new spectrum and normal legato resumes within it. Shape/ratio are configuration, not new continuous targets. Both FM and carrier keep the selected ratio through authored glide and live semitone bend. sustain uses a continuous gate/portamento across overlapping or abutting notes in the same independent pattern/event-binding stream; gaps/pluck reattack. color controls resonant lowpass, index FM depth, drive soft saturation, glide finite pitch travel, release finite tail. New live targets lane.index/lane.bend/lane.drive affect already sounding owned voices and tails at nominal10ms updates with smoothing; bend is +/-2 semitones on both FM/carrier, authored base0. Stale/unbound targets return to authored index/drive and bend0. No instrument or body mapping is installed by default. Mode switches retire private legacy epochs permanently and release owned voices; unsupported old-chord holds retire finitely. Instrument receipts report nodes, envelopes, legato, curves, control targets, requested stops and observed ends. legacy_instrument overrides only new DSP; instrument_expression_held keeps reed but neutralizes ONLY new expression routes to authored values. Existing body buses, harmonic degrees, coupling/event policy and all onsets remain active.',
  melodicPace='Optional score.keysRate .5/1/2/4 multiplies the existing two-cycle keys phrase; absent means1 and old score behavior. Related multi-cell literal phrases can develop from initialization without awaiting another model edit. Actual coupling history/coverage reports realized pattern onsets/cells; a currently selected cell does not prove its notes sounded.',
  coupling=coupling_schema(),couplingMeaning='Optional couple edit commissions an internal held degree sequence for ONLY the continuing keys or arp pattern. It creates no attacks or bindings and never changes gesture phrases. At a scheduled note onset, cursor=floor(phase), cell=cursor modulo sequence length, heldDegree=degrees[cell], and integer offset=round(heldDegree*effectiveDepth) is added before ordered current-chord pitch placement. Phase integrates cycles/stepCycles; first commission phase0 begins at initial0 or the first unsent scheduling boundary after admission. Every subsequent settings/rate/depth/score/route change preserves fractional phase; disabled still advances. Optional coupling.depth body route overrides authored depth only while fresh; binding alone cannot enable a component. Missing/stale tracking returns to authored depth. Already submitted notes are never reinterpreted. Full maximum potential offset is reserved even when disabled or diagnostic, including keys body-degree0..3, over all chords in the proposed/active score geometries; incompatible wide patterns reject atomically, never fold/clip notes. Prefer compact degrees0..1 or0..2 with a related short coupling sequence initially. Current coupling state, immutable coupling.applied epochs and coupling.sampled/note provenance expose timing, held values and actual offsets. coupling_disabled preserves phase, reservation, policy and all other music but bypasses the degree offset. No coupling exists before you choose it; choose/disable it when musically useful, not as a compulsory novelty.',
  pad=pad_schema(),padMeaning='Optional pad edit settings choose block (existing articulated chords), ensemble (persistent phase-continuous voiced harmony), or silent (score pad only; optional pad gesture commissions remain separate). Missing pad settings preserve block behavior. Ensemble retains exact common pitches and moves remaining voices with minimum total semitone assignment among existing target voicings, using finite glide0..1.2s. detune0..8 means symmetric +/- cents around each nominal voice, not Hz. pad.detune routes reach already held voices; pad.glide routes are sampled at the next harmonic transition. Unbound/stale routes return to authored settings. No gesture route is installed. Mode changes use a finite handover and permanently retire obsolete block-score epochs, preserving pad gesture tails. legacy_pad diagnostic forces ensemble to original block behavior. actual.pad.submittedMode/submittedApplyAt expose future submitted commands; effectiveMode/currentAudioClockMode follow commands at or before the audio clock, not measured audibility. targetMidi names a submitted destination, not an attack. Voice/gate/curve receipts distinguish starts, holds, moves, releases, scheduled stop and observed end; a held common tone is not a new attack.',
  sustainedVoicing=dict(settings=voicing_schema(),registers=VOICING_REGISTERS,weights=VOICING_WEIGHTS,
   authority='Optional voicing object in the SAME pad edit activates adaptive placement only for ensemble. Old three-field settings retain exact fixed-target behavior. Remove the voicing object to restore fixed targets. No notes, routes or interventions are added implicitly.',
   meaning='Select distinct octave-equivalent notes preserving the actual chord voicing pitch-class MULTISET and cardinality, including doubled classes. center is preferred mean MIDI; spread is preferred highest-minus-lowest semitones; register supplies hard voice bounds. Center/spread are soft preferences, not guaranteed endpoints. retain weights continuity and existing common tones; reshape weights explicit geometry more and permits deliberate redistribution. Neither forces small leaps or randomly moves voices.',
   cost='movement=sum absolute assigned semitone moves using the SAME common-first/minimum-move assignment as actual ensemble execution; center=absolute mean deviation; spread=absolute span deviation; crowding=sum max(0,3-adjacentGap) for lower notes below60; crossings=count inverted assigned-voice pairs; lostCommon=available exact common pitches not retained. Multiply by declared continuity weights, sum, deterministic lexicographic pitch tie-break. Costs describe this choice, not beauty.',
   timing='Optional pad.center/pad.spread routes are sampled at harmonic transitions. Explicit voicing-setting edits can revoice at the next scheduling boundary using existing gates and finite glide. Continuous route changes alone never repitch a held chord between transitions. Missing/stale routes return to authored geometry. Candidate pitch grids are cached; measured searchMs and considered candidates are traced.',
   evidence='ensemble.voicing receipts contain original/selected pitches, exact pitch-class multiset, bounds, requested/achieved geometry, current voice pitches, executed-assignment plan, cost components/weights, runner-up and search time. legacy_voicing disables ONLY adaptive placement, keeping the ensemble performer, glide/detune, gates and actual policy.'),
  noteMeaning='Single integers0..6 select current-chord tones, not chromatic MIDI. Foreground keys/arp use ascending root-first chord pitch classes and extend upward by octaves: Dsus2 degrees0..6 are D E A D E A D; Dm9 starts D E F A C D E. Thus 2 1 descends within an anchored phrase, and 0 6 deliberately leaps. Bass retains the root-containing bass voicing dictionary. ~ is a rest. [] groups time; <> alternates cycles. Score cycles follow the continuing clock; event cycles follow accepted occurrences of that binding. Maximum48steps/depth3. All pitched lanes share harmony.',
  foregroundPitch=dict(
   orderedIntervals={'Dm9':[0,2,3,7,10],'Bb^7':[0,4,7,11],'F^7':[0,4,7,11],'Cadd9':[0,2,4,7],'Gm9':[0,2,3,7,10],'Am7':[0,3,7,10],'Dsus2':[0,2,7]},
   registers={'keys':[48,89],'arp':[53,89]},
   placement='One root octave is retained per independent event binding or pattern lane while chord and authored pattern stay unchanged. Whole-pattern degree extent must fit its register; keys patterns reserve the full0..3 body degree shift. No note is clipped, folded or independently pulled to a nearer chord tone. Chord or pattern changes choose the legal octave closest to that voice latest known scheduled pitch at or before this onset (initial keys69/arp74); ties choose the lower octave. Already submitted later notes cannot be repitched: their same-chord/phrase anchor is retained if necessary, explicitly traced as an exception to a new nearest-octave choice. Larger authored degree gaps retain their exact ordered-tone interval within the same chord/anchor.',
   evidence='Foreground notes and pitch.placed receipts expose requestedDegree, bodyDegree, effectiveDegree, chord, extent, voice, previousPitch/previousOnset, targetPitch, rootAnchor, placedPitch, register, candidate costs and rule. previousBasis describes chronological scheduled-note evidence, not measured audio. anchorBasis/anchorSelectedForOnset disclose previously submitted later-onset anchor reuse. legacy_pitch declares the former voicing/folding comparison; it is not normal behavior.'),
  eventPhrases=dict(
   notation='An optional multi-cell phrase such as <[0 ~ 2] [1 3 ~] [2 ~ 0] [0 ~ ~]> advances one cell per fresh matching event. Related call, continuation, answer and space can develop the gesture identity. Choose the notes, rhythm, rest and policy yourself; plain patterns still repeat.',
   memory='Each event binding has an independent nextCycle, exposed in music.actual.eventPhrases. Unchanged bindings preserve it across score/CV/other-binding edits. Changing any field of an event binding resets it to zero; removal discards it. An unchanged reissued binding preserves it.',
   admission='Only a fresh accepted matching occurrence advances the cursor, including an intentional rest cell. Lost, stale, future, duplicate and unbound events do not advance it. A non-rest first step attacks immediately; initial or internal rests are intentional authored delays. No hidden notes are added.',
   evidence='event.fired receipts expose phrase.cursor, the actual Strudel phrase.cycle, nextCycle and realized cell degree/offset/length. Gesture notes retain phrase provenance. A declared phrase_restart diagnostic queries cell zero while tracing the would-have cursor.'),
  score=score_schema(),binding=binding_schema(),eventBinding=event_schema(),
  controlDependencies='Amplitude ripple rate has no modulation effect at depth0. Check the corresponding lane.ripple_depth as well as rate; a silent lane or zero echo send cannot demonstrate downstream effect. Nonzero depth is necessary, not proof of audibility. Nothing is auto-enabled.',
  timing='Pattern edits at next cycle. Live bus controls and gesture attacks immediate. arp.speed quantizes to .5/1/2/4 at the next cycle. keys.degree selects a different current-chord tone at the next note. Keep session tempo after initialization.')
