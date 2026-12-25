"""Causal fine-body geometry and a past-only frozen novelty model.

Hand lists have no identity metadata. Assignment uses pose wrists; no source is
invented for missing tracking. PCA describes a learned movement vocabulary,
never an emotion or a body part. NumPy is needed only at the first qualified fit.
"""
from hashlib import sha256
from itertools import permutations
from math import atan2, hypot, isfinite, pi, sqrt

SOURCE_RANGES={**{x:(0.,1.)for x in('left_height','right_height','hand_gap','hand_nearness','hand_speed',
    'left_speed','right_speed','head_motion','head_speed','stillness')},
    **{x:(-1.,1.)for x in('left_x','right_x','head_roll','head_vx','head_vy','hand_balance')},
    **{x:(0.,1.)for x in('finger_spread','finger_pinch','finger_flicker','torso_speed','posture_novelty',
                        'mouth_open','left_eye_open','right_eye_open','brow_height')},
    **{x:(-1.,1.)for x in('torso_lean','torso_pitch','torso_twist')},
    **{x:(0.,1.)for x in('shoulder_lift','shoulder_speed')},'shoulder_tilt':(-1.,1.)}
SOURCE_MEANINGS={
    'shoulder_lift':'Image-plane shrug: vertical ear-midpoint to shoulder-midpoint distance / shoulder width, fixed ratio .60 (0, shoulders low) to .20 (1, shoulders raised toward the ears). A lowered or raised head changes it too; not a personalized neutral, tension or emotion.',
    'shoulder_tilt':'Signed image-plane height difference between pose shoulders 11 and 12 / shoulder width; +/-1 at half a shoulder width (about 30 degrees). Positive means landmark 11 (anatomical left) is lower in the image.',
    'shoulder_speed':'Image-plane speed of the shoulder midpoint in shoulder widths per second; 1 means at least 2 widths/s. Whole upper-body sway, bounce or step, including camera-relative travel; unavailable on tracking gaps.',
    'finger_spread':'Maximum adjacent-fingertip separation / palm width across uniquely associated real hand meshes; fixed ratio .30..90.',
    'finger_pinch':'Maximum thumb/index closeness across associated hand meshes; 1 means tip gap zero, 0 means gap at least1.5 palm widths.',
    'finger_flicker':'Intrinsic fingertip/palm shape velocity, excluding rigid translation/rotation/uniform scale; 1 means at least3 palm-shape units/s. Unavailable on identity/gap transitions.',
    'torso_lean':'Signed world shoulder-midpoint lateral lean relative to hip midpoint; +/-1 at45degrees.',
    'torso_pitch':'Signed world shoulder-midpoint depth lean relative to hip midpoint; +/-1 at45degrees.',
    'torso_twist':'Signed shoulder-vs-hip yaw difference; +/-1 at60degrees, not whole-body camera yaw.',
    'torso_speed':'RMS rate of torso lean/pitch/twist in their normalized ranges; 1 means at least3 units/s.',
    'posture_novelty':'Fraction of current standardized body deviation outside the frozen past-only PCA vocabulary; not emotion, limb identity or movement intensity. Requires10s continuous supported warmup.',
    'mouth_open':'Real face mesh inner-lip gap / mouth width; fixed0..0.6 ratio, not speech or emotion.',
    'left_eye_open':'Anatomical MediaPipe left eye (362/263), not image-left: eyelid aperture / eye width, fixed EAR .13 to .60. Missing mesh is unknown, not a blink; no attention/gaze inference.',
    'right_eye_open':'Anatomical MediaPipe right eye (33/133), not image-right: independently measured eyelid aperture / eye width, fixed EAR .13 to .60.',
    'brow_height':'Bilateral brow-to-eye-center distance / eye width; 1 means1.5 eye widths. Geometric height, not emotion or a personalized neutral baseline.',
}
# Preserve concise meanings for the unchanged source bank too.
for _name in SOURCE_RANGES:SOURCE_MEANINGS.setdefault(_name,_name.replace('_',' ')+' (existing pose-based control)')


def clip(x,lo=0.,hi=1.):return max(lo,min(hi,x))
def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def norm(a):return hypot(*a)
def distance(a,b):return norm(sub(a,b))
def midpoint(a,b):return tuple((x+y)/2 for x,y in zip(a,b))
def group(row,name):
    value=row.get(name)or[]
    return value[0]if isinstance(value,list)and value and isinstance(value[0],list)else value


def point(points,index,aspect=1.,world=False):
    if not isinstance(points,list)or index>=len(points)or not isinstance(points[index],dict):return None
    p=points[index];xyz=[p.get(k)for k in('x','y','z')];v=p.get('visibility')
    if not all(type(x)in(int,float)and isfinite(x)for x in xyz+[v]):return None
    if not .5<=v<=1.:return None
    x,y,z=xyz
    if world:return (x,y,z)
    if not(0<=x<=1 and 0<=y<=1):return None
    return (x*aspect,y,z*aspect)


class TemporalNovelty:
    """One ten-second qualified prefix fit; fixed mean/scale/axes thereafter."""
    FEATURES=('torso_lean','torso_pitch','torso_twist','left_height','right_height','hand_gap')
    def __init__(self):
        self.last=None;self.samples=[];self.sample_times=[];self.seconds=0.;self.basis=None;self.mean=None;self.scale=None
        self.rank=None;self.frozen_at=None;self.basis_id=None;self.np=None;self.unavailable=False
        self.total=0;self.qualified=0;self.reason='warming_up';self.previous_supported=False
        self.loadings=[];self.frozen_samples=0;self.frozen_seconds=0.

    def update(self,values,t):
        self.total+=1
        vector=[values.get(k)for k in self.FEATURES]
        supported=all(type(v)in(int,float)and isfinite(v)for v in vector)
        dt=None if self.last is None else t-self.last
        continuous=self.previous_supported and dt is not None and 0<dt<=.22
        self.last=t;self.previous_supported=supported
        if not supported:
            if self.basis is None:self.samples=[];self.sample_times=[];self.seconds=0.
            self.reason='missing_vector';return None
        self.qualified+=1
        if self.basis is None:
            if not continuous:self.samples=[];self.sample_times=[];self.seconds=0.
            else:self.seconds+=dt
            self.samples.append(vector)
            self.sample_times.append(t)
            # An uninformative warmup may last longer than ten seconds; retain
            # only the recent ten-second fit window plus its leading sample.
            while len(self.sample_times)>2 and self.sample_times[1]<t-10.:
                self.sample_times.pop(0);self.samples.pop(0)
            if self.seconds<10. or len(self.samples)<12:self.reason='warming_up';return None
            if self.unavailable:self.reason='numpy_unavailable';return None
            if self.np is None:
                try:import numpy as np
                except ImportError:
                    self.unavailable=True;self.reason='numpy_unavailable';return None
                self.np=np
            np=self.np;data=np.array(self.samples,dtype=float);mean=data.mean(axis=0);std=data.std(axis=0)
            if float(std.max())<.015:self.reason='insufficient_variation';return None
            scale=np.maximum(std,.02);z=(data-mean)/scale
            _u,s,vt=np.linalg.svd(z,full_matrices=False)
            rank=int(np.sum(s>max(1e-8,float(s[0])*1e-6)))
            if rank<2:self.reason='insufficient_rank';return None
            basis=vt[:min(3,rank)].copy()
            for axis in basis:
                if axis[int(np.argmax(np.abs(axis)))]<0:axis*=-1
            self.basis=basis;self.mean=mean;self.scale=scale;self.rank=rank;self.frozen_at=t
            self.frozen_samples=len(data);self.frozen_seconds=self.seconds
            self.basis_id=sha256(mean.tobytes()+scale.tobytes()+basis.tobytes()).hexdigest()
            self.loadings=[[(self.FEATURES[int(i)],float(axis[i]))for i in np.argsort(-np.abs(axis))[:2]]for axis in basis]
            self.samples=[];self.sample_times=[];self.reason='frozen_basis_arrival';return None
        if not continuous:self.reason='reacquired_vector';return None
        z=(self.np.asarray(vector)-self.mean)/self.scale;denom=float(z@z)
        residual=z-(z@self.basis.T)@self.basis
        self.reason='available'
        return 0. if denom<1e-6 else clip(float(residual@residual)/denom)

    def status(self):
        return dict(status=self.reason,warmupSeconds=self.frozen_seconds if self.basis is not None else self.seconds,
                    requiredSeconds=10.,samples=self.frozen_samples if self.basis is not None else len(self.samples),
                    supportedFrames=self.qualified,observedFrames=self.total,features=list(self.FEATURES),
                    frozen=self.basis is not None,frozenAt=self.frozen_at,basisId=self.basis_id,
                    components=None if self.basis is None else len(self.basis),rank=self.rank,
                    topLoadings=self.loadings,standardDeviationFloor=.02,refits=False,recurrence='deferred')

    def calibration(self):
        """Exact static calibration for evidence/export; not repeated in context."""
        if self.basis is None:return None
        return dict(mean=self.mean.tolist(),scale=self.scale.tolist(),axes=self.basis.tolist(),basisId=self.basis_id)


class Motion:
    def __init__(self,aspect):
        self.aspect=aspect;self.last=None;self.previous_hands={};self.previous_torso=None
        self.hand_count=None;self.temporal=TemporalNovelty();self.metadata={}
        self.counts={name:0 for name in('pose','hands','torso','face')};self.frames=0

    def _face(self,row):
        status=dict(status='unavailable',space='normalized_face_mesh');self.metadata['face']=status
        quality=row.get('mp_quality');face=group(row,'face')
        if not isinstance(quality,dict)or quality.get('face_ok')is not True:
            status['reason']='tracking_quality';return {}
        if not isinstance(face,list)or len(face)<468:
            status['reason']='no_face_mesh';return {}
        indices=(13,14,78,308,33,160,158,133,153,144,362,385,387,263,373,380,105,334)
        pts={i:point(face,i,self.aspect)for i in indices}
        if any(p is None for p in pts.values()):status['reason']='invalid_face_geometry';return {}
        mouth_width=distance(pts[78],pts[308])
        values={};brows=[]
        for side,idx,brow in [('left',(362,385,387,263,373,380),334),('right',(33,160,158,133,153,144),105)]:
            p=[pts[i]for i in idx];width=distance(p[0],p[3])
            if width<.008:status['reason']='degenerate_eye';return {}
            ear=(distance(p[1],p[5])+distance(p[2],p[4]))/(2*width)
            values[side+'_eye_open']=clip((ear-.13)/.47)
            brows.append(distance(pts[brow],midpoint(p[0],p[3]))/width)
        if mouth_width<.01:status['reason']='degenerate_mouth';return {}
        values['mouth_open']=clip(distance(pts[13],pts[14])/mouth_width/.6)
        values['brow_height']=clip(sum(brows)/2/1.5)
        status.update(status='available',reason=None)
        return values

    def _hand_shape(self,hand):
        if not isinstance(hand,list)or len(hand)!=21:return None
        points=[point(hand,i,self.aspect)for i in range(21)]
        if any(p is None for p in points):return None
        width=distance(points[5],points[17]);length=distance(points[0],points[9])
        projected_width=distance(points[5][:2],points[17][:2]);projected_length=distance(points[0][:2],points[9][:2])
        if not all(isfinite(v)for v in(width,length,projected_width,projected_length)):return None
        if min(width,length,projected_length)<.015 or projected_width/projected_length<.25:return None
        a,b=sub(points[5],points[0]),sub(points[17],points[0])
        area=norm((a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]))
        if not isfinite(area)or area/(width*length)<.05:return None
        # Distance coordinates are invariant to 3D rigid motion and scale.
        scale=(width+length)/2
        shape=tuple(distance(points[t],points[a])/scale for t in(4,8,12,16,20)for a in(0,5,9,17))
        spread=sum(distance(points[a],points[b])for a,b in((8,12),(12,16),(16,20)))/3/width
        pinch=distance(points[4],points[8])/width
        if not all(isfinite(v)for v in shape+(spread,pinch)):return None
        return dict(shape=shape,spread=clip((spread-.3)/.6),pinch=clip(1-pinch/1.5),wrist=points[0])

    def _hands(self,row,fresh,dt):
        quality=row.get('mp_quality');hands=row.get('hands')or[];pose=group(row,'pose')
        status=dict(status='unavailable',detected=len(hands)if isinstance(hands,list)else 0,matchedSides=[])
        self.metadata['hands']=status
        def absent(reason):
            status['reason']=reason;self.previous_hands={};self.hand_count=None;return {}
        if not isinstance(quality,dict)or quality.get('hands_ok')is not True or quality.get('pose_ok')is not True:return absent('tracking_quality')
        if not isinstance(hands,list)or not 1<=len(hands)<=2:return absent('no_hand_mesh')
        wrists=[point(pose,i,self.aspect)for i in(15,16)];shoulders=[point(pose,i,self.aspect)for i in(11,12)]
        if any(p is None for p in wrists+shoulders):return absent('pose_association_unavailable')
        scale=distance(shoulders[0][:2],shoulders[1][:2])
        if scale<.055:return absent('degenerate_shoulders')
        extracted=[self._hand_shape(h)for h in hands]
        if any(h is None for h in extracted):return absent('invalid_or_edge_on_palm')
        candidates=[]
        for assignment in permutations(range(2),len(hands)):
            distances=[distance(h['wrist'][:2],wrists[s][:2])/scale for h,s in zip(extracted,assignment)]
            if max(distances)<=.65:candidates.append((sum(distances),assignment))
        candidates.sort()
        if not candidates:return absent('wrist_distance')
        if len(candidates)>1 and candidates[1][0]-candidates[0][0]<.15:return absent('ambiguous_wrist_assignment')
        matched={('left','right')[s]:h for h,s in zip(extracted,candidates[0][1])}
        continuity=fresh and len(hands)==self.hand_count and matched.keys()==self.previous_hands.keys()
        values=dict(finger_spread=max(h['spread']for h in matched.values()),finger_pinch=max(h['pinch']for h in matched.values()))
        if continuity:
            speeds=[sqrt(sum((v-p)**2 for v,p in zip(h['shape'],self.previous_hands[side]))/len(h['shape']))/dt/3 for side,h in matched.items()]
            values['finger_flicker']=clip(max(speeds))
        self.previous_hands={s:h['shape']for s,h in matched.items()};self.hand_count=len(hands)
        status.update(status='available',matchedSides=sorted(matched),derivativeReady=continuity,reason=None)
        return values

    def _torso(self,row,fresh,dt):
        quality=row.get('mp_quality');world=group(row,'pose_world');pose=group(row,'pose')
        status=dict(status='unavailable',space='metric_pose_world');self.metadata['torso']=status
        pts=[point(world,i,world=True)for i in(11,12,23,24)]
        image=[point(pose,i,self.aspect)for i in(11,12,23,24)]
        if not isinstance(quality,dict)or quality.get('pose_ok')is not True or any(p is None for p in pts+image):
            self.previous_torso=None;status['reason']='tracking_quality_or_geometry';return {}
        ls,rs,lh,rh=pts;up=sub(midpoint(ls,rs),midpoint(lh,rh));shoulder=sub(rs,ls);hips=sub(rh,lh)
        if min(norm(up),norm(shoulder),norm(hips))<.05 or -up[1]<.05:
            self.previous_torso=None;status['reason']='degenerate_torso';return {}
        twist=atan2(shoulder[2],shoulder[0])-atan2(hips[2],hips[0]);twist=(twist+pi)%(2*pi)-pi
        angles=(atan2(up[0],-up[1]),atan2(up[2],-up[1]),twist)
        normalized=(clip(angles[0]/(pi/4),-1,1),clip(angles[1]/(pi/4),-1,1),clip(angles[2]/(pi/3),-1,1))
        values=dict(zip(('torso_lean','torso_pitch','torso_twist'),normalized))
        if fresh and self.previous_torso is not None:
            values['torso_speed']=clip(sqrt(sum((a-b)**2 for a,b in zip(normalized,self.previous_torso))/3)/dt/3)
        self.previous_torso=normalized;status.update(status='available',reason=None)
        return values

    def observe(self,row,t,base):
        dt=None if self.last is None else t-self.last;fresh=dt is not None and 0<dt<=.22
        values=self._hands(row,fresh,dt);values.update(self._torso(row,fresh,dt));values.update(self._face(row))
        novelty=self.temporal.update({**base,**values},t)
        if novelty is not None:values['posture_novelty']=novelty
        self.last=t;self.metadata['temporal']=self.temporal.status()
        self.frames+=1
        quality=row.get('mp_quality');quality=quality if isinstance(quality,dict)else{}
        pose_available=quality.get('pose_ok')is True and any(v is not None for v in base.values())
        for family in self.counts:
            available=pose_available if family=='pose' else self.metadata[family]['status']=='available'
            if available:self.counts[family]+=1
        self.metadata['families']={name:dict(availableFrames=count,observedFrames=self.frames,
                current=pose_available if name=='pose'else self.metadata[name]['status']=='available')
                for name,count in self.counts.items()}
        return values
