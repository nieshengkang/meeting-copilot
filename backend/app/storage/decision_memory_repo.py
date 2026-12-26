"""Decision store. All mutators participate in the caller's write transaction."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import unicodedata
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from threading import Lock
from typing import Any

from .database import Database, utc_now_iso

Row = dict[str, Any]
Conn = sqlite3.Connection
_TIME = "%Y-%m-%dT%H:%M:%SZ"
_LABELS = ("object_label", "metric", "scope")
_UTTERANCE = """SELECT u.*,s.name AS speaker_name FROM utterances u
                JOIN speakers s ON s.id=u.speaker_id"""


class MemoryConflict(ValueError):
    def __init__(self, reason: str = "unavailable") -> None:
        super().__init__(reason)
        self.reason = reason


def _require(value: Any, reason: str = "unavailable") -> None:
    if not value:
        raise MemoryConflict(reason)


@contextmanager
def snapshot(db: Database) -> Iterator[Conn]:
    with db.connection() as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        before = metadata(c)
        yield c
        c.rollback()
        _require(before == metadata(c), "stale_source")
        # A completed read can observe expiry before the next routine write.
        # Never let a process restart followed by clock rollback revive it.
        cutoff = _observed(before[0], "")
        expired = (
            cutoff
            and c.execute("SELECT 1 FROM dm_receipts WHERE expires_at<=? LIMIT 1", (cutoff,)).fetchone()
        )
    if expired:
        # Separate retention transaction. The read snapshot remains query_only.
        with db.write_transaction() as maintenance:
            _require(metadata(maintenance)[0] == before[0], "stale_source")


def metadata(conn: Conn) -> tuple[str, int]:
    row = conn.execute("SELECT dataset_id,epoch FROM dm_store WHERE id=1").fetchone()
    _require(row)
    return row[0], row[1]


def meetings(conn: Conn, meeting_ids: Sequence[str]) -> list[Row]:
    return [
        dict(row)
        for mid in meeting_ids
        if (row := conn.execute("SELECT * FROM meetings WHERE id=?", (mid,)).fetchone())
    ]


def utterances(conn: Conn, meeting_id: str) -> list[Row]:
    return [
        dict(row)
        for row in conn.execute(_UTTERANCE + " WHERE u.meeting_id=? ORDER BY u.start_ms,u.id", (meeting_id,))
    ]


def evidence(conn: Conn, meeting_id: str, utterance_id: str) -> Row | None:
    row = conn.execute(_UTTERANCE + " WHERE u.meeting_id=? AND u.id=?", (meeting_id, utterance_id)).fetchone()
    return dict(row) if row else None


def chain(conn: Conn, decision_id: str) -> list[Row]:
    rows = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM dm_versions WHERE decision_id=? ORDER BY revision", (decision_id,)
        )
    ]
    if rows:
        epoch = metadata(conn)[1]
        _require(len({r["meeting_id"] for r in rows}) <= 8)
        for i, row in enumerate(rows, 1):
            _require(i == row["revision"] and row["state_seq"] <= epoch)
            _require(i == len(rows) or row["state"] == "superseded")
            _require(all(row[k] == rows[0][k] for k in _LABELS))
    return rows


def heads(conn: Conn, meeting_ids: Sequence[str] | None) -> Iterator[Row]:
    # Only K8 passes None. No lookup of a meeting or utterance in this query.
    sql = """SELECT v.* FROM dm_versions v WHERE NOT EXISTS
             (SELECT 1 FROM dm_versions n WHERE n.decision_id=v.decision_id AND n.revision>v.revision)"""
    if meeting_ids is not None:
        if not meeting_ids:
            return
        marks = ",".join("?" for _ in meeting_ids)
        sql += f""" AND NOT EXISTS (SELECT 1 FROM dm_versions a WHERE a.decision_id=v.decision_id
                                  AND a.meeting_id NOT IN ({marks}))"""
    sql += " ORDER BY v.state_seq DESC,v.decision_id,v.revision DESC"
    for row in conn.execute(sql, tuple(meeting_ids or ())):
        yield dict(row)


def _parse(value: str) -> datetime:
    parsed = datetime.strptime(value, _TIME)
    if parsed.strftime(_TIME) != value:
        raise ValueError("invalid time")
    return parsed


def eligible_meeting(m: Row) -> bool:
    try:
        return (
            m["source_mode"] == "live"
            and m["status"] == "ended"
            and m["dm_completed"] == 1
            and _parse(m["started_at"]) <= _parse(m["ended_at"]) <= _parse(utc_now_iso())
        )
    except (ValueError, TypeError, KeyError):
        return False


def _moment(m: Row, u: Row) -> datetime:
    return _parse(m["started_at"]) + timedelta(milliseconds=u["start_ms"])


def eligible_utterance(m: Row, u: Row) -> bool:
    try:
        return (
            eligible_meeting(m)
            and u["meeting_id"] == m["id"]
            and bool(u["dm_instance"])
            and u["dm_revision"] >= 1
            and u["channel"] in {"mic", "loopback"}
            and type(u["start_ms"]) is int
            and type(u["end_ms"]) is int
            and 0 <= u["start_ms"] <= u["end_ms"]
            and _moment(m, u) <= _parse(m["ended_at"])
        )
    except (ValueError, TypeError, KeyError, OverflowError):
        return False


def _source(conn: Conn, r: Row) -> tuple[Row, Row]:
    m = meetings(conn, [r["meeting_id"]])
    u = evidence(conn, r["meeting_id"], r["utterance_id"])
    _require(m and u, "stale_source")
    assert u is not None
    return m[0], u


def valid_evidence(conn: Conn, version: Row) -> bool:
    m, u = _source(conn, version)
    return (
        eligible_utterance(m, u)
        and version["source_instance"] == u["dm_instance"]
        and version["source_revision"] == u["dm_revision"]
        and version["end_cp"] <= len(u["text"]) <= 600
    )


def lineage_digest(conn: Conn, versions: list[Row]) -> str:
    rows = []
    for v in versions:
        m, u = _source(conn, v)
        rows.append(
            [
                v["revision"],
                v["action"],
                v["object_label"],
                v["metric"],
                v["scope"],
                v["meeting_id"],
                v["utterance_id"],
                v["start_cp"],
                v["end_cp"],
                u["dm_instance"],
                u["dm_revision"],
                m["source_mode"],
                m["status"],
                m["started_at"],
                m["ended_at"],
                m["dm_completed"],
                u["channel"],
                u["speaker_id"],
                u["start_ms"],
                u["end_ms"],
                u["text"],
            ]
        )
    data = json.dumps(["j4-v1", versions[0]["decision_id"], rows], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf8")).hexdigest()


def valid_head(conn: Conn, versions: list[Row]) -> bool:
    return bool(
        versions
        and versions[-1]["state"] == "current"
        and valid_evidence(conn, versions[-1])
        and lineage_digest(conn, versions) == versions[-1]["lineage_digest"]
    )


# A read cannot persist a clock check. Remember the largest observed result time
# per active dataset until maintenance removes expired rows or the process exits.
_seen_time: dict[str, str] = {}
_clock_lock = Lock()


def _observed(dataset: str, now: str) -> str:
    with _clock_lock:
        return _seen_time.get(dataset, now)


def prune_receipts(conn: Conn) -> None:
    now = utc_now_iso()
    cutoff = max(now, _observed(metadata(conn)[0], now))
    conn.execute("DELETE FROM dm_receipts WHERE expires_at<=?", (cutoff,))
    conn.execute("DELETE FROM dm_receipts WHERE committed_at>?", (now,))


def receipt(conn: Conn, operation_id: str) -> Row | None:
    now = utc_now_iso()
    dataset = metadata(conn)[0]
    with _clock_lock:
        if _seen_time.get(dataset, now) > now:
            return None
        _seen_time[dataset] = now
    row = conn.execute(
        """SELECT * FROM dm_receipts WHERE operation_id=? AND dataset_id=?
                          AND committed_at<=? AND expires_at>?""",
        (operation_id, dataset, now, now),
    ).fetchone()
    return dict(row) if row else None


def validate(conn: Conn, *, action: str, target: Row | None, source: Row | None, labels: Row | None) -> None:
    allowed = {
        "revise": {"current"},
        "withdraw": {"current"},
        "reconfirm": {"stale"},
        "revoke": {"current", "stale", "withdrawn"},
        "forget": {"current", "stale", "withdrawn", "revoked", "superseded"},
    }
    versions = []
    if action == "confirm":
        _require(target is None and labels and set(labels) == set(_LABELS))
        assert labels is not None
        for name, n in zip(_LABELS, (60, 60, 120), strict=True):
            v = labels[name]
            _require(
                0 < len(v) <= n
                and v.strip() == v
                and all(unicodedata.category(ch) not in {"Cc", "Cf", "Cs"} for ch in v)
            )
    else:
        _require(target and action in allowed and labels is None)
        assert target is not None
        versions = chain(conn, target["decision_id"])
        _require(
            versions
            and str(target["epoch"]) == str(metadata(conn)[1])
            and versions[-1]["state"] == target["state"] in allowed[action]
            and versions[-1]["revision"] == target["revision"],
            "stale_target",
        )
        if action in ("revoke", "forget"):
            _require(source is None)
            return
        _require(len(versions) < 32, "limit_reached")
        if action != "reconfirm":
            _require(valid_head(conn, versions), "stale_source")
    _require(source)
    assert source is not None
    m, u = _source(conn, source)
    _require(eligible_utterance(m, u), "ineligible")
    start, end = source["start_cp"], source["end_cp"]
    _require(
        0 <= start < end <= len(u["text"]) <= 600 and end - start <= 240 and u["text"][start:end].strip(),
        "ineligible",
    )
    _require(len({v["meeting_id"] for v in versions} | {m["id"]}) <= 8, "limit_reached")
    duplicate = conn.execute(
        """SELECT decision_id FROM dm_versions WHERE meeting_id=?
        AND utterance_id=? AND source_instance=? AND start_cp=? AND end_cp=? LIMIT 1""",
        (m["id"], u["id"], u["dm_instance"], start, end),
    ).fetchone()
    same_position = (
        action == "reconfirm"
        and versions[-1]["source_instance"] == u["dm_instance"]
        and versions[-1]["start_cp"] == start
        and versions[-1]["end_cp"] == end
    )
    _require(not duplicate or (same_position and duplicate[0] == versions[-1]["decision_id"]))
    for v in versions:
        old_m, old_u = _source(conn, v)
        _require(
            eligible_utterance(old_m, old_u) and old_u["dm_instance"] == v["source_instance"], "stale_source"
        )
        if u["dm_instance"] == v["source_instance"]:
            if same_position and (start, end) == (v["start_cp"], v["end_cp"]):
                continue
            _require(start >= v["end_cp"], "ineligible")
        else:
            _require(_moment(m, u) > _moment(old_m, old_u), "ineligible")


def _advance(conn: Conn, epoch: int) -> None:
    _require(conn.in_transaction)
    _require(epoch < 2**63 - 1, "limit_reached")
    _require(
        conn.execute("UPDATE dm_store SET epoch=epoch+1 WHERE id=1 AND epoch=?", (epoch,)).rowcount == 1,
        "stale_target",
    )


def _delete_tail(conn: Conn, decision: str, revision: int) -> None:
    params = (decision, revision)
    _require(conn.execute("DELETE FROM dm_versions WHERE decision_id=? AND revision=?", params).rowcount == 1)
    for table in ("dm_versions", "dm_receipts"):
        _require(
            not conn.execute(f"SELECT 1 FROM {table} WHERE decision_id=? AND revision>=?", params).fetchone()
        )


def commit(
    conn: Conn,
    *,
    operation_id: str,
    dataset_id: str,
    epoch: int,
    action: str,
    target: Row | None,
    source: Row | None,
    labels: Row | None,
) -> Row:
    _require(conn.in_transaction and metadata(conn) == (dataset_id, epoch), "stale_target")
    validate(conn, action=action, target=target, source=source, labels=labels)
    decision = target["decision_id"] if target else secrets.token_hex(16)
    versions = chain(conn, decision)
    now = utc_now_iso()
    _require(now >= _observed(dataset_id, now))
    seq = epoch + 1
    _require(seq < 2**63, "limit_reached")
    _require(not conn.execute("SELECT 1 FROM dm_versions WHERE state_at>? LIMIT 1", (now,)).fetchone())
    rev = len(versions)
    if action == "forget":
        _delete_tail(conn, decision, 1)
        outcome = "forgotten"
    else:
        outcome = {"withdraw": "withdrawn", "revoke": "revoked"}.get(action, "current")
        if target:
            _require(
                conn.execute(
                    """UPDATE dm_versions SET state=?,state_seq=?,state_at=?
                WHERE decision_id=? AND revision=? AND state=?""",
                    (
                        "revoked" if action == "revoke" else "superseded",
                        seq,
                        now,
                        decision,
                        rev,
                        target["state"],
                    ),
                ).rowcount
                == 1
            )
        else:
            _require(not versions)
        if source:
            _, u = _source(conn, source)
            rev += 1
            prev = labels or versions[-1]
            row = dict(
                decision_id=decision,
                revision=rev,
                previous_revision=rev - 1 or None,
                action=action,
                state=outcome,
                confirmed_at=now,
                state_at=now,
                state_seq=seq,
                source_instance=u["dm_instance"],
                source_revision=u["dm_revision"],
                **{key: prev[key] for key in _LABELS},
                **{key: source[key] for key in ("meeting_id", "utterance_id", "start_cp", "end_cp")},
            )
            row["lineage_digest"] = lineage_digest(conn, versions + [row])
            _require(
                conn.execute(
                    f"INSERT INTO dm_versions ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                    tuple(row.values()),
                ).rowcount
                == 1
            )
        _require(
            conn.execute(
                """INSERT INTO dm_receipts VALUES(?,?,?,?,?,?,?,
            strftime('%Y-%m-%dT%H:%M:%SZ',?,'+1 day'))""",
                (operation_id, dataset_id, decision, rev, action, seq, now, now),
            ).rowcount
            == 1
        )
    _advance(conn, epoch)
    after = chain(conn, decision)
    if after:
        _require(len(after) == rev and after[-1]["state"] == outcome)
        if source:
            _require(
                valid_evidence(conn, after[-1]) and lineage_digest(conn, after) == after[-1]["lineage_digest"]
            )
    else:
        _require(action == "forget")
    return {
        "operation_id": operation_id,
        "decision_id": decision,
        "revision": rev,
        "outcome": outcome,
        "epoch": str(seq),
    }


def delete_dependencies(conn: Conn, meeting_id: str, utterance_id: str | None = None) -> None:
    _require(conn.in_transaction)
    sql = "SELECT decision_id,min(revision) FROM dm_versions WHERE meeting_id=?"
    args = [meeting_id]
    if utterance_id is not None:
        sql += " AND utterance_id=?"
        args.append(utterance_id)
    for decision, rev in conn.execute(sql + " GROUP BY decision_id", args).fetchall():
        _delete_tail(conn, decision, rev)
    _advance(conn, metadata(conn)[1])


def display_changed(conn: Conn) -> None:
    _advance(conn, metadata(conn)[1])


def invalidate(conn: Conn, ids: Sequence[str]) -> None:
    _require(conn.in_transaction)
    if not ids:
        return
    epoch = metadata(conn)[1]
    now = utc_now_iso()
    for offset in range(0, len(ids), 500):
        batch = ids[offset : offset + 500]
        marks = ",".join("?" for _ in batch)
        conn.execute(
            f"""UPDATE utterances SET dm_revision=dm_revision+1
                         WHERE id IN ({marks}) AND dm_instance IS NOT NULL""",
            batch,
        )
        conn.execute(
            f"""UPDATE dm_versions SET state='stale', state_seq=?,state_at=?
            WHERE state='current' AND decision_id IN
            (SELECT decision_id FROM dm_versions WHERE utterance_id IN ({marks}))""",
            (epoch + 1, now, *batch),
        )
    _advance(conn, epoch)
