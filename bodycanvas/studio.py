"""Optional loopback studio inside the same admitted, supervised model worker.

Uses existing recorded camera input. GET/page load does not request generation.
The HTTP request loop serializes model work; Stop retires this owned worker.
"""
import json
from pathlib import Path
import threading
import time
from http.server import BaseHTTPRequestHandler,HTTPServer

from .admission import YieldRequested


class StudioRenderer:
    def __init__(self,model,job):
        from .recording import Recording
        self.model=model;self.job=job
        self.samples=list(Recording(job['source'],job['start'],job['end'],job.get('sourceIndex'),job.get('cameraIndex')).samples())
        if not self.samples:raise ValueError('No recorded camera source')
        self.world=None;self.last_elapsed=None;self.count=0;self.cycle=None
        self.period=job['end']-self.samples[0].time

    def render(self,payload):
        import math
        from .tracking import Tracker
        from .field import WorldField
        from .story import program_for,StreamInput,STORIES
        from .proof import compose_stream,compose_flow
        world=payload.get('world','bloom');elapsed=payload.get('elapsed',0.)
        if world not in STORIES or type(elapsed)not in(int,float)or not math.isfinite(elapsed)or elapsed<0:
            raise ValueError('Choose an existing world and finite nonnegative elapsed time')
        overrides=payload.get('controls')or{}
        allowed={'cameraMix','strength','feedback','noiseTravel'}|({'bodyGain'}if self.job.get('bodyFlow')else set())
        if not isinstance(overrides,dict)or set(overrides)-allowed:
            raise ValueError('Unknown live control')
        for name,value in overrides.items():
            bound=4 if name=='noiseTravel'else(2 if name=='bodyGain'else(.95 if name=='feedback'else 1))
            lower=.1 if name=='strength'else 0
            if type(value)not in(int,float)or not math.isfinite(value)or not lower<=value<=bound:raise ValueError('Invalid live control')
        if world!=self.world or self.last_elapsed is not None and elapsed<self.last_elapsed:
            self.model.reset_scene(self.job['model']);self.world=world;self.program=program_for(self.job,world)
            self.cycle=None
            self.encodings={b.prompt:self.model.pipe.encode_prompt(b.prompt)for b in self.program.beats}
        cycle=int(elapsed/self.period)
        if cycle!=self.cycle:
            self.tracker=Tracker();self.field=WorldField(theme=world);self.index=0;self.current=None
            from .flow import make_flow
            self.flow=make_flow(self.job.get('bodyMaterial','flow'))if self.job.get('bodyFlow')else None
            self.width=self.height=None;self.cycle=cycle
        camera_target=self.samples[0].time+elapsed-cycle*self.period
        target=self.samples[0].time+elapsed
        while self.index<len(self.samples)and self.samples[self.index].time<=camera_target+1e-9:
            self.current=self.samples[self.index];self.index+=1
            if self.width is None:
                image=self.current.camera();self.height,self.width=image.shape[:2]
            from .protocol import Observation
            observation=Observation.from_record({**self.current.record,'t_perf':self.current.time+cycle*self.period},
                width=self.width,height=self.height,source=str(self.current.root))
            if self.flow is not None:self.flow.advance(observation.time,self.field,self.program.at(max(0,observation.time-self.samples[0].time)))
            self.signals=self.tracker.update(observation);self.field.observe(self.signals)
        camera=self.current.camera();c=self.program.at(elapsed);c.update(overrides)
        if 'cameraMix'in overrides:c['poseScale']=.375*c['cameraMix'];c['depthScale']=.375*c['cameraMix']
        c['cameraAppearanceIndependent']=c['cameraMix']==0 and c['feedback']==0
        c['cameraIndependent']=c['cameraAppearanceIndependent']and c.get('bodyGain',0)==0
        if self.flow is not None:self.flow.advance(target,self.field,c)
        a,b=self.encodings[c['fromPrompt']],self.encodings[c['prompt']]
        encoding=tuple(self.model.torch.lerp(x,y,c['promptWeight'])for x,y in zip(a,b))
        neural,depth,_,receipt=self.model.render(camera,self.signals,StreamInput(self.field,c,self.flow),generation_time=target,
            live_controls=c,prompt=c['prompt'],prompt_encoding=encoding)
        receipt.update(story=c,signals=self.signals.witness(),replayCameraTime=receipt['cameraSourceTime'],
            cameraSourceTime=self.current.time,cameraReplayCycle=cycle)
        self.last_elapsed=elapsed;self.count+=1
        image=compose_flow(camera,self.flow.present(neural,gain=c['bodyGain']),depth,receipt,c)if self.flow is not None else compose_stream(camera,neural,depth,receipt)
        return image,neural,receipt


def serve(job,admission,model=None,fixture=False):
    import cv2
    from .recording import native_path
    from .neural import NeuralWorld
    owns_model=model is None
    if owns_model:model=NeuralWorld(job['model'],admission)
    renderer=StudioRenderer(model,job);stop=threading.Event();errors=[];checks=[]
    out=native_path(job['out']);out.mkdir(parents=True,exist_ok=True)
    root=Path(__file__).resolve().parents[1]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,status,data,kind='application/json',state=None):
            self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store')
            if state is not None:self.send_header('X-BodyCanvas-State',json.dumps(state))
            self.end_headers();self.wfile.write(data)
        def do_GET(self):
            if self.path in('/','/studio.html'):self.send(200,(root/'studio.html').read_bytes(),'text/html; charset=utf-8')
            elif self.path=='/health':self.send(200,json.dumps({'ready':True,'bodyFlow':bool(job.get('bodyFlow')),'source':'recorded camera; no device acquisition'}).encode())
            else:self.send(404,b'{}')
        def do_POST(self):
            if self.path=='/stop':stop.set();self.send(200,b'{"stopping":true}');return
            if self.path!='/render':self.send(404,b'{}');return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=16384:raise ValueError('Bounded JSON request required')
                payload=json.loads(self.rfile.read(length));admission.assert_owned()
                image,neural,receipt=renderer.render(payload)
                ok,jpeg=cv2.imencode('.jpg',image,[cv2.IMWRITE_JPEG_QUALITY,91])
                if not ok:raise OSError('Could not encode generated frame')
                state={**receipt['story'],'frame':renderer.count,'sourceTime':receipt['sourceTime'],
                    'cameraSourceTime':receipt['cameraSourceTime'],'generationMs':1000*receipt['generationSeconds'],
                    'outputSha256':receipt['outputSha256'],'effectiveStrength':receipt['sampling']['strength'],
                    'effectiveEta':receipt['sampling']['effectiveEta'],'poseScaleApplied':receipt['poseScaleApplied'],
                    'depthScaleApplied':receipt['depthScale'],'bodyFlow':receipt.get('bodyFlow'),
                    'baseNoiseSha256':receipt.get('baseNoiseSha256'),'noiseSha256':receipt.get('noiseSha256'),
                    'conditioningSha256':receipt['conditioningSha256']}
                with(out/'frames.jsonl').open('a')as f:f.write(json.dumps(state)+'\n')
                if fixture:
                    (out/f'{renderer.count:04d}.jpg').write_bytes(jpeg.tobytes())
                self.send(200,jpeg.tobytes(),'image/jpeg',state)
            except YieldRequested:stop.set();self.send(409,b'{"error":"GPU share retiring"}')
            except (BrokenPipeError,ConnectionAbortedError,ConnectionResetError):
                # A browser retiring an in-flight JPEG is not a model failure.
                print(json.dumps({'event':'studio_client_disconnected'}),flush=True)
            except (ValueError,KeyError,TypeError)as error:self.send(400,json.dumps({'error':str(error)}).encode())
            except Exception as error:
                errors.append(f'{type(error).__name__}: {error}');stop.set()
                self.send(500,json.dumps({'error':'Model failed; owned worker retiring'}).encode())
    server=HTTPServer(('127.0.0.1',0 if fixture else job.get('port',8769)),Handler);server.timeout=.25
    port=server.server_port
    (out/'server.json').write_text(json.dumps({'url':f'http://127.0.0.1:{port}','recordedInput':True,'noCameraAcquisition':True})+'\n')
    print(json.dumps({'event':'studio_ready','url':f'http://127.0.0.1:{port}','recordedInput':True}),flush=True)
    driver=None
    if fixture:
        def drive():
            try:
                from playwright.sync_api import sync_playwright
                with sync_playwright()as p:
                    browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True,
                        args=['--disable-gpu','--disable-accelerated-video-decode'])
                    try:
                        page=browser.new_page(viewport={'width':1440,'height':1100});page.goto(f'http://127.0.0.1:{port}')
                        page.click('#play');page.wait_for_function('window.lastState && window.lastState.frame>=3',timeout=60000)
                        page.evaluate("document.querySelector('#cameraMix').value=0; document.querySelector('#feedback').value=0; document.querySelector('#cameraMix').dispatchEvent(new Event('input'))")
                        page.wait_for_function('window.lastState.cameraAppearanceIndependent===true',timeout=30000)
                        checks.append({'cameraAppearanceIndependent':True,'frame':page.evaluate('window.lastState.frame')})
                        if job.get('bodyFlow'):
                            page.evaluate("document.querySelector('#bodyGain').value=0; document.querySelector('#bodyGain').dispatchEvent(new Event('input'))")
                            page.wait_for_function('window.lastState.bodyGain===0 && window.lastState.cameraIndependent===true',timeout=30000)
                            checks.append({'bodyGainZero':True})
                            page.evaluate("document.querySelector('#bodyGain').value=1; document.querySelector('#bodyGain').dispatchEvent(new Event('input'))")
                            page.wait_for_function('window.lastState.bodyGain===1 && window.lastState.cameraIndependent===false',timeout=30000)
                            checks.append({'bodyGainOne':True})
                        page.evaluate("document.querySelector('#strength').value=.95; document.querySelector('#strength').dispatchEvent(new Event('input'))")
                        page.wait_for_function('window.lastState.effectiveStrength===.95',timeout=30000)
                        checks.append({'effectiveStrength':page.evaluate('window.lastState.effectiveStrength'),'frame':page.evaluate('window.lastState.frame')})
                        page.screenshot(path=str(out/'studio-desktop.png'),full_page=True)
                        page.set_viewport_size({'width':390,'height':844})
                        if not page.evaluate('document.documentElement.scrollWidth<=innerWidth'):raise AssertionError('Studio mobile overflow')
                        page.screenshot(path=str(out/'studio-mobile.png'),full_page=True);page.click('#stop')
                        page.wait_for_function("document.querySelector('#status').textContent.startsWith('Stopped.')",timeout=30000)
                        checks.append({'stopResponseConfirmed':True})
                    finally:browser.close()
            except BaseException as error:errors.append(f'{type(error).__name__}: {error}');stop.set()
        driver=threading.Thread(target=drive);driver.start()
    try:
        while not stop.is_set():admission.assert_owned();server.handle_request()
    finally:
        server.server_close()
        if driver:driver.join()
        if owns_model:model.close()
        result={'status':'failed'if errors else'complete','frames':renderer.count,'fixture':fixture,'checks':checks,'errors':errors}
        (out/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    if errors:raise RuntimeError('Studio fixture failed; retained local result')
    return 0
