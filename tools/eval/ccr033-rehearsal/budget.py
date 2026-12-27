"""Offline W calendar and release checks. All externally supplied times are UTC ms."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from clock import Interval
from wire import Rejected, integer, require

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_MS = timedelta(milliseconds=1)


def deadline(first_access, zone, *ends):
    """Use the immutable root's first contact. Never restart on a new ticket."""
    require(type(zone) is str and zone in ("UTC", "Asia/Shanghai"), "DENIED")
    try:
        local = timezone.utc if zone == "UTC" else ZoneInfo(zone)
        day = (_EPOCH + integer(first_access) * _MS).astimezone(local).date()
        midnight = datetime.combine(day + timedelta(days=30), datetime.min.time(), local)
        limit = (midnight.astimezone(timezone.utc) - _EPOCH) // _MS
    except (KeyError, OSError, OverflowError):
        raise Rejected("INCOMPLETE") from None
    return min([integer(limit), *(integer(end) for end in ends)])


def check_release(stage, now, *, not_before, deadlines, caps_ms, overhead_ms):
    """At each gate sum the original 80 caps plus that gate's remaining work."""
    require(stage in ("A17", "A19") and type(now) is Interval)
    require(type(deadlines) in (tuple, list) and deadlines and
            type(caps_ms) in (tuple, list) and len(caps_ms) == 80, "INCOMPLETE")
    budget = integer(overhead_ms, 1) + sum(integer(cap, 1) for cap in caps_ms)
    now.check(not_before, min(integer(end) for end in deadlines), budget)
    return budget


def cleanup_deadline(stopped, *limits):
    require(type(stopped) is Interval)
    return min([integer(stopped.lower + 86_400_000), *(integer(end) for end in limits)])
