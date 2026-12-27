import test_inventory

import ctypes as c
import itertools
import unittest
from contextlib import contextmanager
from dataclasses import replace
from time import perf_counter_ns
from unittest.mock import patch

import handoff
import win_api as abi
from handoff import Handoff, Rpc, send
from pipe import DONE, HELLO, READY
from win_peer import Entry, Process, Token
from wire import BUSINESS, Rejected, encode, frame, require, sha, unframe


_ids = itertools.count(1)
_OK = dict(status="OK", receipt="r", next=None)


def registration(*, subject="personD", role="D", device_ref="dev", batch="bat", run="run",
                 epoch=1, kind=None, action="submit", desktop="Default"):
    i = next(_ids)
    server = Process(123, 0x100000002, r"Z:\Managed\Worker.exe",
                     Token("S-1-5-21-111", "S-1-5-5-0-111", 0x100000004, 88, 0))
    client = Process(321, 0x200000003, r"Z:\Managed\Role.exe",
                     Token("S-1-5-21-222", "S-1-5-5-0-222", 0x200000005, 89,
                           0 if desktop is None else 2))
    claimed = False

    def claim():
        nonlocal claimed
        require(not claimed, "DENIED")
        claimed = True
        return e

    e = Entry("launch", "a" * 64, f"req{i}", f"h{i}", f"{i:032x}", action, kind,
              subject, role, device_ref, batch, run, epoch, desktop,
              perf_counter_ns() + 300_000_000_000, server, client, lambda: e, claim)
    return e


def request(e, body=None):
    control = dict(schema="ccr032/1", request=e.request, action=e.action, handoff=e.handoff, seq=1)
    if body is None:
        return frame(control)
    raw = body if type(body) is bytes else encode(body)
    descriptor = dict(request=e.request, kind=e.kind, length=len(raw), sha256=sha(raw))
    return frame(control) + frame(descriptor) + len(raw).to_bytes(4, "big") + raw


class Replay:
    """Synthetic results at the individual Win32 call boundary. Never load a DLL."""
    def __init__(self, e, content=None, *, server=True):
        self.e, self.server = e, server
        self.worker, self.role = e.server, e.client
        self.connection = self.role.token
        self.pid = (self.role if server else self.worker).pid
        self.session = (self.role if server else self.worker).token.session
        self.active, self.desktop = self.role.token.session, e.desktop
        self.content = content if content is not None else request(e)
        self.input = HELLO if server else b""
        self.trace, self.owned, self.output, self.freed = [], {}, [], []
        self.next_handle = itertools.count(2**40)
        self.err, self.count, self.elevated = 0, 0, 0
        self.impersonating = self.timed_out = False
        self.now = self.e.deadline_ns - 1_500_000_000
        self.polls = []
        self.signal = None
        self.pending_reply = False
        self.chunk = 1 << 26
        self.hello = READY
        self.sid_ref = {}

    def new(self, value):
        h = next(self.next_handle)
        self.owned[h] = value
        return h

    def CloseHandle(self, h):
        self.owned.pop(h)
        self.freed.append(h)
        return True

    CloseDesktop = CloseHandle

    def LocalFree(self, h):
        self.owned.pop(h)

    def error(self):
        return self.err

    def terminate(self):
        raise SystemExit(71)

    def GetCurrentThread(self):
        return 42

    GetCurrentThreadId = GetCurrentThread

    def GetCurrentProcessId(self):
        return (self.e.server if self.server else self.e.client).pid

    def OpenProcess(self, access, inherit, pid):
        assert (access, inherit) == (0x101000, False)
        return self.new(self.worker if pid == self.worker.pid else self.role)

    def GetProcessId(self, h):
        return self.owned[h].pid

    def GetProcessTimes(self, h, created, *unused):
        v = self.owned[h].created
        created._obj.low, created._obj.high = v & 0xffffffff, v >> 32
        return True

    def QueryFullProcessImageNameW(self, h, flags, buf, size):
        buf.value = self.owned[h].image
        size._obj.value = len(buf.value)
        return True

    def OpenProcessToken(self, h, flags, ref):
        ref._obj.value = self.new(self.owned[h].token)
        return True

    def OpenThreadToken(self, thread, rights, own, ref):
        if self.impersonating:
            ref._obj.value = self.new(self.connection)
            return True
        self.err = 1008
        return False

    def GetTokenInformation(self, h, kind, buf, n, size):
        token = self.owned[h]
        ty = {1: abi.SidEntry, 28: abi.LogonGroup, 10: abi.TokenStatistics,
              12: abi.DWORD, 20: abi.DWORD}[kind]
        size._obj.value = c.sizeof(ty) + (16 if kind in (1, 28) else 0)
        if not n:
            self.err = 122
            return False
        data = ty.from_buffer(buf)
        if kind in (1, 28):
            sid = c.addressof(buf) + c.sizeof(ty)
            buf[c.sizeof(ty)] = 1
            if kind == 28:
                data.count = 1
                data.entry.sid, data.entry.flags = sid, 0xc0000000
                self.sid_ref[sid] = token.logon_sid
            else:
                data.sid = sid
                self.sid_ref[sid] = token.sid
        elif kind == 10:
            data.kind = 2 if self.impersonating else 1
            data.level = 1
            data.token.low, data.token.high = token.token_id & 0xffffffff, token.token_id >> 32
            data.auth.low, data.auth.high = token.auth_id & 0xffffffff, token.auth_id >> 32
        else:
            data.value = token.session if kind == 12 else self.elevated
        return True

    def ConvertSidToStringSidW(self, sid, ptr):
        s = c.create_unicode_buffer(self.sid_ref.pop(sid))
        ptr._obj.value = c.addressof(s)
        self.owned[ptr._obj.value] = s
        return True

    def ImpersonateNamedPipeClient(self, h):
        self.trace.append("impersonate")
        self.impersonating = True
        return True

    def RevertToSelf(self):
        self.trace.append("revert")
        self.impersonating = False
        return True

    def GetNamedPipeClientProcessId(self, h, ptr):
        ptr._obj.value = self.pid
        return True

    GetNamedPipeServerProcessId = GetNamedPipeClientProcessId

    def GetNamedPipeClientSessionId(self, h, ptr):
        ptr._obj.value = self.session
        return True

    GetNamedPipeServerSessionId = GetNamedPipeClientSessionId

    def WTSGetActiveConsoleSessionId(self):
        return self.active

    def GetProcessWindowStation(self):
        return 5

    def GetThreadDesktop(self, tid):
        return 6

    def OpenInputDesktop(self, *args):
        return self.new("desktop")

    def GetUserObjectInformationW(self, h, kind, buf, n, size):
        buf.value = {5: "WinSta0", 6: self.e.desktop}.get(h, self.desktop)
        size._obj.value = c.sizeof(c.c_wchar) * (len(buf.value) + 1)
        return True

    def ConvertStringSecurityDescriptorToSecurityDescriptorW(self, sddl, rev, desc, n):
        self.sddl = sddl
        desc._obj.value = self.new("sddl")
        return True

    def CreateNamedPipeW(self, name, flags, mode, limit, out, inbound, timeout, sa):
        self.created = name, flags, mode, limit, sa._obj.inherit
        return self.new("pipe")

    def CreateFileW(self, name, access, share, sa, creation, flags, template):
        self.opened = name, access, share, sa, creation, flags
        return self.new("pipe")

    def CreateEventW(self, *args):
        return self.new("event")

    def ConnectNamedPipe(self, handle, ref):
        self.err = 997
        return False

    def WaitForSingleObject(self, h, wait):
        if self.owned[h] != "event":
            return 258
        if not self.timed_out:
            return 0
        self.polls.append(wait)
        self.now += wait * 1_000_000
        if self.signal is not None and len(self.polls) >= self.signal:
            self.timed_out = False
            return 0
        return 258

    def CancelIoEx(self, h, ref):
        self.trace.append("cancel")
        self.timed_out = False
        return True

    def GetOverlappedResult(self, h, ref, count, wait):
        count._obj.value = self.count
        return True

    def ReadFile(self, h, data, n, count, ref):
        self.trace.append("read")
        self.count = min(n, len(self.input), self.chunk)
        c.memmove(data, self.input, self.count)
        self.input = self.input[self.count:]
        if self.pending_reply and not self.server and len(self.output) > 1:
            self.pending_reply = False
            self.timed_out, self.err = True, 997
            return False
        return True

    def WriteFile(self, h, data, n, count, ref):
        assert not self.impersonating
        self.trace.append("write")
        self.output.append(data.raw)
        self.count = n
        if self.server:
            self.input += self.content if data.raw == READY else DONE
        elif data.raw == HELLO:
            self.input += self.hello
        elif data.raw != DONE and (not self.e.kind or len(self.output) == 4):
            self.input += self.content
        return True

    def PeekNamedPipe(self, h, data, n, count, avail, left):
        avail._obj.value = len(self.input)
        return True


@contextmanager
def peer_session(*, body=None, **kwargs):
    """One fresh synthetic session for dependent E suites, safe for nesting."""
    e = registration(**kwargs)
    api = Replay(e, request(e, body))
    with patch.object(handoff, "Native", return_value=api):
        with Handoff.take(e, lambda reason: None) as peer:
            yield peer
            if peer._state == "open":
                peer.receive()
            if peer._state == "accepted":
                peer.reply(_OK)
    assert not api.owned


def _run(api, stop, *, body=None):
    with patch.object(handoff, "Native", return_value=api):
        if not api.server:
            return send(api.e, stop, body)
        with Handoff.take(api.e, stop) as peer:
            control, raw = peer.receive()
            peer.reply(_OK)
            return control, raw


def _inject(api, name):
    """Fail the named OS call once. A failed close still consumes its handle."""
    original = getattr(api, name)
    def fail(*args):
        setattr(api, name, original)
        api.err = 5
        if name in ("CloseDesktop", "CloseHandle", "LocalFree"):
            original(*args)
            return 1 if name == "LocalFree" else False
        if name in ("CreateNamedPipeW", "CreateFileW"):
            return abi.INVALID
        if name in ("OpenProcess", "CreateEventW", "OpenInputDesktop"):
            return None
        if name == "WaitForSingleObject":
            return 0xffffffff
        return 0
    setattr(api, name, fail)


class PeerTests(unittest.TestCase):
    def rejected(self, api):
        stops = []
        with self.assertRaises((Rejected, SystemExit)):
            _run(api, stops.append)
        self.assertEqual(stops, ["handoff"])
        self.assertFalse(api.owned)

    def test_x64_abi_and_errors(self):
        self.assertEqual([c.sizeof(t) for t in (abi.HANDLE, abi.SecurityAttributes,
                         abi.Overlapped, abi.FileTime, abi.TokenStatistics, abi.LogonGroup,
                         abi.DWORD, abi.BOOL)], [8, 24, 32, 8, 56, 24, 4, 4])
        self.assertEqual(abi.Overlapped.event.offset, 24)
        self.assertEqual(abi.TokenStatistics.modified.offset, 48)
        self.assertEqual(abi.LogonGroup.entry.offset, 8)
        for name in ("OpenProcess", "CreateNamedPipeW", "CreateFileW", "CreateEventW",
                     "GetCurrentThread", "LocalFree"):
            self.assertIs(abi._BINDINGS["kernel32"][name][0], abi.HANDLE)
        for bad in (0, -1, False, None, abi.INVALID):
            with self.assertRaises(Rejected):
                abi.valid(bad)

    def test_acquire_query_release_faults(self):
        common = ("OpenProcess GetProcessId GetProcessTimes QueryFullProcessImageNameW "
                  "OpenProcessToken OpenThreadToken GetTokenInformation ConvertSidToStringSidW "
                  "GetCurrentProcessId WTSGetActiveConsoleSessionId ReadFile WriteFile "
                  "WaitForSingleObject CreateEventW GetOverlappedResult PeekNamedPipe "
                  "CloseHandle LocalFree")
        for server, selected in (
            (True, "CreateNamedPipeW ConnectNamedPipe GetNamedPipeClientProcessId "
             "GetNamedPipeClientSessionId ConvertStringSecurityDescriptorToSecurityDescriptorW "
             "ImpersonateNamedPipeClient RevertToSelf"),
            (False, "CreateFileW GetNamedPipeServerProcessId GetNamedPipeServerSessionId "
             "GetProcessWindowStation GetThreadDesktop OpenInputDesktop CloseDesktop "
             "GetUserObjectInformationW"),
        ):
            for fn in (common + " " + selected).split():
                with self.subTest(server=server, function=fn):
                    api = Replay(registration(), server=server, content=frame(_OK))
                    _inject(api, fn)
                    self.rejected(api)

    def test_pending_io_outlasts_one_second_with_valid_registration(self):
        for server in (True, False):
            api = Replay(registration(), None if server else frame(_OK), server=server)
            api.timed_out, api.pending_reply, api.signal = server, not server, 12
            with (patch("pipe.perf_counter_ns", lambda: api.now),
                  patch("win_peer.perf_counter_ns", lambda: api.now)):
                result = _run(api, self.fail)
            self.assertEqual(result[0]["seq"] if server else result, 1 if server else _OK)
            self.assertEqual(sum(api.polls), 1200)
            self.assertNotIn("cancel", api.trace)
            self.assertFalse(api.owned)

    def test_poll_stops_on_independent_revocation(self):
        entry = registration()
        api = Replay(replace(entry, current=lambda: None if api.polls else entry))
        api.timed_out = True
        self.rejected(api)
        self.assertEqual(api.polls, [100])
        self.assertEqual(api.trace, ["cancel"])

    def test_partial_pending_and_canceled(self):
        for cancel_ok in (True, False):
            api = Replay(registration())
            api.timed_out = True
            api.now += 17_000_000  # Last poll limited to 83 ms.
            with (patch("pipe.perf_counter_ns", lambda: api.now),
                  patch("win_peer.perf_counter_ns", lambda: api.now)):
                if cancel_ok:
                    self.rejected(api)
                    self.assertEqual(api.trace, ["cancel"])
                    self.assertEqual(sum(api.polls), 1483)
                    self.assertEqual(api.polls[-1], 83)
                else:
                    _inject(api, "CancelIoEx")
                    with self.assertRaises(SystemExit):
                        _run(api, lambda reason: None)
        api = Replay(registration())
        api.chunk = 1
        self.assertEqual(_run(api, self.fail)[0]["seq"], 1)
        self.assertFalse(api.owned)

    def test_both_directions_early_identification(self):
        api = Replay(registration())
        self.assertIsNone(_run(api, self.fail)[1])
        self.assertEqual(api.created, ("\\\\.\\pipe\\ccr033-" + api.e.instance,
                                       0x40080003, 8, 1, 0))
        self.assertEqual(api.sddl, "D:P(A;;0x12019f;;;S-1-5-5-0-111)(A;;0x100003;;;S-1-5-5-0-222)")
        self.assertEqual(api.trace[:5], ["read", "impersonate", "revert", "write", "read"])
        self.assertEqual(api.output, [READY, frame(_OK)])
        self.assertFalse(api.owned)
        client = Replay(registration(), frame(_OK), server=False)
        self.assertEqual(_run(client, self.fail), _OK)
        self.assertEqual(client.opened, ("\\\\.\\pipe\\ccr033-" + client.e.instance,
                                        0x100003, 0, None, 3, 0x40110000))
        self.assertEqual(client.output, [HELLO, request(client.e), DONE])
        self.assertFalse(client.owned)

    def test_identity_swaps(self):
        for server in (True, False):
            for key, value in (("pid", 999), ("session", 9), ("active", 9), ("elevated", 1),
                               ("impersonating", True)):
                api = Replay(registration(), frame(_OK), server=server)
                setattr(api, key, value)
                self.rejected(api)
                self.assertFalse(api.output)
            for key, value in (("pid", 999), ("created", 88), ("image", r"Z:\Moved\Role.exe"),
                               ("sid", "S-1-5-21-777"), ("session", 77), ("token_id", 1),
                               ("auth_id", 206), ("logon_sid", "S-1-5-5-2-4")):
                api = Replay(registration(), frame(_OK), server=server)
                remote = "role" if server else "worker"
                p = getattr(api, remote)
                changed = ({key: value} if hasattr(p, key) else
                           dict(token=replace(p.token, **{key: value})))
                setattr(api, remote, replace(p, **changed))
                self.rejected(api)
                self.assertFalse(api.output)
        api = Replay(registration(), frame(_OK), server=False)
        api.desktop = "LockScreen"
        self.rejected(api)
        self.assertFalse(api.output)

    def test_desktop_moves_after_authentication(self):
        e = registration()
        live = [e]
        api = Replay(replace(e, current=lambda: live[0]))
        stops = []
        with patch.object(handoff, "Native", return_value=api), self.assertRaises(Rejected):
            with Handoff.take(api.e, stops.append) as peer:
                peer.receive()
                live[0] = replace(e, desktop="Other")
                peer.reply(_OK)
        self.assertEqual(stops, ["handoff"])
        self.assertEqual(api.output, [READY])
        self.assertFalse(api.owned)

    def test_handshake_only_reverts_before_protocol(self):
        for bad in (b"", HELLO[:-1], b"nope", HELLO + b"premature"):
            api = Replay(registration())
            api.input = bad
            self.rejected(api)
            self.assertFalse(api.output)
        api = Replay(registration())
        api.connection = api.worker.token
        self.rejected(api)
        self.assertEqual(api.trace, ["read", "impersonate", "revert"])
        self.assertFalse(api.impersonating)
        for fails in (True, False):
            api = Replay(registration())
            api.RevertToSelf = lambda: not fails  # Includes reported success under wrong token.
            stops = []
            with self.assertRaises(SystemExit) as exc:
                _run(api, stops.append)
            self.assertEqual(exc.exception.code, 71)
            self.assertEqual(stops, ["handoff"])
            self.assertFalse(api.output)

    def test_registered_control_sequence_and_no_resumption(self):
        original = registration()
        replay = request(original)
        expected = unframe(replay)
        for data in (replay, replay[:-1], replay + replay, frame(dict(expected, role="D")),
                     frame(dict(expected, action="other")), b"\xff"*4):
            self.rejected(Replay(registration(), data))
        for mismatch in (dict(seq=0), dict(seq=True), dict(seq=2), dict(role="D"),
                         dict(handoff="other"), dict(action="other"), dict(request="other")):
            e = registration()
            self.rejected(Replay(e, frame(unframe(request(e)) | mismatch)))
        self.rejected(Replay(original, replay + b"\0"))
        self.rejected(Replay(original, replay))  # Already claimed, even after a bad first frame.
        e = registration()
        api = Replay(e)
        stops = []
        with patch.object(handoff, "Native", return_value=api), self.assertRaises(Rejected):
            with Handoff.take(e, stops.append) as peer:
                peer.receive()
                peer.receive()
        self.assertEqual(api.output, [READY])
        self.assertEqual(stops, ["handoff"])
        with self.assertRaises(Rejected):
            peer.verify()

    def test_registered_payload_and_exact_bytes(self):
        b = dict(schema="ccr031/1", lane="synthetic", kind="S", batch="bat", run="run",
                 revision=1, parents=[], count=0, records=[])
        for obj in (b, dict(count=2, parts=[]),
                    dict(schema="ccr032/1", batch="bat", run="run", kind="timing_collected",
                         epoch=1, parents=[], payload={})):
            raw = b" " + encode(obj)
            kind = obj.get("kind", "S")
            with peer_session(kind=kind, body=raw) as peer:
                self.assertEqual(peer.receive()[1], raw)
                self.assertEqual(peer.verify(), "personD")
            api = Replay(registration(kind=kind), frame(_OK), server=False)
            self.assertEqual(_run(api, self.fail, body=raw), _OK)
            self.assertEqual(b"".join(api.output[1:-1]), request(api.e, raw))
        for kind, obj in (("S", dict(schema="ccr032/1", kind="S", batch="bat", run="run",
                                      epoch=1, parents=[], payload={})),
                          ("timing_collected", b | {"kind": "timing_collected"}),
                          ("timing_collected", dict(count=2, parts=[]))):
            e = registration(kind=kind)
            self.rejected(Replay(e, request(e, obj)))
        for update in (dict(role="D"), dict(lane="live"), dict(batch="other"), dict(kind="A")):
            e = registration(kind="S")
            self.rejected(Replay(e, request(e, b | update)))
        for edit in (lambda p: p[:-2], lambda p: p[:-1] + b"[",
                     lambda p: p[:-len(encode(b))-4] + (BUSINESS+1).to_bytes(4, "big")):
            e = registration(kind="S")
            self.rejected(Replay(e, edit(request(e, b))))

    def test_witness_management_isolated(self):
        obj = dict(schema="ccr032/1", witness="W1", operation="stop", nonce="r", expected=None,
                   fields=dict(reason="timeout"))
        e = registration(role="CONTROL", desktop=None, action="stop")
        api = Replay(e, frame(dict(answer="stopped")), server=False)
        stops = []
        with patch.object(handoff, "Native", return_value=api):
            channel = Rpc(lambda operation: e, stops.append)
            self.assertEqual(channel.call(obj), {"answer": "stopped"})
            self.assertEqual(api.output, [HELLO, frame(obj), DONE])
            with self.assertRaises(Rejected):
                channel.call(obj)
        self.assertEqual(stops, ["handoff"])
        with self.assertRaises(Rejected):
            Rpc(lambda operation: {}[operation], stops.append).call(obj)
        self.assertEqual(stops, ["handoff", "handoff"])
        for e in (registration(action="stop"),
                  registration(role="CONTROL", desktop=None, action="current")):
            api = Replay(e, frame(_OK), server=False)
            with patch.object(handoff, "Native", return_value=api), self.assertRaises(Rejected):
                Rpc(lambda operation: e, stops.append).call(obj)
            self.assertEqual(api.output, [HELLO])

    def test_witness_cross_domain_fails_before_first_request(self):
        domain = dict(batch="bat", run="run", epoch=1, device_ref="dev")
        for changed in (dict(batch="other"), dict(epoch=2), dict(run="r2"), dict(device_ref="d2")):
            e = registration(role="CONTROL", desktop=None, action="current")
            obj = dict(schema="ccr032/1", witness="W1", operation="current", nonce="n",
                       expected={"domain": domain | changed}, fields={})
            api = Replay(e, frame(_OK), server=False)
            stops = []
            with patch.object(handoff, "Native", return_value=api), self.assertRaises(Rejected):
                Rpc(lambda operation: e, stops.append).call(obj)
            self.assertEqual(api.output, [HELLO])
            self.assertEqual(stops, ["handoff"])
