"""M5 V1.0 enhancement orchestration service (Contract 05 §§1-3).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.explain`,
  `app.domain.session_state`, or `app.api.*`.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.core.errors import CONFLICT_REASONS, AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.providers.base import LLMCompletionBudget
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import utc_now_iso
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRecord, MeetingRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.v1enh_repo import (
    ActionItemConflictError,
    ActionItemRecord,
    ActionItemValidationError,
    ActionItemWithMeetingRecord,
    ExportLimitExceededError,
    KBTermRecord,
    MeetingHistoryItem,
    MeetingNotFoundRepoError,
    MeetingSearchHit,
    MeetingUsageSummary,
    SummaryConflictError,
    SummaryRecord,
    TermConflictError,
    TotalUsageSummary,
    UsageRecord,
    UsageWriteSpec,
    V1EnhRepository,
)

from .action_items import (
    ACTION_ITEMS_MAX_DUE_CHARS,
    ACTION_ITEMS_MAX_OWNER_CHARS,
    ACTION_ITEMS_MAX_TITLE_CHARS,
    build_extraction_windows,
    build_merge_plan,
    compute_input_snapshot_digest,
    compute_input_snapshot_digest_from_conn,
    compute_request_digest,
    estimate_window_count,
    make_action_item_id,
    normalize_provider_name,
    parse_action_items_json_v1,
    reconcile_candidates,
    strip_unicode_whitespace,
    verify_window_candidate,
)
from .export import (
    ACTION_ITEMS_EXPORT_FORMATS,
    CSV_MEDIA_TYPE,
    DOCX_MEDIA_TYPE,
    HTML_MEDIA_TYPE,
    MARKDOWN_MEDIA_TYPE,
    SUMMARY_EXPORT_FORMATS,
    TEXT_PLAIN_MEDIA_TYPE,
    TRANSCRIPT_EXPORT_CHANNELS,
    TRANSCRIPT_EXPORT_FORMATS,
    VTT_MEDIA_TYPE,
    ExportArtifact,
    build_summary_export_filename,
    build_transcript_export_filename,
    render_action_items_csv,
    render_action_items_md,
    render_summary_docx,
    render_summary_html,
    render_transcript_md,
    render_transcript_srt,
    render_transcript_txt,
    render_transcript_vtt,
)
from .glossary import (
    MAX_ACTIVE_HOTWORDS,
    build_active_hotwords,
    extract_metadata_hotword_candidates,
    extract_terms_rule_based,
    extract_terms_with_llm,
)
from .summary import (
    DEFAULT_MAP_REDUCE_CHAR_THRESHOLD,
    DEFAULT_SUMMARY_TEMPLATE_ID,
    SummaryUsageTracker,
    generate_meeting_summary,
    get_summary_template,
)
from .summary_evidence import SummaryEvidenceFn
from .usage import (
    PRICING_UPDATED_AT,
    DailyUsageRange,
    ProviderUsageRange,
    UnitPriceRef,
    UsageKind,
    compute_llm_usage_spec,
    compute_usage_window,
    estimate_tokens,
    record_usage_entry,
    resolve_unit_price_ref,
)

ACTION_EXTRACT_LEASE_TTL_MS = 60_000
ACTION_EXTRACT_RENEW_INTERVAL_S = 20.0
ACTION_EXTRACT_MAX_LEASE_MS = 300_000
_VALID_ACTION_STATUS_FILTER = frozenset({"open", "done", "cancelled", "all"})
_VALID_ACTION_STATUS_WRITE = frozenset({"open", "done", "cancelled"})
_VALID_ACTION_PRIORITIES = frozenset({"high", "medium", "low"})
_VALID_REPLACE_MODES = frozenset({"keep_edited", "replace_all"})


def _make_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class TermExtractionResult:
    kb_id: str
    extracted_count: int
    skipped_count: int
    is_mock: bool
    items: list[KBTermRecord]


@dataclass(frozen=True)
class ActiveTermsResult:
    items: list[KBTermRecord]
    hotwords: list[str]


@dataclass(frozen=True)
class UsageSummaryResult:
    meeting: MeetingUsageSummary | None
    total: TotalUsageSummary


@dataclass(frozen=True)
class UsageWindowInfo:
    range: str
    start_iso: str | None
    end_iso: str
    tz_offset_minutes: int


@dataclass(frozen=True)
class ProviderUsageItemResult:
    kind: str
    provider: str
    model: str
    is_mock: bool
    record_count: int
    audio_s: float
    input_tokens: int
    output_tokens: int
    estimated_cost_cny: float
    unit_price_ref: UnitPriceRef


@dataclass(frozen=True)
class ProviderUsageTotalResult:
    record_count: int
    asr_duration_s: float
    llm_input_tokens: int
    llm_output_tokens: int
    embedding_tokens: int
    estimated_cost_cny: float
    has_mock_usage: bool


@dataclass(frozen=True)
class UsageByProviderResult:
    window: UsageWindowInfo
    pricing_updated_at: str
    items: list[ProviderUsageItemResult]
    total: ProviderUsageTotalResult


@dataclass(frozen=True)
class DailyUsageItemResult:
    date: str
    asr_audio_s: float
    llm_input_tokens: int
    llm_output_tokens: int
    embedding_tokens: int
    estimated_cost_cny: float
    has_mock_usage: bool


@dataclass(frozen=True)
class UsageDailyResult:
    window: UsageWindowInfo
    days: list[DailyUsageItemResult]


@dataclass(frozen=True)
class ActionItemsExtractResult:
    meeting_id: str
    action_revision: int
    outcome: str
    extracted_count: int
    kept_count: int
    is_mock: bool
    items: list[ActionItemRecord]


class V1EnhService:
    """Coordinates M5 post-meeting summary, history search, glossary/hotwords, and local usage."""

    def __init__(
        self,
        *,
        v1enh_repo: V1EnhRepository,
        meeting_repo: MeetingRepository,
        explain_repo: ExplainRepository,
        kb_repo: KBRepository,
        settings_repo: SettingsRepository,
        secret_store: InMemorySecretStore,
        provider_registry: ProviderRegistry,
        is_meeting_active_fn: Callable[[str], bool] | None = None,
        summary_evidence_fn: SummaryEvidenceFn | None = None,
        on_meeting_deleted: Callable[[str], None] | None = None,
        map_reduce_threshold: int = DEFAULT_MAP_REDUCE_CHAR_THRESHOLD,
        owner_instance_id: str | None = None,
        is_instance_alive_fn: Callable[[str], bool] | None = None,
        extract_lease_ttl_ms: int = ACTION_EXTRACT_LEASE_TTL_MS,
        extract_renew_interval_s: float = ACTION_EXTRACT_RENEW_INTERVAL_S,
    ) -> None:
        self._repo = v1enh_repo
        self._meeting_repo = meeting_repo
        self._explain_repo = explain_repo
        self._kb_repo = kb_repo
        self._settings_repo = settings_repo
        self._secret_store = secret_store
        self._provider_registry = provider_registry
        self._is_meeting_active_fn = is_meeting_active_fn
        self._summary_evidence_fn = summary_evidence_fn
        self._on_meeting_deleted = on_meeting_deleted
        self._map_reduce_threshold = max(100, int(map_reduce_threshold))
        # Wave 22 (CCR-024 G1-07): same-meeting, same-intent summary requests share one in-flight task.
        self._summary_inflight: dict[str, tuple[tuple[str, bool, int], asyncio.Task[SummaryRecord]]] = {}
        # Wave 22 (CCR-024 §3.4 / NEW-B-01): instance-scoped single-flight extract tasks.
        self._owner_instance_id = owner_instance_id or f"inst_{uuid.uuid4().hex}"
        self._is_instance_alive_fn = is_instance_alive_fn
        self._extract_lease_ttl_ms = max(1_000, int(extract_lease_ttl_ms))
        self._extract_renew_interval_s = max(0.05, float(extract_renew_interval_s))
        self._action_extract_inflight: dict[str, tuple[str, asyncio.Task[ActionItemsExtractResult]]] = {}

    def set_map_reduce_threshold(self, threshold: int) -> None:
        """Adjust Map-Reduce character threshold (useful for tests)."""
        self._map_reduce_threshold = max(100, int(threshold))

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

    def _require_kb(self, kb_id: str) -> None:
        kb = self._kb_repo.get_kb(kb_id)
        if kb is None:
            raise AppError(
                code=ErrorCode.KB_NOT_FOUND,
                status_code=404,
                message=f"Knowledge base {kb_id!r} not found",
                details={"kb_id": kb_id},
            )

    def _ensure_meeting_ended(self, meeting: MeetingRecord) -> None:
        """Reject summary generation while a meeting is still active/paused (R4).

        Prevents caching an incomplete in-meeting snapshot as the final summary and
        prevents sharing an active-phase in-flight task with post-end requests.
        Whether in-meeting uncached drafts should exist is a D1 decision (BLOCKED).
        """
        is_active = bool(
            self._is_meeting_active_fn is not None and self._is_meeting_active_fn(meeting.id)
        )
        if meeting.status != "ended" or is_active:
            raise AppError(
                code=ErrorCode.MEETING_ALREADY_ACTIVE,
                status_code=409,
                message="会议尚未结束，请等待结束确认后再生成纪要",
                details={"meeting_id": meeting.id, "status": meeting.status},
            )

    # ------------------------------------------------------------------
    # 3.1 Post-Meeting Summary & Markdown Export
    # ------------------------------------------------------------------

    async def generate_summary(
        self,
        meeting_id: str,
        *,
        force_regenerate: bool = False,
        template_id: str | None = None,
        expected_revision: int | None = None,
        confirm_overwrite: bool = False,
    ) -> SummaryRecord:
        """Generate (or fetch) a meeting summary under the Wave 22 single-version CAS state machine."""
        if template_id is not None:
            get_summary_template(template_id)
        if expected_revision is not None:
            if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="expected_revision must be a non-negative integer",
                    details={},
                )

        meeting = self._require_meeting(meeting_id)
        self._ensure_meeting_ended(meeting)

        existing = self._repo.get_summary(meeting_id)
        if existing is not None and not force_regenerate:
            # Cache-first: return real template_id & revision with zero LLM call,
            # never joining an in-flight regeneration (even if another valid template_id was passed).
            return existing

        if existing is None:
            if expected_revision is not None and expected_revision > 0:
                raise AppError(
                    code=ErrorCode.SUMMARY_CONFLICT,
                    status_code=409,
                    message="Summary does not exist yet for the requested revision",
                    details={"reason": "stale_revision", "current_revision": 0},
                )
            target_template_id = template_id or DEFAULT_SUMMARY_TEMPLATE_ID
            cas_expected_rev = 0
        else:
            if expected_revision is None or expected_revision < 1 or confirm_overwrite is not True:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Overwriting an existing summary requires expected_revision and confirm_overwrite=true",
                    details={},
                )
            if expected_revision != existing.revision:
                raise AppError(
                    code=ErrorCode.SUMMARY_CONFLICT,
                    status_code=409,
                    message="Summary revision conflict; reload before regenerating",
                    details={"reason": "stale_revision", "current_revision": existing.revision},
                )
            target_template_id = template_id or existing.template_id
            cas_expected_rev = expected_revision

        intent_key = (target_template_id, bool(force_regenerate), cas_expected_rev)
        inflight = self._summary_inflight.get(meeting_id)
        if inflight is not None and not inflight[1].done():
            if inflight[0] == intent_key:
                return await asyncio.shield(inflight[1])
            raise AppError(
                code=ErrorCode.SUMMARY_CONFLICT,
                status_code=409,
                message="Another summary generation is already running for this meeting",
                details={"reason": "inflight_conflict"},
            )

        task = asyncio.create_task(
            self._generate_summary_impl(
                meeting_id,
                target_template_id=target_template_id,
                cas_expected_rev=cas_expected_rev,
            )
        )
        self._summary_inflight[meeting_id] = (intent_key, task)

        def _cleanup(done_task: asyncio.Task[SummaryRecord]) -> None:
            current = self._summary_inflight.get(meeting_id)
            if current is not None and current[1] is done_task:
                self._summary_inflight.pop(meeting_id, None)
            if not done_task.cancelled():
                _ = done_task.exception()

        task.add_done_callback(_cleanup)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if self._meeting_repo.get_meeting(meeting_id) is None:
                raise AppError(
                    code=ErrorCode.MEETING_NOT_FOUND,
                    status_code=404,
                    message=f"Meeting {meeting_id!r} not found",
                    details={"meeting_id": meeting_id},
                ) from None
            raise

    async def _generate_summary_impl(
        self,
        meeting_id: str,
        *,
        target_template_id: str,
        cas_expected_rev: int,
    ) -> SummaryRecord:
        meeting = self._require_meeting(meeting_id)
        self._ensure_meeting_ended(meeting)

        utterances = self._meeting_repo.list_utterances(meeting_id)
        segments = self._explain_repo.list_segments(meeting_id)
        qas = self._explain_repo.list_qas(meeting_id)

        settings = self._settings_repo.get_settings()
        llm_provider = self._provider_registry.resolve_llm(settings, self._secret_store)
        if isinstance(llm_provider, OpenAICompatLLMProvider):
            llm_provider = llm_provider.for_checked_stream()
        norm_provider = normalize_provider_name(llm_provider.provider_name)
        model_name = llm_provider.model_name
        is_mock = bool(llm_provider.is_mock)
        run_id = uuid.uuid4().hex
        usage_tracker = SummaryUsageTracker()

        def _owns_generation() -> bool:
            # Deletion evicts the leader before cancelling it. A provider
            # that returns late must not touch a new meeting with the same ID.
            entry = self._summary_inflight.get(meeting_id)
            return entry is not None and entry[1] is asyncio.current_task()

        def _build_usage_spec() -> UsageWriteSpec | None:
            if not usage_tracker.consumed_any:
                return None
            return compute_llm_usage_spec(
                run_id=run_id,
                meeting_id=meeting_id,
                provider=norm_provider,
                model=model_name,
                is_mock=is_mock,
                input_tokens=usage_tracker.input_tokens,
                output_tokens=usage_tracker.output_tokens,
            )

        def _settle_partial_usage() -> None:
            spec = _build_usage_spec()
            if spec is not None:
                try:
                    self._repo.record_usage_if_meeting_exists(spec)
                except Exception:
                    pass

        try:
            generated = await generate_meeting_summary(
                meeting=meeting,
                utterances=utterances,
                segments=segments,
                qas=qas,
                llm_provider=llm_provider,
                template_id=target_template_id,
                map_reduce_threshold=self._map_reduce_threshold,
                usage_tracker=usage_tracker,
                summary_evidence_fn=self._summary_evidence_fn,
            )

            # Re-verify meeting still exists (404 zero usage) and is still ended (409 settle usage).
            refreshed = self._meeting_repo.get_meeting(meeting_id)
            if not _owns_generation() or refreshed is None:
                raise AppError(
                    code=ErrorCode.MEETING_NOT_FOUND,
                    status_code=404,
                    message=f"Meeting {meeting_id!r} not found",
                    details={"meeting_id": meeting_id},
                )
            is_active = bool(
                self._is_meeting_active_fn is not None and self._is_meeting_active_fn(meeting_id)
            )
            if refreshed.status != "ended" or is_active:
                raise AppError(
                    code=ErrorCode.MEETING_ALREADY_ACTIVE,
                    status_code=409,
                    message="会议尚未结束，请等待结束确认后再生成纪要",
                    details={"meeting_id": meeting_id, "status": refreshed.status},
                )

            usage_spec = compute_llm_usage_spec(
                run_id=run_id,
                meeting_id=meeting_id,
                provider=normalize_provider_name(generated.provider),
                model=generated.model,
                is_mock=generated.is_mock,
                input_tokens=generated.input_tokens,
                output_tokens=generated.output_tokens,
            )
            try:
                saved = self._repo.upsert_summary_cas(
                    meeting_id=meeting_id,
                    content_md=generated.content_md,
                    template_id=target_template_id,
                    model=generated.model,
                    provider=generated.provider,
                    is_mock=generated.is_mock,
                    used_map_reduce=generated.used_map_reduce,
                    expected_revision=(None if cas_expected_rev == 0 else cas_expected_rev),
                    usage_spec=usage_spec,
                )
            except MeetingNotFoundRepoError as exc:
                raise AppError(
                    code=ErrorCode.MEETING_NOT_FOUND,
                    status_code=404,
                    message=f"Meeting {meeting_id!r} not found",
                    details={"meeting_id": meeting_id},
                ) from exc
            except SummaryConflictError as exc:
                raise AppError(
                    code=ErrorCode.SUMMARY_CONFLICT,
                    status_code=409,
                    message="Summary revision conflict; reload before saving",
                    details={
                        "reason": exc.reason,
                        "current_revision": exc.current_revision,
                    },
                ) from exc
            return saved
        except (asyncio.CancelledError, Exception) as exc:
            # A meeting deletion also invalidates its proof. Preserve the existing
            # deletion response even if cancellation became a partial result.
            if not _owns_generation() or (
                isinstance(exc, AppError) and exc.details.get("stage") == "summary_evidence"
                and self._meeting_repo.get_meeting(meeting_id) is None
            ):
                raise AppError(
                    code=ErrorCode.MEETING_NOT_FOUND,
                    status_code=404,
                    message="会议已删除",
                ) from None
            _settle_partial_usage()
            raise

    def get_summary(self, meeting_id: str) -> SummaryRecord:
        self._require_meeting(meeting_id)
        summary = self._repo.get_summary(meeting_id)
        if summary is None:
            raise AppError(
                code=ErrorCode.SUMMARY_NOT_FOUND,
                status_code=404,
                message=f"Summary not generated yet for meeting {meeting_id!r}",
                details={"meeting_id": meeting_id},
            )
        return summary

    def update_summary(
        self,
        meeting_id: str,
        *,
        content_md: str,
        expected_revision: int,
    ) -> SummaryRecord:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 1:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="expected_revision must be a positive integer",
                details={},
            )
        self._require_meeting(meeting_id)
        cleaned = content_md.strip()
        if not cleaned:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Summary content_md must not be empty",
                details={},
            )
        try:
            updated = self._repo.update_summary_content_cas(
                meeting_id,
                content_md,
                expected_revision=expected_revision,
            )
        except SummaryConflictError as exc:
            raise AppError(
                code=ErrorCode.SUMMARY_CONFLICT,
                status_code=409,
                message="Summary revision conflict; reload before saving",
                details={
                    "reason": exc.reason,
                    "current_revision": exc.current_revision,
                },
            ) from exc
        if updated is None:
            raise AppError(
                code=ErrorCode.SUMMARY_NOT_FOUND,
                status_code=404,
                message=f"Summary not generated yet for meeting {meeting_id!r}",
                details={"meeting_id": meeting_id},
            )
        return updated

    def export_summary(self, meeting_id: str, *, format: str = "md") -> ExportArtifact:
        """Return a downloadable summary artifact (`md` default; `docx` / `html` per 20 号裁决)."""
        normalized = (format or "").strip().lower()
        if normalized not in SUMMARY_EXPORT_FORMATS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                message=(
                    f"Unsupported summary export format {format!r}; "
                    f"expected one of {', '.join(SUMMARY_EXPORT_FORMATS)}"
                ),
                details={"format": format, "supported": list(SUMMARY_EXPORT_FORMATS)},
            )
        meeting = self._require_meeting(meeting_id)
        summary = self._repo.get_summary(meeting_id)
        if summary is None:
            raise AppError(
                code=ErrorCode.SUMMARY_NOT_FOUND,
                status_code=404,
                message=f"Summary not generated yet for meeting {meeting_id!r}",
                details={"meeting_id": meeting_id},
            )
        if normalized == "docx":
            return ExportArtifact(
                filename=build_summary_export_filename(meeting.title, meeting.id, ".docx"),
                content=render_summary_docx(summary.content_md, title=meeting.title),
                media_type=DOCX_MEDIA_TYPE,
            )
        if normalized == "html":
            return ExportArtifact(
                filename=build_summary_export_filename(meeting.title, meeting.id, ".html"),
                content=render_summary_html(summary.content_md, title=meeting.title).encode("utf-8"),
                media_type=HTML_MEDIA_TYPE,
            )
        return ExportArtifact(
            filename=build_summary_export_filename(meeting.title, meeting.id, ".md"),
            content=summary.content_md.encode("utf-8"),
            media_type=MARKDOWN_MEDIA_TYPE,
        )

    def export_transcript(
        self,
        meeting_id: str,
        *,
        format: str,
        channel: str = "all",
    ) -> ExportArtifact:
        """Return a downloadable transcript artifact (`srt` / `vtt` / `txt` / `md`).

        One subtitle cue per utterance; `channel` filters `loopback` / `mic` (`all` by default).
        """
        normalized_format = (format or "").strip().lower()
        if normalized_format not in TRANSCRIPT_EXPORT_FORMATS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                message=(
                    f"Unsupported transcript export format {format!r}; "
                    f"expected one of {', '.join(TRANSCRIPT_EXPORT_FORMATS)}"
                ),
                details={"format": format, "supported": list(TRANSCRIPT_EXPORT_FORMATS)},
            )
        normalized_channel = (channel or "all").strip().lower()
        if normalized_channel not in TRANSCRIPT_EXPORT_CHANNELS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                message=(
                    f"Unsupported transcript export channel {channel!r}; "
                    f"expected one of {', '.join(TRANSCRIPT_EXPORT_CHANNELS)}"
                ),
                details={"channel": channel, "supported": list(TRANSCRIPT_EXPORT_CHANNELS)},
            )

        meeting = self._require_meeting(meeting_id)
        utterances = self._meeting_repo.list_utterances(meeting_id)
        if normalized_channel != "all":
            utterances = [u for u in utterances if u.channel == normalized_channel]
        if not utterances:
            raise AppError(
                code=ErrorCode.TRANSCRIPT_NOT_FOUND,
                status_code=404,
                message=f"No transcript utterances to export for meeting {meeting_id!r}",
                details={"meeting_id": meeting_id, "channel": normalized_channel},
            )

        filename = build_transcript_export_filename(
            meeting.title,
            meeting.id,
            f".{normalized_format}",
        )
        if normalized_format == "srt":
            rendered = render_transcript_srt(utterances)
            media_type = TEXT_PLAIN_MEDIA_TYPE
        elif normalized_format == "vtt":
            rendered = render_transcript_vtt(utterances)
            media_type = VTT_MEDIA_TYPE
        elif normalized_format == "txt":
            rendered = render_transcript_txt(utterances)
            media_type = TEXT_PLAIN_MEDIA_TYPE
        else:
            rendered = render_transcript_md(meeting.title, utterances)
            media_type = TEXT_PLAIN_MEDIA_TYPE
        return ExportArtifact(
            filename=filename,
            content=rendered.encode("utf-8"),
            media_type=media_type,
        )

    # ------------------------------------------------------------------
    # 3.2 History Meetings, Full-Text Search & Cascade Delete
    # ------------------------------------------------------------------

    def list_meetings(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MeetingHistoryItem], int]:
        return self._repo.list_meetings(limit=limit, offset=offset)

    def search_meetings(self, query: str, *, limit: int = 30) -> list[MeetingSearchHit]:
        cleaned = query.strip()
        if not cleaned:
            return []
        return self._repo.search_meetings(cleaned, limit=limit)

    def delete_meeting(self, meeting_id: str) -> None:
        meeting = self._require_meeting(meeting_id)
        is_active_runtime = (
            self._is_meeting_active_fn(meeting_id)
            if self._is_meeting_active_fn is not None
            else False
        )
        if meeting.status in ("active", "paused") or is_active_runtime:
            raise AppError(
                code=ErrorCode.MEETING_ALREADY_ACTIVE,
                status_code=409,
                message="Cannot delete an active or paused meeting; stop it first",
                details={"meeting_id": meeting_id, "status": meeting.status},
            )
        deleted = self._repo.delete_meeting_cascade(meeting_id)
        if not deleted:
            raise AppError(
                code=ErrorCode.MEETING_NOT_FOUND,
                status_code=404,
                message=f"Meeting {meeting_id!r} not found",
                details={"meeting_id": meeting_id},
            )
        # Synchronous with the successful cascade on the application loop.
        # No worker gets another turn between the commit and invalidation.
        if self._on_meeting_deleted is not None:
            self._on_meeting_deleted(meeting_id)
        inflight = self._action_extract_inflight.pop(meeting_id, None)
        if inflight is not None and not inflight[1].done():
            inflight[1].cancel()
        sum_inflight = self._summary_inflight.pop(meeting_id, None)
        if sum_inflight is not None and not sum_inflight[1].done():
            sum_inflight[1].cancel()

    # ------------------------------------------------------------------
    # 3.3 Glossary Terms & Active Hotwords
    # ------------------------------------------------------------------

    def list_kb_terms(self, kb_id: str) -> list[KBTermRecord]:
        self._require_kb(kb_id)
        return self._repo.list_terms(kb_id)

    def create_kb_term(
        self,
        kb_id: str,
        *,
        term: str,
        definition: str,
        source_chunk_id: str | None = None,
    ) -> KBTermRecord:
        self._require_kb(kb_id)
        cleaned_term = term.strip()
        if not cleaned_term:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Term must not be empty",
            )

        src_doc_id: str | None = None
        src_doc_name = ""
        src_heading_path = ""
        cleaned_chunk_id = source_chunk_id.strip() if source_chunk_id and source_chunk_id.strip() else None
        if cleaned_chunk_id is not None:
            meta = self._repo.get_chunk_source_meta(cleaned_chunk_id)
            if meta is not None:
                _, src_doc_id, src_doc_name, src_heading_path = meta

        try:
            return self._repo.create_term(
                term_id=_make_id("trm"),
                kb_id=kb_id,
                term=cleaned_term,
                definition=definition,
                source_chunk_id=cleaned_chunk_id,
                source_doc_id=src_doc_id,
                source_doc_name=src_doc_name,
                source_heading_path=src_heading_path,
            )
        except TermConflictError as exc:
            raise AppError(
                code=ErrorCode.TERM_CONFLICT,
                status_code=409,
                message=f"Term {cleaned_term!r} already exists in knowledge base {kb_id!r}",
                details={"kb_id": kb_id, "term": cleaned_term},
            ) from exc

    def update_term(
        self,
        term_id: str,
        *,
        term: str | None = None,
        definition: str | None = None,
    ) -> KBTermRecord:
        cleaned_term: str | None = None
        if term is not None:
            cleaned_term = term.strip()
            if not cleaned_term:
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Term must not be empty",
                )
        try:
            updated = self._repo.update_term(
                term_id,
                term=cleaned_term,
                definition=definition,
            )
        except TermConflictError as exc:
            raise AppError(
                code=ErrorCode.TERM_CONFLICT,
                status_code=409,
                message=f"Term {exc.term!r} already exists in knowledge base {exc.kb_id!r}",
                details={"kb_id": exc.kb_id, "term": exc.term},
            ) from exc

        if updated is None:
            raise AppError(
                code=ErrorCode.TERM_NOT_FOUND,
                status_code=404,
                message=f"Term {term_id!r} not found",
                details={"term_id": term_id},
            )
        return updated

    def delete_term(self, term_id: str) -> None:
        deleted = self._repo.delete_term(term_id)
        if not deleted:
            raise AppError(
                code=ErrorCode.TERM_NOT_FOUND,
                status_code=404,
                message=f"Term {term_id!r} not found",
                details={"term_id": term_id},
            )

    async def extract_kb_terms(self, kb_id: str) -> TermExtractionResult:
        self._require_kb(kb_id)
        chunks = self._kb_repo.list_searchable_chunks([kb_id])
        settings = self._settings_repo.get_settings()
        llm_provider = self._provider_registry.resolve_llm(settings, self._secret_store)

        if not chunks:
            return TermExtractionResult(
                kb_id=kb_id,
                extracted_count=0,
                skipped_count=0,
                is_mock=llm_provider.is_mock,
                items=self._repo.list_terms(kb_id),
            )

        if llm_provider.is_mock:
            candidates = extract_terms_rule_based(chunks)
            is_mock = True
        else:
            candidates, in_tok, out_tok = await extract_terms_with_llm(chunks, llm_provider)
            is_mock = False
            self.record_usage(
                meeting_id=None,
                kind="llm",
                provider=llm_provider.provider_name,
                model=llm_provider.model_name,
                is_mock=False,
                input_tokens=in_tok,
                output_tokens=out_tok,
            )

        extracted_count = 0
        skipped_count = 0
        for cand in candidates:
            try:
                self._repo.create_term(
                    term_id=_make_id("trm"),
                    kb_id=kb_id,
                    term=cand.term,
                    definition=cand.definition,
                    source_chunk_id=cand.source_chunk_id,
                    source_doc_id=cand.source_doc_id,
                    source_doc_name=cand.source_doc_name,
                    source_heading_path=cand.source_heading_path,
                )
                extracted_count += 1
            except TermConflictError:
                skipped_count += 1

        all_items = self._repo.list_terms(kb_id)
        return TermExtractionResult(
            kb_id=kb_id,
            extracted_count=extracted_count,
            skipped_count=skipped_count,
            is_mock=is_mock,
            items=all_items,
        )

    def get_active_terms(
        self,
        kb_ids: Sequence[str] | None = None,
    ) -> ActiveTermsResult:
        items = self._repo.list_active_terms(kb_ids)
        hotwords = build_active_hotwords([item.term for item in items], limit=MAX_ACTIVE_HOTWORDS)
        return ActiveTermsResult(items=items, hotwords=hotwords)

    def get_active_hotwords_for_asr(
        self,
        kb_ids: Sequence[str] | None = None,
        meeting_title: str | None = None,
    ) -> list[str]:
        """Aggregate up to 100 session hotwords (glossary -> meeting title -> KB doc/heading titles).

        Privacy redline (OD-013 / CCR-005): strictly metadata-only; NEVER reads chunk/doc body content.
        """
        tier1_glossary = [item.term for item in self._repo.list_active_terms(kb_ids)]

        enabled_kb_map = {kb.id: kb for kb in self._kb_repo.list_kbs() if kb.enabled}
        if kb_ids:
            target_kb_ids = [kid for kid in kb_ids if kid in enabled_kb_map]
        else:
            target_kb_ids = list(enabled_kb_map.keys())

        doc_filenames: list[str] = []
        for kid in target_kb_ids:
            for doc in self._kb_repo.list_documents(kid):
                if doc.enabled and doc.status == "ready":
                    doc_filenames.append(doc.filename)

        heading_paths: list[str] = []
        if target_kb_ids:
            for chunk_meta in self._kb_repo.list_searchable_chunks(target_kb_ids):
                if chunk_meta.heading_path:
                    heading_paths.append(chunk_meta.heading_path)

        tier2_and_3 = extract_metadata_hotword_candidates(
            meeting_title=meeting_title,
            doc_filenames=doc_filenames,
            heading_paths=heading_paths,
        )
        return build_active_hotwords([*tier1_glossary, *tier2_and_3], limit=MAX_ACTIVE_HOTWORDS)

    # ------------------------------------------------------------------
    # 3.4 Local Usage & Cost Estimation
    # ------------------------------------------------------------------

    def record_usage(
        self,
        *,
        meeting_id: str | None,
        kind: UsageKind,
        provider: str,
        model: str,
        is_mock: bool,
        audio_ms: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> UsageRecord:
        return record_usage_entry(
            self._repo,
            meeting_id=meeting_id,
            kind=kind,
            provider=provider,
            model=model,
            is_mock=is_mock,
            audio_ms=audio_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def get_usage_summary(self, *, meeting_id: str | None = None) -> UsageSummaryResult:
        meeting_summary: MeetingUsageSummary | None = None
        if meeting_id is not None and meeting_id.strip():
            cleaned_id = meeting_id.strip()
            self._require_meeting(cleaned_id)
            meeting_summary = self._repo.get_meeting_usage_summary(cleaned_id)
        total_summary = self._repo.get_total_usage_summary()
        return UsageSummaryResult(meeting=meeting_summary, total=total_summary)

    def get_usage_by_provider(
        self,
        *,
        range_key: ProviderUsageRange = "30d",
        tz_offset_minutes: int = 0,
        include_mock: bool = False,
        now_utc: datetime | None = None,
    ) -> UsageByProviderResult:
        start_iso, end_iso, _ = compute_usage_window(
            range_key=range_key,
            tz_offset_minutes=tz_offset_minutes,
            now_utc=now_utc,
        )
        rows = self._repo.get_usage_by_provider(
            start_iso=start_iso,
            end_iso=end_iso,
            include_mock=include_mock,
        )
        items: list[ProviderUsageItemResult] = []
        total_records = 0
        total_asr_ms = 0
        total_llm_in = 0
        total_llm_out = 0
        total_emb = 0
        total_cost = 0.0
        has_mock = False

        for row in rows:
            price_ref = resolve_unit_price_ref(
                kind=row.kind,
                provider=row.provider,
                model=row.model,
                is_mock=row.is_mock,
            )
            items.append(
                ProviderUsageItemResult(
                    kind=row.kind,
                    provider=row.provider,
                    model=row.model,
                    is_mock=row.is_mock,
                    record_count=row.record_count,
                    audio_s=round(row.audio_ms / 1000.0, 2),
                    input_tokens=row.input_tokens,
                    output_tokens=row.output_tokens,
                    estimated_cost_cny=row.estimated_cost_cny,
                    unit_price_ref=price_ref,
                )
            )
            total_records += row.record_count
            if row.kind == "asr":
                total_asr_ms += row.audio_ms
            elif row.kind == "llm":
                total_llm_in += row.input_tokens
                total_llm_out += row.output_tokens
            elif row.kind == "embedding":
                total_emb += row.input_tokens + row.output_tokens
            if row.is_mock:
                has_mock = True
            else:
                total_cost += row.estimated_cost_cny

        return UsageByProviderResult(
            window=UsageWindowInfo(
                range=range_key,
                start_iso=start_iso,
                end_iso=end_iso,
                tz_offset_minutes=int(tz_offset_minutes),
            ),
            pricing_updated_at=PRICING_UPDATED_AT,
            items=items,
            total=ProviderUsageTotalResult(
                record_count=total_records,
                asr_duration_s=round(total_asr_ms / 1000.0, 2),
                llm_input_tokens=total_llm_in,
                llm_output_tokens=total_llm_out,
                embedding_tokens=total_emb,
                estimated_cost_cny=round(total_cost, 6),
                has_mock_usage=has_mock,
            ),
        )

    def get_daily_usage(
        self,
        *,
        range_key: DailyUsageRange = "7d",
        tz_offset_minutes: int = 0,
        include_mock: bool = False,
        now_utc: datetime | None = None,
    ) -> UsageDailyResult:
        start_iso, end_iso, local_dates = compute_usage_window(
            range_key=range_key,
            tz_offset_minutes=tz_offset_minutes,
            now_utc=now_utc,
        )
        assert start_iso is not None
        bucket_map = self._repo.get_daily_usage_rows(
            start_iso=start_iso,
            end_iso=end_iso,
            tz_offset_minutes=tz_offset_minutes,
            include_mock=include_mock,
        )
        days: list[DailyUsageItemResult] = []
        for date_str in local_dates:
            row = bucket_map.get(date_str)
            if row is None:
                days.append(
                    DailyUsageItemResult(
                        date=date_str,
                        asr_audio_s=0.0,
                        llm_input_tokens=0,
                        llm_output_tokens=0,
                        embedding_tokens=0,
                        estimated_cost_cny=0.0,
                        has_mock_usage=False,
                    )
                )
            else:
                days.append(
                    DailyUsageItemResult(
                        date=date_str,
                        asr_audio_s=round(row.asr_audio_ms / 1000.0, 2),
                        llm_input_tokens=row.llm_input_tokens,
                        llm_output_tokens=row.llm_output_tokens,
                        embedding_tokens=row.embedding_tokens,
                        estimated_cost_cny=row.estimated_cost_cny,
                        has_mock_usage=row.has_mock_usage,
                    )
                )

        return UsageDailyResult(
            window=UsageWindowInfo(
                range=range_key,
                start_iso=start_iso,
                end_iso=end_iso,
                tz_offset_minutes=int(tz_offset_minutes),
            ),
            days=days,
        )

    # ------------------------------------------------------------------
    # Wave 22 Structured Action Items (CCR-024 §3–§4)
    # ------------------------------------------------------------------

    @staticmethod
    def _map_action_repo_error(exc: Exception, *, meeting_id: str | None = None) -> AppError:
        if isinstance(exc, MeetingNotFoundRepoError):
            return AppError(
                code=ErrorCode.MEETING_NOT_FOUND,
                status_code=404,
                message="Meeting not found",
                details={"meeting_id": meeting_id} if meeting_id else {},
            )
        if isinstance(exc, ActionItemConflictError):
            if exc.meeting_active:
                return AppError(
                    code=ErrorCode.MEETING_ALREADY_ACTIVE,
                    status_code=409,
                    message="会议尚未结束或正在进行，请先结束会议",
                    details={"reason": "policy_conflict"},
                )
            reason = exc.reason if exc.reason in CONFLICT_REASONS else "policy_conflict"
            details: dict[str, object] = {"reason": reason}
            if exc.current_revision is not None:
                details["current_revision"] = exc.current_revision
            return AppError(
                code=ErrorCode.ACTION_ITEM_CONFLICT,
                status_code=409,
                message="Action item conflict",
                details=details,
            )
        if isinstance(exc, ActionItemValidationError):
            return AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Action item validation failed",
                details={},
            )
        raise exc

    def _validate_request_uuid(self, request_id: str) -> str:
        cleaned = strip_unicode_whitespace(request_id)
        try:
            parsed = uuid.UUID(cleaned)
        except (ValueError, AttributeError) as exc:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Invalid request_id format",
                details={},
            ) from exc
        return str(parsed)

    def list_meeting_action_items(self, meeting_id: str) -> tuple[int, list[ActionItemRecord]]:
        try:
            return self._repo.list_meeting_action_items(meeting_id)
        except MeetingNotFoundRepoError as exc:
            raise self._map_action_repo_error(exc, meeting_id=meeting_id) from exc

    def list_action_items(
        self,
        *,
        meeting_id: str | None = None,
        status: str = "open",
        owner: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ActionItemWithMeetingRecord], int]:
        norm_status = strip_unicode_whitespace(status).lower() or "open"
        if norm_status not in _VALID_ACTION_STATUS_FILTER:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Invalid status filter",
                details={},
            )
        clean_owner = strip_unicode_whitespace(owner) if owner is not None else None
        if clean_owner is not None and len(clean_owner) > ACTION_ITEMS_MAX_OWNER_CHARS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Owner filter exceeds maximum length",
                details={},
            )
        clean_q = strip_unicode_whitespace(q) if q is not None else None
        if clean_q is not None and len(clean_q) > ACTION_ITEMS_MAX_TITLE_CHARS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Query filter exceeds maximum length",
                details={},
            )
        if not (1 <= int(limit) <= 200) or int(offset) < 0:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Invalid pagination parameters",
                details={},
            )
        clean_mid = strip_unicode_whitespace(meeting_id) if meeting_id is not None else None
        return self._repo.list_action_items_filtered(
            meeting_id=clean_mid or None,
            status=norm_status,
            owner=clean_owner or None,
            q=clean_q or None,
            limit=int(limit),
            offset=int(offset),
        )

    def export_action_items(
        self,
        *,
        format: str = "md",
        meeting_id: str | None = None,
        status: str = "open",
        owner: str | None = None,
        q: str | None = None,
    ) -> ExportArtifact:
        """Export all matching action items locally (`md`/`csv`, zero input echo on 400/422)."""
        norm_format = strip_unicode_whitespace(format).lower()
        if norm_format not in ACTION_ITEMS_EXPORT_FORMATS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                message="Unsupported action-items export format",
                details={"supported": list(ACTION_ITEMS_EXPORT_FORMATS)},
            )
        norm_status = strip_unicode_whitespace(status).lower() or "open"
        if norm_status not in _VALID_ACTION_STATUS_FILTER:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Invalid status filter",
                details={},
            )
        clean_owner = strip_unicode_whitespace(owner) if owner is not None else None
        if clean_owner is not None and len(clean_owner) > ACTION_ITEMS_MAX_OWNER_CHARS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Owner filter exceeds maximum length",
                details={},
            )
        clean_q = strip_unicode_whitespace(q) if q is not None else None
        if clean_q is not None and len(clean_q) > ACTION_ITEMS_MAX_TITLE_CHARS:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Query filter exceeds maximum length",
                details={},
            )
        clean_mid = strip_unicode_whitespace(meeting_id) if meeting_id is not None else None
        try:
            records = self._repo.export_action_items_filtered(
                meeting_id=clean_mid or None,
                status=norm_status,
                owner=clean_owner or None,
                q=clean_q or None,
            )
        except ExportLimitExceededError as exc:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Matching action items exceed export limit (10,000 rows); narrow your filters",
                details={},
            ) from exc

        if norm_format == "csv":
            return ExportArtifact(
                filename="待办.csv",
                content=render_action_items_csv(records),
                media_type=CSV_MEDIA_TYPE,
            )
        return ExportArtifact(
            filename="待办.md",
            content=render_action_items_md(records).encode("utf-8"),
            media_type=MARKDOWN_MEDIA_TYPE,
        )

    def create_action_item(
        self,
        meeting_id: str,
        *,
        request_id: str,
        expected_revision: int,
        title: str,
        owner_name: str = "",
        owner_speaker_id: str | None = None,
        due_text: str = "",
        priority: str = "medium",
        source_utterance_id: str | None = None,
    ) -> ActionItemRecord:
        norm_req_id = self._validate_request_uuid(request_id)
        if expected_revision < 0:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid expected_revision")
        clean_title = strip_unicode_whitespace(title)
        if not (1 <= len(clean_title) <= ACTION_ITEMS_MAX_TITLE_CHARS):
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid title length")
        clean_owner = strip_unicode_whitespace(owner_name)
        if len(clean_owner) > ACTION_ITEMS_MAX_OWNER_CHARS:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid owner_name length")
        clean_due = strip_unicode_whitespace(due_text)
        if len(clean_due) > ACTION_ITEMS_MAX_DUE_CHARS:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid due_text length")
        if priority not in _VALID_ACTION_PRIORITIES:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid priority")
        clean_spk = strip_unicode_whitespace(owner_speaker_id) if owner_speaker_id is not None else None
        if clean_spk == "":
            clean_spk = None
        clean_utt = strip_unicode_whitespace(source_utterance_id) if source_utterance_id is not None else None
        if clean_utt == "":
            clean_utt = None

        digest = compute_request_digest(
            {
                "op": "create",
                "meeting_id": meeting_id,
                "expected_revision": int(expected_revision),
                "title": clean_title,
                "owner_name": clean_owner,
                "owner_speaker_id": clean_spk,
                "due_text": clean_due,
                "priority": priority,
                "source_utterance_id": clean_utt,
            }
        )
        try:
            return self._repo.create_action_item_atomic(
                item_id=make_action_item_id(),
                meeting_id=meeting_id,
                request_id=norm_req_id,
                request_digest=digest,
                expected_revision=int(expected_revision),
                owner_instance_id=self._owner_instance_id,
                title=clean_title,
                owner_name=clean_owner,
                owner_speaker_id=clean_spk,
                due_text=clean_due,
                priority=priority,
                source_utterance_id=clean_utt,
                is_meeting_active_fn=self._is_meeting_active_fn,
            )
        except (MeetingNotFoundRepoError, ActionItemConflictError, ActionItemValidationError) as exc:
            raise self._map_action_repo_error(exc, meeting_id=meeting_id) from exc

    def update_action_item(
        self,
        item_id: str,
        *,
        expected_revision: int,
        fields: dict[str, object],
    ) -> ActionItemRecord:
        if expected_revision < 0:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid expected_revision")
        if not fields:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="PATCH requires at least one field")

        updates: dict[str, object] = {}
        if "title" in fields:
            raw_title = fields["title"]
            if not isinstance(raw_title, str):
                raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid title")
            clean_title = strip_unicode_whitespace(raw_title)
            if not (1 <= len(clean_title) <= ACTION_ITEMS_MAX_TITLE_CHARS):
                raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid title length")
            updates["title"] = clean_title
        if "owner_name" in fields:
            raw_owner = fields["owner_name"]
            if raw_owner is None:
                updates["owner_name"] = ""
            elif not isinstance(raw_owner, str):
                raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid owner_name")
            else:
                clean_owner = strip_unicode_whitespace(raw_owner)
                if len(clean_owner) > ACTION_ITEMS_MAX_OWNER_CHARS:
                    raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid owner_name length")
                updates["owner_name"] = clean_owner
        if "owner_speaker_id" in fields:
            raw_spk = fields["owner_speaker_id"]
            if raw_spk is None:
                updates["owner_speaker_id"] = None
            elif not isinstance(raw_spk, str) or not strip_unicode_whitespace(raw_spk):
                raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid owner_speaker_id")
            else:
                updates["owner_speaker_id"] = strip_unicode_whitespace(raw_spk)
        if "due_text" in fields:
            raw_due = fields["due_text"]
            if raw_due is None:
                updates["due_text"] = ""
            elif not isinstance(raw_due, str):
                raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid due_text")
            else:
                clean_due = strip_unicode_whitespace(raw_due)
                if len(clean_due) > ACTION_ITEMS_MAX_DUE_CHARS:
                    raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid due_text length")
                updates["due_text"] = clean_due
        if "priority" in fields:
            raw_pri = fields["priority"]
            if not isinstance(raw_pri, str) or raw_pri not in _VALID_ACTION_PRIORITIES:
                raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid priority")
            updates["priority"] = raw_pri
        if "status" in fields:
            raw_st = fields["status"]
            if not isinstance(raw_st, str) or raw_st not in _VALID_ACTION_STATUS_WRITE:
                raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid status")
            updates["status"] = raw_st

        try:
            updated = self._repo.update_action_item_atomic(
                item_id=item_id,
                expected_revision=int(expected_revision),
                updates=updates,
                is_meeting_active_fn=self._is_meeting_active_fn,
            )
        except (ActionItemConflictError, ActionItemValidationError) as exc:
            raise self._map_action_repo_error(exc) from exc
        if updated is None:
            raise AppError(
                code=ErrorCode.ACTION_ITEM_NOT_FOUND,
                status_code=404,
                message="Action item not found",
                details={},
            )
        return updated

    def delete_action_item(self, item_id: str, *, expected_revision: int) -> tuple[str, int]:
        if expected_revision < 0:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid expected_revision")
        try:
            deleted = self._repo.delete_action_item_atomic(
                item_id=item_id,
                expected_revision=int(expected_revision),
                is_meeting_active_fn=self._is_meeting_active_fn,
            )
        except ActionItemConflictError as exc:
            raise self._map_action_repo_error(exc) from exc
        if deleted is None:
            raise AppError(
                code=ErrorCode.ACTION_ITEM_NOT_FOUND,
                status_code=404,
                message="Action item not found",
                details={},
            )
        return deleted

    async def extract_action_items(
        self,
        meeting_id: str,
        *,
        request_id: str,
        expected_revision: int,
        replace_mode: str = "keep_edited",
        confirm_replace: bool = False,
    ) -> ActionItemsExtractResult:
        """User-initiated structured action-item extraction with DB lease + single-flight (`[NEW-B-01]`)."""
        norm_req_id = self._validate_request_uuid(request_id)
        if expected_revision < 0:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid expected_revision")
        if replace_mode not in _VALID_REPLACE_MODES:
            raise AppError(code=ErrorCode.VALIDATION_ERROR, status_code=422, message="Invalid replace_mode")
        if replace_mode == "replace_all" and not confirm_replace:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="replace_all requires confirm_replace=true",
                details={},
            )

        meeting = self._require_meeting(meeting_id)
        self._ensure_meeting_ended(meeting)
        utterances = self._meeting_repo.list_utterances(meeting_id)
        if not utterances:
            raise AppError(
                code=ErrorCode.TRANSCRIPT_NOT_FOUND,
                status_code=404,
                message="No final transcript available for action-item extraction",
                details={"meeting_id": meeting_id},
            )

        # Fail fast before acquiring lease if window count exceeds cap (20).
        windows = build_extraction_windows(utterances)
        settings = self._settings_repo.get_settings()
        llm_cfg = settings.get("llm") if isinstance(settings, dict) else {}
        primary_profile_id = str(llm_cfg.get("primary_profile_id") or "") if isinstance(llm_cfg, dict) else ""
        base_url = ""
        if isinstance(llm_cfg, dict) and isinstance(llm_cfg.get("profiles"), list):
            for prof in llm_cfg["profiles"]:
                if isinstance(prof, dict) and str(prof.get("id") or "") == primary_profile_id:
                    base_url = str(prof.get("base_url") or "").strip().rstrip("/").lower()
                    break
        llm_provider = self._provider_registry.resolve_llm(settings, self._secret_store)
        norm_provider = normalize_provider_name(llm_provider.provider_name)
        input_digest = compute_input_snapshot_digest(meeting, utterances)
        digest = compute_request_digest(
            {
                "op": "extract",
                "meeting_id": meeting_id,
                "expected_revision": int(expected_revision),
                "input_digest": input_digest,
                "replace_mode": replace_mode,
                "confirm_replace": bool(confirm_replace),
                "primary_profile_id": primary_profile_id,
                "base_url": base_url,
                "provider": norm_provider,
                "model": llm_provider.model_name,
                "is_mock": bool(llm_provider.is_mock),
            }
        )
        new_run_id = uuid.uuid4().hex
        try:
            admission = self._repo.register_extract_leader_or_joiner(
                meeting_id=meeting_id,
                request_id=norm_req_id,
                request_digest=digest,
                expected_revision=int(expected_revision),
                run_id=new_run_id,
                owner_instance_id=self._owner_instance_id,
                lease_ttl_ms=self._extract_lease_ttl_ms,
                is_meeting_active_fn=self._is_meeting_active_fn,
                is_instance_alive_fn=self._is_instance_alive_fn,
            )
        except (MeetingNotFoundRepoError, ActionItemConflictError) as exc:
            raise self._map_action_repo_error(exc, meeting_id=meeting_id) from exc

        if admission.role == "joiner":
            entry = self._action_extract_inflight.get(meeting_id)
            if entry is not None and entry[0] == admission.run_id and not entry[1].done():
                # Single waiter cancellation must NOT cancel the shared leader task.
                return await asyncio.shield(entry[1])
            try:
                self._repo.finalize_extract_terminal_request(
                    meeting_id=meeting_id,
                    request_id=norm_req_id,
                    state="failed",
                )
            except Exception:
                pass
            raise AppError(
                code=ErrorCode.ACTION_ITEM_CONFLICT,
                status_code=409,
                message="Concurrent extraction could not join in-flight task",
                details={"reason": "inflight_conflict"},
            )

        run_id = admission.run_id
        task = asyncio.create_task(
            self._run_extract_leader(
                meeting_id=meeting_id,
                run_id=run_id,
                expected_revision=int(expected_revision),
                expected_input_digest=input_digest,
                replace_mode=replace_mode,
                windows=windows,
                llm_provider=llm_provider,
            )
        )
        self._action_extract_inflight[meeting_id] = (run_id, task)

        def _cleanup(done_task: asyncio.Task[ActionItemsExtractResult]) -> None:
            current = self._action_extract_inflight.get(meeting_id)
            if current is not None and current[1] is done_task:
                self._action_extract_inflight.pop(meeting_id, None)
            if not done_task.cancelled():
                _ = done_task.exception()

        task.add_done_callback(_cleanup)
        return await asyncio.shield(task)

    async def _run_extract_leader(
        self,
        *,
        meeting_id: str,
        run_id: str,
        expected_revision: int,
        expected_input_digest: str,
        replace_mode: str,
        windows: list,
        llm_provider,
    ) -> ActionItemsExtractResult:
        budget = LLMCompletionBudget()
        norm_provider = normalize_provider_name(llm_provider.provider_name)
        model_name = llm_provider.model_name
        is_mock = bool(llm_provider.is_mock)
        total_in_tokens = 0
        total_out_tokens = 0
        consumed_any = False
        started_ms = int(time.time() * 1000)

        async def _lease_renewer() -> None:
            while True:
                await asyncio.sleep(self._extract_renew_interval_s)
                now_ms = int(time.time() * 1000)
                if now_ms - started_ms >= ACTION_EXTRACT_MAX_LEASE_MS:
                    break
                cap_exp = started_ms + ACTION_EXTRACT_MAX_LEASE_MS
                next_exp = min(cap_exp, now_ms + self._extract_lease_ttl_ms)
                try:
                    still_active = self._repo.renew_extract_lease(
                        meeting_id=meeting_id,
                        run_id=run_id,
                        owner_instance_id=self._owner_instance_id,
                        lease_expires_at_ms=next_exp,
                    )
                    if not still_active:
                        break
                except Exception:
                    break

        renew_task = asyncio.create_task(_lease_renewer())
        try:
            verified_all = []
            all_windows_empty = True
            for win in windows:
                response = await llm_provider.complete_chat_response(
                    win.messages,
                    response_format={"type": "json_object"},
                    temperature=0.1,
                    budget=budget,
                )
                consumed_any = True
                if isinstance(response.usage, dict):
                    prompt_tok = response.usage.get("prompt_tokens")
                    comp_tok = response.usage.get("completion_tokens")
                    total_in_tokens += (
                        prompt_tok
                        if isinstance(prompt_tok, int) and not isinstance(prompt_tok, bool) and prompt_tok >= 0
                        else estimate_tokens("\n".join(m["content"] for m in win.messages))
                    )
                    total_out_tokens += (
                        comp_tok
                        if isinstance(comp_tok, int) and not isinstance(comp_tok, bool) and comp_tok >= 0
                        else estimate_tokens(response.content or "")
                    )
                else:
                    total_in_tokens += estimate_tokens("\n".join(m["content"] for m in win.messages))
                    total_out_tokens += estimate_tokens(response.content or "")

                raw_candidates = parse_action_items_json_v1(
                    response.content,
                    finish_reason=response.finish_reason,
                    tool_calls=response.tool_calls,
                )
                if raw_candidates:
                    all_windows_empty = False
                for raw in raw_candidates:
                    verified_all.append(verify_window_candidate(raw, win))

            merged = reconcile_candidates(verified_all)
            _, existing_items = self._repo.list_meeting_action_items(meeting_id)
            suppressions = self._repo.list_suppressions(meeting_id)
            plan = build_merge_plan(
                candidates=merged,
                all_windows_empty=all_windows_empty,
                existing_items=existing_items,
                suppressions=suppressions,
                replace_mode=replace_mode,
                model=model_name,
                provider=norm_provider,
                is_mock=is_mock,
                now_iso=utc_now_iso(),
            )
            usage_spec: UsageWriteSpec | None = None
            if consumed_any:
                usage_spec = compute_llm_usage_spec(
                    run_id=run_id,
                    meeting_id=meeting_id,
                    provider=norm_provider,
                    model=model_name,
                    is_mock=is_mock,
                    input_tokens=total_in_tokens,
                    output_tokens=total_out_tokens,
                )
            final_rev, final_items = self._repo.finalize_extract_commit_atomic(
                meeting_id=meeting_id,
                run_id=run_id,
                expected_revision=expected_revision,
                expected_input_digest=expected_input_digest,
                compute_input_digest_fn=compute_input_snapshot_digest_from_conn,
                replace_mode=replace_mode,
                has_unverified=plan.has_unverified,
                outcome=plan.outcome,
                rows_to_insert=plan.rows_to_insert,
                rows_to_update=plan.rows_to_update,
                ids_to_delete=plan.ids_to_delete,
                clear_suppressions=plan.clear_suppressions,
                usage_spec=usage_spec,
                is_meeting_active_fn=self._is_meeting_active_fn,
            )
            return ActionItemsExtractResult(
                meeting_id=meeting_id,
                action_revision=final_rev,
                outcome=plan.outcome,
                extracted_count=plan.extracted_count,
                kept_count=plan.kept_count,
                is_mock=is_mock,
                items=final_items,
            )
        except asyncio.CancelledError:
            usage_spec = None
            if consumed_any:
                usage_spec = compute_llm_usage_spec(
                    run_id=run_id,
                    meeting_id=meeting_id,
                    provider=norm_provider,
                    model=model_name,
                    is_mock=is_mock,
                    input_tokens=total_in_tokens,
                    output_tokens=total_out_tokens,
                )
            try:
                self._repo.finalize_extract_terminal(
                    meeting_id=meeting_id,
                    run_id=run_id,
                    state="unknown",
                    usage_spec=usage_spec,
                )
            except Exception:
                pass
            raise
        except Exception as exc:
            usage_spec = None
            if consumed_any:
                usage_spec = compute_llm_usage_spec(
                    run_id=run_id,
                    meeting_id=meeting_id,
                    provider=norm_provider,
                    model=model_name,
                    is_mock=is_mock,
                    input_tokens=total_in_tokens,
                    output_tokens=total_out_tokens,
                )
            try:
                self._repo.finalize_extract_terminal(
                    meeting_id=meeting_id,
                    run_id=run_id,
                    state="failed",
                    usage_spec=usage_spec,
                )
            except Exception:
                pass
            if isinstance(exc, (MeetingNotFoundRepoError, ActionItemConflictError, ActionItemValidationError)):
                raise self._map_action_repo_error(exc, meeting_id=meeting_id) from exc
            raise
        finally:
            renew_task.cancel()
            try:
                await renew_task
            except (asyncio.CancelledError, Exception):
                pass
