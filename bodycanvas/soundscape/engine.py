"""One chronological sample clock: body evidence, musical actor and admitted goals."""
from __future__ import annotations
import copy
import heapq
import math
from .contract import (SR,BLOCK,TICK,NAMES,NEUTRAL,TARGETS,GRAPH_REVISION,MOTIF_OPS,
    action,receipt,validate_decision,beat_at,sample_at_beat,quantize_sample,tick_at_or_after,PALETTES,STEMS)
from .control import Bindings
from .theory import HarmonyGraph
from .phrase import PhraseActor,menus as phrase_menus
from .instrument import menus as instrument_menus

class Engine:
    def __init__(self,piece,tape,*,synth=None,session_id='soundscape',intervention='none',automatic_commissions=True):
        self.piece=copy.deepcopy(piece);self.tape=tape;self.sample=0;self.session_id=session_id
        self.intervention=intervention
        self.automatic_commissions=automatic_commissions
        if synth is None:
            from .synthesis import Synth
            synth=Synth(piece)
        self.synth=synth;self.bindings=Bindings(piece);self.graph=HarmonyGraph(piece);self.walker=PhraseActor(piece);self.instrument=self.bindings.instrument_router
        initial=self.graph.initial();self.node=initial['node'];self.upper=list(initial['upperMidi']);self.bass=initial['bassMidi']
        self.context_revision=0;self.harmony_revision=0;self.epoch=0;self.cue_index=0
        self.texture=list(piece['initialTexture']);self.texture_start=self.texture[:];self.texture_target=self.texture[:]
        self.texture_from=0;self.texture_until=0;self.beat_mode='off';self.veto_until=0.;self.residence_until=0.
        self.control={'sample':0,'epoch':0,'renderValues':list(NEUTRAL),'available':[False]*8,'fresh':[],'stale':True}
        self.targets={'pad.brightness':.4,'pad.detuneCents':5.,'lead.cutoffHz':1800.,'arp.rateHz':2.,'fx.spaceSend':.15,'fx.wobbleDepth':.08,'stereo.pan':0.}
        self.queue=[];self.counter=0;self.receipts=[];self.trace=[];self.pitch_trace=[];self.note_trace=[]
        self.pending=None;self.cancelled_requests=[];self.seen_decisions=set();self.model_memory='';self.body_memory='';self.applied_decisions=[]
        self.orchestration=dict(paletteWeights=[1./len(piece['palette']) if n in piece['palette'] else 0. for n in PALETTES],roleGains=[1.]*len(STEMS))
        self.instrument_readback={};self.instrument_history=[];self.instrument_trace=[];self._active_lead=None;self._note_ends={};self._lead_gates={}
        self.arp_remaining=0.;self.note_index=0;self.next_drum=0;self.last_fallback=0;self.last_commission=-12*SR;self.commission_index=0
        self.actor_steps=0;self._note_id_sample=-1;self._note_ordinals={}
        self._pitch_events=[dict(voiceId=i,sample=0,targetMidi=float(m),durationSamples=1,curve='smoothstep',gate=True) for i,m in enumerate(self.upper+[self.bass])]
        self._note_events=[];self._closed=False;self.last_readback={}
        self._due_body_entry=None;self._overlay_until=[];self._last_overlay=-SR;self._effect_last={}

    def state_view(self):
        return dict(sample=self.sample,beat=self.beat,bpm=self.piece['bpm'],beatsPerBar=self.piece['beatsPerBar'],
            contextRevision=self.context_revision,epoch=self.epoch,harmonyRevision=self.harmony_revision,
            harmonicNode=self.node,upperMidi=self.upper[:],bassMidi=self.bass,beatMode=self.beat_mode,
            vetoUntilBeat=self.veto_until,residenceUntilBeat=self.residence_until,
            activeTransition=self.texture_until if self.texture_until>self.sample else None,
            textureCurrent=self.texture[:],textureTarget=self.texture_target[:],motifOperation=self.walker.operation,
            phrasePlan=copy.deepcopy(self.walker.current_plan),orchestration=copy.deepcopy(self.orchestration))

    @property
    def beat(self):return beat_at(self.sample,self.piece['bpm'])

    def _record(self,r):self.receipts.append(r);return r

    def _schedule(self,sample,kind,value,priority=2):
        self.counter+=1;heapq.heappush(self.queue,(int(sample),priority,self.counter,kind,value))

    def _cancel_request(self,reason):
        if self.pending:
            identity=self.pending['snapshot']['requestId']
            self._record(receipt(identity,'director','cancelled',self.sample,reason))
            self.cancelled_requests.append((identity,reason));self.pending=None

    def _cancel_body_queue(self,reason):
        keep=[]
        for entry in self.queue:
            if entry[3]=='action':
                a=entry[4];self._record(receipt(a['id'],a['kind'],'cancelled',self.sample,reason,parent=a['owner']))
            elif entry[3]=='body_map':
                self._record(receipt(entry[4]['decision']['requestId']+':body','body.map','cancelled',self.sample,reason,parent=entry[4]['decision']['requestId']))
            else:keep.append(entry)
        self.queue=keep;heapq.heapify(self.queue)

    def _at_context(self):
        cues=self.piece['narrative']
        while self.cue_index+1<len(cues) and self.sample>=round(cues[self.cue_index+1]['atSeconds']*SR):
            self.cue_index+=1;self.context_revision+=1;self._cancel_request('context_changed');self._cancel_body_queue('context_changed')
            if hasattr(self.bindings,'cancel_context'):
                result=self.bindings.cancel_context(self.state_view())
                if result:self.receipts.extend(result)
            self.trace.append(dict(sample=self.sample,kind='context',cueId=cues[self.cue_index]['cueId'],revision=self.context_revision))

    def _tick(self):
        self.control=self.tape.tick(self.sample)
        if self.control['epoch']!=self.epoch:
            self.epoch=self.control['epoch'];self._cancel_request('epoch_changed');self._cancel_body_queue('epoch_changed')
        self._ensure_commission()
        result=self.bindings.tick(self.control,self.state_view())
        self.receipts.extend(result['receipts'])
        # Enrich the same source tick after the unchanged physical episode detector.
        # MotionFeatures/router are idempotent at an identical sample; no second pole.
        self.control['instrumentFeatures']=self.tape.motion_features.tick(
            self.sample,self.control,self.bindings.stillness_support(self.sample))
        self._render_instrument()
        for proposed in result['actions']:
            if self.intervention=='events_disabled':
                self._record(receipt(proposed['id'],proposed['kind'],'rejected',self.sample,'events_disabled',parent=proposed['owner']))
                continue
            at=quantize_sample(max(self.sample,proposed['earliestSample']),self.piece['bpm'],self.piece['beatsPerBar'],proposed['quantize'])
            priority=0 if proposed['kind']=='beat.set'and proposed['payload']['mode']=='off'else 2
            self._schedule(at,'action',proposed,priority)

    def _render_control(self):
        if self.intervention!='held_expression':return self.control
        neutral=copy.deepcopy(self.control);neutral['renderValues']=list(NEUTRAL)
        features=neutral.get('instrumentFeatures')
        if features:
            features['values'].update(dict(zip(NAMES,NEUTRAL)))
            features['values'].update(speed=0.,impulse=0.,opening_velocity=0.,stillness_pressure=0.)
        return neutral

    def _render_instrument(self):
        control=self._render_control()
        result=self.instrument.tick(control.get('instrumentFeatures'),control,self.state_view())
        self.targets.update(result['targets']);self.instrument_readback=result['readback']
        if self.instrument_history and self.instrument_history[-1]['sample']==self.sample:self.instrument_history.pop()
        self.instrument_history.append(dict(sample=self.sample,intervention=self.intervention,
            measuredFeatures=copy.deepcopy({k:self.control['instrumentFeatures'][k]for k in ('values','available')})if self.control.get('instrumentFeatures')else None,
            renderedFeatures=copy.deepcopy({k:control['instrumentFeatures'][k]for k in ('values','available')})if control.get('instrumentFeatures')else None,
            targets=self.targets.copy(),mapId=self.instrument_readback['mapId']))
        del self.instrument_history[:-16]
        compact=dict(sample=self.sample,mapId=self.instrument_readback['mapId'],intervention=self.intervention,measuredFeatures={k:v for k,v in self.control.get('instrumentFeatures',{}).get('values',{}).items()if k not in NAMES},renderedFeatures={k:v for k,v in control.get('instrumentFeatures',{}).get('values',{}).items()if k not in NAMES},targets=self.targets.copy(),epoch=self.epoch,stale=self.control['stale'])
        if self.instrument_trace and self.instrument_trace[-1]['sample']==self.sample:self.instrument_trace[-1]=compact
        else:self.instrument_trace.append(compact)

    def _ensure_commission(self):
        if not self.automatic_commissions:return
        if self.sample-self.last_commission<12*SR:return
        pending=getattr(self.bindings,'pending_promise',None)
        if pending is not None and pending.get('state')=='armed':return
        self.last_commission=self.sample;self.commission_index+=1
        condition='movement_build' if self.commission_index%2 else 'opening_held'
        identity=f'body-commission-{self.commission_index}'
        effect=('echo_throw','shimmer','swirl')[(self.commission_index-1)%3]
        children=[action(identity+':fx',identity,'overlay.fire',dict(effect=effect,episodeId=None),self.sample,self.context_revision)]
        if self.commission_index%2:
            children.insert(0,action(identity+':beat',identity,'beat.set',dict(mode='pulse'if self.texture[0]>.5 else 'ghost',holdBeats=2),self.sample,self.context_revision,quantize='beat'))
        promise=dict(id=identity,condition=condition,epoch=self.epoch,contextRevision=self.context_revision,
            armedSample=self.sample,expiresSample=self.sample+24*SR,actions=children,state='armed')
        self.receipts.extend(self.bindings.commission(promise,self.state_view()))

    def _model_precondition(self,decision):
        if decision['contextRevision']!=self.context_revision:return 'context_revision_mismatch'
        if decision['epoch']!=self.epoch:return 'epoch_mismatch'
        if decision['harmonyRevision']!=self.harmony_revision:return 'harmony_revision_mismatch'
        if decision['beatIntent']=='on' and self._due_body_entry not in (None,decision['beatMode']):return 'body_same_sample_priority'
        if decision['beatIntent']=='on' and self.beat<self.residence_until and self.beat_mode!=decision['beatMode']:return 'body_residence'
        if decision['overlay']!='none' and self._overlay_reason(decision['overlay']):return self._overlay_reason(decision['overlay'])
        return None

    def _overlay_reason(self,effect):
        self._overlay_until=[s for s in self._overlay_until if s>self.sample]
        if len(self._overlay_until)>=2:return 'overlay_budget'
        if self.sample-self._last_overlay<round(.35*SR):return 'overlay_global_cooldown'
        if self.sample-self._effect_last.get(effect,-SR)<SR:return 'overlay_effect_cooldown'
        return None

    def admit(self,decision,arrivalSample=None):
        if arrivalSample is None:arrivalSample=self.sample
        if arrivalSample!=self.sample:raise ValueError('admit_requires_current_unrendered_sample')
        identity=decision.get('requestId','invalid')
        if identity in self.seen_decisions:return [self._record(receipt(identity,'director','rejected',self.sample,'duplicate_decision'))]
        pending=self.pending
        if pending is None or identity!=pending['snapshot']['requestId']:
            return [self._record(receipt(identity,'director','rejected',self.sample,'no_current_request'))]
        try:validate_decision(decision,pending['snapshot'])
        except ValueError as error:
            self.pending=None;return [self._record(receipt(identity,'director','rejected',self.sample,str(error)))]
        # A route plan has no harmonic dependency and must not wait for a bar.
        # The musical bundle retains its own stricter preconditions and memory.
        shared=None
        if decision['contextRevision']!=self.context_revision:shared='context_revision_mismatch'
        elif decision['epoch']!=self.epoch:shared='epoch_mismatch'
        elif self.sample>=pending['deadline']:shared='request_expired'
        if shared or self.intervention=='director_held':
            self.pending=None
            return [self._record(receipt(identity,'director','rejected',self.sample,shared or 'director_held'))]
        self.seen_decisions.add(identity)
        body_at=tick_at_or_after(self.sample)
        result=[]
        if body_at<pending['deadline']:
            self._schedule(body_at,'body_map',dict(decision=copy.deepcopy(decision),deadline=pending['deadline']),1)
            result.append(self._record(receipt(identity+':body','body.map','scheduled',self.sample,'next_control_tick',parent=identity,applied=body_at)))
        else:result.append(self._record(receipt(identity+':body','body.map','rejected',self.sample,'commit_after_expiry',parent=identity)))
        changes_pitch=decision['edgeId']!='hold' or decision['voicingIntent']!='keep'
        at=quantize_sample(self.sample,self.piece['bpm'],self.piece['beatsPerBar'],'bar'if changes_pitch else 'beat')
        reason=self._model_precondition(decision)
        if at>=pending['deadline']:reason='commit_after_expiry'
        if reason:
            self.pending=None
            result.append(self._record(receipt(identity,'director','rejected',self.sample,reason)))
        else:
            pending['decision']=copy.deepcopy(decision);pending['commit']=at
            self._schedule(at,'model',copy.deepcopy(decision),0 if decision['beatIntent']=='off'else 2)
            result.append(self._record(receipt(identity,'director','scheduled',self.sample,'musical_bundle',applied=at)))
        return result

    def _apply_body_map(self,payload):
        d=payload['decision'];reason=None
        if d['contextRevision']!=self.context_revision:reason='context_revision_mismatch'
        elif d['epoch']!=self.epoch:reason='epoch_mismatch'
        elif self.sample>=payload['deadline']:reason='request_expired'
        if reason:
            self._record(receipt(d['requestId']+':body','body.map','rejected',self.sample,reason,parent=d['requestId']));return
        state={**self.state_view(),'requestId':d['requestId'],'mapId':d['requestId']+':body'}
        self._record(self.instrument.set_map(d['bodyMap'],state));self.body_memory=d['bodyMemory']
        self._render_instrument()

    def snapshot(self,requestId):
        if self.pending:raise RuntimeError('request_already_pending')
        latest=getattr(self.tape,'latest_frame',None)
        available=dict(zip(NAMES,self.control['available']))
        edges=self.graph.candidates(self.node,self.upper)
        cue=self.piece['narrative'][self.cue_index]
        result=dict(schema='bodycanvas.soundscape-snapshot/2',sessionId=self.session_id,requestId=requestId,
            cutoffSample=self.sample,lastObservedOriginalFrame=None if latest is None else latest['originalFrame'],
            contextRevision=self.context_revision,epoch=self.epoch,harmonyRevision=self.harmony_revision,graphRevision=GRAPH_REVISION,
            transport=dict(sample=self.sample,beat=self.beat,bpm=self.piece['bpm'],beatsPerBar=self.piece['beatsPerBar'],committedThroughSample=self.sample-1,remainingSeconds=max(0,self.piece['duration']-self.sample/SR)),
            body=dict(windows=[self.tape.summary(self.sample,s)for s in (.25,2,8)],available=available,recentEpisodes=copy.deepcopy(self.bindings.episodes[-12:]),
                instrumentFeatures=copy.deepcopy(self.control.get('instrumentFeatures')),recentInstrumentTicks=copy.deepcopy(self.instrument_history),
                activeMap=copy.deepcopy(self.instrument_readback),bodyMemory=self.body_memory),
            narrative=copy.deepcopy(cue),
            music=dict(harmonicNode=self.node,upperMidi=self.upper[:],bassMidi=self.bass,motifId=getattr(self.walker,'cell_id','A'),
                cursor=self.walker.cursor,operation=self.walker.operation,beatMode=self.beat_mode,vetoUntilBeat=self.veto_until,
                textureCurrent=self.texture[:],textureTarget=self.texture_target[:],activeTransition=self.texture_until if self.texture_until>self.sample else None,modelMemory=self.model_memory,
                phrase=self.walker.snapshot(),effectiveMelodyBeatsPerSecond=self._melody_rate(),orchestration=copy.deepcopy(self.orchestration),
                recentDevelopments=copy.deepcopy([dict(sample=a['sample'],rationale=a['decision']['rationale'],
                    **({'edits':a['decision']['edits'],'execution':a['receipt']} if a['decision']['schema']=='bodycanvas.soundscape-decision/3'
                       else {'phrase':a['decision']['phrase'],'orchestration':a['decision']['orchestration']})) for a in self.applied_decisions[-6:]])),
            allowedEdges=[{k:e[k]for k in ('id','to','label','upperMidi','bassMidi','cost')}for e in edges],
            capabilities=dict(phrase=phrase_menus(),instrument=instrument_menus(),paletteOrder=list(PALETTES),roleOrder=list(STEMS)),executedReceipts=copy.deepcopy([r for r in self.receipts if r['status']=='applied'][-10:]))
        self.pending={'snapshot':result,'deadline':self.sample+14*SR,'decision':None,'commit':None}
        self.trace.append(dict(kind='request',sample=self.sample,requestId=requestId))
        return result

    def fail_request(self,requestId,reason):
        if self.pending and self.pending['snapshot']['requestId']==requestId:self._cancel_request(reason)

    def _set_harmony(self,edge,intent,duration,owner):
        self.graph.current_node=self.node
        target=self.graph.realize(edge,self.upper,voicingIntent=intent)
        changed=target['node']!=self.node or tuple(target['upperMidi'])!=tuple(self.upper) or target['bassMidi']!=self.bass
        if changed:
            self.node=target['node'];self.upper=list(target['upperMidi']);self.bass=target['bassMidi'];self.graph.current_node=self.node
            self.harmony_revision+=1;self.last_fallback=self.sample
            seconds=duration*60/self.piece['bpm']
            for i,midi in enumerate(self.upper+[self.bass]):
                p=dict(voiceId=i,sample=self.sample,targetMidi=float(midi),durationSamples=round(min(seconds,.9 if i<4 else .12)*SR),curve='smoothstep',gate=True)
                self._pitch_events.append(p);self.pitch_trace.append({**p,'owner':owner,'node':self.node})
        return changed

    def _apply_model(self,d):
        if not self.pending or self.pending['snapshot']['requestId']!=d['requestId']:return
        reason=self._model_precondition(d)
        if self.sample>=self.pending['deadline']:reason='request_expired'
        if reason:
            self._record(receipt(d['requestId'],'director','rejected',self.sample,reason));self.pending=None;return
        before=self.state_view();changed=self._set_harmony(d['edgeId'],d['voicingIntent'],d['transitionBeats'],d['requestId'])
        motif_changed=d['motifOp']!=self.walker.operation
        self.walker.set_operation(d['motifOp']);self.walker.set_plan(d['phrase'])
        self.orchestration=copy.deepcopy(d['orchestration'])
        self.trace.append(dict(kind='phrase.intent',sample=self.sample,requestId=d['requestId'],plan=copy.deepcopy(d['phrase'])))
        self.texture_start=self.texture[:];self.texture_target=list(d['textureTarget']);self.texture_from=self.sample
        self.texture_until=self.sample+round(d['transitionBeats']*60/self.piece['bpm']*SR)
        intent=d['beatIntent']
        if intent in ('on','off'):
            self._apply_action(action(d['requestId']+':beat','model','beat.set',dict(mode='off'if intent=='off'else d['beatMode'],holdBeats=d['beatHoldBeats']),self.sample,self.context_revision))
        elif intent=='arm':
            child=action(d['requestId']+':bodybeat',d['requestId'],'beat.set',dict(mode=d['beatMode'],holdBeats=d['beatHoldBeats']),self.sample,self.context_revision,quantize='beat')
            promise=dict(id=d['requestId']+':promise',condition=d['beatCondition'],epoch=self.epoch,contextRevision=self.context_revision,armedSample=self.sample,expiresSample=self.sample+24*SR,actions=[child],state='armed')
            self.receipts.extend(self.bindings.commission(promise,self.state_view()))
        if d['overlay']!='none':self._apply_action(action(d['requestId']+':overlay','model','overlay.fire',dict(effect=d['overlay'],episodeId=None),self.sample,self.context_revision))
        self.model_memory=d['nextMemory'];self.last_fallback=self.sample;self.pending=None
        r=self._record(receipt(d['requestId'],'director','applied',self.sample,'structural_change'if changed or motif_changed else 'goal_update',applied=self.sample,before=before,after=self.state_view()))
        self.applied_decisions.append(dict(sample=self.sample,decision=d,structural=changed or motif_changed,receipt=r))

    def _apply_action(self,a):
        before=self.state_view();kind=a['kind'];p=a['payload'];reason=None
        if a['contextRevision']!=self.context_revision:reason='context_revision_mismatch'
        elif a['expectedHarmonyRevision']is not None and a['expectedHarmonyRevision']!=self.harmony_revision:reason='harmony_revision_mismatch'
        if reason:return self._record(receipt(a['id'],kind,'rejected',self.sample,reason,parent=a['owner']))
        if kind=='beat.set':
            if p['mode']=='off':
                self.beat_mode='off';self.veto_until=self.beat+p['holdBeats'];self.residence_until=0
            elif a['owner']=='model':
                self.veto_until=0;self.beat_mode=p['mode'];self.residence_until=self.beat+p['holdBeats']
            elif self.beat<self.veto_until:reason='off_veto'
            elif self.beat<self.residence_until and self.beat_mode!=p['mode']:reason='body_residence'
            else:self.beat_mode=p['mode'];self.residence_until=self.beat+2
        elif kind=='overlay.fire':
            reason=self._overlay_reason(p['effect'])
            if reason is None:
                self._overlay_until.append(self.sample+round(1.5*SR));self._last_overlay=self.sample;self._effect_last[p['effect']]=self.sample
                self._new_note('overlay',60,.6,round(1.5*SR),'effect:'+p['effect'],pan=self.targets['stereo.pan'])
        elif kind=='harmony.edge':
            self._cancel_request('body_harmonic_preemption');self._set_harmony(p['edgeId'],'keep',p['durationBeats'],a['owner'])
        elif kind=='motif.op':self.walker.set_operation(p['op'])
        elif kind=='texture.to':
            self.texture_start=self.texture[:];self.texture_target=p['sixCoordinates'][:];self.texture_from=self.sample
            self.texture_until=self.sample+round(p['durationBeats']*60/self.piece['bpm']*SR)
        elif kind=='promise.arm':self.receipts.extend(self.bindings.commission(a,self.state_view()))
        elif kind=='binding.set':pass  # Bindings installs its admitted route before emitting it.
        return self._record(receipt(a['id'],kind,'rejected'if reason else'applied',self.sample,reason or'',parent=a['owner'],applied=None if reason else self.sample,before=before,after=self.state_view()))

    def _new_note(self,role,midi,velocity,duration,owner,pan=0,musical_gate=None,**metadata):
        if self._note_id_sample!=self.sample:
            self._note_id_sample=self.sample;self._note_ordinals={}
        key=(role,int(midi),owner);ordinal=self._note_ordinals.get(key,0);self._note_ordinals[key]=ordinal+1
        identity=f'{role}:{self.sample}:{int(midi)}:{owner}:{ordinal}';self.note_index+=1
        n=dict(id=identity,role=role,sample=self.sample,durationSamples=max(1,int(duration)),midi=int(max(0,min(127,midi))),velocity=max(.001,min(1,float(velocity))),pan=float(pan),owner=owner,on=True,**metadata)
        self._note_ends[identity]=self.sample+n['durationSamples']
        if role=='lead':self._active_lead=n
        self._note_events.append(n);self.note_trace.append(n.copy())
        off={**n,'sample':self.sample+n['durationSamples'],'durationSamples':0,'velocity':0.,'on':False}
        if musical_gate is not None:self._lead_gates[identity]=dict(remaining=float(musical_gate),note=n)
        else:self._schedule(off['sample'],'off',off,0)
        return n

    def _release_lead(self,identity):
        gate=self._lead_gates.pop(identity);note=gate['note']
        off={**note,'sample':self.sample,'durationSamples':0,'velocity':0.,'on':False}
        self._note_events.append(off);self.note_trace.append(off.copy());self._note_ends.pop(identity,None)
        if self._active_lead and self._active_lead['id']==identity:self._active_lead=None

    def _melody_rate(self):
        # Phrase durations are quarter-note beats. Body rate is a bounded
        # multiplier around the authored rate, so tempo retains real meaning.
        base=max(.4,self.instrument.base['arp.rateHz'])
        ratio=max(.55,min(2.5,self.targets['arp.rateHz']/base))
        return self.piece['bpm']/60*ratio

    def _actor(self):
        if self.arp_remaining<=1e-8:
            summary=self.tape.summary(self.sample,2)
            step=self.walker.next_event(self.node,self.upper,summary,dict(op=self.walker.operation,activation=self.texture[0],tension=self.texture[4]))
            self.arp_remaining=step['beats'];self.actor_steps+=1
            duration=round(step['beats']/self._melody_rate()*SR*step['gateRatio'])
            tie_applied=False
            if step['rest']:
                # A new rest releases owned gates, including a previous legato
                # overlap. Persistent instrument/FX release tails remain causal.
                for identity in list(self._lead_gates):self._release_lead(identity)
            if not step['rest']:
                if not step['legato']:
                    # Fingered native portamento must see all old gates off
                    # before a detached/staccato attack can retrigger its envelope.
                    for identity in list(self._lead_gates):self._release_lead(identity)
                active=self._active_lead
                if step['tie'] and active and active['midi']==step['midi'] and active['id']in self._lead_gates:
                    gate=self._lead_gates[active['id']];gate['remaining']=max(gate['remaining'],step['beats']*step['gateRatio'])
                    tie_applied=True
                else:
                    self._new_note('lead',step['midi'],step['velocity']*(.65+.35*self.texture[0]),duration,'actor',self.targets['stereo.pan']*.65,
                        articulation=step['articulation'],glideSeconds=step['glideSeconds'],musical_gate=step['beats']*step['gateRatio'])
                if self.actor_steps%3==0 or self.texture[3]>.65:
                    self._new_note('material',step['midi']-12,.35+.25*self.texture[3],max(duration,round(.35*SR)),'actor',-self.targets['stereo.pan']*.5)
            if not self.trace or self.walker.history[-1]['phraseId']!=getattr(self,'_last_phrase_id',None):
                self._last_phrase_id=step['phraseId']
                mode=getattr(self.walker,'mode','phrase')
                self.trace.append(dict(sample=self.sample,kind='phrase.begin' if mode=='phrase' else 'sequence.begin',phraseId=step['phraseId'],
                    plan=copy.deepcopy(self.walker.current_plan) if mode=='phrase' else copy.deepcopy(self.walker.sequencer.snapshot())))
            self.trace.append(dict(sample=self.sample,kind='motif',**step,
                executedOperation=self.walker.history[-1]['operation'],commissionedOperation=self.walker.operation if getattr(self.walker,'mode','phrase')=='phrase' else self.walker.mode,tieApplied=tie_applied))
        if self.sample>=self.next_drum:
            subdivision=round(self.beat*4);self.next_drum=sample_at_beat((subdivision+1)/4,self.piece['bpm'])
            if self.beat_mode!='off' and self.beat>=self.veto_until:
                accent=subdivision%16
                if accent in (0,8)or(self.beat_mode=='broken'and accent in (7,13)):
                    self._new_note('kick',36,.55 if accent==0 else .42,round(.18*SR),'beat')
                if accent in (4,12) and self.beat_mode!='ghost':self._new_note('snare',38,.38,round(.16*SR),'beat')
                if subdivision%(4 if self.beat_mode=='ghost'else 2)==0:self._new_note('hat',42,.16+.12*self.texture[0],round(.05*SR),'beat',.3)

    def _palette_weights(self):
        a,b,s,g,t,m=self.texture
        scores={'warm':.2+(1-b)*(1-g),'glass':.2+b*(.4+s),'reed':.2+(1-g)*(.4+t),
            'metal':.2+g*(.4+t),'choir':.2+s*(1-a*.6),'plucked':.2+a*(1-s*.6),
            'bowed':.2+(1-a)*(.4+s),'electric':.2+a*(.4+m)}
        selected={name:scores[name]for name in self.piece['palette']};total=sum(selected.values())
        return {name:weight/total for name,weight in selected.items()}

    def _boundary(self):
        self._at_context()
        if self.pending and self.sample>=self.pending['deadline']:self._cancel_request('request_expired')
        if self.sample%TICK==0:self._tick()
        self._due_body_entry=next((q[4]['payload']['mode'] for q in self.queue if q[0]<=self.sample and q[3]=='action' and q[4]['kind']=='beat.set' and q[4]['owner']!='model' and q[4]['payload']['mode']!='off'),None)
        while self.queue and self.queue[0][0]<=self.sample:
            _,_,_,kind,value=heapq.heappop(self.queue)
            if kind=='off':
                if self._note_ends.get(value['id'])==self.sample:
                    self._note_events.append(value);self._note_ends.pop(value['id'],None)
            elif kind=='model':self._apply_model(value)
            elif kind=='body_map':self._apply_body_map(value)
            else:self._apply_action(value)
        self._due_body_entry=None
        if self.sample%TICK==0 and self.texture_until>self.texture_from:
            u=min(1,max(0,(self.sample-self.texture_from)/(self.texture_until-self.texture_from)))
            u=u*u*(3-2*u);self.texture=[a+(b-a)*u for a,b in zip(self.texture_start,self.texture_target)]
        if self.pending is None and self.sample-self.last_fallback>=16*SR and self.sample==quantize_sample(self.sample,self.piece['bpm'],self.piece['beatsPerBar'],'bar'):
            edges=self.graph.candidates(self.node,self.upper)
            if edges:
                edge=edges[(self.commission_index+self.context_revision)%len(edges)]
                self._set_harmony(edge['id'],'keep',1,'fallback')
                self._record(receipt('fallback:'+str(self.sample),'harmony.edge','applied',self.sample,'symbolic_fallback',applied=self.sample))
        for identity,gate in list(self._lead_gates.items()):
            if gate['remaining']<=1e-8:self._release_lead(identity)
        self._actor()

    def process_block(self,frames=BLOCK):
        import numpy as np
        if not 1<=frames<=BLOCK:raise ValueError('block_frames')
        start=self.sample;end=start+frames;parts=[];stem_parts={};receipt_start=len(self.receipts)
        while self.sample<end:
            self._boundary()
            rate=self._melody_rate()
            next_arp=self.sample+max(1,math.ceil(self.arp_remaining*SR/rate-1e-7))
            future=[end,((self.sample//TICK)+1)*TICK,next_arp,self.next_drum]
            if self._lead_gates:future.append(self.sample+max(1,math.ceil(min(g['remaining']for g in self._lead_gates.values())*SR/rate-1e-7)))
            if self.queue:future.append(self.queue[0][0])
            if self.pending:future.append(self.pending['deadline'])
            else:
                fallback_at=quantize_sample(max(self.sample+1,self.last_fallback+16*SR),self.piece['bpm'],self.piece['beatsPerBar'],'bar')
                future.append(fallback_at)
            if self.cue_index+1<len(self.piece['narrative']):future.append(round(self.piece['narrative'][self.cue_index+1]['atSeconds']*SR))
            stop=min(s for s in future if s>self.sample);n=stop-self.sample
            render_control=self._render_control();values=render_control['renderValues']
            scalar={**self.targets,'textureCurrent':self.texture[:],'bpm':self.piece['bpm'],'beatMode':self.beat_mode,
                'paletteWeights':self._palette_weights(),'orchestration':copy.deepcopy(self.orchestration),'totalFrames':round(self.piece['duration']*SR),'durationSeconds':self.piece['duration']}
            plan=dict(startSample=self.sample,frames=n,controls=[dict(offset=0,values=values,targets=self.targets.copy(),available=render_control['available'],stale=render_control['stale'],epoch=self.epoch,instrumentFeatures=render_control.get('instrumentFeatures'))],
                pitchTargets=self._pitch_events,notes=self._note_events,scalarAtStart=scalar)
            output=self.synth.process(plan);self.last_readback=output.get('readback',{})
            parts.append(output['mix'])
            for key,array in output['stems'].items():stem_parts.setdefault(key,[]).append(array)
            self._pitch_events=[];self._note_events=[];self.arp_remaining-=n*rate/SR
            for gate in self._lead_gates.values():gate['remaining']-=n*rate/SR
            self.sample=stop
        return dict(mix=np.concatenate(parts),stems={k:np.concatenate(v)for k,v in stem_parts.items()},receipts=self.receipts[receipt_start:],readback=self.last_readback)

    def close(self):
        if not self._closed:self.synth.close();self._closed=True
