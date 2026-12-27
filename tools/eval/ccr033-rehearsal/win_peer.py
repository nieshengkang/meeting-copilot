"""Check both process objects against the independent, live launch register."""
from dataclasses import dataclass, field
from typing import Callable
from time import perf_counter_ns
import ctypes as c
import re

from win_api import DWORD, HANDLE, FileTime, LogonGroup, SidEntry, TokenStatistics, owned, valid
from wire import Rejected, ident, integer, require


@dataclass(frozen=True, slots=True)
class Token:
    sid: str
    logon_sid: str
    auth_id: int
    token_id: int
    session: int


@dataclass(frozen=True, slots=True)
class Process:
    pid: int
    created: int
    image: str
    token: Token


@dataclass(frozen=True, slots=True)
class Entry:
    """Private capability supplied by the managed launcher, never deserialized.

    claim spends the reservation on this endpoint even on failed connection.
    current returns the register's fresh matching record only while the launch,
    device, pinned tool, containment and active desktop still match. Both reads
    are independent of this pipe, including on the session-zero side.
    """
    launch: str
    tool_sha256: str
    request: str
    handoff: str
    instance: str
    action: str
    kind: str | None
    subject: str
    role: str
    device_ref: str
    batch: str
    run: str
    epoch: int
    desktop: str | None
    deadline_ns: int
    server: Process
    client: Process
    current: Callable[[], "Entry"] = field(compare=False, repr=False)
    claim: Callable[[], "Entry"] = field(compare=False, repr=False)

    def check(self, *, spend=False):
        require(type(self.deadline_ns) is int and perf_counter_ns() < self.deadline_ns, "DENIED")
        if spend:
            for ref in (self.launch, self.request, self.handoff, self.action, self.subject,
                        self.role, self.device_ref, self.batch, self.run):
                ident(ref)
            if self.kind is not None:
                ident(self.kind)
            integer(self.epoch)
            require(re.fullmatch("[a-f0-9]{64}", self.tool_sha256) and
                    re.fullmatch("[a-f0-9]{32}", self.instance), "DENIED")
            for p in (self.server, self.client):
                require(type(p) is Process and type(p.token) is Token and
                        0 < integer(p.pid) < 2**32 and type(p.created) is int and p.created > 0
                        and re.fullmatch(r"[A-Za-z]:\\[^:]*", p.image) and
                        re.fullmatch(r"S-1-5-5-[0-9]{1,10}-[0-9]{1,10}", p.token.logon_sid)
                        and 0 <= integer(p.token.session) < 0xffffffff
                        and all(type(v) is int and 0 < v < 2**64
                                for v in (p.token.auth_id, p.token.token_id)), "DENIED")
            server, client = self.server.token, self.client.token
            require(self.server.pid != self.client.pid and server.sid != client.sid
                    and server.logon_sid != client.logon_sid and server.session == 0, "DENIED")
            if self.desktop is None:
                require(client.session == 0, "DENIED")
            else:
                require(client.session > 0 and ident(self.desktop), "DENIED")
            require(type(receipt := self.claim()) is Entry and receipt == self, "DENIED")
        require(type(live := self.current()) is Entry and live == self
                and perf_counter_ns() < self.deadline_ns, "DENIED")


def _info(api, token, kind, struct):
    size = DWORD()
    require(not api.GetTokenInformation(token, kind, None, 0, c.byref(size))
            and api.error() == 122 and c.sizeof(struct) <= size.value <= 65536, "DENIED")
    buf = c.create_string_buffer(size.value)
    require(api.GetTokenInformation(token, kind, buf, len(buf), c.byref(size))
            and size.value == len(buf), "DENIED")
    return struct.from_buffer(buf), buf


def _sid(api, token, *, logon=False):
    item, buf = _info(api, token, 28 if logon else 1, LogonGroup if logon else SidEntry)
    if logon:
        require(item.count == 1 and item.entry.flags & 0xc0000000 == 0xc0000000, "DENIED")
        item = item.entry
    offset = valid(item.sid) - c.addressof(buf)
    require(0 <= offset <= len(buf) - 8 and buf.raw[offset] == 1
            and offset + 8 + 4 * buf.raw[offset + 1] <= len(buf), "DENIED")
    ptr = HANDLE()
    require(api.ConvertSidToStringSidW(item.sid, c.byref(ptr)), "DENIED")
    with owned(api, ptr.value, release="LocalFree"):
        return c.wstring_at(ptr.value)


def _check_token(api, token, expected, *, impersonating=False):
    stats, _ = _info(api, token, 10, TokenStatistics)
    if impersonating:
        # SQOS identification only. The impersonation token is a separate object.
        require(stats.kind == 2 and stats.level == 1, "DENIED")
    else:
        require(stats.kind == 1 and stats.token.number() == expected.token_id, "DENIED")
    require(stats.auth.number() == expected.auth_id
            and _info(api, token, 12, DWORD)[0].value == expected.session
            and _info(api, token, 20, DWORD)[0].value == 0
            and _sid(api, token) == expected.sid
            and _sid(api, token, logon=True) == expected.logon_sid, "DENIED")


def _primary(api, handle, proc):
    require(api.WaitForSingleObject(handle, 0) == 258 and api.GetProcessId(handle) == proc.pid,
            "DENIED")
    stamps = [FileTime() for _ in range(4)]
    require(api.GetProcessTimes(handle, *(c.byref(stamp) for stamp in stamps)), "DENIED")
    require((stamps[0].high << 32 | stamps[0].low) == proc.created, "DENIED")
    buf, n = c.create_unicode_buffer(32768), DWORD(32768)
    require(api.QueryFullProcessImageNameW(handle, 0, buf, c.byref(n)) and n.value < len(buf)
            and n.value * c.sizeof(c.c_wchar) == len(proc.image.encode("utf-16-le"))
            and buf.value == proc.image, "DENIED")
    token = HANDLE()
    require(api.OpenProcessToken(handle, 8, c.byref(token)), "DENIED")
    with owned(api, token.value):
        _check_token(api, token.value, proc.token)


def _no_thread_token(api):
    token = HANDLE()
    if api.OpenThreadToken(api.GetCurrentThread(), 8, True, c.byref(token)):
        with owned(api, token.value):
            raise Rejected("DENIED")
    require(api.error() == 1008, "DENIED")  # ERROR_NO_TOKEN


def _object_name(api, handle):
    buf, n = c.create_unicode_buffer(256), DWORD()
    require(api.GetUserObjectInformationW(valid(handle), 2, buf, c.sizeof(buf), c.byref(n))
            and 0 < n.value <= c.sizeof(buf), "DENIED")
    return buf.value


class Pair:
    """Keep both process handles open for the entire lifetime of this pipe."""

    def __init__(self, api, stack, entry, server):
        self.api, self.entry, self.server = api, entry, server
        self.local = entry.server if server else entry.client
        self.remote = entry.client if server else entry.server
        _no_thread_token(api)
        require(api.GetCurrentProcessId() == self.local.pid, "DENIED")
        self.handles = {}
        for proc in (self.local, self.remote):
            handle = stack.enter_context(owned(api, api.OpenProcess(0x101000, False, proc.pid)))
            _primary(api, handle, proc)
            self.handles[proc.pid] = handle

    def check(self, pipe):
        api, entry = self.api, self.entry
        _no_thread_token(api)
        entry.check()
        pid, session = DWORD(), DWORD()
        pid_fn = api.GetNamedPipeClientProcessId if self.server else api.GetNamedPipeServerProcessId
        sid_fn = api.GetNamedPipeClientSessionId if self.server else api.GetNamedPipeServerSessionId
        require(pid_fn(pipe, c.byref(pid)) and pid.value == self.remote.pid and
                sid_fn(pipe, c.byref(session)) and session.value == self.remote.token.session,
                "DENIED")
        for proc in (self.local, self.remote):
            _primary(api, self.handles[proc.pid], proc)
        if entry.desktop is not None:
            require(api.WTSGetActiveConsoleSessionId() == entry.client.token.session, "DENIED")
            if not self.server:
                desktop = api.GetThreadDesktop(api.GetCurrentThreadId())
                with owned(api, api.OpenInputDesktop(0, False, 1), release="CloseDesktop") as active:
                    require(_object_name(api, api.GetProcessWindowStation()) == "WinSta0"
                            and _object_name(api, desktop) == entry.desktop
                            and _object_name(api, active) == entry.desktop, "DENIED")
        entry.check()

    def identify_client(self, pipe):
        api = self.api
        require(self.server and api.ImpersonateNamedPipeClient(pipe), "DENIED")
        try:
            token = HANDLE()
            require(api.OpenThreadToken(api.GetCurrentThread(), 8, True, c.byref(token)), "DENIED")
            with owned(api, token.value):
                _check_token(api, token.value, self.remote.token, impersonating=True)
        finally:
            try:
                require(api.RevertToSelf(), "DENIED")
                _no_thread_token(api)
                _primary(api, self.handles[self.local.pid], self.local)
            except BaseException:
                # Never return to application code under uncertain credentials.
                api.terminate()
                raise
