"""Private native render bridge; admission precedes every DSP import."""
from __future__ import annotations

import argparse
from collections import deque
from contextlib import redirect_stdout
import hashlib
import json
import math
from pathlib import Path
import queue
import sys
import threading
import time

from . import contract as C
from ..native_process import ProcessObject, current_identity
from ..recording import native_path

HEARTBEAT_SECONDS = 2.
HEARTBEAT_TIMEOUT = 10.
MAX_LINE = 2 * 1024 * 1024


def identity(value):
    C.closed(value, ('pythonPid', 'creationFileTime100ns'), 'native identity')
    if type(value['pythonPid']) is not int or value['pythonPid'] <= 0:
        raise ValueError('native identity pid')
    birth = value['creationFileTime100ns']
    if not isinstance(birth, str) or not birth.isascii() or not birth.isdecimal() or int(birth) <= 0:
        raise ValueError('native identity birth')
    return dict(value)


def exact_identity(value):
    return identity({k: value[k] for k in ('pythonPid', 'creationFileTime100ns')})


def validate_message(message, session, last_seq):
    """Contract envelope plus nested startup/transport fields used by this bridge."""
    C.validate_envelope(message, session, last_seq)
    p, kind = message['payload'], message['type']
    if kind == 'hello':
        if p['role'] != 'worker':
            raise ValueError('startup role')
        identity(p['identity']); identity(p['supervisorIdentity'])
    if kind in ('ready', 'native_exit'):
        identity(p['workerIdentity'])
    if kind == 'ready':
        identity(p['supervisorIdentity'])
        if type(p['verified']) is not bool:
            raise ValueError('ready verified')
    for key in ('codeManifestSha256', 'sourceManifestSha256'):
        if key in p and (not isinstance(p[key], str) or len(p[key]) != 64 or any(c not in '0123456789abcdef' for c in p[key])):
            raise ValueError('manifest digest')
    if kind == 'grant' and (not isinstance(p['jobId'], str) or not p['jobId']):
        raise ValueError('grant job id')
    if kind == 'heartbeat' and not C.number(p['monotonicSeconds'], 0):
        raise ValueError('heartbeat clock')
    if kind in ('stop', 'cancel_request') and not isinstance(p['reason'], str):
        raise ValueError('stop/cancel reason')
    if kind == 'proposal':
        receipt = p['transportReceipt']
        C.closed(receipt, C.TRANSPORT_RECEIPT_FIELDS, 'transportReceipt')
        if not isinstance(receipt['requestId'], str) or not C.number(receipt['elapsedSeconds'], 0) or type(receipt['exitCode']) is not int or not isinstance(receipt['usage'], list):
            raise ValueError('transportReceipt fields')
        if not isinstance(p['decision'], dict):
            raise ValueError('proposal decision')
    if kind == 'native_exit':
        if type(p['signaled']) is not bool or type(p['exitCode']) is not int or type(p['launcherExitCode']) is not int or not isinstance(p['reason'], str):
            raise ValueError('native_exit witness')
    if kind == 'failure':
        if not isinstance(p['code'], str) or not isinstance(p['message'], str) or type(p['fatal']) is not bool:
            raise ValueError('failure fields')
        if any(p[k] is not None and not isinstance(p[k], str) for k in ('caseId', 'requestId')):
            raise ValueError('failure identifiers')
    return message


def read_message(stream):
    line = stream.readline(MAX_LINE + 1)
    if not line:
        return None
    if len(line) > MAX_LINE or not line.endswith('\n'):
        raise ValueError('oversized or unterminated bridge line')
    return json.loads(line)


def verify_stage(manifest):
    """Verify the exact retained staging manifest and every listed source byte."""
    path = native_path(manifest).resolve()
    raw = path.read_bytes()
    value = json.loads(raw)
    C.closed(value, ('module', 'sha256', 'modelsRun'), 'CPU-SOURCE')
    if value['modelsRun'] is not False or not isinstance(value['module'], str) or not isinstance(value['sha256'], dict) or not value['sha256']:
        raise ValueError('invalid CPU source manifest')
    code = (path.parent / 'code').resolve()
    for relative, digest in value['sha256'].items():
        if not isinstance(relative, str) or not isinstance(digest, str):
            raise ValueError('invalid staged source entry')
        source = (code / relative).resolve()
        if not source.is_relative_to(code) or not source.is_file():
            raise ValueError('staged source escapes or is missing: ' + relative)
        if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
            raise ValueError('staged source hash mismatch: ' + relative)
    return hashlib.sha256(raw).hexdigest()


def verify_runtime_location(manifest):
    code = (native_path(manifest).resolve().parent / 'code').resolve()
    if Path(__file__).resolve().parents[2] != code:
        raise ValueError('native runtime was not imported from its pinned code stage')


def job_hashes(job, manifest):
    if not isinstance(job, dict) or not isinstance(job.get('id'), str) or not job['id']:
        raise ValueError('job requires an id')
    root = native_path(job['projectRoot'])
    if not root.is_absolute():
        raise ValueError('job projectRoot must be absolute')
    source = native_path(job['sourceManifest'])
    if not source.is_absolute():
        source = root / source
    return dict(codeManifestSha256=verify_stage(manifest),
                sourceManifestSha256=hashlib.sha256(source.read_bytes()).hexdigest())


class NativeBridge:
    """One reader, one serialized writer; parent object retained until watcher joins."""

    def __init__(self, job, session, manifest, parent, *, input_stream=None, output_stream=None):
        self.job, self.session, self.manifest = job, session, manifest
        self.hashes = job_hashes(job, manifest)
        self.identity = exact_identity(current_identity())
        self.parent_identity = identity(parent)
        self._parent = ProcessObject(parent['pythonPid'])
        if exact_identity(self._parent.identity()) != self.parent_identity:
            self._parent.close()
            raise RuntimeError('native worker parent birth mismatch')
        self._input = input_stream or sys.stdin
        self._output = output_stream or sys.stdout
        self._lock = threading.Lock()
        self._seq = 0
        self._last_seq = -1
        self._last_heartbeat = time.monotonic()
        self._incoming = queue.Queue()
        self._granted = threading.Event()
        self.stopped = threading.Event()
        self._closed = threading.Event()
        self.reason = None
        self._threads = []
        self.send('hello', dict(role='worker', identity=self.identity,
                               supervisorIdentity=self.parent_identity, **self.hashes))
        for target, name in ((self._reader, 'native-control'), (self._parent_watch, 'native-parent'),
                             (self._heartbeat, 'native-heartbeat')):
            thread = threading.Thread(target=target, name=name, daemon=True)
            self._threads.append(thread)
            thread.start()

    def _revoke(self, reason):
        with self._lock:
            if self.reason is None:
                self.reason = reason
            self.stopped.set()

    def send(self, kind, payload):
        with self._lock:
            if self._closed.is_set():
                raise RuntimeError('native bridge is closed')
            value = C.envelope(kind, payload, self.session, self._seq)
            validate_message(value, self.session, self._seq - 1)
            try:
                self._output.write(json.dumps(value, separators=(',', ':'), allow_nan=False) + '\n')
                self._output.flush()
            except (OSError, ValueError):
                self.reason = self.reason or 'output_closed'
                self.stopped.set()
                raise
            self._seq += 1

    def _reader(self):
        try:
            while not self._closed.is_set():
                value = read_message(self._input)
                if value is None:
                    self._revoke('stdin_eof'); return
                validate_message(value, self.session, self._last_seq)
                self._last_seq = value['seq']
                kind, p = value['type'], value['payload']
                if kind == 'heartbeat':
                    self._last_heartbeat = time.monotonic()
                elif kind == 'stop':
                    self._revoke('stop:' + p['reason']); return
                elif kind == 'grant':
                    if self._granted.is_set() or p != dict(jobId=self.job['id'], **self.hashes):
                        raise ValueError('grant identity/hash mismatch or duplicate grant')
                    # Recheck bytes at the actual grant boundary, not only startup.
                    if job_hashes(self.job, self.manifest) != self.hashes:
                        raise ValueError('source/code bytes changed before grant')
                    self._granted.set()
                elif kind in ('proposal', 'cancel_request'):
                    if not self._granted.is_set():
                        raise ValueError('proposal before grant')
                    self._incoming.put(value)
                else:
                    raise ValueError('unexpected native control type: ' + kind)
        except (ValueError, KeyError, OSError, TypeError) as exc:
            self._revoke('invalid_protocol:' + str(exc))
            try:
                self.send('failure', dict(code='invalid_native_control', message=str(exc), caseId=None, requestId=None, fatal=True))
            except (OSError, ValueError, RuntimeError):
                pass

    def _parent_watch(self):
        while not self._closed.is_set():
            result = self._parent.kernel.WaitForSingleObject(self._parent.handle, 100)
            if result == 0:
                self._revoke('parent_exited'); return
            if result != 258:
                self._revoke('parent_wait_failed'); return
            if time.monotonic() - self._last_heartbeat > HEARTBEAT_TIMEOUT:
                self._revoke('heartbeat_expired'); return

    def _heartbeat(self):
        while not self._closed.wait(HEARTBEAT_SECONDS):
            if self.stopped.is_set():
                return
            try:
                self.send('heartbeat', dict(monotonicSeconds=time.monotonic()))
            except (OSError, ValueError, RuntimeError):
                return

    def wait_grant(self):
        while not self.stopped.is_set():
            if self._granted.wait(.05):
                return not self.stopped.is_set()
        return False

    def poll(self, timeout=0):
        if not C.number(timeout, 0):
            raise ValueError('poll timeout')
        messages = []
        try:
            messages.append(self._incoming.get(timeout=timeout))
        except queue.Empty:
            return messages
        while True:
            try:
                messages.append(self._incoming.get_nowait())
            except queue.Empty:
                return messages

    def close(self):
        if self._closed.is_set():
            return
        self._closed.set()
        self.stopped.set()
        # Reader is daemon-owned by this interpreter and may be blocked on stdin.
        # Parent/heartbeat waits are bounded and settle before closing the handle.
        for thread in self._threads[1:]:
            thread.join(timeout=1.)
            if thread.is_alive():
                raise RuntimeError('native watcher did not join before parent handle close')
        self._parent.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job', required=True)
    parser.add_argument('--session', required=True)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--parent', required=True)
    args = parser.parse_args(argv)
    bridge = None
    try:
        job_path = native_path(args.job)
        if not job_path.is_absolute():
            raise ValueError('job path must be absolute')
        job = json.loads(job_path.read_text(encoding='utf-8'))
        verify_runtime_location(args.manifest)
        bridge = NativeBridge(job, args.session, args.manifest, json.loads(args.parent))
        if not bridge.wait_grant():
            return 0
        # Native instruments are imported only after birth/hash grant validation.
        with redirect_stdout(sys.stderr):
            from .render import run_job
            run_job(job, bridge=bridge)
        return 0
    except BaseException as exc:
        if bridge is not None:
            try:
                bridge.send('failure', dict(code=type(exc).__name__, message=str(exc), caseId=None, requestId=None, fatal=True))
            except (OSError, ValueError, RuntimeError):
                pass
        else:
            print('Native worker startup failed: ' + str(exc), file=sys.stderr, flush=True)
        return 1
    finally:
        if bridge is not None:
            bridge.close()


if __name__ == '__main__':
    raise SystemExit(main())
