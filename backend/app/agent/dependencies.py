"""Pure in-memory selection dependency tracker for Wave 30 (M30-BE-001).

Strictly adheres to `docs/04-api/09-Wave30-Lineage-Coach-Contract-v0.1.md §5`:
- Zero database imports, zero J4 imports, zero persistence, zero langgraph imports.
- Thread-safe across FastAPI meeting-deletion callbacks (`on_delete(mid)`) and
  asyncio task runner operations.
- Bounded lifecycle: entries are explicitly removed on `unregister(task_id)`.
"""

from __future__ import annotations

import threading


class SelectionDependencyTracker:
    """Tracks in-memory `meeting_id <-> task_id` dependency edges for active lineage tasks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._task_meetings: dict[str, frozenset[str]] = {}
        self._meeting_tasks: dict[str, set[str]] = {}
        self._task_session: dict[str, str] = {}
        self._invalidated_tasks: set[str] = set()

    def register(self, session_id: str, task_id: str, meeting_ids: frozenset[str]) -> None:
        """Register dependency edges for `task_id`, preserving any prior invalidated flag."""
        with self._lock:
            if task_id in self._invalidated_tasks:
                return
            self._remove_edges_locked(task_id)
            clean_ids = frozenset(meeting_ids)
            if not clean_ids:
                return
            self._task_session[task_id] = session_id
            self._task_meetings[task_id] = clean_ids
            for mid in clean_ids:
                self._meeting_tasks.setdefault(mid, set()).add(task_id)

    def unregister(self, task_id: str) -> None:
        """Remove all dependency edges and invalidated state for `task_id`."""
        with self._lock:
            self._remove_edges_locked(task_id)
            self._invalidated_tasks.discard(task_id)

    def invalidate_meeting(self, meeting_id: str) -> list[str]:
        """Mark all tasks depending on `meeting_id` invalidated and drop that meeting's edges."""
        with self._lock:
            affected_set = self._meeting_tasks.pop(meeting_id, None)
            if not affected_set:
                return []
            affected = sorted(affected_set)
            for tid in affected:
                self._invalidated_tasks.add(tid)
                remaining = self._task_meetings.get(tid)
                if remaining is not None:
                    updated = remaining - {meeting_id}
                    if updated:
                        self._task_meetings[tid] = updated
                    else:
                        self._task_meetings.pop(tid, None)
                        self._task_session.pop(tid, None)
            return affected

    def is_invalidated(self, task_id: str) -> bool:
        """Return True iff `task_id` has been invalidated and not yet unregistered."""
        with self._lock:
            return task_id in self._invalidated_tasks

    def active_count(self) -> int:
        """Return count of tracked tasks with >=1 active edge (excludes unregistered invalidated markers)."""
        with self._lock:
            return len(self._task_meetings)

    def _remove_edges_locked(self, task_id: str) -> None:
        old_meetings = self._task_meetings.pop(task_id, None)
        self._task_session.pop(task_id, None)
        if not old_meetings:
            return
        for mid in old_meetings:
            tids = self._meeting_tasks.get(mid)
            if tids is not None:
                tids.discard(task_id)
                if not tids:
                    self._meeting_tasks.pop(mid, None)
