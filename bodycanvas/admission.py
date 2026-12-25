"""Private parent-to-child admission channel. EOF and invalid input revoke it.

The actual lease capability never enters this channel. A child cannot load a
model until the parent has retained its native process object and sent admission.
"""
import json
import math
import threading
import time


class YieldRequested(Exception):pass


class Admission:
    def __init__(self,stream,owner,clock=time.time,parent_alive=lambda:True):
        self.owner,self.clock,self.parent_alive=owner,clock,parent_alive
        self._state={};self._updates=0;self._lock=threading.Lock()
        self.ready=threading.Event();self.revoked=threading.Event()
        self.reader=threading.Thread(target=self._read,args=(stream,),daemon=True)
        self.reader.start()

    def _read(self,stream):
        try:
            for line in stream:
                value=json.loads(line)
                expiry=value.get("validUntil")
                if (set(value)!={"owner","mayAdmit","validUntil"}or value["owner"]!=self.owner
                    or type(value["mayAdmit"])is not bool or type(expiry)not in(int,float)
                    or not math.isfinite(expiry)):
                    break
                with self._lock:self._state=value;self._updates+=1
                self.ready.set()
                if not value["mayAdmit"]:break
        except (ValueError,TypeError,OverflowError,OSError):
            pass  # Control corruption revokes; it is never converted into admission.
        finally:
            self.revoked.set();self.ready.set()

    def wait_initial(self,timeout=30):
        if not self.ready.wait(timeout):raise YieldRequested("Parent sent no initial admission")
        self.assert_owned()

    def assert_owned(self):
        with self._lock:value=self._state
        if not self.parent_alive()or self.revoked.is_set()or not value.get("mayAdmit")or self.clock()>=value.get("validUntil",0):
            raise YieldRequested("Parent admission ended or expired")

    def witness(self):
        with self._lock:value=dict(self._state);updates=self._updates
        return {"owner":self.owner,"controlUpdatesObserved":updates,"revoked":self.revoked.is_set(),
                "validUntil":value.get("validUntil"),"transport":"private_stdin_pipe; EOF_revokes"}


class ControlPipe:
    def __init__(self,stream,owner):self.stream,self.owner=stream,owner
    def publish(self,may_admit,valid_until):
        if self.stream.closed:raise BrokenPipeError("Admission pipe is closed")
        try:
            self.stream.write(json.dumps({"owner":self.owner,"mayAdmit":bool(may_admit),"validUntil":valid_until})+"\n")
            self.stream.flush()
        except ValueError as error:raise BrokenPipeError("Admission pipe closed during publication")from error
    def close(self):
        try:self.stream.close()
        except (BrokenPipeError,OSError,ValueError):pass
