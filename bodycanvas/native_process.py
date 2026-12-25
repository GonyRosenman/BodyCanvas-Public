"""Retain an exact Windows process object and its kernel creation identity."""
import ctypes
from ctypes import wintypes
import os


class ProcessObject:
    def __init__(self,pid):
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.WaitForSingleObject.restype=wintypes.DWORD
        kernel.GetProcessTimes.argtypes=[wintypes.HANDLE,*([ctypes.POINTER(wintypes.FILETIME)]*4)]
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        self.kernel,self.pid=kernel,pid
        self.handle=kernel.OpenProcess(0x100000|0x1000,False,pid)
        if not self.handle:raise RuntimeError("Cannot retain exact owned native process object")
        times=[wintypes.FILETIME()for _ in range(4)]
        if not kernel.GetProcessTimes(self.handle,*(ctypes.byref(t)for t in times)):
            self.close();raise RuntimeError("Cannot observe native process creation identity")
        self.birth=(times[0].dwHighDateTime<<32)|times[0].dwLowDateTime

    def identity(self):
        return {"pythonPid":self.pid,"creationFileTime100ns":str(self.birth),
                "creationUnixSeconds":self.birth/10000000-11644473600}

    def exited(self):return self.kernel.WaitForSingleObject(self.handle,0)==0
    def close(self):
        if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None


def current_identity():
    process=ProcessObject(os.getpid())
    try:return process.identity()
    finally:process.close()
