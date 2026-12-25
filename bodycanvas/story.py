"""Timed creative direction and effective image/prompt controls, on one clock."""
from dataclasses import dataclass,asdict,replace
import math


@dataclass(frozen=True)
class Parameters:
    cameraMix: float
    strength: float
    feedback: float
    noiseTravel: float
    poseScale: float
    depthScale: float
    ancestralEta: float


@dataclass(frozen=True)
class EmbodiedParameters(Parameters):
    bodyGain: float
    traceSeconds: float
    curl: float


@dataclass(frozen=True)
class GrowthParameters(EmbodiedParameters):
    feedRate: float
    killRate: float
    growthSpeed: float


@dataclass(frozen=True)
class Beat:
    title: str
    prompt: str
    parameters: Parameters | None = None


STYLE = ' Expansive psychedelic cinema, luminous volumetric depth, intricate realistic materials, saturated jewel colors, dramatic perspective.'
STORIES = {
    'bloom': (
        Beat('Before the bloom', 'An immense moonlit jungle of tightly closed violet lotus buds, iridescent seed pods suspended above a black mirrored lake, glowing veins beneath translucent petals.'+STYLE),
        Beat('First opening', 'Giant violet lotuses opening into spiraling golden stamens, turquoise rivers pouring between unfolding translucent petals, luminous pollen drifting through a deep impossible garden.'+STYLE),
        Beat('A universe of blossoms', 'A vast cathedral of fully blossomed orchids, concentric petals unfolding into galaxies, giant flowers reflecting in liquid opal rivers, cascades of luminous pollen and infinite botanical spirals.'+STYLE),
        Beat('Flowers become fire', 'An enormous blossoming lotus erupting into radiant orange and magenta fire, burning petals transforming into phoenix feathers and glowing embers, a cosmic garden flowering into a new sun.'+STYLE)),
    'prism': (
        Beat('The hidden crystal', 'An immense dark obsidian valley containing tiny glowing mineral seeds, blue moonlight reflecting on perfectly still pools, submerged crystalline geometry.'+STYLE),
        Beat('The valley fractures', 'Obsidian cliffs splitting open to reveal enormous translucent rainbow crystals, prismatic shafts of light crossing a deep turquoise valley, intricate refracting glass.'+STYLE),
        Beat('Liquid cathedrals', 'Towering crystal cathedrals melting into rivers of liquid rainbow glass, mirrored arches curling into impossible spirals, immense opal waterfalls and luminous spectral caustics.'+STYLE),
        Beat('A thousand suns', 'An exploding mandala of enormous crystalline suns, molten magenta glass petals unfolding into kaleidoscopic heavens, brilliant gold and ultraviolet rays filling an infinite mirrored universe.'+STYLE)),
    'wonder': (
        Beat('A small possibility', 'A tiny closed wooden music box in an enormous dark forest, warm amber light leaking through delicate carved seams, dew and luminous mushrooms surrounding it.'+STYLE),
        Beat('The box opens', 'A wooden music box opening into a floating miniature carnival, paper lantern planets rising between giant enchanted trees, glowing stairways and impossible toy architecture.'+STYLE),
        Beat('The world escapes', 'An expansive airborne wonderland of floating gardens, gigantic iridescent butterflies and miniature golden cities spilling from an open music box, rivers flowing upward between lantern planets.'+STYLE),
        Beat('Wonder without edges', 'An enormous playful universe of luminous paper dragons, rainbow waterfalls and floating golden castles, a music box unfolding into a kaleidoscopic sky of stars and fireworks.'+STYLE)),
    'metamorphosis': (
        Beat('Inside the cocoon', 'An immense translucent emerald cocoon suspended above a dark reflective lake, fine glowing copper threads weaving a mysterious silhouette inside, luminous mist.'+STYLE),
        Beat('Breaking through', 'An emerald cocoon splitting open as enormous translucent botanical wings unfurl, copper silk threads spiraling across a reflective lake, a luminous figure emerging into golden mist.'+STYLE),
        Beat('The unfolding self', 'A radiant winged silhouette expanding into an immense aurora, intricate emerald and copper wings becoming a forest of light, mirrored water opening into a cosmic horizon.'+STYLE),
        Beat('Becoming a constellation', 'An enormous winged figure dissolving into a spiral galaxy of butterflies and stars, flaming copper feathers becoming nebulae, the entire reflective lake transforming into a luminous universe.'+STYLE)),
    'ocean':(
        Beat('Pearls beneath the tide','An immense midnight ocean containing closed luminous pearl shells, translucent seaweed drifting through sapphire water, tiny glowing coral seeds on a mirrored seabed.'+STYLE),
        Beat('The reef awakens','Giant pearl shells opening into an enormous living coral garden, turquoise anemones and luminous golden sea creatures unfolding through a deep sapphire ocean.'+STYLE),
        Beat('An ocean of galaxies','An infinite ocean of enormous translucent jellyfish, their luminous tentacles weaving spiral galaxies between floating coral cities and opal waterfalls.'+STYLE),
        Beat('The tide becomes the sky','An enormous wave of liquid starlight rising from a coral ocean into a blazing aurora, jellyfish becoming constellations and golden seashells opening into suns.'+STYLE)),
    'cosmos':(
        Beat('A sleeping desert','An immense violet desert beneath a black starry sky, small glowing geometric seeds buried in mirrored dunes, mysterious golden ruins on the horizon.'+STYLE),
        Beat('Temples from the sand','Enormous golden temples rising from spiraling violet dunes, intricate floating arches and luminous stairways opening toward a turquoise moon.'+STYLE),
        Beat('The desert takes flight','An infinite universe of floating golden temples and enormous kaleidoscopic planets, violet dunes unraveling into luminous ribbons and spiraling celestial rivers.'+STYLE),
        Beat('A new universe','An immense supernova flowering into a rainbow mandala, golden temple fragments becoming galaxies, luminous violet and orange nebulae expanding through an infinite kaleidoscopic cosmos.'+STYLE))}

POINTS=(Parameters(1.,.75,.125,.75,.375,.375,.5),
        Parameters(.5,.875,.125,1.5,.1875,.1875,.875),
        Parameters(0.,1.,0.,2.5,0.,0.,1.),
        Parameters(.75,.96875,.0625,3.,.28125,.28125,1.))
STORIES={world:tuple(Beat(b.title,b.prompt,POINTS[i])for i,b in enumerate(beats))for world,beats in STORIES.items()}


class StoryProgram:
    def __init__(self,world='bloom',beat_seconds=11.25,transition_seconds=None,*,embodied=False,profile='baseline',growth=False,points=None):
        if transition_seconds is None:transition_seconds=.6*beat_seconds
        if world not in STORIES:raise ValueError('Unknown story world')
        if not math.isfinite(beat_seconds)or beat_seconds<=0 or not 0<=transition_seconds<=beat_seconds:
            raise ValueError('Story timing must be finite and ordered')
        if profile not in ('baseline','clarity')or (profile!='baseline'or growth)and not embodied:
            raise ValueError('Material experiments require an embodied story and known profile')
        self.beats=STORIES[world];self.beat_seconds=beat_seconds;self.transition_seconds=transition_seconds
        if embodied:
            # Story changes the material; movement supplies its force.
            material={'ocean':(3.8,.65),'prism':(1.8,.4),'wonder':(2.6,1.2),
                'bloom':(3.2,.9),'metamorphosis':(3.6,1.1),'cosmos':(4.2,1.4)}[world]
            self.beats=tuple(Beat(b.title,b.prompt,EmbodiedParameters(**asdict(b.parameters),
                bodyGain=g,traceSeconds=material[0]*life,curl=material[1]*curl))
                for b,g,life,curl in zip(self.beats,(.75,1.,1.15,.9),(.7,1.,1.25,.85),(.6,1.,1.2,1.5)))
            self.beats=tuple(replace(b,parameters=replace(b.parameters,strength=strength,ancestralEta=eta))
                for b,strength,eta in zip(self.beats,(.8125,.875,.875,.9375),(.4,.45,.35,.5)))
        if profile=='clarity':
            self.beats=tuple(replace(b,parameters=replace(b.parameters,cameraMix=camera,
                strength=strength,feedback=feedback,poseScale=pose,depthScale=depth,ancestralEta=eta))
                for b,camera,strength,feedback,pose,depth,eta in zip(self.beats,
                    (.4,.15,0.,.1),(.875,.875,.875,.9375),(.2,.25,.2,.15),
                    (.12,.06,0.,.04),(.1,.06,0.,.04),(.15,.2,.2,.35)))
        if growth:
            self.beats=tuple(replace(b,parameters=GrowthParameters(**asdict(b.parameters),
                feedRate=feed,killRate=kill,growthSpeed=speed))
                for b,feed,kill,speed in zip(self.beats,(.055,.037,.026,.0367),(.062,.060,.055,.0649),(36.,48.,60.,44.)))
        if points is not None:
            if not isinstance(points,list)or len(points)!=4:
                raise ValueError('A custom story needs four text/parameter points')
            parameter_type=type(self.beats[0].parameters)
            keys=set(asdict(self.beats[0].parameters));beats=[]
            for point in points:
                if not isinstance(point,dict)or any(not isinstance(point.get(k),str)or not point[k].strip()for k in ('title','prompt')):
                    raise ValueError('Each story point needs a title and prompt')
                parameters=point.get('parameters')
                if not isinstance(parameters,dict)or set(parameters)!=keys:
                    raise ValueError('Each story point needs its complete parameter values')
                for key,value in parameters.items():
                    if isinstance(value,bool)or not isinstance(value,(int,float))or not math.isfinite(value)or value<0:
                        raise ValueError('Story parameter values must be finite nonnegative numbers')
                    if key in ('cameraMix','strength','feedback','ancestralEta','feedRate','killRate')and value>1:
                        raise ValueError('Normalized story parameters must be at most one')
                    if key in ('strength','traceSeconds')and value==0:
                        raise ValueError('Strength and trace duration must be positive')
                beats.append(Beat(point['title'],point['prompt'],parameter_type(**parameters)))
            self.beats=tuple(beats)

    def at(self,elapsed):
        if not math.isfinite(elapsed)or elapsed<0:raise ValueError('Finite nonnegative story time required')
        phase=min(3,int(elapsed/self.beat_seconds));inside=elapsed-phase*self.beat_seconds
        progress=1 if phase==0 or not self.transition_seconds else min(1,inside/self.transition_seconds)
        weight=progress*progress*(3-2*progress)
        before=asdict(self.beats[max(0,phase-1)].parameters);target=asdict(self.beats[phase].parameters)
        controls={key:before[key]+(target[key]-before[key])*weight for key in target}
        return {'elapsed':elapsed,'phase':phase,'title':self.beats[phase].title,
            'fromPrompt':self.beats[max(0,phase-1)].prompt,'prompt':self.beats[phase].prompt,
            'promptWeight':weight,'transitionWeight':weight,'fromParameters':before,'targetParameters':target,**controls,
            'cameraIndependent':controls['cameraMix']==0 and controls['feedback']==0 and controls.get('bodyGain',0)==0,
            'cameraAppearanceIndependent':controls['cameraMix']==0 and controls['feedback']==0}


class StreamInput:
    """Neural input construction, independent from display graphics and memory."""
    def __init__(self,field,controls,flow=None):
        self.field=field;self.controls=controls;self.theme=field.theme;self.last_witness={};self.flow=flow

    def conditioning(self,camera,previous,time,**unused):
        import cv2
        import numpy as np
        c=self.controls;mix=c['cameraMix'];feedback=c['feedback']if previous is not None else 0
        base=cv2.addWeighted(camera,mix,np.zeros_like(camera),1-mix,0)
        if feedback:base=cv2.addWeighted(base,1-feedback,previous,feedback,0)
        if mix>0:
            base=self.field.displace(base,time,depth=unused.get('depth'))
        if self.flow is not None:
            base=self.flow.condition(base,previous,c.get('bodyGain',1.))
        self.last_witness={**self.field.last_witness,'kind':'live_camera_and_immediate_feedback',
            'cameraMix':mix,'feedbackApplied':feedback,'slowSceneReference':False,
            'depthApplied':mix>0 and unused.get('depth')is not None,
            'cameraIndependent':mix==0 and feedback==0 and (self.flow is None or c.get('bodyGain',0)==0),
            'cameraAppearanceIndependent':mix==0 and feedback==0,'displayGraphicsAdded':False}
        self.last_witness['bodyMaterialInput']=self.flow is not None and c.get('bodyGain',0)>0
        return base


def program_for(job,world=None):
    return StoryProgram(world or job.get('theme','bloom'),job.get('storyBeatSeconds',11.25),
        embodied=bool(job.get('bodyFlow')),profile=job.get('storyProfile','baseline'),
        growth=job.get('bodyMaterial','flow')=='growth',points=job.get('storyPoints'))
