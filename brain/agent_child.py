"""agent_child: a program that must not outlive the brain that started it (a sign-in that waits for the browser and holds
its port, a picture being made).

On Windows the system ends a tied program together with this one, however this one ends, even when it is killed. What the
tied program itself starts is not tied: a sign-in opens the browser, and that is the editor's. On the Mac nothing of the
kind exists: there the brains end these programs when they are told to quit (Logins.close, agent_image's server)."""
import os

JOB = {}


def tie(child):
    """ties a subprocess.Popen to this process; a tie that fails only means the usual ways of ending it are left"""
    if os.name != "nt": return
    import ctypes
    from ctypes import wintypes as w

    class Limits(ctypes.Structure):       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", w.DWORD), ("sizes", ctypes.c_size_t * 2), ("processes", w.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", w.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
    try:
        k = ctypes.WinDLL("kernel32")
        k.CreateJobObjectW.restype, k.CreateJobObjectW.argtypes = w.HANDLE, [w.LPVOID, w.LPCWSTR]
        k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
        k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        if "job" not in JOB:
            job, limits = k.CreateJobObjectW(None, None), Limits()
            limits.flags = 0x2000 | 0x1000                     # KILL_ON_JOB_CLOSE, SILENT_BREAKAWAY_OK
            if not job or not k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)): return
            JOB["job"] = job                                   # open until this process ends: then the system closes it
        k.AssignProcessToJobObject(JOB["job"], int(child._handle))
    except (OSError, AttributeError): pass
