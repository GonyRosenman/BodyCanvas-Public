"""Authored openings and possible destinations, never a scheduled musical score.

Every piece can use the complete phrase language. These artistic intentions do
not classify recorded people; later plans remain decisions of the director.
"""
from __future__ import annotations

from copy import deepcopy

from .phrase import validate_phrase


def _plan(character, contour, rhythm, articulation, register, density, tension,
          color, resolution, span):
    return validate_phrase(dict(character=character, role='establish', contour=contour,
                                rhythm=rhythm, articulation=articulation, registerShift=register,
                                density=density, tension=tension, color=color,
                                resolution=resolution, spanBeats=float(span)))


INITIAL_PLANS = {
    'tidal-glass': _plan('mystery', 'circling', 'suspended', 'portamento', 7, .35, .58, 'whole_tone', 'delayed', 8),
    'copper-orbit': _plan('defiance', 'zigzag', 'insistent', 'detached', -5, .88, .74, 'chromatic_neighbors', 'open', 7),
    'reed-lantern': _plan('grief', 'falling', 'sighing', 'legato', -7, .38, .64, 'harmonic_minor', 'delayed', 9),
    'paper-constellation': _plan('joy', 'leap_answer', 'dancing', 'staccato', 5, .84, .18, 'pentatonic', 'settled', 10),
    'velvet-faultline': _plan('fear', 'circling', 'fragmented', 'detached', -12, .55, .90, 'chromatic_neighbors', 'open', 8),
    'rain-clock': _plan('joy', 'zigzag', 'dancing', 'detached', 0, .96, .28, 'diatonic', 'settled', 7),
    'blue-rooms': _plan('tenderness', 'arch', 'suspended', 'portamento', -5, .25, .22, 'pentatonic', 'delayed', 12),
    'kinetic-moss': _plan('defiance', 'rising', 'insistent', 'staccato', -7, .76, .72, 'harmonic_minor', 'delayed', 10),
    'silver-estuary': _plan('wonder', 'arch', 'spacious', 'legato', 7, .44, .36, 'whole_tone', 'open', 14),
    'ember-telegraph': _plan('fear', 'leap_answer', 'fragmented', 'staccato', 5, .90, .92, 'chromatic_neighbors', 'open', 8),
    'hollow-cedar': _plan('mystery', 'falling', 'sighing', 'portamento', -12, .32, .72, 'harmonic_minor', 'delayed', 6),
    'aurora-thread': _plan('wonder', 'rising', 'suspended', 'portamento', 5, .52, .52, 'whole_tone', 'open', 12),
    'amber-stair': _plan('joy', 'rising', 'dancing', 'detached', -5, .72, .18, 'pentatonic', 'settled', 7),
    'night-ferry': _plan('grief', 'circling', 'spacious', 'legato', -12, .20, .74, 'chromatic_neighbors', 'delayed', 8),
    'ceramic-weather': _plan('tenderness', 'leap_answer', 'sighing', 'detached', 0, .60, .30, 'diatonic', 'settled', 10),
    'violet-engine': _plan('defiance', 'falling', 'insistent', 'portamento', -7, .94, .88, 'harmonic_minor', 'open', 14),
}


# Each pair is (displayed story, musical destination offered to the director).
# A destination has no notes, model actions, or automatic parameter assignment.
_CUES = {
    'tidal-glass': (
        ('Glass circles hover under dark water. A high, uncertain question leaves room for the chord beneath it.',
         'Establish mystery through circular whole-tone questions, audible rests and unhurried glide. Keep one recognizable seed interval.'),
        ('The water presses against the glass until its quiet pattern fractures. Small bright shards interrupt the held surface.',
         'Depart toward exposed tension: contrast the sustained opening with broken attacks, a lower reply or chromatic pressure. Preserve an anchor elsewhere.'),
        ('A slit of daylight crosses the water. The fragments find a buoyant rhythm and spread into an open, unfamiliar color.',
         'Transform pressure into buoyancy using a different rhythmic grouping, more open pitch color and a changed foreground. Choose the pace from current music and body.'),
        ('The water opens onto a shore that was hidden before. Leave a clear, sparse line suspended above its newly spacious horizon.',
         'Reveal a new calm destination through simpler color and selective silence. Keep evidence of the earlier fracture rather than restoring the opening patch.'),
    ),
    'copper-orbit': (
        ('Copper rings strike against their own orbit. A low, firm call cuts across bright unequal steps.',
         'Establish defiance with detached zigzags and a repeated anchor. Let speed govern a clearly audible instrumental route without choosing a performer emotion.'),
        ('One ring slips free and the machine suddenly feels too large. Its repeated signal breaks into separated warnings.',
         'Depart from firmness into uncertainty: fragment the rhythm, expose rests and alter register or pitch tension. Avoid merely making the same cell louder.'),
        ('The loose ring rolls into an empty chamber. A warm, connected answer emerges where the metal attacks have fallen away.',
         'Reveal vulnerability through a connected or sighing phrase and a new foreground balance. Hold one metallic memory while the lead changes character.'),
        ('The chamber answers with a broad rising arc. The rings are now part of a larger moving instrument.',
         'Transform into expansive wonder: widen contour and register, change the orchestral environment and give the answering arc its own breathing pattern.'),
    ),
    'reed-lantern': (
        ('A reed lantern dims in a narrow doorway. Falling breaths carry a weight that the silence does not hurry away.',
         'Establish grief as an authored musical intention: low falling appoggiaturas, connected gates and asymmetric breaths; keep the remembered head audible.'),
        ('The doorway seems to close, but the flame leans against it. A restrained knock starts to resist the falling line.',
         'Depart toward restrained defiance: trade some legato for firmer attacks and change the rhythmic direction while retaining the falling interval as memory.'),
        ('The door yields into a small amber room. A gentler voice answers in a color that the first lantern never used.',
         'Transform resistance into tenderness with simpler pitch color, a different register and clear phrase punctuation. Let an inner voice carry the old tension.'),
        ('Several quiet lights appear beyond the room. Let the melody reach outward, carrying its old breath into a place with more air.',
         'Reveal a tentative rising destination. A single remembered breath can link the ending to the opening without reproducing its whole contour or environment.'),
    ),
    'paper-constellation': (
        ('Paper stars skip across a five-step floor. Short, playful leaps make a clear constellation with space between its points.',
         'Establish buoyant pentatonic play with short gates and answering leaps; keep the seed rhythm recognizable without requiring constant attacks.'),
        ('A shadow passes over the stars. Their neat spacing tilts into a question, and one point remains unexpectedly alone.',
         'Depart into mystery: break the regular grouping, suspend closure and expose a contrasting register or whole-tone color. Preserve a small rhythmic fingerprint.'),
        ('The paper folds inward like a broken wing. A slow falling voice carries the shape through the shadow.',
         'Transform toward a vulnerable falling phrase: use breaths, longer connections and a leaner foreground instead of another rotation of the playful cell.'),
        ('The wing unfolds as a broad sail. Its new curve crosses the old constellation and continues beyond the last star.',
         'Reveal expansive wonder with a new long arc and environment. Retain one point of recognition while allowing a destination beyond the original dance.'),
    ),
    'velvet-faultline': (
        ('A velvet surface hides a thin fault in stone. Low fragments circle a close interval, with silence exposing each edge.',
         'Establish fear as musical tension through broken low gestures, chromatic neighbors and open endings. Do not equate the observed body with that character.'),
        ('The fault opens enough for a firm pulse to strike through it. The fragments gather into a line that pushes against the stone.',
         'Depart into defiance: give the fragmented contour a more deliberate direction and firmer rhythmic identity, with an audible change of foreground.'),
        ('Beyond the split, the stone gives way to a large empty room. A single connected tone reveals its height.',
         'Reveal spacious wonder by withdrawing attacks, moving register and changing pitch color. Carry a small rough texture across the environmental transition.'),
        ('Soft light settles on the far wall. A gentle answer moves through the opening without closing the fault behind it.',
         'Transform into tenderness with a genuinely different phrase contour and articulation. Leave a declared trace of unresolved tension instead of restoring the first loop.'),
    ),
    'rain-clock': (
        ('Rain plays uneven little steps across a bright roof. Quick answers bounce against a suspended chord.',
         'Establish dancing joy with detached diatonic zigzags. Keep motion-driven modulation fast and legible while the musical pulse retains its own identity.'),
        ('The clock loses a tooth and the rain hangs in midair. Its bright counting becomes a sparse question.',
         'Depart through a marked reduction of attacks and a suspended or whole-tone field. Let silence and register make the lost tooth audible.'),
        ('A heavy drop falls through the stopped clock. Darker, insistent fragments gather beneath the suspended roof.',
         'Transform uncertainty into force using a lower firm figure, changed articulation and controlled tension. Do not solve the contrast through tempo alone.'),
        ('The roof is gone; the same rain now falls across an open field. A long, gentle line can finally stretch between the drops.',
         'Reveal an open tender environment with longer breathing phrases and a changed orchestration. Keep the rain fingerprint as an occasional detail.'),
    ),
    'blue-rooms': (
        ('A quiet blue room holds one low window. Connected notes leave broad intervals of air around a small tender arch.',
         'Establish tenderness with low activity, long connected gates and an open pentatonic field. Let held sound evolve internally instead of filling every gap.'),
        ('A second door opens onto a room with no visible walls. A distant question climbs out of the low window.',
         'Depart toward mystery with a clear upward register or contour change and delayed closure. Let the original arch remain in a quieter layer.'),
        ('The distant room flashes into sharp white light. Its answer is brief, irregular, and suddenly close.',
         'Transform into a brief exposed disturbance: contrast the suspended opening with detached fragments and a different spectral foreground.'),
        ('The light softens into morning across a much larger floor. A sparse rising line makes the room feel newly inhabited.',
         'Reveal spacious wonder after the disturbance. Recollect one interval only if useful; retain the enlarged environment and new phrase direction.'),
    ),
    'kinetic-moss': (
        ('Moss grips the teeth of a moving machine. A short rising figure presses upward against the weight of the gears.',
         'Establish defiance through rising short attacks and harmonic-minor color. Keep a rooted bass while the phrase finds an assertive rhythm.'),
        ('A gear catches and the green surface trembles. The rising line narrows into a repeated, unsettled signal.',
         'Depart into compressed tension: change the contour to a tight call, expose interruptions and let delayed resolution carry the pressure.'),
        ('The gear gives way beneath the roots. A loose bright dance crosses the machine where its rigid pulse once stood.',
         'Transform toward buoyancy with a different pitch field, dancing rhythm and lighter foreground. Preserve a short machine accent as memory.'),
        ('New branches lean into the empty space above the gears. A broad, quiet phrase grows where the hard little figure began.',
         'Reveal tenderness or wonder through a long arc, fewer attacks and a wider environment. End somewhere beyond the first machine texture.'),
    ),
    'silver-estuary': (
        ('Silver streams spread into a wide bend. A high spacious arch leaves its final color open to the water.',
         'Establish wonder through long arcs, clear air and ambiguous whole-tone color. Let the phrase keep its seed intervals rather than become an unrelated wash.'),
        ('The streams divide around a dark bank. One narrow channel carries a low falling line away from the open bend.',
         'Depart toward a more weighted, falling voice: change register, articulation and closure rather than only choosing another luminous chord.'),
        ('Water accelerates between the stones and strikes bright fragments from the bank. Their answer takes an uneven dancing shape.',
         'Transform the falling material into rhythmic play with a simpler or pentatonic field. Let the new foreground remain audibly connected to the stream rhythm.'),
        ('A remembered interval appears on the far shore, stretched across an unfamiliar current. The estuary now opens toward the sea.',
         'A changed reprise is optional: recover one heard interval within the new rhythm or register, while keeping the environmental expansion instead of resetting the beginning.'),
    ),
    'ember-telegraph': (
        ('Embers send a broken warning across an old wire. High short leaps leave their answers exposed in the dark.',
         'Establish fear through staccato fragments, close chromatic pressure and sudden gaps. The character is authored sound, not a reading of the person.'),
        ('A lower signal interrupts the warning with a steady knock. Its firmness changes the meaning of the wire.',
         'Depart into defiance: move the foreground lower, strengthen a repeated rhythmic anchor and replace some jitter with deliberate articulation.'),
        ('The wire melts into a soft continuous glow. The knock gives way to a slow falling line with room to breathe.',
         'Transform force into tenderness or grief through connected gates, a longer contour and clear silence. Keep an ember accent in a separate layer.'),
        ('Daylight reaches the end of the wire. A few broad rising answers turn the old signal into an invitation.',
         'Reveal buoyant openness with a new tonal field and a patient rising answer. Let the warning survive as a changed memory, not the final patch.'),
    ),
    'hollow-cedar': (
        ('A hollow cedar releases a low descending call. The space inside the wood keeps its answer hidden.',
         'Establish mystery with low sighing portamento and delayed harmonic-minor tension. Keep breaths sufficiently clear to expose the hollow resonance.'),
        ('A thin crack carries the call upward. Short irregular knocks reveal that the tree is much larger than its first sound.',
         'Depart through a clear change of register and attack pattern. Fragment the remembered call while preserving its downward interval in another layer.'),
        ('Wind crosses the crack and the knocks become a playful exchange between branches. Light touches the high wood.',
         'Transform toward joy using answering leaps, simpler pitch color and a new rhythmic grouping. Avoid merely speeding up the low sigh.'),
        ('The branches open onto a broad field. A long airy phrase leaves the tree behind while one wooden tone remains nearby.',
         'Reveal wonder and environmental expansion. Let a wooden anchor connect the journey while the foreground adopts a genuinely different long contour.'),
    ),
    'aurora-thread': (
        ('An aurora thread climbs through suspended stars. Long sliding tones leave the sky open around each bright step.',
         'Establish wonder through a rising suspended whole-tone field, connected glide and clear rests. Let the phrase reach without relentless intensity growth.'),
        ('The thread tightens until the stars seem to pull in opposite directions. Its smooth climb fractures into tense short calls.',
         'Depart into a sharper unsettled character: change articulation, rhythm and interval pressure rather than simply raising the same line again.'),
        ('The tight thread breaks into a shower of small lights. A buoyant exchange travels sideways across the sky.',
         'Transform tension into rhythmic play with a different contour, an open pitch field and a changed foreground balance.'),
        ('The lights drift toward a low, quiet horizon. A gentle falling answer gives the sky a new depth.',
         'Reveal a tender lower destination through a falling or circling phrase and a leaner environment. Do not automatically restore the original high climb.'),
    ),
    'amber-stair': (
        ('Amber steps rise in unequal pairs. A light, detached tune makes a playful path around the warm center.',
         'Establish joy through a rising pentatonic dance and articulated gaps. Keep its uneven rhythmic fingerprint available for later transformation.'),
        ('A landing opens onto a stair with no visible end. The playful path becomes a suspended high question.',
         'Depart toward mystery by changing register, closure and phrase length. Let the bright rhythmic head become a distant detail.'),
        ('One amber step cracks under a firm descending answer. The staircase now carries weight as well as light.',
         'Transform toward defiance with a falling, firmer rhythm and new tonal tension. Make the contrast larger than an operation-label change.'),
        ('Beyond the broken step lies an open balcony. A broad soft arc crosses the air where the staircase has ended.',
         'Reveal wonder through a spacious new contour and environment. Preserve one amber accent while allowing the final foreground to leave the stair rhythm.'),
    ),
    'night-ferry': (
        ('A night ferry leaves a low reflected window behind. Sparse circling notes let their unresolved weight hang over the water.',
         'Establish grief through low chromatic questions and substantial breaths. Held sound may intensify internally without forcing additional melodic attacks.'),
        ('The reflected window vanishes and the channel narrows. A brief, close signal interrupts the slow circle.',
         'Depart into exposed uncertainty with a new attack pattern, tighter rhythmic fragments and a contrasting register. Keep one low interval as an anchor.'),
        ('A light on the opposite bank answers in a color the ferry has not heard. Its line rises and starts to find a wider rhythm.',
         'Transform uncertainty into tentative openness: change tonal color and contour, then let the answer gain room instead of repeating the low four-note loop.'),
        ('The ferry enters a pale harbor. Quiet, widely spaced answers make the water feel larger than the night that held it.',
         'Reveal tenderness or wonder in a different register and environment. The remembered window may remain as one detail, not a mandatory full return.'),
    ),
    'ceramic-weather': (
        ('A small ceramic bowl catches a gentle uneven rain. Its detached answer bends into a soft sigh.',
         'Establish tenderness with a clear articulated head, sighing rhythm and restrained diatonic color. Let the sustained harmony remain audible underneath.'),
        ('The rain gathers into a bright dance around the rim. A second bowl answers across a wider interval.',
         'Depart toward joy through a more buoyant rhythm, larger answering leaps and a changed foreground role. Preserve the bowl attack as the audible link.'),
        ('A dark cloud crosses both bowls. The bright exchange breaks into low, uncertain fragments with space between them.',
         'Transform the dance into mystery using register, silence and delayed tonal closure. Make the new phrase grammar clear rather than only darkening the filter.'),
        ('The cloud passes over an empty basin. A single long arc joins the two bowls into a different resonant landscape.',
         'Reveal spacious wonder with connected long gestures and a broader environment. Carry a small rhythmic memory across the change without resetting the first bowl.'),
    ),
    'violet-engine': (
        ('A violet engine pushes a heavy line downward. Connected force runs beneath its insistent seven-step surface.',
         'Establish defiance with a falling, insistent harmonic-minor phrase and clear portamento. Let its energy come from shape as well as attack count.'),
        ('The engine stalls against an unseen load. Its broad line compresses into tense exposed repetitions.',
         'Depart into fear or uncertainty: narrow the contour, break the rhythmic certainty and expose a different spectral foreground while retaining one engine accent.'),
        ('A side chamber opens and the weight falls away. Sparse high tones reveal air that the engine had concealed.',
         'Reveal wonder through silence, a strong register change and ambiguous open color. Let internal body pressure remain meaningful even when new attacks are rare.'),
        ('The machine is now only a distant pulse beneath a broad, gentle horizon. A low answer moves freely across the space it once filled.',
         'Transform into a tender, spacious destination with a different foreground contour and articulation. Keep the engine as memory while the environment travels beyond it.'),
    ),
}


def initial_phrase(identity):
    if identity not in INITIAL_PLANS:
        raise ValueError('unknown piece journey: ' + identity)
    return deepcopy(INITIAL_PLANS[identity])


def narrative(identity):
    if identity not in _CUES:
        raise ValueError('unknown piece journey: ' + identity)
    return [dict(atSeconds=seconds, text=text, cueId=f'{identity}:{index}',
                 origin='authored-demo', stageGoal=goal)
            for index, (seconds, (text, goal)) in enumerate(zip((0., 22.5, 45., 67.5), _CUES[identity]))]
