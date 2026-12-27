"""Narrow Windows x64 ABI. Importing these declarations opens no device."""
from contextlib import contextmanager
import ctypes as c
import os

from wire import require

DWORD = c.c_uint32
BOOL = c.c_int32
HANDLE = c.c_void_p
PWSTR = c.c_wchar_p
P = c.POINTER
INVALID = c.c_void_p(-1).value


class SecurityAttributes(c.Structure):
    _fields_ = [("size", DWORD), ("descriptor", HANDLE), ("inherit", BOOL)]


class Overlapped(c.Structure):
    # Offset / OffsetHigh occupy the same x64 slot as Pointer.
    _fields_ = [("internal", c.c_size_t), ("high", c.c_size_t),
                ("offsets", c.c_uint64), ("event", HANDLE)]


class FileTime(c.Structure):
    _fields_ = [("low", DWORD), ("high", DWORD)]


class Luid(c.Structure):
    _fields_ = [("low", DWORD), ("high", DWORD)]

    def number(self):
        return (self.high << 32) | self.low


class TokenStatistics(c.Structure):
    _fields_ = [("token", Luid), ("auth", Luid), ("expires", c.c_int64),
                ("kind", DWORD), ("level", DWORD), ("charged", DWORD),
                ("available", DWORD), ("groups", DWORD), ("privileges", DWORD),
                ("modified", Luid)]


class SidEntry(c.Structure):
    _fields_ = [("sid", HANDLE), ("flags", DWORD)]


class LogonGroup(c.Structure):
    _fields_ = [("count", DWORD), ("entry", SidEntry)]


# Each tuple starts with the result type. Pointer-size handles are never DWORDs.
_BINDINGS = {
    "kernel32": {
        "CloseHandle": (BOOL, HANDLE),
        "LocalFree": (HANDLE, HANDLE),
        "GetCurrentProcessId": (DWORD,),
        "GetCurrentThread": (HANDLE,),
        "GetCurrentThreadId": (DWORD,),
        "WTSGetActiveConsoleSessionId": (DWORD,),
        "OpenProcess": (HANDLE, DWORD, BOOL, DWORD),
        "GetProcessId": (DWORD, HANDLE),
        "GetProcessTimes": (BOOL, HANDLE, P(FileTime), P(FileTime), P(FileTime), P(FileTime)),
        "QueryFullProcessImageNameW": (BOOL, HANDLE, DWORD, PWSTR, P(DWORD)),
        "GetNamedPipeClientProcessId": (BOOL, HANDLE, P(DWORD)),
        "GetNamedPipeServerProcessId": (BOOL, HANDLE, P(DWORD)),
        "GetNamedPipeClientSessionId": (BOOL, HANDLE, P(DWORD)),
        "GetNamedPipeServerSessionId": (BOOL, HANDLE, P(DWORD)),
        "CreateNamedPipeW": (HANDLE, PWSTR, DWORD, DWORD, DWORD, DWORD, DWORD, DWORD,
                             P(SecurityAttributes)),
        "ConnectNamedPipe": (BOOL, HANDLE, P(Overlapped)),
        "CreateFileW": (HANDLE, PWSTR, DWORD, DWORD, P(SecurityAttributes), DWORD, DWORD, HANDLE),
        "CreateEventW": (HANDLE, P(SecurityAttributes), BOOL, BOOL, PWSTR),
        "ReadFile": (BOOL, HANDLE, HANDLE, DWORD, P(DWORD), P(Overlapped)),
        "WriteFile": (BOOL, HANDLE, HANDLE, DWORD, P(DWORD), P(Overlapped)),
        "PeekNamedPipe": (BOOL, HANDLE, HANDLE, DWORD, P(DWORD), P(DWORD), P(DWORD)),
        "WaitForSingleObject": (DWORD, HANDLE, DWORD),
        "CancelIoEx": (BOOL, HANDLE, P(Overlapped)),
        "GetOverlappedResult": (BOOL, HANDLE, P(Overlapped), P(DWORD), BOOL),
    },
    "advapi32": {
        "ConvertStringSecurityDescriptorToSecurityDescriptorW":
            (BOOL, PWSTR, DWORD, P(HANDLE), P(DWORD)),
        "OpenProcessToken": (BOOL, HANDLE, DWORD, P(HANDLE)),
        "OpenThreadToken": (BOOL, HANDLE, DWORD, BOOL, P(HANDLE)),
        "GetTokenInformation": (BOOL, HANDLE, DWORD, HANDLE, DWORD, P(DWORD)),
        "ConvertSidToStringSidW": (BOOL, HANDLE, P(HANDLE)),
        "ImpersonateNamedPipeClient": (BOOL, HANDLE),
        "RevertToSelf": (BOOL,),
    },
    "user32": {
        "GetProcessWindowStation": (HANDLE,),
        "GetThreadDesktop": (HANDLE, DWORD),
        "OpenInputDesktop": (HANDLE, DWORD, BOOL, DWORD),
        "CloseDesktop": (BOOL, HANDLE),
        "GetUserObjectInformationW": (BOOL, HANDLE, c.c_int, HANDLE, DWORD, P(DWORD)),
    },
}


class Native:
    """Load only from the Windows system directory after the W entry gate."""

    def __init__(self):
        require(os.name == "nt" and c.sizeof(HANDLE) == 8 and c.sizeof(c.c_wchar) == 2,
                "DENIED")
        require((c.sizeof(SecurityAttributes), c.sizeof(Overlapped), c.sizeof(LogonGroup),
                 c.sizeof(TokenStatistics)) == (24, 32, 24, 56), "DENIED")
        for dll, specs in _BINDINGS.items():
            lib = c.WinDLL(dll + ".dll", use_last_error=True, winmode=0x800)
            for name, (result, *args) in specs.items():
                fn = getattr(lib, name)
                fn.restype, fn.argtypes = result, args
                setattr(self, name, fn)

    @staticmethod
    def error():
        return c.get_last_error()

    @staticmethod
    def terminate():
        # Never run Python callbacks in an unverified impersonation context or
        # return pending OVERLAPPED buffers to the allocator. Guardian observes exit.
        os._exit(71)


def valid(handle):
    require(type(handle) is int and 0 < handle < INVALID, "DENIED")
    return handle


@contextmanager
def owned(api, handle, *, release="CloseHandle"):
    handle = valid(handle)
    try:
        yield handle
    finally:
        result = getattr(api, release)(handle)
        require((result is None if release == "LocalFree" else bool(result)), "DENIED")
