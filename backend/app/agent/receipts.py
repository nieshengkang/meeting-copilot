"""Pure in-memory one-time copy-permit ledger for Wave 32 `kind="handoff"` (M32-BE-001).

Strictly implements `planning/ccr/CCR-040/HANDOFF_HTTP.md §5`:
- Process-local memory only: zero SQLite, zero file persistence, zero `langgraph` imports.
- Thread-safe (`threading.Lock`) with monotonic clock (`time.monotonic`), default `ttl_sec = 10.0`
  (`< TERMINAL_TTL_MS 30s`), and bounded capacity `max_entries = 128`.
- Maintains independent `meeting_id -> set[task_id]` and `session_id` indices so `on_delete(mid)`
  and session/task revocations remain instantaneous even after `DONE`.
- Enforces at most 1 active unconsumed permit per `session_id` at any time.
- `close()` permanently blocks new `issue_permit()` calls (`503 AGENT_UNAVAILABLE`) and clears
  all permits and indices to eliminate `runner.shutdown()` races.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.agent.state import AgentError, AgentErrorCode

HANDOFF_DEFAULT_PERMIT_TTL_SEC = 10.0
HANDOFF_DEFAULT_MAX_PERMIT_ENTRIES = 128


@dataclass
class _PermitRecord:
    receipt_id: str
    session_id: str
    task_id: str
    generation: int
    preview_digest: str
    meeting_id: str
    expires_at: float
    consumed: bool = False


class HandoffReceiptStore:
    """Thread-safe, process-local in-memory store for single-use 10s handoff copy permits."""

    def __init__(
        self,
        *,
        ttl_sec: float = HANDOFF_DEFAULT_PERMIT_TTL_SEC,
        max_entries: int = HANDOFF_DEFAULT_MAX_PERMIT_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if ttl_sec <= 0:
            raise ValueError("ttl_sec must be positive")
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")
        self._lock = threading.Lock()
        self._ttl_sec = float(ttl_sec)
        self._max_entries = int(max_entries)
        self._clock = clock
        self._closed: bool = False
        self._permits: dict[str, _PermitRecord] = {}
        self._session_receipts: dict[str, set[str]] = {}
        self._task_receipts: dict[str, set[str]] = {}
        self._meeting_tasks: dict[str, set[str]] = {}
        self._task_meeting: dict[str, str] = {}

    @property
    def ttl_sec(self) -> float:
        return self._ttl_sec

    @property
    def is_closed(self) -> bool:
        with self._lock:
            return self._closed

    def active_count(self) -> int:
        """Return count of currently unconsumed, unexpired permits."""
        with self._lock:
            if self._closed:
                return 0
            now = float(self._clock())
            self._prune_expired_locked(now)
            return sum(1 for rec in self._permits.values() if not rec.consumed and now < rec.expires_at)

    def _remove_record_locked(self, receipt_id: str) -> bool:
        rec = self._permits.pop(receipt_id, None)
        if rec is None:
            return False
        sess_set = self._session_receipts.get(rec.session_id)
        if sess_set is not None:
            sess_set.discard(receipt_id)
            if not sess_set:
                self._session_receipts.pop(rec.session_id, None)
        task_set = self._task_receipts.get(rec.task_id)
        if task_set is not None:
            task_set.discard(receipt_id)
            if not task_set:
                self._task_receipts.pop(rec.task_id, None)
                mid = self._task_meeting.pop(rec.task_id, None)
                if mid:
                    mtasks = self._meeting_tasks.get(mid)
                    if mtasks is not None:
                        mtasks.discard(rec.task_id)
                        if not mtasks:
                            self._meeting_tasks.pop(mid, None)
        return True

    def _prune_expired_locked(self, now: float) -> None:
        expired = [rid for rid, rec in self._permits.items() if now >= rec.expires_at]
        for rid in expired:
            self._remove_record_locked(rid)

    def _revoke_task_locked(self, task_id: str) -> int:
        rids = list(self._task_receipts.get(task_id, ()))
        removed = 0
        for rid in rids:
            if self._remove_record_locked(rid):
                removed += 1
        return removed

    def _revoke_session_locked(self, session_id: str) -> int:
        rids = list(self._session_receipts.get(session_id, ()))
        removed = 0
        for rid in rids:
            if self._remove_record_locked(rid):
                removed += 1
        return removed

    def issue_permit(
        self,
        session_id: str,
        task_id: str,
        generation: int,
        preview_digest: str,
        meeting_id: str = "",
    ) -> str:
        """Issue a single-use short-lived permit, replacing any older permit in the same session."""
        if not isinstance(session_id, str) or not session_id:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(task_id, str) or not task_id:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(preview_digest, str) or not preview_digest:
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if isinstance(generation, bool) or not isinstance(generation, int):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)
        if not isinstance(meeting_id, str):
            raise AgentError(422, AgentErrorCode.VALIDATION_ERROR)

        with self._lock:
            if self._closed:
                raise AgentError(503, AgentErrorCode.AGENT_UNAVAILABLE)
            now = float(self._clock())
            self._prune_expired_locked(now)
            # Ensure at most 1 valid permit exists per session and none linger for the same task.
            self._revoke_session_locked(session_id)
            self._revoke_task_locked(task_id)
            while len(self._permits) >= self._max_entries:
                oldest_rid = next(iter(self._permits))
                self._remove_record_locked(oldest_rid)

            receipt_id = secrets.token_hex(16)
            rec = _PermitRecord(
                receipt_id=receipt_id,
                session_id=session_id,
                task_id=task_id,
                generation=int(generation),
                preview_digest=preview_digest,
                meeting_id=meeting_id,
                expires_at=now + self._ttl_sec,
                consumed=False,
            )
            self._permits[receipt_id] = rec
            self._session_receipts.setdefault(session_id, set()).add(receipt_id)
            self._task_receipts.setdefault(task_id, set()).add(receipt_id)
            if meeting_id:
                self._meeting_tasks.setdefault(meeting_id, set()).add(task_id)
                self._task_meeting[task_id] = meeting_id
            return receipt_id

    def consume_permit(
        self,
        receipt_id: str,
        session_id: str,
        task_id: str,
        generation: int,
        preview_digest: str,
    ) -> bool:
        """Atomically verify ownership, expiry, and byte-exact preview_digest; consume once."""
        if (
            not isinstance(receipt_id, str)
            or not receipt_id
            or not isinstance(session_id, str)
            or not isinstance(task_id, str)
            or not isinstance(preview_digest, str)
            or isinstance(generation, bool)
            or not isinstance(generation, int)
        ):
            return False

        with self._lock:
            if self._closed:
                return False
            rec = self._permits.get(receipt_id)
            if rec is None or rec.consumed:
                return False
            now = float(self._clock())
            if now >= rec.expires_at:
                self._remove_record_locked(receipt_id)
                return False
            if rec.session_id != session_id or rec.task_id != task_id or rec.generation != generation:
                return False
            try:
                digest_ok = secrets.compare_digest(
                    rec.preview_digest.encode("utf-8"),
                    preview_digest.encode("utf-8"),
                )
            except UnicodeEncodeError:
                return False
            if not digest_ok:
                return False
            rec.consumed = True
            return True

    def revoke_task(self, task_id: str) -> int:
        """Immediately revoke all permits bound to `task_id`."""
        with self._lock:
            return self._revoke_task_locked(task_id)

    def revoke_meeting(self, meeting_id: str) -> int:
        """Immediately revoke all permits whose source scope references `meeting_id`."""
        with self._lock:
            tids = self._meeting_tasks.pop(meeting_id, None)
            if not tids:
                return 0
            removed = 0
            for tid in list(tids):
                self._task_meeting.pop(tid, None)
                removed += self._revoke_task_locked(tid)
            return removed

    def revoke_session(self, session_id: str) -> int:
        """Immediately revoke all permits bound to `session_id`."""
        with self._lock:
            return self._revoke_session_locked(session_id)

    def clear(self) -> None:
        """Clear all stored permits and indices while keeping the store open."""
        with self._lock:
            self._permits.clear()
            self._session_receipts.clear()
            self._task_receipts.clear()
            self._meeting_tasks.clear()
            self._task_meeting.clear()

    def close(self) -> None:
        """Permanently close the store and purge every permit and index."""
        with self._lock:
            self._closed = True
            self._permits.clear()
            self._session_receipts.clear()
            self._task_receipts.clear()
            self._meeting_tasks.clear()
            self._task_meeting.clear()
