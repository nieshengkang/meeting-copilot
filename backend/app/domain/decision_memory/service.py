"""One instance per managed backend. No browser session or durable drafts."""

import sqlite3
from copy import deepcopy
from secrets import token_hex
from threading import Lock
from time import monotonic

from app.storage import decision_memory_repo as repo

from . import Rejected, require
from .evidence import (
    evidence,
    labels,
    matches,
    require_same_subject,
    selected,
    summary,
    verify_input,
    visible,
)

IMPACT = {
    "forget": "永久清除整条记忆及回执，原会议仍保留。",
    "revoke": "撤销本人确认，历史和原会议仍保留。",
    "confirm": "仅保存在本机，直到本人删除或删除来源。原工具仍可查原会议。不会自动导出。",
    "withdraw": "记录业务撤回，旧版保留为历史，不再生效。",
    "revise": "以新决定替代前版，删除前版来源将清除后继版本。",
    "reconfirm": "重新确认整链，失效原话仍隐藏。祖先变化会再次失效。",
}


def _allowed(action: str) -> bool:
    """CCR-030: only maintenance of existing records is available in this build."""
    return action in ("revoke", "forget")


class Memory:
    def __init__(self, db, clock=monotonic):
        self.db = db
        self.clock = clock
        self.lock = Lock()
        self.pending = None
        self.cursors = {}
        self.cleanup = None
        self.refs = {}
        self.used_cleanup = set()
        self.selection = None

    def invalidate(self):
        with self.lock:
            self._clear()

    def _clear(self):
        self.cleanup = self.pending = None
        self.refs.clear()
        self.cursors.clear()

    def execute(self, op, data):
        try:
            return self._execute(op, data)
        except repo.MemoryConflict as exc:
            raise Rejected(exc.reason) from None
        except sqlite3.Error:
            raise Rejected(status=503) from None

    def _execute(self, op, data):
        with self.lock:
            now = self.clock()
            self.cursors = {k: v for k, v in self.cursors.items() if v[0] > now}
            if self.cleanup and now >= self.cleanup[0]:
                self._clear()
            if op == "cancel" and "selection" in data:
                require(self.cleanup and self.cleanup[1] == data["selection"], status=410)
                self._clear()
                return {"cancelled": True}
            if op in ("commit", "cancel"):
                pending = self.pending
                require(pending and pending[0] == data, status=410)
                self.pending = None
                require(now < pending[1], status=410)
                if op == "cancel":
                    return {"cancelled": True}
                return self._commit(*pending)
            if op == "prepare":
                self.pending = None
            selection = data["selection"]
            if selection != self.selection:
                self._clear()
                self.selection = deepcopy(selection)
            if self.cleanup and selection != self.cleanup[1]:
                self._clear()
            if op == "prepare":
                # Authentication and shape validation have already completed.
                # Invalidate any earlier ticket even when this action is paused.
                require(_allowed(data["action"]), "unavailable")
            with repo.snapshot(self.db) as c:
                meta = repo.metadata(c)
                if self.cleanup and meta != self.cleanup[2]:
                    self._clear()
                    raise Rejected("stale_cursor")
                if op == "list":
                    return self._list(c, data, meta)
                if op == "result":
                    return self._result(c, data)
                if op == "detail":
                    meetings = selected(c, selection)
                    rows = visible(c, selection, data["decision_id"])
                    require(str(meta[1]) == data["epoch"], "stale_target")
                    return {
                        "epoch": str(meta[1]),
                        "versions": [dict(summary(r), evidence=evidence(c, meetings, r)) for r in rows],
                    }
                snapshot = self._preview(c, data, meta)
            ids = {"operation_id": token_hex(16), "preview_id": token_hex(16)}
            now = self.clock()
            expiry = self.cleanup[0] if self.cleanup else now + 120
            require(expiry > now, status=410)
            self.pending = deepcopy((ids, expiry, meta, data, snapshot))
            return dict(ids, epoch=str(meta[1]), preview=snapshot[0], expires_in_s=int(expiry - now))

    def _commit(self, ids, expiry, meta, data, snapshot):
        with self.db.write_transaction() as c:
            require(self.clock() < expiry, status=410)
            require(_allowed(data["action"]), status=410)
            require(repo.metadata(c) == meta, "stale_target")
            current = self._preview(c, data, meta)
            require(current == snapshot, "stale_source")
            require(self.clock() < expiry, status=410)
            result = repo.commit(
                c, operation_id=ids["operation_id"], dataset_id=meta[0], epoch=meta[1], **current[1]
            )
        self._clear()
        return result

    def _result(self, c, data):
        unknown = {"status": "unknown"}
        try:
            selected(c, data["selection"])
            r = repo.receipt(c, data["operation_id"])
            if not r:
                return unknown
            visible(c, data["selection"], r["decision_id"])
        except (Rejected, repo.MemoryConflict):
            return unknown
        return dict(
            status="committed",
            committed_epoch=str(r["committed_epoch"]),
            **{k: r[k] for k in ("decision_id", "revision", "action", "committed_at")},
        )

    def _list(self, c, data, meta):
        s, view, limit = data["selection"], data["view"], data["limit"]
        cleanup = view == "cleanup"
        binding = (meta, s, view, limit)
        after = None
        if "cursor" in data:
            cursor = self.cursors.pop(data["cursor"], None)
            require(cursor and cursor[1] == binding, "stale_cursor")
            after = cursor[2]
        if cleanup:
            if not self.cleanup:
                require(not after, "stale_cursor")
                self._clear()
                require(s["cleanup_id"] not in self.used_cleanup, status=410)
                require(len(self.used_cleanup) < 65536, "limit_reached")
                self.used_cleanup.add(s["cleanup_id"])
                self.cleanup = (self.clock() + 120, s, meta)
        else:
            selected(c, s, strict=view == "current")
        items, last, next_cursor = [], None, None
        for row in repo.heads(c, s.get("meeting_ids")):
            key = (-row["state_seq"], row["decision_id"], -row["revision"])
            if after and key <= after:
                continue
            if not cleanup:
                if view == "current" and row["state"] != "current":
                    continue
                if not matches(labels(row), s["topic"]):
                    continue
                visible(c, s, row["decision_id"])
            if len(items) == limit:
                next_cursor = token_hex(16)
                if len(self.cursors) >= 128:
                    self.cursors.pop(next(iter(self.cursors)))
                self.cursors[next_cursor] = self.clock() + 120, binding, last
                break
            last = key
            item = summary(row, archive=True)
            if cleanup:
                ref = token_hex(16)
                self.refs[ref] = {k: row[k] for k in ("decision_id", "revision", "state")}
                item = self._minimal(item, ref)
            items.append(item)
        return {"epoch": str(meta[1]), "items": items, "next_cursor": next_cursor}

    @staticmethod
    def _minimal(item, ref):
        return dict(item_ref=ref, **{k: item[k] for k in ("state", "confirmed_at", "state_at", "labels")})

    def _preview(self, c, data, meta):
        s, action = data["selection"], data["action"]
        target, source = data.get("target"), data.get("source")
        identity = None
        if "item_ref" in data:
            ref = data["item_ref"]
            require(self.cleanup and self.cleanup[1:] == (s, meta) and ref in self.refs, status=410)
            target = dict(self.refs[ref], epoch=data["epoch"])
            rows = repo.chain(c, target["decision_id"])
            require(rows, "stale_target")
            preview = self._minimal(summary(rows[-1], archive=True), ref)
        else:
            meetings = selected(c, s, strict=bool(source))
            rows = visible(c, s, target["decision_id"]) if target else []
            tags = labels(rows[-1]) if rows else data["labels"]
            require(matches(tags, s["topic"]))
            if source:
                identity = verify_input(c, meetings, data, rows[-1] if rows else None)
            preview = {
                "action": action,
                "target": target,
                "labels": tags,
                "previous": evidence(c, meetings, rows[-1], preview=True) if rows else None,
                "source": evidence(c, meetings, source, preview=True) if source else None,
            }
            if target and source:
                require_same_subject(preview["previous"], preview["source"], tags)
        preview["impact"] = IMPACT[action]
        args = {"action": action, "target": target, "source": source, "labels": data.get("labels")}
        repo.validate(c, **args)
        return preview, args, identity
