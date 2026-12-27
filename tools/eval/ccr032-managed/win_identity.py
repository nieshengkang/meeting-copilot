"""Verify both *pinned* process tokens of a local handoff.

The evidence source is privileged, not a pipe message or role assertion. It must
keep both process handles open for the lifetime of a PeerBinding. No native
provider or device enrollment is enabled in the engineering distribution.
"""
from dataclasses import dataclass

from wire import Rejected, ident, integer, require

ROLES = frozenset("DABCXYQV")


@dataclass(frozen=True, slots=True)
class Process:
    pid: int
    created: int
    sid: str
    logon: str
    token: str
    session: int
    program: str
    elevated: bool = False

    def validate(self):
        integer(self.pid, 1)
        integer(self.created, 1)
        integer(self.session)
        for ref in (self.sid, self.logon, self.token, self.program):
            ident(ref)
        require(self.elevated is False, "DENIED")


@dataclass(frozen=True, slots=True)
class Connection:
    device: str
    instance: str
    server: Process
    client: Process
    active_session: int
    desktop: str
    remote: bool
    # Kernel token of the currently attached pipe client, independently of PID.
    pipe_sid: str
    pipe_logon: str
    reverted: bool


class PeerBinding:
    """Compare operator and worker with the protected launch record on every use."""

    def __init__(self, probe, *, launch, accounts, subjects, role, worker_sid):
        try:
            require(callable(probe) and type(launch) is Connection)
            require(type(accounts) is dict and type(subjects) is dict and
                    accounts.keys() == subjects.keys() == ROLES and role in ROLES)
            for roster in (accounts, subjects):
                require(len({ident(v) for v in roster.values()}) == len(ROLES))
            require(ident(worker_sid) not in accounts.values())
            require(type(launch.server) is Process and type(launch.client) is Process)
            launch.server.validate()
            launch.client.validate()
            for value in (launch.device, launch.instance, launch.desktop):
                ident(value)
            require(launch.server.sid == worker_sid and launch.server.session == 0)
            require(launch.server.pid != launch.client.pid and
                    launch.server.logon != launch.client.logon and
                    launch.server.token != launch.client.token)
            require(launch.client.sid == accounts[role] == launch.pipe_sid and
                    launch.client.logon == launch.pipe_logon)
            require(launch.client.session == integer(launch.active_session, 1))
            require(launch.remote is False and launch.reverted is True)
            self._launch, self._probe, self._subject = launch, probe, subjects[role]
            self._lost = False
        except Exception:
            raise Rejected("DENIED") from None

    @property
    def device_ref(self):
        return self._launch.device

    def __call__(self):
        try:
            require(not self._lost)
            actual = self._probe()
            require(type(actual) is Connection and actual == self._launch)
            # Do not accept bool-as-int in token, session or process fields.
            require(actual.remote is False and actual.reverted is True)
            integer(actual.active_session, 1)
            actual.server.validate()
            actual.client.validate()
            return self._subject
        except Exception:
            self._lost = True
            raise Rejected("DENIED") from None
