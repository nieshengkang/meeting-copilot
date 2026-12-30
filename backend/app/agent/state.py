"""Wave 28/29 task lifecycle models, constants, and error types (M28-BE-002 / M29-BE-001).

Strictly matches `planning/ccr/CCR-035/openapi.json`, `HTTP.md`, and `CCR-036/AUDIT_HTTP.md`:
- Zero persistence, zero raw text/title/token/pause ticket in checkpoints or error details.
- Fixed short error messages with empty `details = {}`.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal

OP_TIMEOUT_MS = 30_000
WAIT_TIMEOUT_MS = 120_000
TERMINAL_TTL_MS = 30_000
MAX_TERMINAL_RECORDS = 64
MAX_GLOBAL_ACTIVE = 2
MAX_SESSION_RUNNING = 1
MAX_SESSION_WAITING = 1
MAX_CUMULATIVE_TRANSITIONS = 16
MAX_GENERATION = 2_147_483_647

AUDIT_MAX_CLAUSES = 120
AUDIT_MAX_WEAK_CLUES = 3
AUDIT_DIMENSIONS: frozenset[str] = frozenset(
    {"subject", "action", "condition", "metric", "polarity", "sequence"}
)
AUDIT_VERDICTS: frozenset[str] = frozenset({"verified", "insufficient", "conflict"})
AUDIT_RESUME_ACTIONS: frozenset[str] = frozenset({"reselect", "keep_pending", "cancel"})

LINEAGE_MAX_MEETINGS = 8
LINEAGE_MAX_PRIOR = 7
LINEAGE_MAX_SLOTS = 64
LINEAGE_MAX_REFS_PER_SLOT = 16
LINEAGE_MAX_TOPIC_CODE_POINTS = 60
LINEAGE_STATUSES: frozenset[str] = frozenset(
    {"active", "superseded", "withdrawn", "ambiguous", "conflict"}
)
LINEAGE_RESUME_ACTIONS: frozenset[str] = frozenset({"reselect", "keep_pending", "cancel"})

VALIDATION_MAX_CASES = 64
VALIDATION_MAX_REFS_PER_KIND = 32
VALIDATION_MAX_GAP_CODES = 8
VALIDATION_CATEGORIES: frozenset[str] = frozenset({"positive", "boundary", "exception", "pending"})
VALIDATION_RESUME_ACTIONS: frozenset[str] = frozenset({"reselect", "keep_pending", "cancel"})

HANDOFF_MAX_ITEMS = 64
HANDOFF_MAX_REFS_PER_KIND = 32
HANDOFF_MAX_GAP_CODES = 8
HANDOFF_PERMIT_TTL_SEC = 10
HANDOFF_SECTIONS: frozenset[str] = frozenset({"goal", "rule", "acceptance", "pending"})
HANDOFF_ACTIONS: frozenset[str] = frozenset({"issue_copy_permit", "reselect", "cancel"})
HANDOFF_ALLOWED_DRAFT_VERSIONS: frozenset[str] = frozenset({"v3", "v4"})


class TaskState(str, Enum):
    CREATED = "CREATED"
    RUNNING = "RUNNING"
    WAITING_INPUT = "WAITING_INPUT"
    DONE = "DONE"
    CANCELLED = "CANCELLED"
    STALE = "STALE"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"


TERMINAL_STATES: frozenset[TaskState] = frozenset(
    {
        TaskState.DONE,
        TaskState.CANCELLED,
        TaskState.STALE,
        TaskState.EXPIRED,
        TaskState.FAILED,
    }
)


class AgentErrorCode(str, Enum):
    UNAUTHORIZED = "UNAUTHORIZED"
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    AGENT_CONFLICT = "AGENT_CONFLICT"
    AGENT_STALE = "AGENT_STALE"
    AGENT_EXPIRED = "AGENT_EXPIRED"
    AGENT_TOO_LARGE = "AGENT_TOO_LARGE"
    AGENT_CAPACITY = "AGENT_CAPACITY"
    AGENT_UNAVAILABLE = "AGENT_UNAVAILABLE"
    AGENT_TIMEOUT = "AGENT_TIMEOUT"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# Fixed safe messages — never interpolate caller input, meeting IDs, or exception text.
DEFAULT_ERROR_MESSAGES: dict[AgentErrorCode, str] = {
    AgentErrorCode.UNAUTHORIZED: "未授权或令牌无效",
    AgentErrorCode.NOT_FOUND: "未找到对应任务或资源",
    AgentErrorCode.VALIDATION_ERROR: "请求参数不符合契约",
    AgentErrorCode.AGENT_CONFLICT: "任务状态或代次冲突",
    AgentErrorCode.AGENT_STALE: "资料已变化，请重新选择",
    AgentErrorCode.AGENT_EXPIRED: "等待已过期，请重新发起",
    AgentErrorCode.AGENT_TOO_LARGE: "请求或资料超出上限",
    AgentErrorCode.AGENT_CAPACITY: "当前任务槽位已满",
    AgentErrorCode.AGENT_UNAVAILABLE: "准备能力当前不可用",
    AgentErrorCode.AGENT_TIMEOUT: "操作超时，已中止",
    AgentErrorCode.INTERNAL_ERROR: "无法完成本次操作",
}


class AgentError(Exception):
    """Structured Wave 28/29 error guaranteed to carry no caller-supplied content."""

    def __init__(
        self,
        status_code: int,
        code: AgentErrorCode,
        message: str | None = None,
    ) -> None:
        safe_msg = message if (message and len(message) <= 120) else DEFAULT_ERROR_MESSAGES[code]
        super().__init__(safe_msg)
        self.status_code = int(status_code)
        self.code = code
        self.message = safe_msg

    def to_payload(self) -> dict[str, object]:
        return {
            "error": {
                "code": self.code.value,
                "message": self.message,
                "details": {},
            }
        }


@dataclass(frozen=True)
class PrepareScopeRef:
    meeting_id: str
    offset: int


@dataclass(frozen=True)
class CandidateRef:
    row: int
    utterance_id: str


@dataclass(frozen=True)
class CandidateSpec:
    slot: int
    category: Literal["disagreement", "pending", "revisit", "recap"]
    refs: tuple[CandidateRef, ...]


@dataclass(frozen=True)
class AuditDocRef:
    doc_id: str
    version: str


@dataclass(frozen=True)
class AuditScopeRef:
    kb_id: str
    old_doc: AuditDocRef
    meeting: PrepareScopeRef
    new_doc: AuditDocRef


@dataclass(frozen=True)
class AuditDocCitationRef:
    doc_id: str
    chunk_id: str


@dataclass(frozen=True)
class AuditCandidateSpec:
    slot: int
    verdict: Literal["verified", "insufficient", "conflict"]
    dimensions: tuple[str, ...]
    old_refs: tuple[AuditDocCitationRef, ...]
    meeting_refs: tuple[CandidateRef, ...]
    new_refs: tuple[AuditDocCitationRef, ...]
    weak_clue_count: int
    gap_codes: tuple[str, ...]


@dataclass(frozen=True)
class LineageScopeRef:
    current: PrepareScopeRef
    prior: tuple[PrepareScopeRef, ...]
    topic: str


@dataclass(frozen=True)
class LineageCitationRef:
    meeting_id: str
    row: int
    utterance_id: str


@dataclass(frozen=True)
class LineageCandidateSpec:
    slot: int
    status: Literal["active", "superseded", "withdrawn", "ambiguous", "conflict"]
    refs: tuple[LineageCitationRef, ...]
    has_unverified_premise: bool
    same_name_distinct_object: bool


@dataclass(frozen=True)
class ValidationScopeRef:
    kb_id: str
    old_doc: AuditDocRef
    meeting: PrepareScopeRef
    new_doc: AuditDocRef


@dataclass(frozen=True)
class ValidationCandidateSpec:
    slot: int
    category: Literal["positive", "boundary", "exception", "pending"]
    determinable: bool
    four_tuple_complete: bool
    old_refs: tuple[AuditDocCitationRef, ...]
    meeting_refs: tuple[CandidateRef, ...]
    new_refs: tuple[AuditDocCitationRef, ...]
    gap_codes: tuple[str, ...]


@dataclass(frozen=True)
class HandoffScopeRef:
    kb_id: str
    old_doc: AuditDocRef
    meeting: PrepareScopeRef
    new_doc: AuditDocRef
    draft_version: Literal["v3", "v4"]


@dataclass(frozen=True)
class HandoffCandidateSpec:
    slot: int
    section: Literal["goal", "rule", "acceptance", "pending"]
    verified: bool
    user_edited: bool
    old_refs: tuple[AuditDocCitationRef, ...]
    meeting_refs: tuple[CandidateRef, ...]
    new_refs: tuple[AuditDocCitationRef, ...]
    gap_codes: tuple[str, ...]


@dataclass(frozen=True)
class CreateTaskResult:
    task_id: str
    generation: int
    state: Literal["RUNNING"]
    snapshot: str
    replayed: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
            "snapshot": self.snapshot,
        }


@dataclass(frozen=True)
class SubmittedResult:
    task_id: str
    generation: int
    state: Literal["WAITING_INPUT", "DONE"]

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
        }


@dataclass(frozen=True)
class StatusResult:
    task_id: str
    generation: int
    state: str
    pause_id: str | None = None
    remaining_ms: int | None = None
    slots: tuple[int, ...] | None = None

    def to_dict(self) -> dict[str, object]:
        if self.state == TaskState.WAITING_INPUT.value:
            return {
                "task_id": self.task_id,
                "generation": self.generation,
                "state": self.state,
                "pause_id": self.pause_id,
                "remaining_ms": self.remaining_ms,
                "slots": list(self.slots or ()),
            }
        return {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
        }


@dataclass(frozen=True)
class ResumedResult:
    task_id: str
    generation: int
    state: Literal["DONE", "CANCELLED"]
    selected_slots: tuple[int, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
            "selected_slots": list(self.selected_slots),
        }


@dataclass(frozen=True)
class AuditResumedResult:
    task_id: str
    generation: int
    state: Literal["DONE", "CANCELLED"]
    action: Literal["reselect", "keep_pending", "cancel"]
    pending_slots: tuple[int, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
            "action": self.action,
            "pending_slots": list(self.pending_slots),
        }


@dataclass(frozen=True)
class LineageResumedResult:
    task_id: str
    generation: int
    state: Literal["DONE", "CANCELLED"]
    action: Literal["reselect", "keep_pending", "cancel"]
    pending_slots: tuple[int, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
            "action": self.action,
            "pending_slots": list(self.pending_slots),
        }


@dataclass(frozen=True)
class ValidationResumedResult:
    task_id: str
    generation: int
    state: Literal["DONE", "CANCELLED"]
    action: Literal["reselect", "keep_pending", "cancel"]
    pending_slots: tuple[int, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
            "action": self.action,
            "pending_slots": list(self.pending_slots),
        }


@dataclass(frozen=True)
class CopyPermitSpec:
    receipt_id: str
    expires_in_sec: int
    preview_digest: str

    def to_dict(self) -> dict[str, object]:
        return {
            "receipt_id": self.receipt_id,
            "expires_in_sec": int(self.expires_in_sec),
            "preview_digest": self.preview_digest,
        }


@dataclass(frozen=True)
class HandoffResumedResult:
    task_id: str
    generation: int
    state: Literal["DONE", "CANCELLED"]
    action: Literal["issue_copy_permit", "reselect", "cancel"]
    pending_slots: tuple[int, ...]
    copy_permit: CopyPermitSpec | None = None

    def to_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
            "action": self.action,
            "pending_slots": list(self.pending_slots),
        }
        if self.state == "DONE" and self.copy_permit is not None:
            out["copy_permit"] = self.copy_permit.to_dict()
        return out


@dataclass(frozen=True)
class TerminalResult:
    task_id: str
    generation: int
    state: str

    def to_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "generation": self.generation,
            "state": self.state,
        }


@dataclass(frozen=True)
class ReleasedResult:
    released: bool = True

    def to_dict(self) -> dict[str, object]:
        return {"released": True}
