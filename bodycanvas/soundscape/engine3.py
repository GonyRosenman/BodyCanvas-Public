"""Shared encounter context and sparse edits on the existing sound performer."""
from copy import deepcopy
import heapq
from .engine import Engine
from . import contract as C
from .delta import validate_decision
from .sequencer import CONTROL_RANGES


class EncounterEngine(Engine):
    def __init__(self, piece, tape, encounter, *, synth=None, session_id='sound3', intervention='none', sequence=None, initial_instrument=None):
        spec=getattr(tape,'spec',None)
        if spec is not None:
            segment=encounter.segment
            if intervention!='wrong_body' and (spec['id']!=segment.source_id or spec['preparedSha256']!=segment.prepared_landmarks_sha256
                or spec['origin']!=segment.source_clock_origin_seconds or spec['video']!=segment.video
                or spec['videoOffset']!=segment.video_offset_seconds):
                raise ValueError('encounter_body_segment_mismatch')
        piece=deepcopy(piece)
        if initial_instrument is not None:
            from .instrument import validate_map
            piece['initialInstrument']=validate_map(initial_instrument)
        piece['narrative']=[dict(atSeconds=e.at_seconds,cueId=e.id,text=e.context.situation,
                                stageGoal=e.context.encounterIntention) for e in encounter.timeline()]
        super().__init__(piece,tape,synth=synth,session_id=session_id,intervention=intervention,automatic_commissions=False)
        self.encounter=encounter
        self.bindings.preserve_instrument_on_context=True
        self._delta_groups={}
        if sequence:
            self.walker.set_mode(sequence['mode'])
            self.walker.set_sequence_pattern(sequence.get('pattern',{}))
        # Authored initial wiring, not a mandatory schema prescription. Agent
        # route edits can replace/remove these just like any other routes.
        self.instrument.base.update({'seq.rate':1.,'seq.density':1.,'seq.swing':0.,'seq.register':0.,'seq.travel':0.,'seq.gate':.7})

    def _at_context(self):
        cues=self.piece['narrative']
        while self.cue_index+1<len(cues) and self.sample>=round(cues[self.cue_index+1]['atSeconds']*C.SR):
            self.cue_index+=1;self.context_revision+=1
            self._cancel_request('encounter_stage_changed')
            # Pending plans are judged in their original scene. Running sound
            # and mappings remain intact; each queued edit rechecks its stage.
            self.trace.append(dict(sample=self.sample,kind='context',cueId=cues[self.cue_index]['cueId'],revision=self.context_revision))

    def _boundary(self):
        # Continue the musical actor during inference; no periodic forced chord
        # or body-event intervention replaces the contextual director.
        self.last_fallback=self.sample
        super()._boundary()

    def _cancel_body_queue(self,reason):
        for entry in list(self.queue):
            if entry[3]=='action' and entry[4].get('kind')=='director.edit':
                a=entry[4];group=self._delta_groups.get(a['owner'])
                if group is not None:
                    group['remaining']-=1
                    if group['remaining']==0:self._finish_group(a['owner'])
        super()._cancel_body_queue(reason)

    def _melody_rate(self):
        multiplier=max(.25,min(4.,self.targets.get('seq.rate',1.)))
        if getattr(self.walker,'mode','phrase')=='phrase':
            return super()._melody_rate()*multiplier
        return self.piece['bpm']/60*multiplier

    def _actor(self):
        self.walker.set_sequence_controls({k:self.targets.get(k,v[2]) for k,v in CONTROL_RANGES.items()})
        super()._actor()

    def snapshot(self,requestId):
        snapshot=super().snapshot(requestId)
        encounter=self.encounter.snapshot(self.sample/C.SR)
        snapshot.update(schema='bodycanvas.soundscape-snapshot/3',encounter=encounter,
                        encounterRevision=encounter['stageRevision'])
        spec=getattr(self.tape,'spec',None)
        if spec is not None:snapshot['body']['inputSource']=dict(sourceId=spec['id'],preparedSha256=spec['preparedSha256'],
            meaning='declared counterfactual body substitution' if self.intervention=='wrong_body' else 'matching shared encounter body')
        snapshot['music']['phrase']=self.walker.snapshot()
        from .sequencer import menus
        from .instrument import edits_schema,TARGET_SPECS
        snapshot['capabilities'].update(sequencer=menus(),bindingEdits=edits_schema(),physicalTargets=deepcopy(TARGET_SPECS))
        self.pending['snapshot']=deepcopy(snapshot)
        return snapshot

    def admit(self,decision,arrivalSample=None):
        if arrivalSample is not None and arrivalSample!=self.sample:
            raise ValueError('admit_requires_current_unrendered_sample')
        identity=decision.get('requestId','invalid');pending=self.pending
        if identity in self.seen_decisions:
            return [self._record(C.receipt(identity,'director','rejected',self.sample,'duplicate_decision'))]
        if pending is None or identity!=pending['snapshot']['requestId']:
            return [self._record(C.receipt(identity,'director','rejected',self.sample,'no_current_request'))]
        try:
            d=validate_decision(decision,pending['snapshot'])
            if d['contextRevision']!=self.context_revision or d['epoch']!=self.epoch:
                raise ValueError('context_or_source_changed')
            if self.sample>=pending['deadline']: raise ValueError('request_expired')
            if self.intervention=='director_held': raise ValueError('director_held')
        except ValueError as exc:
            self.pending=None
            return [self._record(C.receipt(identity,'director','rejected',self.sample,str(exc)))]
        self.seen_decisions.add(identity)
        pending['decision']=deepcopy(d)
        group=dict(decision=d,remaining=len(d['edits']),applied=0,settled=[],deadline=pending['deadline'])
        self._delta_groups[identity]=group
        if not d['edits']:
            self._finish_group(identity)
            return [self.receipts[-1]]
        result=[]
        for index,edit in enumerate(d['edits']):
            earliest=self.sample+C.sample_for_time(edit['afterBeats']*60/self.piece['bpm'])
            at=(C.tick_at_or_after(earliest) if edit['boundary']=='tick' else C.quantize_sample(
                earliest,self.piece['bpm'],self.piece['beatsPerBar'],edit['boundary']))
            a=dict(id=f'{identity}:{index}',owner=identity,kind='director.edit',payload=deepcopy(edit['change']),
                   contextRevision=d['contextRevision'],epoch=d['epoch'],deadline=pending['deadline'],
                   encounterRevision=d['encounterRevision'],expectedHarmonyRevision=d['harmonyRevision'] if edit['change']['kind']=='harmony' else None)
            self._schedule(at,'action',a,1)
            result.append(self._record(C.receipt(a['id'],a['kind'],'scheduled',self.sample,parent=identity,applied=at)))
        return result

    def _finish_group(self,identity):
        group=self._delta_groups.pop(identity)
        d=group['decision']
        if group['applied']==len(d['edits']):
            self.model_memory=d['nextMemory']
        self.applied_decisions.append(dict(sample=self.sample,decision=d,structural=bool(group['applied']),
            receipt=self._record(C.receipt(identity,'director','applied' if group['applied'] or not d['edits'] else 'rejected',
                self.sample,'sparse_edits' if group['applied'] else 'unchanged' if not d['edits'] else 'all_edits_refused',applied=self.sample))))
        if self.pending and self.pending['snapshot']['requestId']==identity:self.pending=None

    def _apply_action(self,a):
        if a['kind']!='director.edit':return super()._apply_action(a)
        group=self._delta_groups.get(a['owner'])
        if group is None:return
        reason=None
        try:
            if a['contextRevision']!=self.context_revision or a['epoch']!=self.epoch:raise ValueError('context_or_source_changed')
            if a['encounterRevision']!=self.encounter.snapshot(self.sample/C.SR)['stageRevision']:raise ValueError('encounter_changed')
            if a['expectedHarmonyRevision'] is not None and a['expectedHarmonyRevision']!=self.harmony_revision:raise ValueError('harmony_changed')
            if self.sample>=a['deadline']:raise ValueError('edit_expired')
            self._change(a['payload'],a['id'],a['owner'])
        except ValueError as exc:reason=str(exc)
        group['remaining']-=1
        if reason is None:group['applied']+=1
        self._record(C.receipt(a['id'],a['kind'],'rejected' if reason else 'applied',self.sample,
                               reason or a['payload']['kind'],parent=a['owner'],applied=None if reason else self.sample))
        if group['remaining']==0:self._finish_group(a['owner'])

    def _change(self,c,identity,owner):
        kind=c['kind'];state={**self.state_view(),'requestId':owner,'mapId':identity}
        if kind=='bindings':
            self._record(self.instrument.apply_edits(c['edits'],state));self._render_instrument()
        elif kind=='targets':
            self._record(self.instrument.set_base({r['target']:r['value']for r in c['values']},state));self._render_instrument()
        elif kind=='sequence':
            # Validate/edit pattern before changing generator mode.
            self.walker.set_sequence_pattern(c['pattern']);self.walker.set_mode(c['mode'])
            self.trace.append(dict(sample=self.sample,kind='sequence.intent',mode=c['mode'],pattern=c['pattern']))
        elif kind=='phrase':
            self.walker.set_plan(c['plan'])
            self.trace.append(dict(sample=self.sample,kind='phrase.intent',requestId=owner,plan=deepcopy(c['plan'])))
        elif kind=='harmony':self._set_harmony(c['edgeId'],c['voicingIntent'],c['transitionBeats'],owner)
        elif kind=='motif':self.walker.set_operation(c['operation'])
        elif kind=='texture':
            self.texture_start=self.texture[:];self.texture_target=c['values'][:];self.texture_from=self.sample
            self.texture_until=self.sample+round(c['transitionBeats']*60/self.piece['bpm']*C.SR)
        elif kind=='orchestration':
            self.orchestration=dict(paletteWeights=c['paletteWeights'][:],roleGains=c['roleGains'][:])
        elif kind in ('beat','overlay'):
            payload=(dict(mode=c['mode'],holdBeats=c['holdBeats']) if kind=='beat' else dict(effect=c['effect'],episodeId=None))
            result=super()._apply_action(C.action(identity,owner,'beat.set' if kind=='beat' else 'overlay.fire',payload,
                                                  self.sample,self.context_revision))
            if result['status']=='rejected':raise ValueError(result['reason'])
        elif kind=='event':
            child=c['consequence'];childkind=child['kind']
            if childkind=='beat':payload=dict(mode=child['mode'],holdBeats=child['holdBeats']);actionkind='beat.set'
            elif childkind=='overlay':payload=dict(effect=child['effect'],episodeId=None);actionkind='overlay.fire'
            else:payload=dict(op=child['operation']);actionkind='motif.op'
            action=C.action(identity+':child',identity,actionkind,payload,self.sample,self.context_revision,quantize='beat')
            promise=dict(id=identity,condition=c['condition'],epoch=self.epoch,contextRevision=self.context_revision,
                         armedSample=self.sample,expiresSample=self.sample+C.sample_for_time(c['ttlSeconds']),actions=[action],state='armed')
            rows=self.bindings.commission(promise,state);self.receipts.extend(rows)
            if any(r['status']=='rejected'for r in rows):raise ValueError('event_refused')
        else:raise ValueError('unknown edit kind')

    def close(self):
        if not self._closed:
            self._cancel_body_queue('source_ended')
        super().close()
