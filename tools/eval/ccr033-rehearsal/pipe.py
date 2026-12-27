"""One local, byte-mode, overlapped pipe per managed handoff."""
from contextlib import ExitStack, contextmanager
import ctypes as c
from time import perf_counter_ns

from win_api import DWORD, HANDLE, Overlapped, SecurityAttributes, owned
from win_peer import Pair
from wire import BUSINESS, CONTROL, require


# Neither marker contains a launch ID, a capability or any application fields.
HELLO, READY, DONE = b"\0W1?", b"\0W1!", b"\0W1."
_ACCESS = 0x100003  # SYNCHRONIZE + FILE_READ_DATA + FILE_WRITE_DATA, no create
_OVERLAPPED, _FIRST, _LOCAL_ONLY = 0x40000000, 0x80000, 8
_POLL_MS = 100


def _server(api, stack, entry, name):
    # No inherited, owner or group grant to the interactive account.
    sddl = ("D:P(A;;0x12019f;;;" + entry.server.token.logon_sid + ")"
            "(A;;0x100003;;;" + entry.client.token.logon_sid + ")")
    descriptor = HANDLE()
    require(api.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, 1, c.byref(descriptor), None), "DENIED")
    with owned(api, descriptor.value, release="LocalFree"):
        sa = SecurityAttributes(c.sizeof(SecurityAttributes), descriptor.value, False)
        pipe = api.CreateNamedPipeW(name, 3 | _OVERLAPPED | _FIRST, _LOCAL_ONLY,
                                    1, CONTROL, CONTROL, 0, c.byref(sa))
        return stack.enter_context(owned(api, pipe))


def _client(api, stack, name):
    # No inheritance, no dynamic tracking or delegation. Server may identify only.
    pipe = api.CreateFileW(name, _ACCESS, 0, None, 3, _OVERLAPPED | 0x110000, None)
    return stack.enter_context(owned(api, pipe))


class Pipe:
    def __init__(self, api, handle, pair):
        self.api, self.handle, self.pair = api, handle, pair

    def _timeout(self):
        # The independent register also closes on stop or lost authorization.
        # The poll interval is not the handoff deadline or the heartbeat lease.
        self.pair.entry.check()
        remaining = self.pair.entry.deadline_ns - perf_counter_ns()
        require(remaining > 0, "DENIED")
        return min((remaining + 999_999) // 1_000_000, _POLL_MS)

    def _op(self, fn, *args, connecting=False, on_result=None):
        """Drain canceled I/O before allowing buffers or the event to disappear."""
        api = self.api
        with owned(api, api.CreateEventW(None, True, False, None)) as event:
            self._timeout()
            data, count = Overlapped(event=event), DWORD()
            ref = c.byref(data)
            if not fn(self.handle, *args, ref):
                err = api.error()
                if connecting and err == 535:  # connected between create and connect
                    return 0
                require(err == 997, "INCOMPLETE")  # ERROR_IO_PENDING
                try:
                    while True:
                        status = api.WaitForSingleObject(event, self._timeout())
                        if status == 0:
                            break
                        require(status == 258, "INCOMPLETE")  # WAIT_TIMEOUT
                        if not connecting:
                            self.check()  # Same endpoints throughout a long transfer.
                except BaseException:
                    try:
                        api.CancelIoEx(self.handle, ref)
                        require(api.WaitForSingleObject(event, 1000) == 0, "INCOMPLETE")
                    except BaseException:
                        api.terminate()
                    raise
            require(api.GetOverlappedResult(self.handle, ref, c.byref(count), False),
                    "INCOMPLETE")
            # Capture only the final successful read, before any external
            # registry check, handle cleanup or copy of the completed buffer.
            # A failed post-read check still discards the entire transfer.
            if on_result is not None:
                on_result(count.value)
            self._timeout()
            return count.value

    def read(self, n, *, on_complete=None):
        buf = c.create_string_buffer(n)
        pos = 0

        def completed(done):
            if pos + done == n:
                on_complete()

        while pos < n:
            done = self._op(self.api.ReadFile, c.byref(buf, pos), n - pos, None,
                            on_result=completed if on_complete is not None else None)
            require(0 < done <= n - pos, "INCOMPLETE")
            pos += done
        return buf.raw

    def write(self, data):
        buf = c.create_string_buffer(data, len(data))
        n = self._op(self.api.WriteFile, buf, len(data), None)
        require(n == len(data), "INCOMPLETE")

    def read_frame(self, *, business=False, expected=None, on_complete=None):
        prefix = self.read(4)
        n = int.from_bytes(prefix, "big")
        require(0 < n <= (BUSINESS if business else CONTROL))
        require(expected is None or n == expected, "CONFLICT")
        return prefix + self.read(n, on_complete=on_complete)

    def read_timed_frame(self, *, expected, clock):
        """Timestamp only the final payload byte, never the frame length."""
        tick = None

        def capture():
            nonlocal tick
            tick = clock()

        data = self.read_frame(business=True, expected=expected, on_complete=capture)
        require(tick is not None, "INCOMPLETE")
        return data, tick

    def empty(self):
        n = DWORD()
        require(self.api.PeekNamedPipe(self.handle, None, 0, None, c.byref(n), None)
                and n.value == 0)

    def check(self):
        self.pair.check(self.handle)


@contextmanager
def connect(api, entry, *, server):
    with ExitStack() as stack:
        pair = Pair(api, stack, entry, server)
        name = "\\\\.\\pipe\\ccr033-" + entry.instance
        handle = (_server(api, stack, entry, name) if server
                  else _client(api, stack, name))
        pipe = Pipe(api, handle, pair)
        if server:
            pipe._op(api.ConnectNamedPipe, connecting=True)
        pipe.check()
        if server:
            require(pipe.read(4) == HELLO, "DENIED")
            pipe.empty()
            pair.identify_client(handle)
            pipe.check()
            pipe.write(READY)
        else:
            pipe.write(HELLO)
            require(pipe.read(4) == READY, "DENIED")
            pipe.empty()
            pipe.check()
        yield pipe
