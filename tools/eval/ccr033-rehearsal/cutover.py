"""Evidence for one cut, in common monotonic counter ticks. No averaging."""
from wire import fields, integer, require


def bounds(value):
    fields(value, "lower upper")
    require(integer(value["lower"]) <= integer(value["upper"]))
    return value


def assess(heartbeat, display, disabled, *, frequency, explicit=None):
    """Classify only the measured interval, never the batch or the machine.

    D and I are per-surface arrays. An unknown endpoint cannot cancel a
    proven violation on a different surface. A positive explicit delay is
    never allowed the silence grace period.
    """
    hz = integer(frequency, 1)
    origin = bounds(heartbeat if explicit is None else explicit)
    limit = hz if explicit is None else 0
    require(type(display) is list and type(disabled) is list and
            len(display) == len(disabled) > 0)
    events = [bounds(v) for v in display + disabled if v is not None]
    complete = len(events) == 2 * len(display)
    best = max((v["lower"] - origin["upper"] for v in events), default=None)
    worst = max(v["upper"] - origin["lower"] for v in events) if complete else None
    status = "NOT_EXECUTED"
    if best is not None and best > limit:
        status = "FAIL"
    elif complete and worst <= limit:
        status = "PASS"
    return dict(timing=status, best_ticks=best, worst_ticks=worst, frequency=hz)
