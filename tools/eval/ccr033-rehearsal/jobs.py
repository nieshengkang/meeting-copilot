"""Windows x64 process-tree containment in the independent supervisor.

The organization creates children suspended under the registered restricted
identity. Only the supervisor owns the unnamed non-inheritable Job handle.
No local command, path, process ID or token can be used to request a launch.
"""
import ctypes as c
from dataclasses import dataclass, field
from threading import Event, Lock
from time import monotonic_ns, sleep
from typing import Callable

from win_api import BOOL, DWORD, HANDLE, INVALID, Native, owned, valid
from win_peer import Process, Token, _primary
from wire import Rejected, encode, ident, integer, require, sha

_KILL_ON_CLOSE = 0x2000
_WORKERS = {"desktop", "browser", "renderer", "count", "judge", "first_score",
            "review", "surface", "answer", "observation"}


def process_ref(process):
    """Bind all pinned Win32 identity fields without writing paths or token values to W1."""
    require(type(process) is Process and type(process.token) is Token)
    token = process.token
    # FILETIME and LUIDs are wider than wire integers. Preserve all bits.
    for value in (process.created, token.auth_id, token.token_id):
        require(type(value) is int and 0 < value < 2**64)
    return sha(encode(dict(pid=integer(process.pid, 1), created=str(process.created),
                           image=process.image, sid=token.sid, logon=token.logon_sid,
                           auth=str(token.auth_id), token=str(token.token_id),
                           session=integer(token.session))))


class Limits(c.Structure):
    _fields_ = [("time", c.c_int64 * 2), ("flags", DWORD),
                ("working", c.c_size_t * 2), ("active", DWORD),
                ("affinity", c.c_size_t), ("priority", DWORD), ("scheduling", DWORD),
                ("io", c.c_uint64 * 6), ("memory", c.c_size_t * 4)]


class Accounting(c.Structure):
    _fields_ = [("time", c.c_int64 * 4), ("faults", DWORD), ("total", DWORD),
                ("active", DWORD), ("terminated", DWORD)]


class JobApi(Native):
    def __init__(self):
        super().__init__()
        require(c.sizeof(Limits) == 144 and c.sizeof(Accounting) == 48)
        lib = c.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
        for name, (result, *args) in {
            "CreateJobObjectW": (HANDLE, HANDLE, c.c_wchar_p),
            "SetInformationJobObject": (BOOL, HANDLE, c.c_int, HANDLE, DWORD),
            "QueryInformationJobObject": (BOOL, HANDLE, c.c_int, HANDLE, DWORD, c.POINTER(DWORD)),
            "GetHandleInformation": (BOOL, HANDLE, c.POINTER(DWORD)),
            "IsProcessInJob": (BOOL, HANDLE, HANDLE, c.POINTER(BOOL)),
            "AssignProcessToJobObject": (BOOL, HANDLE, HANDLE),
            "GetProcessIdOfThread": (DWORD, HANDLE),
            "ResumeThread": (DWORD, HANDLE),
            "TerminateProcess": (BOOL, HANDLE, DWORD),
            "TerminateJobObject": (BOOL, HANDLE, DWORD),
        }.items():
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = result, args
            setattr(self, name, fn)


@dataclass(frozen=True)
class Child:
    """One issued suspended child. The issuer retains independent revocation.

    current() rechecks native launch provenance, suspended creation, program
    allowlist and actual inherited handles against the protected launch record.
    Handles here are owned by the supervisor once the issuer returns.
    """
    launch: str
    job: str
    role: str
    process: int
    thread: int
    identity: Process
    inherited: tuple[int, ...]
    approved: tuple[int, ...]
    deadline_ns: int
    current: Callable[[], "Child"] = field(compare=False, repr=False)


class Job:
    def __init__(self, ref, issue):
        self.ref = ident(ref)
        require(callable(issue), "DENIED")
        self._api, self._issue = JobApi(), issue
        self._lock, self._sealed = Lock(), Event()
        self._seen, self._issued = set(), {}
        self._pending = 0
        self._draining = False
        self._clean = self._uncertain = False
        api = self._api
        self._handle = valid(api.CreateJobObjectW(None, None))
        try:
            info = Limits(flags=_KILL_ON_CLOSE)
            require(api.SetInformationJobObject(self._handle, 9, c.byref(info), c.sizeof(info)))
            flags = DWORD()
            require(api.GetHandleInformation(self._handle, c.byref(flags)) and flags.value == 0)
            require(self._query(9, Limits).flags == _KILL_ON_CLOSE)
        except Exception:
            self._close()
            raise Rejected("DENIED") from None

    def _query(self, code, shape):
        value, length = shape(), DWORD()
        require(self._api.QueryInformationJobObject(self._handle, code, c.byref(value),
                                                     c.sizeof(value), c.byref(length)))
        require(length.value == c.sizeof(value))
        return value

    def _close(self):
        with self._lock:
            handle, self._handle = self._handle, None
        if handle is not None:
            require(self._api.CloseHandle(handle))

    def _verify(self, child, launch, role, check, expected):
        require(not self._sealed.is_set() and child.job == self.ref and child.role == role
                and child.launch == launch and type(child.identity) is Process)
        if role == "judge":
            require(child.identity.token.session == 0 and
                    process_ref(child.identity) == expected, "DENIED")
        require(type(child.approved) is tuple and child.approved == child.inherited and
                len({valid(h) for h in child.inherited}) == len(child.inherited))
        require(type(child.deadline_ns) is int and child.deadline_ns > monotonic_ns())
        live = child.current()
        require(type(live) is Child and live == child and check() is True)
        _primary(self._api, child.process, child.identity)
        require(self._api.GetProcessIdOfThread(child.thread) == child.identity.pid)
        require(not self._sealed.is_set() and child.deadline_ns > monotonic_ns())

    def start(self, launch, role, check, *, expected=None):
        require(ident(role) in _WORKERS and callable(check))
        with self._lock:
            require(not self._sealed.is_set() and ident(launch) not in self._seen)
            self._seen.add(launch)
            self._pending += 1
        try:
            require(check() is True)
            child = self._issue(launch)
            require(type(child) is Child)
            api = self._api
            if type(child.process) is not int or not 0 < child.process < INVALID:
                require(api.CloseHandle(valid(child.thread)))
                raise Rejected("INCOMPLETE")
            with owned(api, child.process) as process:
                try:
                    require(child.thread != process)
                    with owned(api, child.thread) as thread:
                        self._verify(child, launch, role, check, expected)
                        require(api.AssignProcessToJobObject(self._handle, process))
                        self._verify(child, launch, role, check, expected)
                        member = BOOL()
                        require(api.IsProcessInJob(process, self._handle, c.byref(member))
                                and member.value == 1)
                        require(not self._sealed.is_set() and monotonic_ns() < child.deadline_ns)
                        require(api.ResumeThread(thread) == 1)
                        require(check() is True and not self._sealed.is_set() and
                                monotonic_ns() < child.deadline_ns)
                        with self._lock:
                            self._issued[launch] = role
                except Exception:
                    if not (api.TerminateProcess(process, 71) and
                            api.WaitForSingleObject(process, 250) == 0):
                        self._uncertain = True
                        raise Rejected("INCOMPLETE") from None
                    raise
            return launch
        except Exception:
            self._sealed.set()
            raise Rejected("DENIED") from None
        finally:
            with self._lock:
                self._pending -= 1
                close = self._draining and not self._pending
            if close:
                self._close()

    def terminate(self, reason):
        # Never wait for issue(), role verification, or a hung startup.
        self._sealed.set()
        try:
            require(self._api.TerminateJobObject(self._handle, 71))
            deadline = monotonic_ns() + 500_000_000
            while self._query(1, Accounting).active:
                require(monotonic_ns() < deadline)
                sleep(.002)
            with self._lock:
                require(not self._pending and not self._uncertain)
        finally:
            with self._lock:
                self._draining = True
                close = not self._pending
            if close:
                self._close()
        self._clean = True
        return {"receipt": self.ref}

    def snapshot(self):
        with self._lock:
            return dict(job=self.ref, started=self._issued.copy(), attempts=sorted(self._seen),
                        pending=self._pending, closed=self._handle is None, clean=self._clean)
