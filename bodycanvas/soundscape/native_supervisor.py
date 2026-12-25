"""Own one native interpreter by its birth-validated retained Win32 handle.

The venv launcher's Popen object remains separate from the actual interpreter.
No Job Object, PID-kill fallback or descendant-tree claim is made here.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import json
import os
import queue
import subprocess
import sys
import threading
import time

from . import contract as C
from .native_worker import (HEARTBEAT_SECONDS, HEARTBEAT_TIMEOUT, exact_identity,
                            identity, job_hashes, read_message, validate_message, verify_runtime_location)
from ..native_process import ProcessObject, current_identity
from ..recording import native_path

ACCESS = 0x100000 | 0x1000 | 0x0001
FORCED_EXIT = 0xE001
GRACE_SECONDS = 5.


def _kernel():
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]; k.OpenProcess.restype = W.HANDLE
    k.GetProcessTimes.argtypes = [W.HANDLE, *([ctypes.POINTER(W.FILETIME)] * 4)]; k.GetProcessTimes.restype = W.BOOL
    k.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]; k.GetExitCodeProcess.restype = W.BOOL
    k.TerminateProcess.argtypes = [W.HANDLE, W.UINT]; k.TerminateProcess.restype = W.BOOL
    k.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]; k.WaitForSingleObject.restype = W.DWORD
    k.CloseHandle.argtypes = [W.HANDLE]; k.CloseHandle.restype = W.BOOL
    return k


def _api(ok, name):
    if not ok:
        code = ctypes.get_last_error()
        raise OSError(code, name + ': ' + ctypes.FormatError(code))


class OwnedInterpreter:
    """Capability obtained only from this child's private startup identity."""

    def __init__(self, startup_identity):
        claimed = identity(startup_identity)
        self.handle, self.witness = None, None
        self.kernel = _kernel()
        try:
            self.witness = ProcessObject(claimed['pythonPid'])
            if exact_identity(self.witness.identity()) != claimed:
                raise RuntimeError('retained startup identity differs')
            self.handle = self.kernel.OpenProcess(ACCESS, False, claimed['pythonPid'])
            _api(self.handle, 'OpenProcess(owned interpreter QUERY|SYNCHRONIZE|TERMINATE)')
            times = [W.FILETIME() for _ in range(4)]
            _api(self.kernel.GetProcessTimes(self.handle, *(ctypes.byref(x) for x in times)), 'GetProcessTimes(retained owned handle)')
            birth = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            if birth != self.witness.birth:
                raise RuntimeError('termination handle birth mismatch immediately after open')
            self.identity = claimed
        except BaseException:
            self.close()
            raise

    def exited(self):
        result = self.kernel.WaitForSingleObject(self.handle, 0)
        if result not in (0, 258):
            raise RuntimeError('native retained-handle wait failed: ' + str(result))
        return result == 0

    def terminate(self):
        # No PID argument: this capability cannot select another process.
        if not self.exited():
            _api(self.kernel.TerminateProcess(self.handle, FORCED_EXIT), 'TerminateProcess(retained owned interpreter)')

    def wait(self, seconds=5.):
        result = self.kernel.WaitForSingleObject(self.handle, round(seconds * 1000))
        if result != 0:
            raise RuntimeError('owned native interpreter did not signal: ' + str(result))
        code = W.DWORD()
        _api(self.kernel.GetExitCodeProcess(self.handle, ctypes.byref(code)), 'GetExitCodeProcess')
        if not self.witness.exited():
            raise RuntimeError('independent retained native witness disagrees')
        return dict(identity=self.identity, birthValidatedImmediatelyAfterOpen=True,
                    nativeHandleSignaled=True, exitCode=code.value, accessMask=ACCESS)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None
        if self.witness:
            self.witness.close()
            self.witness = None


def settle_owned(process, owned, grace=GRACE_SECONDS, writer=None):
    """Private EOF first, exact owned-handle escalation second, real exit witness."""
    if writer is not None:
        writer.finish(timeout=0, close=True)
    elif process.stdin and not process.stdin.closed:
        try:
            process.stdin.close()
        except (OSError, BrokenPipeError):
            pass
    native = None
    forced = False
    if owned is not None:
        result = owned.kernel.WaitForSingleObject(owned.handle, round(grace * 1000))
        if result == 258:
            owned.terminate()
            forced = True
        elif result != 0:
            raise RuntimeError('owned interpreter grace wait failed: ' + str(result))
        native = owned.wait()
    launcher_exit = process.wait(timeout=5.)
    if writer is not None and not writer.finish(timeout=1., close=True):
        raise RuntimeError('owned worker writer did not settle after native exit')
    return dict(nativeExit=native, launcherExitCode=launcher_exit, forced=forced)


class _Writer:
    """One daemon writer per pipe; monitors never wait for an unread pipe."""
    MAX_MESSAGES = 32
    MAX_BYTES = 256 * 1024

    def __init__(self, stream, session):
        self.stream, self.session, self.seq = stream, session, 0
        self._queue = queue.Queue(maxsize=self.MAX_MESSAGES)
        self._lock = threading.Lock()
        self._bytes = 0
        self._stopping = threading.Event()
        self._close_stream = False
        self.failed = None
        self._thread = threading.Thread(target=self._run, daemon=True, name='native-pipe-writer')
        self._thread.start()

    def send(self, kind, payload):
        with self._lock:
            if self._stopping.is_set() or self.failed is not None:
                raise RuntimeError('native pipe writer unavailable: ' + str(self.failed))
            value = C.envelope(kind, payload, self.session, self.seq)
            validate_message(value, self.session, self.seq - 1)
            line = json.dumps(value, separators=(',', ':'), allow_nan=False) + '\n'
            size = len(line.encode('utf-8'))
            if self._bytes + size > self.MAX_BYTES:
                raise RuntimeError('native pipe writer byte budget exceeded')
            try:
                self._queue.put_nowait((line, size))
            except queue.Full:
                raise RuntimeError('native pipe writer message budget exceeded') from None
            self._bytes += size
            self.seq += 1

    def _run(self):
        try:
            while True:
                try:
                    line, size = self._queue.get(timeout=.05)
                except queue.Empty:
                    if self._stopping.is_set():
                        return
                    continue
                try:
                    self.stream.write(line)
                    self.stream.flush()
                finally:
                    with self._lock:
                        self._bytes -= size
                    self._queue.task_done()
        except (OSError, ValueError, RuntimeError) as exc:
            self.failed = str(exc)
        finally:
            if self._close_stream:
                try:
                    self.stream.close()
                except (OSError, ValueError, RuntimeError):
                    pass

    def finish(self, timeout=1., close=False):
        self._close_stream = self._close_stream or close
        self._stopping.set()
        self._thread.join(timeout=timeout)
        return not self._thread.is_alive()


def _spawn_worker(job_path, session, manifest, parent):
    command = [sys.executable, '-u', '-m', 'bodycanvas.soundscape.native_worker',
               '--job', str(job_path), '--session', session, '--manifest', str(native_path(manifest)),
               '--parent', json.dumps(parent, separators=(',', ':'))]
    return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=sys.stderr, text=True, encoding='utf-8', close_fds=True,
                            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONIOENCODING': 'utf-8'})


def _read_loop(stream, origin, events):
    try:
        while True:
            value = read_message(stream)
            if value is None:
                events.put((origin + '_eof', None)); return
            events.put((origin, value))
    except (OSError, ValueError, TypeError) as exc:
        events.put((origin + '_error', str(exc)))


def supervise(job_path, session, manifest, *, worker_factory=None):
    if os.name != 'nt':
        raise RuntimeError('native Windows interpreter required')
    output = _Writer(sys.stdout, session)
    try:
        job_path = native_path(job_path)
        if not job_path.is_absolute():
            raise ValueError('job path must be absolute')
        job = json.loads(job_path.read_text(encoding='utf-8'))
        verify_runtime_location(manifest)
        hashes = job_hashes(job, manifest)
        parent = exact_identity(current_identity())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        output.send('failure', dict(code='native_startup', message=str(exc), caseId=None, requestId=None, fatal=True))
        if not output.finish(timeout=1.):
            os._exit(1)
        return 1
    events = queue.Queue(maxsize=64)
    process, owned, worker_input = None, None, None
    worker_seq = outer_seq = -1
    startup = None
    granted = False
    reason = 'worker_finished'
    failure = False
    last_outer_heartbeat = last_worker_heartbeat = time.monotonic()
    next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
    signaled_at = None
    try:
        process = (worker_factory or _spawn_worker)(job_path, session, manifest, parent)
        worker_input = _Writer(process.stdin, session)
        for stream, origin in ((sys.stdin, 'outer'), (process.stdout, 'worker')):
            threading.Thread(target=_read_loop, args=(stream, origin, events), daemon=True,
                             name='supervisor-' + origin).start()
        while True:
            now = time.monotonic()
            if output.failed is not None or worker_input.failed is not None:
                reason, failure = 'pipe_writer_failed:' + str(output.failed or worker_input.failed), True
                break
            if now - last_outer_heartbeat > HEARTBEAT_TIMEOUT:
                reason, failure = 'outer_heartbeat_expired', True
                break
            if now - last_worker_heartbeat > HEARTBEAT_TIMEOUT:
                reason, failure = 'worker_heartbeat_expired', True
                break
            worker_dead = owned is not None and owned.exited()
            if worker_dead:
                # Reader EOF orders all final messages; a signaled handle alone
                # must not race ahead of its final finished/failure envelope.
                if signaled_at is None:
                    signaled_at = now
                elif now-signaled_at > 1.:
                    raise RuntimeError('worker stdout did not drain after native exit')
            if now >= next_heartbeat and not worker_dead:
                worker_input.send('heartbeat', dict(monotonicSeconds=now))
                next_heartbeat = now + HEARTBEAT_SECONDS
            try:
                origin, value = events.get(timeout=.05)
            except queue.Empty:
                if owned is None and process.poll() is not None:
                    raise RuntimeError('worker launcher exited before verified startup')
                continue
            if origin in ('outer_error', 'worker_error'):
                reason, failure = origin + ':' + str(value), True
                break
            if origin == 'outer_eof':
                reason = 'outer_eof'
                break
            if origin == 'worker_eof':
                reason = 'worker_stdout_eof'
                break
            if origin == 'worker':
                validate_message(value, session, worker_seq)
                worker_seq = value['seq']
                kind, p = value['type'], value['payload']
                if startup is None:
                    if kind != 'hello' or p['supervisorIdentity'] != parent:
                        raise ValueError('worker startup/parent identity mismatch')
                    if any(p[key] != hashes[key] for key in hashes):
                        raise ValueError('worker startup source/code hash mismatch')
                    if p['identity']['pythonPid'] in (parent['pythonPid'],):
                        raise ValueError('worker claims supervisor identity')
                    owned = OwnedInterpreter(p['identity'])
                    startup = p
                    output.send('hello', p)
                    output.send('ready', dict(workerIdentity=owned.identity, supervisorIdentity=parent, verified=True))
                    continue
                if kind in ('hello', 'ready', 'grant', 'proposal', 'stop', 'native_exit'):
                    raise ValueError('unexpected worker message type: ' + kind)
                if kind == 'heartbeat':
                    last_worker_heartbeat = time.monotonic()
                if not granted and kind != 'heartbeat':
                    raise ValueError('worker activity before grant')
                output.send(kind, p)
                if kind == 'failure' and p['fatal']:
                    reason, failure = 'worker_fatal', True
                    break
            else:
                validate_message(value, session, outer_seq)
                outer_seq = value['seq']
                kind, p = value['type'], value['payload']
                if kind == 'heartbeat':
                    last_outer_heartbeat = time.monotonic()
                    # Supervisor generates its own serialized local worker heartbeat.
                    continue
                if kind == 'stop':
                    reason = 'stop:' + p['reason']
                    break
                if kind == 'grant':
                    if owned is None or granted or p != dict(jobId=job['id'], **hashes):
                        raise ValueError('grant before retained ownership, duplicate, or mismatched hashes')
                    if job_hashes(job, manifest) != hashes:
                        raise ValueError('source/code changed before supervisor grant')
                    granted = True
                elif kind not in ('proposal', 'cancel_request') or not granted:
                    raise ValueError('unexpected outer control type or control before grant')
                worker_input.send(kind, p)
    except BaseException as exc:
        reason, failure = type(exc).__name__ + ':' + str(exc), True
    finally:
        if failure:
            try:
                output.send('failure', dict(code='native_supervisor', message=reason, caseId=None, requestId=None, fatal=True))
            except (OSError, ValueError, RuntimeError):
                pass
        if process is not None:
            if worker_input is not None and process.stdin and not process.stdin.closed:
                try:
                    worker_input.send('stop', dict(reason=reason))
                except (OSError, ValueError, RuntimeError):
                    pass
            try:
                settled = settle_owned(process, owned, writer=worker_input)
                native = settled['nativeExit']
                if native is not None:
                    output.send('native_exit', dict(workerIdentity=owned.identity,
                                signaled=native['nativeHandleSignaled'], exitCode=native['exitCode'],
                                launcherExitCode=settled['launcherExitCode'],
                                reason=reason + (':retained_handle_terminated' if settled['forced'] else '')))
                    if native['exitCode'] != 0:
                        failure = True
            except BaseException as exc:
                failure = True
                try:
                    output.send('failure', dict(code='native_settlement', message=str(exc), caseId=None, requestId=None, fatal=True))
                except (OSError, ValueError, RuntimeError):
                    pass
            if owned is not None:
                owned.close()
            # Daemon stdout reader may be unwinding; process exit owns its pipe.
    drained = output.finish(timeout=1.)
    if not drained:
        # Child ownership is already settled. Avoid interpreter finalization
        # waiting on a daemon writer that owns an unread stdout pipe lock.
        os._exit(1)
    return 1 if failure else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job', required=True)
    parser.add_argument('--session', required=True)
    parser.add_argument('--manifest', required=True)
    args = parser.parse_args(argv)
    return supervise(args.job, args.session, args.manifest)


if __name__ == '__main__':
    raise SystemExit(main())
