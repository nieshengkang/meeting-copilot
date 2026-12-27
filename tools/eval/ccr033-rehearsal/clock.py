"""W UTC readings. Only the bound management party issues clock samples."""
from dataclasses import dataclass

from wire import MAX_INT, fields, integer, require

NS_MS = 1_000_000


def counter_ns(value):
    # Host ticks are local 64-bit values. No single wire integer exceeds 53 bits.
    require(type(value) is int and 0 <= value < (1 << 63))
    return value


def _wire_tick(value):
    if type(value) is int:
        return integer(value)
    fields(value, "hi lo")
    hi, lo = integer(value["hi"]), integer(value["lo"])
    require(hi < 2**31 and lo < 2**32)
    tick = (hi << 32) | lo
    require(tick > MAX_INT)
    return tick


@dataclass(frozen=True)
class Interval:
    lower: int
    upper: int

    def __post_init__(self):
        require(integer(self.lower) <= integer(self.upper))

    def check(self, not_before, expires, budget_ms=0):
        require(integer(not_before) <= self.lower and
                self.upper + integer(budget_ms) < integer(expires), "DENIED")


@dataclass(frozen=True)
class Anchor:
    """Samples and local reads share the host's monotonic nanosecond scale."""
    generation: int
    tick: int
    utc: Interval
    lease_ms: int

    def project(self, tick):
        delta = counter_ns(tick) - self.tick
        require(delta >= 0, "CONFLICT")
        return Interval(self.utc.lower + delta // NS_MS,
                        self.utc.upper + (delta + NS_MS - 1) // NS_MS)

    def read(self, tick):
        require(counter_ns(tick) < self.tick + self.lease_ms * NS_MS, "INCOMPLETE")
        return self.project(tick)


def refresh(sample, start, end, previous):
    fields(sample, "generation tick frequency lower upper lease_ms status")
    require(sample["status"] == "continuous" and
            integer(sample["frequency"]) == 1_000_000_000, "INCOMPLETE")
    current = Anchor(integer(sample["generation"], 1), _wire_tick(sample["tick"]),
                     Interval(sample["lower"], sample["upper"]), integer(sample["lease_ms"], 1))
    require(counter_ns(start) <= current.tick <= counter_ns(end), "CONFLICT")
    current.read(end)
    if previous is not None:
        check_progress(previous, current)
    return current


def check_progress(previous, current):
    """Compare both to the last sample and the original, avoiding rounding drift."""
    require(current.generation == previous.generation and
            current.tick > previous.tick and current.utc.lower >= previous.utc.lower,
            "CONFLICT")
    expected = previous.project(current.tick)
    require(expected.lower <= current.utc.upper and current.utc.lower <= expected.upper,
            "CONFLICT")
