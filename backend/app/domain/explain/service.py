"""M4 Explain & Follow-up Ask orchestration service (Contract 04 §§1-4).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.session_state`, or `app.api.*`.
- Collaborates with KB search and WebSocket broadcasting strictly via injected callbacks.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.explain_repo import (
    ExplainRepository,
    MeetingQARecord,
    SegmentRecord,
)
from app.storage.meeting_repo import MeetingRecord, MeetingRepository, UtteranceView
from app.storage.settings_repo import SettingsRepository

from .asker import DEFAULT_ASK_TOTAL_TIMEOUT_MS, GeneratedAskAnswer, stream_generate_ask_answer
from .explainer import (
    NO_KB_CONTENT_EMPTY_MSG,
    NO_KB_CONTENT_NO_HIT_MSG,
    ExplainKBSearchResult,
    ExplainSectionKey,
    GeneratedExplanation,
    KBSearchFn,
    VerbosityLevel,
    stream_generate_explanation,
)
from .segmenter import (
    ExplainSettingsConfig,
    SegmentDraft,
    SemanticSegmenter,
    UtteranceInput,
)
from .verified_sources import VerifiedSources

logger = logging.getLogger(__name__)

EventSink = Callable[[str, dict[str, Any]], Awaitable[None]]
UsageRecorderCallback = Callable[..., Any]

DEFAULT_MAX_CONCURRENT_EXPLAINS = 2
DEFAULT_MAX_CONCURRENT_ASKS = 2
DEFAULT_BACKPRESSURE_MERGE_THRESHOLD = 3
# Idle timeout: abort when no token arrives for this long (Contract 04 §1.2, CCR-009).
DEFAULT_EXPLAIN_TIMEOUT_MS = 15_000
# Total duration cap: a generation that keeps producing tokens is never cut before this.
DEFAULT_EXPLAIN_TOTAL_TIMEOUT_MS = 60_000


def _make_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _classify_kb_search_error(exc: Exception) -> tuple[str, str, str]:
    """Classify KB search failures without leaking keys, internal URLs, or raw text (M21-INT-002).

    Returns ``(error_code, kb_fault_kind, safe_user_message)``.
    """
    if isinstance(exc, AppError):
        if exc.code == ErrorCode.KB_REINDEX_REQUIRED:
            return (
                ErrorCode.KB_REINDEX_REQUIRED.value,
                "reindex_required",
                "知识库向量索引需重建，请前往「知识库」页面执行「重建索引」后重试。",
            )
        if exc.code == ErrorCode.KB_NOT_FOUND:
            return (
                ErrorCode.KB_NOT_FOUND.value,
                "kb_not_found",
                "关联的知识库不存在或已被删除，请重新关联已启用知识库后重试。",
            )
        if exc.code in {ErrorCode.PROVIDER_TIMEOUT, ErrorCode.EXPLAIN_TIMEOUT}:
            return (
                exc.code.value,
                "timeout",
                "知识库检索超时，请检查网络或服务状态后重试。",
            )
        if exc.code in {
            ErrorCode.PROVIDER_UNREACHABLE,
            ErrorCode.NETWORK_DNS_FAILED,
            ErrorCode.NETWORK_PROXY_FAILED,
            ErrorCode.NETWORK_TLS_FAILED,
            ErrorCode.PROVIDER_AUTH_FAILED,
            ErrorCode.PROVIDER_NOT_CONFIGURED,
        }:
            return (
                exc.code.value,
                "unreachable",
                "知识库检索服务暂不可达，请检查网络或向量模型配置后重试。",
            )
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return (
            ErrorCode.PROVIDER_TIMEOUT.value,
            "timeout",
            "知识库检索超时，请检查网络或服务状态后重试。",
        )
    if isinstance(exc, ConnectionError):
        return (
            ErrorCode.PROVIDER_UNREACHABLE.value,
            "unreachable",
            "知识库检索服务暂不可达，请检查网络或向量模型配置后重试。",
        )
    return (
        ErrorCode.INTERNAL_ERROR.value,
        "storage_error",
        "知识库读取或检索发生异常，请重试或前往「知识库」页面检查索引状态。",
    )


def _safe_failure(exc: Exception) -> str:
    # Never copy provider text, an upstream URL or a transport traceback to disk or WS.
    if isinstance(exc, AppError):
        reason = (exc.details or {}).get("reason")
        if reason == "empty_response":
            return "模型返回为空（empty response），请检查模型配置后重试。"
        if reason == "ask_output_limit":
            return "追问回答超出长度上限，请缩小问题范围后重试。已发送的请求可能产生费用。"
        if exc.code in {ErrorCode.PROVIDER_TIMEOUT, ErrorCode.EXPLAIN_TIMEOUT}:
            return "模型响应超时，请稍后重试。已发送的请求可能产生费用。"
        if exc.code == ErrorCode.PROVIDER_AUTH_FAILED:
            return "模型鉴权失败，请检查服务凭据。"
        if exc.code == ErrorCode.PROVIDER_NOT_CONFIGURED:
            return "请检查模型配置及凭据。"
    return "模型请求失败，请检查配置和网络。已发送的请求可能产生费用。"


def _utterance_view_to_input(utt: UtteranceView) -> UtteranceInput:
    return UtteranceInput(
        utterance_id=utt.utterance_id,
        meeting_id=utt.meeting_id,
        channel=utt.channel,
        speaker_id=utt.speaker_id,
        speaker_name=utt.speaker_name,
        speaker_color=utt.speaker_color,
        text=utt.text,
        start_ms=utt.start_ms,
        end_ms=utt.end_ms,
    )


@dataclass
class _PendingSegmentItem:
    segment: SegmentRecord
    verbosity_override: VerbosityLevel | None = None
    regenerating: bool = False


@dataclass
class _MeetingExecutionQueue:
    """A queue is also a single lifetime, never reused after deletion."""

    active_count: int = 0
    pending: list[_PendingSegmentItem] = field(default_factory=list)
    running_ids: set[str] = field(default_factory=set)
    running_tasks: set[asyncio.Task[None]] = field(default_factory=set)
    ask_tasks: dict[asyncio.Task[None], str] = field(default_factory=dict)
    ask_epoch: int = 0
    ending: bool = False
    pause_timer_task: asyncio.Task[None] | None = None
    invalidated: bool = False

    def ensure_current(self) -> None:
        # Cancellation alone cannot fence a late response from a provider
        # which caught CancelledError, or distinguish a re-created meeting.
        if self.invalidated:
            raise asyncio.CancelledError

    def ensure_ask_current(self, epoch: int) -> None:
        self.ensure_current()
        if epoch != self.ask_epoch:
            raise asyncio.CancelledError


class ExplainService:
    """Orchestrates semantic segmentation, 2-way concurrent RAG explanation, backpressure merge, and Q&A."""

    def __init__(
        self,
        *,
        explain_repo: ExplainRepository,
        meeting_repo: MeetingRepository,
        settings_repo: SettingsRepository,
        secret_store: InMemorySecretStore,
        provider_registry: ProviderRegistry,
        kb_search_fn: KBSearchFn | None = None,
        event_sink: EventSink | None = None,
        usage_recorder: UsageRecorderCallback | None = None,
        max_concurrent_explains: int = DEFAULT_MAX_CONCURRENT_EXPLAINS,
        backpressure_merge_threshold: int = DEFAULT_BACKPRESSURE_MERGE_THRESHOLD,
        explain_timeout_ms: int = DEFAULT_EXPLAIN_TIMEOUT_MS,
        explain_total_timeout_ms: int = DEFAULT_EXPLAIN_TOTAL_TIMEOUT_MS,
        ask_total_timeout_ms: int = DEFAULT_ASK_TOTAL_TIMEOUT_MS,
        enable_pause_timer: bool = True,
    ) -> None:
        self._explain_repo = explain_repo
        self._meeting_repo = meeting_repo
        self._settings_repo = settings_repo
        self._secret_store = secret_store
        self._provider_registry = provider_registry
        self._kb_search_fn = kb_search_fn
        self._event_sink = event_sink
        self._usage_recorder = usage_recorder

        self._max_concurrent_explains = max(1, int(max_concurrent_explains))
        self._backpressure_merge_threshold = max(1, int(backpressure_merge_threshold))
        self._explain_timeout_ms = max(50, int(explain_timeout_ms))
        self._explain_total_timeout_ms = max(50, int(explain_total_timeout_ms))
        self._ask_total_timeout_ms = max(50, int(ask_total_timeout_ms))
        self._shutting_down = False
        self._enable_pause_timer = bool(enable_pause_timer)

        self._segmenter = SemanticSegmenter()
        self._queue_lock = asyncio.Lock()
        self._queues: dict[str, _MeetingExecutionQueue] = {}
        self._retiring: set[asyncio.Task[None]] = set()
        self.verified_sources = VerifiedSources(getattr(explain_repo, "current_source_texts", None))

    def _usage_callback(
        self, meeting_id: str, provider: Any, queue: _MeetingExecutionQueue,
    ) -> Callable[[int, int], None]:
        """One record per consumed generation, independent of the redacted display text."""
        recorded = False

        def record(input_chars: int, output_chars: int) -> None:
            nonlocal recorded
            if queue.invalidated or recorded or self._usage_recorder is None:
                return
            # A usage-only final frame proves consumption even if no text was returned.
            usage = provider.checked_usage if isinstance(provider, OpenAICompatLLMProvider) else {}
            if output_chars <= 0 and not any(usage.values()):
                return
            recorded = True
            try:
                if self._meeting_repo.get_meeting(meeting_id) is not None:
                    self._usage_recorder(
                        meeting_id=meeting_id, kind="llm",
                        provider=provider.provider_name, model=provider.model_name,
                        is_mock=provider.is_mock,
                        input_tokens=usage.get("prompt_tokens", (input_chars + 1) // 2),
                        output_tokens=usage.get("completion_tokens", (output_chars + 1) // 2),
                    )
            except Exception:
                logger.warning("LLM usage could not be recorded")
        return record

    @property
    def segmenter(self) -> SemanticSegmenter:
        return self._segmenter

    @property
    def explain_timeout_ms(self) -> int:
        """Idle timeout in ms: abort when no token arrives for this long."""
        return self._explain_timeout_ms

    def set_explain_timeout_ms(self, timeout_ms: int) -> None:
        self._explain_timeout_ms = max(50, int(timeout_ms))

    @property
    def explain_total_timeout_ms(self) -> int:
        """Total duration cap in ms for one explanation attempt."""
        return self._explain_total_timeout_ms

    def set_explain_total_timeout_ms(self, timeout_ms: int) -> None:
        self._explain_total_timeout_ms = max(50, int(timeout_ms))

    def set_kb_search_fn(self, fn: KBSearchFn | None) -> None:
        self._kb_search_fn = fn

    def set_event_sink(self, sink: EventSink | None) -> None:
        self._event_sink = sink

    async def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._event_sink is not None:
            await self._event_sink(event_type, payload)

    def _get_queue(self, meeting_id: str) -> _MeetingExecutionQueue:
        q = self._queues.get(meeting_id)
        if q is None:
            q = _MeetingExecutionQueue()
            self._queues[meeting_id] = q
        return q

    def invalidate_meeting(self, meeting_id: str) -> None:
        """Fence a deleted meeting before requesting cancellation on its tasks.

        Runs synchronously on the same event loop as queue mutation. Workers
        hold their original queue through cleanup and cannot revive this queue
        or dequeue work belonging to another lifetime.
        """
        q = self._queues.pop(meeting_id, None)
        if q is not None:
            q.invalidated = True
            q.pending.clear()
            tasks = q.running_tasks | q.ask_tasks.keys()
            if q.pause_timer_task is not None:
                tasks.add(q.pause_timer_task)
                q.pause_timer_task = None
            for task in tasks:
                if not task.done():
                    self._retiring.add(task)
                    task.add_done_callback(self._retiring.discard)
                    task.cancel()
        self._segmenter.clear_meeting(meeting_id)
        self.verified_sources.forget_meeting(meeting_id)

    def _require_meeting(self, meeting_id: str) -> MeetingRecord:
        meeting = self._meeting_repo.get_meeting(meeting_id)
        if meeting is None:
            raise AppError(
                code=ErrorCode.MEETING_NOT_FOUND,
                status_code=404,
                message=f"Meeting {meeting_id!r} not found",
                details={"meeting_id": meeting_id},
            )
        return meeting

    def _require_segment(self, segment_id: str) -> SegmentRecord:
        seg = self._explain_repo.get_segment(segment_id)
        if seg is None:
            raise AppError(
                code=ErrorCode.SEGMENT_NOT_FOUND,
                status_code=404,
                message=f"Segment {segment_id!r} not found",
                details={"segment_id": segment_id},
            )
        return seg

    def _load_explain_settings(self) -> ExplainSettingsConfig:
        return ExplainSettingsConfig.from_settings_dict(self._settings_repo.get_settings())

    # ------------------------------------------------------------------
    # Utterance Ingestion, Pause Timer & Replay/Stop Flush
    # ------------------------------------------------------------------

    def _cancel_pause_timer(self, meeting_id: str) -> None:
        q = self._queues.get(meeting_id)
        if q is not None and q.pause_timer_task is not None:
            task = q.pause_timer_task
            q.pause_timer_task = None
            if not task.done():
                task.cancel()

    def _schedule_pause_timer(self, meeting_id: str, pause_seconds: float) -> None:
        if not self._enable_pause_timer:
            return
        self._cancel_pause_timer(meeting_id)
        q = self._get_queue(meeting_id)
        delay_s = max(0.05, float(pause_seconds))

        async def _timer() -> None:
            try:
                await asyncio.sleep(delay_s)
                q.ensure_current()
                cfg = self._load_explain_settings()
                if not cfg.auto_explain:
                    return
                draft = self._segmenter.flush_if_paused(meeting_id, settings=cfg)
                if draft is not None:
                    await self.enqueue_segment_draft(draft)
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("Pause timer failed (%s)", type(exc).__name__)

        q.pause_timer_task = asyncio.create_task(_timer())

    async def on_utterance_final(self, utterance: UtteranceView) -> list[SegmentRecord]:
        """Callback invoked by RealtimeService whenever a `transcript.final` is persisted."""
        if self._meeting_repo.get_meeting(utterance.meeting_id) is None:
            return []
        self._cancel_pause_timer(utterance.meeting_id)
        cfg = self._load_explain_settings()
        utt_input = _utterance_view_to_input(utterance)
        drafts = self._segmenter.ingest(utt_input, cfg)

        if not cfg.auto_explain:
            return []

        created: list[SegmentRecord] = []
        for draft in drafts:
            seg = await self.enqueue_segment_draft(draft)
            created.append(seg)

        if self._segmenter.has_pending_buffer(utterance.meeting_id):
            self._schedule_pause_timer(utterance.meeting_id, cfg.pause_seconds)

        return created

    async def on_session_ending(self, meeting_id: str) -> None:
        """Callback invoked when replay finishes or meeting stops: auto-flushes (when auto_explain=True) & awaits active tasks."""
        self._cancel_pause_timer(meeting_id)
        q = self._get_queue(meeting_id)
        q.ending = True
        try:
            reason = "会议已结束，本次追问已取消。已发送的请求可能产生费用。"
            for ask_id in self._cancel_asks(q, reason):
                if not q.invalidated:
                    await self._notify_ask_failure(meeting_id, ask_id, ErrorCode.VALIDATION_ERROR.value, reason)
            cfg = self._load_explain_settings()
            if cfg.auto_explain:
                draft = self._segmenter.flush_on_stop(meeting_id, settings=cfg)
                if draft is not None:
                    await self.enqueue_segment_draft(draft)
            await self.wait_for_meeting_tasks(meeting_id, timeout_s=10.0)
        finally:
            q.ending = False

    async def wait_for_meeting_tasks(self, meeting_id: str, *, timeout_s: float = 10.0) -> None:
        """Wait for all queued and running explanation tasks for `meeting_id` to complete."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.1, timeout_s)
        while loop.time() < deadline:
            q = self._queues.get(meeting_id)
            if q is None:
                break
            active_tasks = [t for t in q.running_tasks if not t.done()]
            if not active_tasks and not q.pending and q.active_count == 0:
                break
            if active_tasks:
                remaining = max(0.05, deadline - loop.time())
                await asyncio.wait(
                    active_tasks,
                    timeout=min(0.25, remaining),
                    return_when=asyncio.FIRST_COMPLETED,
                )
            else:
                await asyncio.sleep(0.02)

    async def wait_all_tasks(self, *, timeout_s: float = 10.0) -> None:
        """Wait for all meeting explain tasks and ask tasks across the service."""
        for meeting_id in list(self._queues.keys()):
            await self.wait_for_meeting_tasks(meeting_id, timeout_s=timeout_s)
        remaining = set(self._retiring)
        for q in self._queues.values():
            remaining.update(q.ask_tasks)
        if remaining:
            await asyncio.wait(remaining, timeout=max(0.1, timeout_s))

    # ------------------------------------------------------------------
    # Concurrency Scheduler & >3 Pending Backpressure Auto-Merge
    # ------------------------------------------------------------------

    async def enqueue_segment_draft(
        self,
        draft: SegmentDraft,
        *,
        verbosity_override: VerbosityLevel | None = None,
    ) -> SegmentRecord:
        """Persist segment draft and either start streaming immediately or queue with >3 auto-merge."""
        async with self._queue_lock:
            self._require_meeting(draft.meeting_id)
            q = self._get_queue(draft.meeting_id)
            seg = self._explain_repo.create_segment(
                segment_id=_make_id("seg"),
                meeting_id=draft.meeting_id,
                speaker_id=draft.speaker_id,
                speaker_name=draft.speaker_name,
                speaker_color=draft.speaker_color,
                start_ms=draft.start_ms,
                end_ms=draft.end_ms,
                raw_text=draft.raw_text,
                utterance_ids=draft.utterance_ids,
                is_merged=False,
                status="pending",
            )

            if q.active_count < self._max_concurrent_explains and not q.pending:
                q.active_count += 1
                self._spawn_segment_task(
                    q,
                    seg,
                    verbosity_override=verbosity_override,
                    emit_segment_created=True,
                )
                return seg

            q.pending.append(
                _PendingSegmentItem(segment=seg, verbosity_override=verbosity_override)
            )

            # Re-generations own existing persisted records. They must never
            # enter DELETE/INSERT backpressure replacement, even as first item.
            fresh = [item for item in q.pending if not item.regenerating]
            if len(fresh) > self._backpressure_merge_threshold or (
                len(fresh) > 1 and any(item.segment.is_merged for item in fresh)
            ):
                merged_seg = self._merge_pending_queue_locked(draft.meeting_id, q)
                return merged_seg

            return seg

    def _merge_pending_queue_locked(
        self,
        meeting_id: str,
        q: _MeetingExecutionQueue,
    ) -> SegmentRecord:
        items = [item for item in q.pending if not item.regenerating]
        first_seg = items[0].segment
        segment_ids = [item.segment.segment_id for item in items]

        combined_utt_ids: list[str] = []
        seen_utts: set[str] = set()
        for item in items:
            for uid in item.segment.utterance_ids:
                if uid not in seen_utts:
                    seen_utts.add(uid)
                    combined_utt_ids.append(uid)

        combined_raw_text = "\n".join(
            item.segment.raw_text.strip()
            for item in items
            if item.segment.raw_text.strip()
        )
        start_ms = min(item.segment.start_ms for item in items)
        end_ms = max(item.segment.end_ms for item in items)
        verbosity_override = next(
            (item.verbosity_override for item in reversed(items) if item.verbosity_override is not None),
            None,
        )

        merged_seg = self._explain_repo.merge_pending_segments(
            meeting_id=meeting_id,
            segment_ids_to_merge=segment_ids,
            merged_segment_id=first_seg.segment_id,
            seq_num=first_seg.seq_num,
            speaker_id=first_seg.speaker_id,
            speaker_name=first_seg.speaker_name,
            speaker_color=first_seg.speaker_color,
            start_ms=start_ms,
            end_ms=end_ms,
            raw_text=combined_raw_text,
            utterance_ids=combined_utt_ids,
        )
        first_pos = q.pending.index(items[0])
        q.pending[:] = [item for item in q.pending if item.regenerating]
        q.pending.insert(first_pos, _PendingSegmentItem(merged_seg, verbosity_override))
        return merged_seg

    def _spawn_segment_task(
        self,
        q: _MeetingExecutionQueue,
        seg: SegmentRecord,
        *,
        verbosity_override: VerbosityLevel | None,
        emit_segment_created: bool,
    ) -> asyncio.Task[None]:
        q.running_ids.add(seg.segment_id)
        task = asyncio.create_task(
            self._run_segment_worker(
                seg,
                q,
                verbosity_override=verbosity_override,
                emit_segment_created=emit_segment_created,
            )
        )
        q.running_tasks.add(task)
        task.add_done_callback(q.running_tasks.discard)
        return task

    async def _run_segment_worker(
        self,
        seg: SegmentRecord,
        q: _MeetingExecutionQueue,
        *,
        verbosity_override: VerbosityLevel | None,
        emit_segment_created: bool,
    ) -> None:
        try:
            q.ensure_current()
            streaming_seg = self._explain_repo.update_segment_status(seg.segment_id, "streaming")
            if streaming_seg is None:
                return
            if emit_segment_created:
                await self._emit(
                    "segment.created",
                    {
                        "segment_id": streaming_seg.segment_id,
                        "meeting_id": streaming_seg.meeting_id,
                        "seq_num": streaming_seg.seq_num,
                        "speaker_id": streaming_seg.speaker_id,
                        "speaker_name": streaming_seg.speaker_name,
                        "speaker_color": streaming_seg.speaker_color,
                        "start_ms": streaming_seg.start_ms,
                        "end_ms": streaming_seg.end_ms,
                        "raw_text": streaming_seg.raw_text,
                        "utterance_ids": streaming_seg.utterance_ids,
                        "is_merged": streaming_seg.is_merged,
                        "status": "streaming",
                    },
                )
            await self._execute_explanation_with_fallback(
                streaming_seg,
                q,
                verbosity_override=verbosity_override,
            )
        except asyncio.CancelledError:
            if not q.invalidated:
                self._restore_segment(seg.segment_id)
            raise
        except Exception:
            q.ensure_current()
            self._restore_segment(seg.segment_id)
            logger.error("Explanation worker failed")
            await self._emit("error", {
                "code": ErrorCode.INTERNAL_ERROR.value, "message": "解释失败，请稍后重试。",
                "segment_id": seg.segment_id, "meeting_id": seg.meeting_id,
            })
        finally:
            async with self._queue_lock:
                q.running_ids.discard(seg.segment_id)
                if not q.invalidated and q.pending:
                    next_item = q.pending.pop(0)
                    self._spawn_segment_task(
                        q,
                        next_item.segment,
                        verbosity_override=next_item.verbosity_override,
                        emit_segment_created=True,
                    )
                else:
                    q.active_count = max(0, q.active_count - 1)

    def _restore_segment(self, segment_id: str) -> None:
        seg = self._explain_repo.get_segment(segment_id)
        if seg and seg.status == "streaming":
            previous = seg.explanation
            self._explain_repo.update_segment_status(
                segment_id, "done" if previous and previous.content_md else "failed"
            )

    async def _execute_explanation_with_fallback(
        self,
        seg: SegmentRecord,
        q: _MeetingExecutionQueue,
        *,
        verbosity_override: VerbosityLevel | None = None,
    ) -> None:
        q.ensure_current()
        settings = self._settings_repo.get_settings()
        cfg = ExplainSettingsConfig.from_settings_dict(settings)
        verbosity: VerbosityLevel = verbosity_override or cfg.verbosity

        meeting = self._meeting_repo.get_meeting(seg.meeting_id)
        if meeting is None:
            return
        meeting_title = meeting.title
        kb_ids = meeting.kb_ids
        explain_started = asyncio.get_running_loop().time()

        # Fetch prior context before KB network await so it overlaps cleanly with local work.
        prior_segments = self._explain_repo.list_prior_segments(
            seg.meeting_id,
            before_seq_num=seg.seq_num,
            exclude_segment_id=seg.segment_id,
            limit=11,
        )

        if self._kb_search_fn is not None:
            try:
                kb_result = await self._kb_search_fn(
                    seg.raw_text,
                    kb_ids if kb_ids else None,
                    meeting_title,
                    5,
                )
            except Exception as exc:
                q.ensure_current()
                err_code, fault_kind, safe_msg = _classify_kb_search_error(exc)
                logger.warning(
                    "KB search failed during explain for segment=%s code=%s kind=%s exc_type=%s",
                    seg.segment_id,
                    err_code,
                    fault_kind,
                    type(exc).__name__,
                )
                previous_segment = self._explain_repo.get_segment(seg.segment_id)
                previous_explanation = (
                    previous_segment.explanation if previous_segment is not None else None
                )
                has_previous_content = bool(
                    previous_explanation is not None
                    and (
                        previous_explanation.content_md.strip()
                        or previous_explanation.talk_md.strip()
                        or previous_explanation.logic_md.strip()
                        or previous_explanation.relation_md.strip()
                        or previous_explanation.questions_md.strip()
                    )
                )
                if has_previous_content:
                    self._explain_repo.update_segment_status(seg.segment_id, "done")
                else:
                    self._explain_repo.upsert_explanation(
                        segment_id=seg.segment_id,
                        meeting_id=seg.meeting_id,
                        verbosity=verbosity,
                        talk_md="",
                        logic_md="",
                        relation_md="",
                        questions_md="",
                        content_md="",
                        citations=[],
                        model="",
                        provider="kb_search",
                        is_mock=False,
                        used_fallback=False,
                        latency_ms=1,
                        error_message=safe_msg,
                        segment_status="failed",
                    )
                await self._emit(
                    "error",
                    {
                        "code": err_code,
                        "message": safe_msg,
                        "attempt": 1,
                        "segment_id": seg.segment_id,
                        "meeting_id": seg.meeting_id,
                        "source": "kb_search",
                        "kb_fault_kind": fault_kind,
                    },
                )
                return
        else:
            kb_result = ExplainKBSearchResult(hits=[], kb_empty=True)

        q.ensure_current()
        kb_search_ms = max(0, int((asyncio.get_running_loop().time() - explain_started) * 1000))

        llm_cfg = settings.get("llm", {}) if isinstance(settings, dict) else {}
        primary_profile_id = llm_cfg.get("primary_profile_id")
        fallback_profile_id = llm_cfg.get("fallback_profile_id")
        idle_timeout_ms = self._explain_timeout_ms
        total_timeout_ms = self._explain_total_timeout_ms
        total_timeout_sec = max(0.05, total_timeout_ms / 1000.0)
        attempt_started = asyncio.get_running_loop().time()
        # M17-BE-001 (CCR-015): 1-based attempt counter for this explain run — primary = 1,
        # fallback retry = 2. A `regenerate` starts a fresh run and therefore restarts at 1.
        current_attempt = 0
        first_delta_at: float | None = None
        delta_delivery_enabled = True
        delivery_hit_deadline = False
        attempt_deadline = attempt_started + total_timeout_sec
        attempt_timer: asyncio.Timeout
        # A slow renderer may miss temporary deltas and recover from done/GET.
        # Keep its write deadline below both model timers.
        write_timeout = min(1.0, total_timeout_sec / 4, idle_timeout_ms / 4000)

        async def _emit_delta(
            section: ExplainSectionKey,
            delta: str,
            is_mock: bool,
        ) -> None:
            nonlocal first_delta_at, delta_delivery_enabled, delivery_hit_deadline
            q.ensure_current()
            if attempt_timer.expired():
                # A provider that swallowed the model timeout has already
                # expired before this write. Preserve its retry eligibility.
                raise TimeoutError
            if not delta_delivery_enabled:
                return
            if first_delta_at is None and delta.strip():
                first_delta_at = asyncio.get_running_loop().time()
            try:
                async with asyncio.timeout(write_timeout):
                    await self._emit(
                        "explain.delta",
                        {
                            "segment_id": seg.segment_id,
                            "meeting_id": seg.meeting_id,
                            "section": section,
                            "attempt": current_attempt,
                            "delta": delta,
                            "is_mock": is_mock or kb_result.is_mock,
                            **({"citation_policy": "checked_v1"} if section == "relation" else {}),
                        },
                    )
            except Exception:
                # No local sink exception, including TimeoutError, is an
                # upstream failure that authorizes handing off the prompt.
                delta_delivery_enabled = False
                logger.warning("Explanation delta delivery failed")
            finally:
                # The attempt deadline can fire first, even when the sink
                # swallows cancellation. Do not turn this into a model retry.
                if asyncio.get_running_loop().time() >= attempt_deadline:
                    delivery_hit_deadline = True
            q.ensure_current()

        async def _run_attempt(profile_id: str | None) -> GeneratedExplanation:
            nonlocal current_attempt
            q.ensure_current()
            if self._meeting_repo.get_meeting(seg.meeting_id) is None:
                raise asyncio.CancelledError
            current_attempt += 1
            provider = self._provider_registry.resolve_llm(
                settings,
                self._secret_store,
                profile_id=profile_id,
            )
            if isinstance(provider, OpenAICompatLLMProvider):
                provider = provider.for_checked_stream()
            return await stream_generate_explanation(
                raw_text=seg.raw_text,
                speaker_name=seg.speaker_name,
                meeting_title=meeting_title,
                prior_segments=prior_segments,
                kb_result=kb_result,
                verbosity=verbosity,
                llm_provider=provider,
                timeout_ms=idle_timeout_ms,
                idle_timeout_ms=idle_timeout_ms,
                on_delta=_emit_delta,
                on_usage_chars=self._usage_callback(seg.meeting_id, provider, q),
            )

        async def _run_attempt_with_cap(profile_id: str | None) -> GeneratedExplanation:
            """Run one attempt under the total cap and fail closed when the cap is bypassed.

            Keep cancellation attached to the meeting worker. Re-check elapsed
            time even if the provider swallowed the timeout's CancelledError.
            """
            nonlocal attempt_deadline, attempt_timer
            loop = asyncio.get_running_loop()
            attempt_deadline = loop.time() + total_timeout_sec
            async with asyncio.timeout_at(attempt_deadline) as attempt_timer:
                result = await _run_attempt(profile_id)
            q.ensure_current()
            if loop.time() >= attempt_deadline:
                raise asyncio.TimeoutError
            return result

        used_fallback = False
        generated: GeneratedExplanation | None = None
        failure_code = ErrorCode.EXPLAIN_TIMEOUT.value
        timeout_desc = (
            f"idle: no token for {idle_timeout_ms}ms; total cap: {total_timeout_ms}ms"
        )
        failure_msg = f"LLM explanation timed out ({timeout_desc})"

        try:
            generated = await _run_attempt_with_cap(
                str(primary_profile_id) if primary_profile_id else None
            )
        except Exception as primary_exc:
            q.ensure_current()
            is_timeout = isinstance(primary_exc, asyncio.TimeoutError) or (
                isinstance(primary_exc, AppError)
                and primary_exc.code in {ErrorCode.PROVIDER_TIMEOUT, ErrorCode.EXPLAIN_TIMEOUT}
            )
            if not is_timeout and isinstance(primary_exc, AppError):
                failure_code = primary_exc.code.value
                failure_msg = _safe_failure(primary_exc)
            elif not is_timeout:
                failure_code = ErrorCode.PROVIDER_UNREACHABLE.value
                failure_msg = _safe_failure(primary_exc)

            # Never hand the meeting to a second profile on an arbitrary failure.
            incomplete = (
                isinstance(primary_exc, AppError)
                and primary_exc.code == ErrorCode.PROVIDER_UNREACHABLE
                and primary_exc.details.get("reason") in ("empty_response", "missing_sections", "incomplete_stream")
            )
            can_fallback = bool(
                (is_timeout or incomplete)
                and not delivery_hit_deadline
                and fallback_profile_id
                and str(fallback_profile_id).strip()
                and str(fallback_profile_id) != str(primary_profile_id)
            )
            if can_fallback and not self._provider_registry.allow_mock:
                profiles = llm_cfg.get("profiles", []) if isinstance(llm_cfg, dict) else []
                fb_prof = next(
                    (p for p in profiles if isinstance(p, dict) and p.get("id") == fallback_profile_id),
                    None,
                )
                if fb_prof is not None and str(fb_prof.get("provider", "")).strip().lower() == "mock":
                    can_fallback = False
            if can_fallback:
                try:
                    generated = await _run_attempt_with_cap(str(fallback_profile_id))
                    used_fallback = True
                except Exception as fb_exc:
                    if isinstance(fb_exc, AppError) and fb_exc.code not in {
                        ErrorCode.PROVIDER_TIMEOUT,
                        ErrorCode.EXPLAIN_TIMEOUT,
                    }:
                        failure_code = fb_exc.code.value
                        failure_msg = _safe_failure(fb_exc)
                    else:
                        failure_code = ErrorCode.EXPLAIN_TIMEOUT.value
                        failure_msg = (
                            f"Primary and fallback LLM profiles timed out ({timeout_desc})"
                        )

        q.ensure_current()
        if generated is None:
            previous_segment = self._explain_repo.get_segment(seg.segment_id)
            previous_explanation = (
                previous_segment.explanation if previous_segment is not None else None
            )
            has_previous_content = bool(
                previous_explanation is not None
                and (
                    previous_explanation.content_md.strip()
                    or previous_explanation.talk_md.strip()
                    or previous_explanation.logic_md.strip()
                    or previous_explanation.relation_md.strip()
                    or previous_explanation.questions_md.strip()
                )
            )
            if has_previous_content:
                # Reviewer H2 (PR #99 re-review): a failed `regenerate` must not wipe the
                # persisted previous explanation. Keep it untouched (sections / content_md /
                # citations / model / provider / feedback / is_mock / used_fallback /
                # latency_ms / error_message) and restore the segment to `done`; the failure is
                # reported through the `error` event (segment_id + attempt) only.
                self._explain_repo.update_segment_status(seg.segment_id, "done")
            else:
                # First-time failure (or a retry of an already-failed empty explanation):
                # persist the empty explanation and mark the segment `failed`.
                self._explain_repo.upsert_explanation(
                    segment_id=seg.segment_id,
                    meeting_id=seg.meeting_id,
                    verbosity=verbosity,
                    talk_md="",
                    logic_md="",
                    relation_md="",
                    questions_md="",
                    content_md="",
                    citations=[],
                    model="",
                    provider="unknown",
                    is_mock=False,
                    used_fallback=used_fallback,
                    latency_ms=max(
                        1, int((asyncio.get_running_loop().time() - attempt_started) * 1000)
                    ),
                    error_message=failure_msg,
                    segment_status="failed",
                )
            await self._emit(
                "error",
                {
                    "code": failure_code,
                    "message": failure_msg,
                    "attempt": current_attempt,
                    "segment_id": seg.segment_id,
                    "meeting_id": seg.meeting_id,
                },
            )
            return

        if self._meeting_repo.get_meeting(seg.meeting_id) is None:
            return
        source_mock = generated.is_mock or kb_result.is_mock
        saved = self._explain_repo.upsert_explanation(
            segment_id=seg.segment_id,
            meeting_id=seg.meeting_id,
            verbosity=generated.verbosity,
            talk_md=generated.sections.talk,
            logic_md=generated.sections.logic,
            relation_md=generated.sections.relation,
            questions_md=generated.sections.questions,
            content_md=generated.content_md,
            citations=generated.citations,
            model=generated.model,
            provider=generated.provider,
            is_mock=source_mock,
            used_fallback=used_fallback,
            latency_ms=generated.latency_ms,
            error_message=None,
            segment_status="done",
        )
        self.verified_sources.remember(
            replace(seg, status="done", explanation=saved), kb_result.hits, generated.verified_indices
        )
        total_elapsed_ms = max(
            0, int((asyncio.get_running_loop().time() - explain_started) * 1000)
        )
        llm_ttft_ms = (
            max(0, int((first_delta_at - attempt_started) * 1000))
            if first_delta_at is not None
            else -1
        )
        total_ttft_ms = (
            max(0, int((first_delta_at - explain_started) * 1000))
            if first_delta_at is not None
            else -1
        )
        # Structural-only timing telemetry (no raw text, no secrets).
        logger.debug(
            "Explain timing segment=%s kb_search_ms=%d llm_ttft_ms=%d total_ttft_ms=%d total_ms=%d used_fallback=%s",
            seg.segment_id,
            kb_search_ms,
            llm_ttft_ms,
            total_ttft_ms,
            total_elapsed_ms,
            used_fallback,
        )
        await self._emit(
            "explain.done",
            {
                "segment_id": seg.segment_id,
                "meeting_id": seg.meeting_id,
                "attempt": current_attempt,
                "verbosity": generated.verbosity,
                "sections": generated.sections.to_dict(),
                "content_md": generated.content_md,
                "citations": [c.to_dict() for c in generated.citations],
                "model": generated.model,
                "provider": generated.provider,
                "is_mock": source_mock,
                "citation_policy": "checked_v1",
                "used_fallback": used_fallback,
                "latency_ms": generated.latency_ms,
            },
        )

    # ------------------------------------------------------------------
    # REST & WS Control Operations (Contract 04 Section 3)
    # ------------------------------------------------------------------

    def list_meeting_segments(self, meeting_id: str) -> list[SegmentRecord]:
        self._require_meeting(meeting_id)
        return self._explain_repo.list_segments(meeting_id)

    def _resolve_manual_draft(
        self,
        meeting_id: str,
        *,
        utterance_id: str | None = None,
        text: str | None = None,
    ) -> SegmentDraft | None:
        self._cancel_pause_timer(meeting_id)

        specific_utt: UtteranceInput | None = None
        if utterance_id is not None and utterance_id.strip():
            found = self._meeting_repo.get_utterance(utterance_id.strip())
            if found is None or found.meeting_id != meeting_id:
                raise AppError(
                    code=ErrorCode.NO_UTTERANCE_TO_EXPLAIN,
                    status_code=400,
                    message=f"Utterance {utterance_id!r} not found in meeting {meeting_id!r}",
                    details={"meeting_id": meeting_id, "utterance_id": utterance_id},
                )
            specific_utt = _utterance_view_to_input(found)

        # Look for unsegmented utterances in SQLite when segmenter memory is empty (e.g. restart).
        # Never re-explain already-segmented utterances when there is no new content.
        fallback_utts: list[UtteranceInput] | None = None
        if (
            specific_utt is None
            and not self._segmenter.has_unsegmented(meeting_id)
            and not self._segmenter.has_pending_buffer(meeting_id)
        ):
            all_utts = self._meeting_repo.list_utterances(meeting_id)
            if all_utts:
                segmented_ids = self._explain_repo.list_segmented_utterance_ids(meeting_id)
                unsegmented = [u for u in all_utts if u.utterance_id not in segmented_ids]
                if unsegmented:
                    fallback_utts = [_utterance_view_to_input(u) for u in unsegmented]

        return self._segmenter.explain_now(
            meeting_id,
            specific_utterance=specific_utt,
            override_text=text,
            fallback_utterances=fallback_utts,
        )

    def _no_new_content_message(self, meeting_id: str) -> tuple[str, str]:
        has_any_utts = bool(self._meeting_repo.list_utterances(meeting_id))
        if has_any_utts:
            return ("暂无新内容可解释", "no_new_content")
        return ("当前会议尚无可用于解释的发言", "empty_meeting")

    async def explain_now(
        self,
        meeting_id: str,
        *,
        utterance_id: str | None = None,
        text: str | None = None,
    ) -> SegmentRecord:
        """REST `POST /api/v1/meetings/{meeting_id}/explain-now` handler."""
        self._require_meeting(meeting_id)
        draft = self._resolve_manual_draft(
            meeting_id,
            utterance_id=utterance_id,
            text=text,
        )
        if draft is None:
            msg, reason = self._no_new_content_message(meeting_id)
            raise AppError(
                code=ErrorCode.NO_UTTERANCE_TO_EXPLAIN,
                status_code=400,
                message=msg,
                details={"meeting_id": meeting_id, "reason": reason},
            )
        return await self.enqueue_segment_draft(draft)

    async def explain_now_if_available(self, meeting_id: str) -> SegmentRecord | None:
        """WS `control(action="explain_now")` handler (emits NO_UTTERANCE_TO_EXPLAIN if no new content)."""
        meeting = self._meeting_repo.get_meeting(meeting_id)
        if meeting is None:
            return None
        draft = self._resolve_manual_draft(meeting_id)
        if draft is None:
            msg, reason = self._no_new_content_message(meeting_id)
            await self._emit(
                "error",
                {
                    "code": ErrorCode.NO_UTTERANCE_TO_EXPLAIN.value,
                    "message": msg,
                    "meeting_id": meeting_id,
                    "reason": reason,
                },
            )
            return None
        return await self.enqueue_segment_draft(draft)

    async def regenerate_segment(
        self,
        segment_id: str,
        *,
        verbosity: VerbosityLevel | None = None,
    ) -> SegmentRecord:
        """REST `POST /api/v1/segments/{segment_id}/regenerate` handler."""
        async with self._queue_lock:
            seg = self._require_segment(segment_id)
            q = self._get_queue(seg.meeting_id)
            if segment_id in q.running_ids or any(
                item.segment.segment_id == segment_id for item in q.pending
            ):
                return seg
            # Leave a queued original untouched until the worker starts. On
            # either window, same-id segment.created resets the previous stream.
            if q.active_count < self._max_concurrent_explains and not q.pending:
                q.active_count += 1
                self._spawn_segment_task(
                    q, seg, verbosity_override=verbosity, emit_segment_created=True
                )
            else:
                q.pending.append(_PendingSegmentItem(seg, verbosity, regenerating=True))
            return replace(seg, status="streaming")

    def update_segment_feedback(
        self,
        segment_id: str,
        *,
        feedback: Literal[-1, 0, 1],
    ) -> int:
        """REST `PATCH /api/v1/segments/{segment_id}/feedback` handler."""
        if feedback not in (-1, 0, 1):
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="feedback must be -1, 0, or 1",
            )
        updated = self._explain_repo.update_feedback(segment_id, int(feedback))
        if updated is None:
            raise AppError(
                code=ErrorCode.SEGMENT_NOT_FOUND,
                status_code=404,
                message=f"Segment {segment_id!r} not found",
                details={"segment_id": segment_id},
            )
        return updated

    # ------------------------------------------------------------------
    # In-Meeting Follow-up Q&A (`POST /ask` & `GET /qas`, Contract 04 §3.5)
    # ------------------------------------------------------------------

    def _cancel_asks(self, q: _MeetingExecutionQueue, message: str) -> list[str]:
        """Settle even an accepted request whose worker has not started yet."""
        q.ask_epoch += 1
        cancelled = []
        for task, ask_id in q.ask_tasks.items():
            if not task.done():
                task.cancel()
                if self._explain_repo.fail_qa(ask_id=ask_id, error_message=message) is not None:
                    cancelled.append(ask_id)
        return cancelled

    async def _notify_ask_failure(
        self, meeting_id: str, ask_id: str, code: str, message: str, **details: str,
    ) -> None:
        # Terminal state is already durable. A stalled WS must not strand
        # capacity or hold the session stop path indefinitely.
        try:
            async with asyncio.timeout(1):
                await self._emit("error", {
                    "meeting_id": meeting_id, "ask_id": ask_id, "code": code,
                    "message": message, **details,
                })
        except Exception:
            logger.warning("Failed to notify follow-up status")

    async def ask_question(
        self,
        meeting_id: str,
        *,
        question: str,
        selected_text: str | None = None,
        segment_id: str | None = None,
    ) -> MeetingQARecord:
        self._require_meeting(meeting_id)
        cleaned_q = question.strip()
        if not cleaned_q:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Question must not be empty",
            )

        cleaned_selected = (
            selected_text.strip()
            if (selected_text is not None and selected_text.strip())
            else None
        )
        cleaned_seg_id = (
            segment_id.strip()
            if (segment_id is not None and segment_id.strip())
            else None
        )

        target_seg: SegmentRecord | None = None
        if cleaned_seg_id is not None:
            target_seg = self._require_segment(cleaned_seg_id)
            if target_seg.meeting_id != meeting_id:
                raise AppError(
                    code=ErrorCode.SEGMENT_NOT_FOUND,
                    status_code=404,
                    message=f"Segment {cleaned_seg_id!r} does not belong to meeting {meeting_id!r}",
                    details={"segment_id": cleaned_seg_id, "meeting_id": meeting_id},
                )

        # No await between admission and registration. Both windows share
        # this limit, and an excessive burst creates neither rows nor tasks.
        q = self._get_queue(meeting_id)
        if self._shutting_down or q.ending:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR, status_code=422,
                message="会话正在结束，请稍后重新提问。",
            )
        if sum(not task.done() for task in q.ask_tasks) >= DEFAULT_MAX_CONCURRENT_ASKS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR, status_code=422,
                message="本场会议已有追问正在处理，请等待回答后再试。",
            )
        deadline = asyncio.get_running_loop().time() + self._ask_total_timeout_ms / 1000
        settings = self._settings_repo.get_settings()
        llm_provider = self._provider_registry.resolve_llm(settings, self._secret_store)

        qa_record = self._explain_repo.create_qa(
            ask_id=_make_id("ask"),
            meeting_id=meeting_id,
            segment_id=cleaned_seg_id,
            selected_text=cleaned_selected,
            question=cleaned_q,
            model=llm_provider.model_name,
            provider=llm_provider.provider_name,
            is_mock=llm_provider.is_mock,
            status="streaming",
        )

        task = asyncio.create_task(
            self._run_ask_worker(
                q=q,
                epoch=q.ask_epoch,
                deadline=deadline,
                qa_record=qa_record,
                target_seg=target_seg,
            )
        )
        q.ask_tasks[task] = qa_record.ask_id
        task.add_done_callback(q.ask_tasks.pop)
        return qa_record

    async def _run_ask_worker(
        self,
        *,
        q: _MeetingExecutionQueue,
        qa_record: MeetingQARecord,
        epoch: int,
        deadline: float,
        target_seg: SegmentRecord | None,
    ) -> None:
        loop = asyncio.get_running_loop()

        def check() -> None:
            q.ensure_ask_current(epoch)
            # A synchronous result or a swallowed cancellation can bypass
            # timeout_at(). In particular, never dispatch after late retrieval.
            if loop.time() >= deadline:
                raise TimeoutError

        in_search = False
        try:
            async with asyncio.timeout_at(deadline):
                check()
                meeting = self._meeting_repo.get_meeting(qa_record.meeting_id)
                if meeting is None:
                    return
                settings = self._settings_repo.get_settings()
                llm_provider = self._provider_registry.resolve_llm(settings, self._secret_store)

                search_query = (
                    f"{qa_record.question} {qa_record.selected_text}".strip()
                    if qa_record.selected_text
                    else qa_record.question
                )
                if self._kb_search_fn is not None:
                    check()
                    in_search = True
                    kb_result = await self._kb_search_fn(
                        search_query,
                        meeting.kb_ids if meeting.kb_ids else None,
                        meeting.title,
                        5,
                    )
                    check()
                    in_search = False
                else:
                    kb_result = ExplainKBSearchResult(hits=[], kb_empty=True)

                check()
                if self._meeting_repo.get_meeting(meeting.id) is None:
                    return
                local_mock = (llm_provider.is_mock or kb_result.is_mock or qa_record.is_mock
                              or meeting.source_mode in {"mock", "replay"})

                async def _emit_ask_delta(delta: str, is_mock: bool) -> None:
                    check()
                    await self._emit(
                        "ask.delta",
                        {
                            "ask_id": qa_record.ask_id,
                            "meeting_id": qa_record.meeting_id,
                            "delta": delta,
                            "is_mock": is_mock or kb_result.is_mock,
                            "citation_policy": "checked_v1",
                        },
                    )

                if not kb_result.hits:
                    text = NO_KB_CONTENT_EMPTY_MSG if kb_result.kb_empty else NO_KB_CONTENT_NO_HIT_MSG
                    generated = GeneratedAskAnswer(
                        answer_md=text, citations=[], model="", provider="local_rule", is_mock=local_mock
                    )
                    await _emit_ask_delta(text, local_mock)
                else:
                    prior_segments = self._explain_repo.list_prior_segments(meeting.id, limit=11)
                    if isinstance(llm_provider, OpenAICompatLLMProvider):
                        llm_provider = llm_provider.for_checked_stream()
                    generated = await stream_generate_ask_answer(
                        question=qa_record.question,
                        selected_text=qa_record.selected_text,
                        segment_text=target_seg.raw_text if target_seg is not None else None,
                        meeting_title=meeting.title,
                        prior_segments=prior_segments,
                        kb_result=kb_result,
                        llm_provider=llm_provider,
                        timeout_ms=self._explain_timeout_ms,
                        total_deadline=deadline,
                        on_delta=_emit_ask_delta,
                        on_usage_chars=self._usage_callback(meeting.id, llm_provider, q),
                    )

                check()
                saved_qa = self._explain_repo.complete_qa(
                    ask_id=qa_record.ask_id,
                    answer_md=generated.answer_md,
                    citations=generated.citations,
                    model=generated.model,
                    provider=generated.provider,
                    is_mock=generated.is_mock or kb_result.is_mock,
                )
                if saved_qa is None:
                    return
                self.verified_sources.remember(saved_qa, kb_result.hits, generated.verified_indices)
                await self._emit(
                    "ask.done",
                    {
                        "ask_id": qa_record.ask_id,
                        "meeting_id": qa_record.meeting_id,
                        "question": qa_record.question,
                        "selected_text": qa_record.selected_text,
                        "segment_id": qa_record.segment_id,
                        "answer_md": generated.answer_md,
                        "citations": [c.to_dict() for c in generated.citations],
                        "model": generated.model,
                        "provider": generated.provider,
                        "is_mock": saved_qa.is_mock,
                        "citation_policy": "checked_v1",
                    },
                )
        except asyncio.CancelledError:
            if not q.invalidated and q.ask_epoch == epoch:
                self._explain_repo.fail_qa(ask_id=qa_record.ask_id, error_message="本次追问已取消。")
            raise
        except Exception as exc:
            q.ensure_ask_current(epoch)
            details = {}
            if in_search:
                code, fault, message = _classify_kb_search_error(exc)
                details = {"source": "kb_search", "kb_fault_kind": fault}
                logger.warning(
                    "KB search failed during ask_id=%s code=%s kind=%s exc_type=%s",
                    qa_record.ask_id, code, fault, type(exc).__name__,
                )
            elif isinstance(exc, TimeoutError):
                code = ErrorCode.PROVIDER_TIMEOUT.value
                message = "追问处理超时，请稍后重试。已发送的请求可能产生费用。"
            else:
                code = exc.code.value if isinstance(exc, AppError) else ErrorCode.PROVIDER_UNREACHABLE.value
                message = _safe_failure(exc)
            if self._explain_repo.fail_qa(ask_id=qa_record.ask_id, error_message=message) is not None:
                await self._notify_ask_failure(
                    qa_record.meeting_id, qa_record.ask_id, code, message, **details,
                )

    def list_meeting_qas(self, meeting_id: str) -> list[MeetingQARecord]:
        self._require_meeting(meeting_id)
        return self._explain_repo.list_qas(meeting_id)

    async def shutdown(self) -> None:
        """Cancel all timers and running tasks cleanly during app shutdown."""
        self._shutting_down = True
        tasks = set(self._retiring)
        for meeting_id, q in list(self._queues.items()):
            self._cancel_asks(q, "服务已关闭，本次追问已取消。已发送的请求可能产生费用。")
            tasks.update(q.ask_tasks)
            q.pending.clear()
            if q.pause_timer_task:
                tasks.add(q.pause_timer_task)
            self._cancel_pause_timer(meeting_id)
            tasks.update(q.running_tasks)
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._queues.clear()
        self.verified_sources.clear()
