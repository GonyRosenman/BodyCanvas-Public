"""One native CPU supervisor for one owned GPU child; canonical cooperative lease.

The lease capability stays in this process, goes only through CLI stdin, and is
never written to files/logs/argv. Release follows owned native-process exit.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
import threading

from .admission import ControlPipe
from .native_process import ProcessObject,current_identity

CANONICAL="/path/to/gpu_windows.py"


def cli(operation,owner,token=None,floor=16000):
    command=["wsl.exe","-e","python3",CANONICAL,operation,"--owner",owner]
    if operation=="acquire":command += ["--window-seconds","3600","--min-free-mib",str(floor)]
    result=subprocess.run(command,input=json.dumps({"token":token})if token else None,
                          text=True,encoding="utf-8",capture_output=True,timeout=20)
    if result.returncode:raise RuntimeError("Canonical GPU "+operation+" failed; capability redacted")
    return json.loads(result.stdout)


def free_memory():
    result=subprocess.run(["nvidia-smi","--query-gpu=memory.free","--format=csv,noheader,nounits","--id=0"],
                          capture_output=True,text=True,timeout=5,check=True)
    return int(result.stdout.strip())


def compute_pids():
    result=subprocess.run(["nvidia-smi","--query-compute-apps=pid","--format=csv,noheader,nounits"],
                          capture_output=True,text=True,timeout=5,check=True)
    return {int(line.strip())for line in result.stdout.splitlines()if line.strip().isdigit()}


def log_output(stream,log,open_studio=False):
    for line in stream:
        log.write(line);log.flush()
        if line.startswith('{'):
            try:event=json.loads(line)
            except ValueError:continue
            if event.get('event')=='studio_ready':
                print(line,end='',flush=True)
                if open_studio and event['url'].startswith('http://127.0.0.1:'):
                    import webbrowser
                    webbrowser.open(event['url'])


def prepare_inputs(job,control):
    from .recording import Recording,prepare_index
    prepared=json.loads(json.dumps(job));cases=prepared.get("cases")or[prepared];cache={};started=time.perf_counter()
    if prepared.get('studioFixture')and prepared.get('cases'):cases=[*cases,prepared]
    for i,case in enumerate(cases):
        if prepared.get('stream')or case.get('stream'):
            from .story import program_for
            program_for({**prepared,**case})  # Reject malformed stories before GPU admission.
        key=(case["source"],case["start"],case["end"])
        if not case.get("sourceIndex"):
            if key not in cache:
                path=control/f"input-{i}.jsonl";prepare_index(*key,path);cache[key]=str(path)
            case["sourceIndex"]=cache[key]
        first=next(Recording(case["source"],case["start"],case["end"],case["sourceIndex"],case.get('cameraIndex')).samples())
        if not first.jpeg.is_file():raise FileNotFoundError("First original camera JPEG is absent")
    path=control/"prepared-job.json";path.write_text(json.dumps(prepared,indent=2)+"\n")
    print(json.dumps({"event":"inputs_prepared","cases":len(cases),"seconds":time.perf_counter()-started,"modelsLoaded":False}),flush=True)
    return path


def run(job_path):
    if os.name!="nt":raise RuntimeError("Use the existing native Windows Python for the GPU supervisor")
    job=json.loads(job_path.read_text());run_id=uuid.uuid4().hex[:12];owner="bodycanvas-owner10-"+run_id
    control=Path(__file__).resolve().parents[1]/".local/job-control"/run_id;control.mkdir(parents=True)
    startup=control/"worker-start.json";token=None;child=None;process_object=None;pipe=None;reader=None;log=None
    queued=False;draining=False;admitted=False;baseline_free=None;code=1;failure=None;renewals=0;released_here=False
    supervisor_identity=current_identity()
    (control/"supervisor-start.json").write_text(json.dumps({**supervisor_identity,"owner":owner,"job":str(job_path),
        "source":str(Path(__file__).resolve()),"python":sys.executable},indent=2))
    prepared_job=prepare_inputs(job,control)
    try:
        while token is None:
            result=cli("acquire",owner,floor=job.get("minFreeMiB",16000))
            if result.get("granted"):
                token=result["token"];deadline=result["deadline"];break
            if not queued:
                print(json.dumps({"event":"gpu_waiting","owner":owner,"blockingOwner":result.get("owner"),"reason":result.get("reason"),"control":str(control),"canonical":"shared FIFO; no model loaded"}),flush=True)
            queued=True;time.sleep(30)
        print(json.dumps({"event":"gpu_granted","owner":owner,"deadline":deadline}),flush=True)
        baseline_free=free_memory()
        log=(control/"worker.log").open("w",encoding="utf-8")
        child=subprocess.Popen([sys.executable,"-u","-m","bodycanvas.worker","--job",str(prepared_job),"--owner",owner,"--startup",str(startup),
            "--parent-pid",str(supervisor_identity["pythonPid"]),"--parent-birth",supervisor_identity["creationFileTime100ns"]],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",bufsize=1,
            env={**os.environ,"PYTHONIOENCODING":"utf-8"})
        first_line=child.stdout.readline();log.write(first_line);log.flush()
        info=json.loads(first_line)
        if info.get("event")!="worker_start"or info.get("owner")!=owner:raise RuntimeError("Worker startup did not match this owned job")
        process_object=ProcessObject(info["pythonPid"])
        if process_object.identity()["creationFileTime100ns"]!=info["creationFileTime100ns"]:
            raise RuntimeError("Worker process creation identity differs")
        reader=threading.Thread(target=log_output,args=(child.stdout,log,job.get('openStudioBrowser',False)),daemon=True);reader.start()
        pipe=ControlPipe(child.stdin,owner)
        admitted=True  # A partial successful write could already reach the child.
        pipe.publish(True,min(deadline,time.time()+65))
        renewed=time.monotonic()
        while child.poll()is None:
            if time.monotonic()-renewed>=30:
                try:
                    renewal=cli("renew",owner,token)
                    renewals+=1
                    may_admit=bool(renewal.get("ok")and renewal.get("may_admit"))
                    if not may_admit:draining=True
                except Exception:
                    draining=True
                try:pipe.publish(not draining,min(deadline,time.time()+65))
                except (BrokenPipeError,OSError):draining=True;pipe.close()
                renewed=time.monotonic()
                if draining:print(json.dumps({"event":"gpu_draining","owner":owner}),flush=True)
            time.sleep(.25)
        code=child.wait();reader.join()
    except BaseException as error:
        failure=error
    finally:
        if pipe is not None:
            if child.poll()is None:
                try:pipe.publish(False,0)
                except (BrokenPipeError,OSError):pass
            pipe.close()  # EOF itself revokes admission if the control write failed.
        elif child is not None and child.stdin is not None:
            try:child.stdin.close()  # No initial grant was sent, so no model can load.
            except (BrokenPipeError,OSError):pass
        if child is not None:
            code=child.wait()
            if reader is not None:reader.join()
        if log is not None:log.close()
        if token is not None:
            # Keep the capability alive while confirming ONLY our owned resources.
            # Global VRAM can change because of nonparticipants; exact process and
            # NVIDIA-context absence, rather than a global memory-delta threshold,
            # establish that this worker relinquished its model.
            stable=0;memory_after=[];renewed=time.monotonic();reported=False
            while stable<2:
                try:
                    clean=not admitted or process_object is not None and process_object.exited()and process_object.pid not in compute_pids()
                    stable=stable+1 if clean else 0
                    memory_after.append(free_memory())
                except (OSError,ValueError,subprocess.SubprocessError):stable=0
                if stable<2:
                    if stable==0 and not reported:print(json.dumps({"event":"owned_cleanup_wait","owner":owner,"control":str(control)}),flush=True);reported=True
                    if time.monotonic()-renewed>=30:
                        try:cli("renew",owner,token)
                        except (OSError,ValueError,subprocess.SubprocessError,RuntimeError):pass
                        renewed=time.monotonic()
                    time.sleep(1)
            while token is not None:
                try:
                    released=cli("release",owner,token)
                    if released.get("ok"):token=None;released_here=True
                    else:raise RuntimeError("Canonical release identity did not match")
                except (OSError,ValueError,subprocess.SubprocessError,RuntimeError):
                    try:state=cli("status",owner)
                    except (OSError,ValueError,subprocess.SubprocessError,RuntimeError):
                        time.sleep(5);continue  # Keep the capability in this living coordinator.
                    if not state.get("held")or state.get("owner")!=owner:token=None
                    else:time.sleep(5)
            receipt={"event":"job_finished","owner":owner,"workerExitCode":code,"nativeExitVerified":not admitted or process_object.exited(),
                "ownedGpuContextAbsent":True,"control":str(control),"drained":draining,
                "freeMiBBefore":baseline_free,"freeMiBAfter":memory_after[-2:],
                "renewals":renewals,"releasedByThisSupervisor":released_here,
                "failure":None if failure is None else type(failure).__name__}
            (control/"supervisor-result.json").write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt),flush=True)
        elif queued:
            cli("cancel",owner)
        if process_object is not None:process_object.close()
    if failure is not None:raise failure
    return code


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--job",type=Path,required=True);args=parser.parse_args()
    raise SystemExit(run(args.job.resolve()))


if __name__=="__main__":main()
