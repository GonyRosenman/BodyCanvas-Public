"""Owned WSL Codex transport; never called from an audio callback or native DSP."""
from __future__ import annotations
import datetime
import json
import os
from pathlib import Path
import queue
import selectors
import signal
import subprocess
import threading
import time

from .contract import decision_schema, validate_decision, sha256

CODEX = Path('codex')
FEATURES_OFF = ('shell_tool','shell_snapshot','apps','plugins','remote_plugin',
    'plugin_discovery_prefetch','multi_agent','multi_agent_v2','browser_use',
    'browser_use_external','in_app_browser','computer_use','image_generation',
    'view_image','code_mode','goals','memories','hooks','sleep_tool','tool_suggest',
    'skill_search','skill_mcp_dependency_install','daemon_auto_start')

class DirectorClient:
    def __init__(self,out,*,executable=CODEX,model='gpt-6.1-sol',effort='low',timeout=30.,
                 context_projection=False,instruction_root=None,compact_intent=False,feedback_view=False):
        self.out=Path(out);self.out.mkdir(parents=True,exist_ok=True)
        self.executable=Path(executable);self.model=model;self.effort=effort;self.timeout=timeout
        self.results=queue.Queue();self.lock=threading.Lock();self.process=None
        self.thread=None;self.request_id=None;self.cancelled=threading.Event()
        self.context_projection=context_projection
        self.instruction_root=None if instruction_root is None else Path(instruction_root)
        self.compact_intent=compact_intent
        self.feedback_view=feedback_view

    def submit(self,snapshot):
        if self.thread is not None and self.thread.is_alive():raise RuntimeError('director_already_inflight')
        self.cancelled.clear();self.request_id=snapshot['requestId']
        self.thread=threading.Thread(target=self._safe_run,args=(snapshot,),daemon=False)
        self.thread.start()

    def poll(self):
        try:return self.results.get_nowait()
        except queue.Empty:return None

    @property
    def inflight(self):return self.thread is not None and self.thread.is_alive()

    def cancel(self,request_id=None):
        with self.lock:
            if request_id is not None and request_id!=self.request_id:return
            self.cancelled.set()
            process=self.process
        if process is not None:self._stop(process)

    def close(self):
        self.cancel()
        if self.thread is not None:self.thread.join(self.timeout+5)
        if self.thread is not None and self.thread.is_alive():raise RuntimeError('owned_director_not_settled')

    @staticmethod
    def _stop(process):
        if process.poll() is not None:return
        try:os.killpg(process.pid,signal.SIGTERM)
        except ProcessLookupError:pass
        try:process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            process.wait(timeout=2)

    def _command(self,folder,instructions=None):
        empty=folder/'empty-cwd';empty.mkdir()
        args=[str(self.executable),'exec','--ignore-user-config','--strict-config',
              '--ephemeral','--json','--skip-git-repo-check','--sandbox','read-only',
              '-C',str(empty),'--model',self.model,'--output-schema',str(folder/'decision.schema.json'),
              '--output-last-message',str(folder/'decision.raw.json'),'--color','never']
        config={'model_provider':'openai','model_reasoning_effort':self.effort,
            'forced_login_method':'chatgpt','approval_policy':'never','web_search':'disabled',
            'mcp_servers':{},'agents.enabled':False,'tools.update_plan.enabled':False,
            'tools.experimental_request_user_input.enabled':False,'skills.include_instructions':False,
            'skills.bundled.enabled':False,'project_doc_max_bytes':0,
            'model_instructions_file':str(instructions or Path(__file__).with_name('director_instructions.txt')),
            'features.code_mode_host':True}
        config.update({'features.'+name:False for name in FEATURES_OFF})
        for key,value in config.items():args+=['-c',key+'='+('{}'if value=={}else json.dumps(value))]
        return args+['-']

    def _safe_run(self,snapshot):
        started=time.monotonic()
        try:self._run(snapshot)
        except BaseException as error:
            with self.lock:
                if self.process is not None:self._stop(self.process);self.process=None
            result=dict(requestId=snapshot['requestId'],decision=None,
                issues=['transport_preparation:'+type(error).__name__+':'+str(error)[:500]],
                elapsedSeconds=time.monotonic()-started,firstEventSeconds=None,exitCode=None,usage=[],events=[],
                requestSha256=sha256(snapshot),responseSha256=None,ownedProcessSettled=True)
            try:
                (self.out/(snapshot['requestId']+'-preparation-failure-'+str(time.time_ns())+'.json')).write_text(json.dumps(result,indent=2)+'\n')
            finally:self.results.put(result)

    def _run(self,snapshot):
        folder=self.out/snapshot['requestId'];folder.mkdir()
        request_bytes=json.dumps(snapshot,sort_keys=True,allow_nan=False).encode()
        (folder/'snapshot.json').write_bytes(request_bytes)
        model_bytes=request_bytes;projection_format=None;model_snapshot=snapshot
        if self.feedback_view:
            from ..livecoding.feedback import decision_view
            model_snapshot,selection=decision_view(snapshot)
            model_bytes=json.dumps(model_snapshot,sort_keys=True,allow_nan=False).encode()
            (folder/'feedback-view.json').write_text(json.dumps(selection,indent=2)+'\n')
        if self.context_projection and snapshot.get('schema')=='bodycanvas.livecoding-snapshot/1':
            from ..livecoding.context import project_snapshot,FORMAT
            projection=project_snapshot(model_snapshot);model_bytes=projection.rendered;projection_format=FORMAT
            (folder/'context-projection.json').write_text(json.dumps(projection.metadata,indent=2)+'\n')
        stdin_bytes=b'Make one musical decision from this past-only snapshot. No tools. JSON only.\n'+model_bytes
        (folder/'model-input.json').write_bytes(model_bytes)
        (folder/'stdin.txt').write_bytes(stdin_bytes)
        full_schema=decision_schema(snapshot);codec=None;output_schema=full_schema
        if self.compact_intent:
            from ..livecoding.intent import BoundIntent
            codec=BoundIntent(snapshot)
            if codec.snapshot_bytes!=request_bytes:raise ValueError('intent_snapshot_binding_mismatch')
            output_schema=codec.schema()
            (folder/'intent-codec.json').write_text(json.dumps(codec.metadata,indent=2)+'\n')
        (folder/'full-decision.schema.json').write_text(json.dumps(full_schema,indent=2)+'\n')
        (folder/'decision.schema.json').write_text(json.dumps(output_schema,indent=2)+'\n')
        base=self.instruction_root or Path(__file__).parents[1]
        instructions=(base/'livecoding/instructions.txt' if snapshot.get('schema')=='bodycanvas.livecoding-snapshot/1' else
            base/'instrument190/instructions.txt' if snapshot.get('schema')=='bodycanvas.instrument-snapshot/1' else
            base/'soundscape'/('director3_instructions.txt' if snapshot.get('schema')=='bodycanvas.soundscape-snapshot/3' else 'director_instructions.txt'))
        frozen_instructions=folder/'instructions.txt'
        format_bytes=b'' if codec is None else codec.instructions().encode()
        if codec is not None:(folder/'intent-format.txt').write_bytes(format_bytes)
        instruction_bytes=instructions.read_bytes()+format_bytes
        frozen_instructions.write_bytes(instruction_bytes)
        args=self._command(folder,frozen_instructions)
        invocation={'argv':args,'requestedModel':self.model,'effort':self.effort,
            'executableSha256':sha256(self.executable),'instructionsSha256':sha256(frozen_instructions),
            'schemaSha256':sha256(folder/'decision.schema.json'),'requestSha256':sha256(request_bytes),
            'modelInputSha256':sha256(model_bytes),'stdinSha256':sha256(stdin_bytes),
            'contextProjection':projection_format,'sourceInstructions':str(instructions),
            'feedbackView':self.feedback_view,
            'decisionCodec':None if codec is None else codec.metadata['codecVersion'],
            'intentFormatSha256':None if codec is None else sha256(format_bytes),
            'fullDecisionSchemaSha256':sha256(folder/'full-decision.schema.json'),
            'tools':'disabled where supported; observed runtime items independently checked',
            'billing':'unknown; reported usage retained'}
        (folder/'invocation.json').write_text(json.dumps(invocation,indent=2)+'\n')
        started=time.monotonic();started_utc=datetime.datetime.now(datetime.timezone.utc).isoformat()
        events=[];issues=[];usage=[];first=None;decision=None;process=None;selector=None
        try:
            process=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
            with self.lock:self.process=process
            process.stdin.write(stdin_bytes)
            process.stdin.close()
            selector=selectors.DefaultSelector()
            selector.register(process.stdout,selectors.EVENT_READ,'stdout')
            selector.register(process.stderr,selectors.EVENT_READ,'stderr')
            pending=b''
            with (folder/'events.jsonl').open('wb')as stdout,(folder/'stderr.log').open('wb')as stderr:
                while selector.get_map():
                    if self.cancelled.is_set():issues.append('cancelled');break
                    if time.monotonic()-started>=self.timeout:issues.append('wall_timeout');break
                    for key,_ in selector.select(.05):
                        chunk=os.read(key.fd,65536)
                        if not chunk:selector.unregister(key.fileobj);continue
                        (stdout if key.data=='stdout'else stderr).write(chunk)
                        if key.data!='stdout':continue
                        pending+=chunk
                        if len(pending)>2_000_000:raise ValueError('oversize_event')
                        while b'\n'in pending:
                            line,pending=pending.split(b'\n',1)
                            if not line.strip():continue
                            event=json.loads(line);kind=event.get('type');item=event.get('item',{}).get('type')
                            if first is None:first=time.monotonic()-started
                            events.append({'type':kind,'itemType':item,'elapsedSeconds':time.monotonic()-started})
                            if event.get('usage')is not None:usage.append(event['usage'])
                            if kind in ('error','turn.failed'):issues.append('runtime_failure')
                            elif isinstance(kind,str)and kind.startswith('item.'):
                                if item not in ('agent_message','reasoning'):issues.append('unexpected_tool_or_item:'+str(item))
                            elif kind not in ('thread.started','turn.started','turn.completed'):issues.append('unknown_runtime_event:'+str(kind))
                    if issues:break
            if pending.strip():issues.append('incomplete_jsonl')
            if not issues:
                try:process.wait(timeout=2)
                except subprocess.TimeoutExpired:issues.append('pipes_closed_process_alive')
        except Exception as error:
            issues.append(type(error).__name__+':'+str(error)[:500])
        finally:
            if selector is not None:selector.close()
            if process is not None:
                self._stop(process)
                process.stdout.close();process.stderr.close()
            with self.lock:self.process=None
        code=None if process is None else process.returncode
        if code!=0:issues.append('nonzero_exit')
        if not any(e['type']=='turn.completed'for e in events):issues.append('missing_terminal')
        raw=folder/'decision.raw.json'
        if not issues:
            try:
                decision=codec.attach(raw.read_bytes()) if codec is not None else validate_decision(json.loads(raw.read_text()),snapshot)
                (folder/'decision.envelope.json').write_text(json.dumps(decision,sort_keys=True,allow_nan=False)+'\n')
            except Exception as error:issues.append('invalid_decision:'+str(error)[:500])
        result={'requestId':snapshot['requestId'],'decision':decision,'issues':issues,
            'startedAt':started_utc,'elapsedSeconds':time.monotonic()-started,'firstEventSeconds':first,
            'exitCode':code,'usage':usage,'events':events,'requestSha256':sha256(request_bytes),
            'modelInputSha256':sha256(model_bytes),'stdinSha256':sha256(stdin_bytes),'contextProjection':projection_format,
            'responseSha256':sha256(raw)if raw.exists()else None,'folder':str(folder),
            'decisionCodec':None if codec is None else codec.metadata['codecVersion'],
            'normalizedDecisionSha256':sha256(folder/'decision.envelope.json')if (folder/'decision.envelope.json').exists()else None,
            'ownedProcessSettled':process is None or process.poll()is not None}
        (folder/'transport-result.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
        self.results.put(result)
