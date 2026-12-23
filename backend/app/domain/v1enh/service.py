"""M5 V1.0 enhancement orchestration service (Contract 05 §§1-3).

Architectural boundary:
- Must NEVER import `app.domain.kb`, `app.domain.realtime`, `app.domain.explain`,
  `app.domain.session_state`, or `app.api.*`.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.core.errors import AppError, ErrorCode
from app.core.secrets import InMemorySecretStore
from app.providers.registry import ProviderRegistry
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRecord, MeetingRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.v1enh_repo import (
    KBTermRecord,
    MeetingHistoryItem,
    MeetingSearchHit,
    MeetingUsageSummary,
    SummaryRecord,
    TermConflictError,
    TotalUsageSummary,
    UsageRecord,
    V1EnhRepository,
)

from .export import (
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
    generate_meeting_summary,
)
from .usage import (
    PRICING_UPDATED_AT,
    DailyUsageRange,
    ProviderUsageRange,
    UnitPriceRef,
    UsageKind,
    compute_usage_window,
    record_usage_entry,
    resolve_unit_price_ref,
)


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
        map_reduce_threshold: int = DEFAULT_MAP_REDUCE_CHAR_THRESHOLD,
    ) -> None:
        self._repo = v1enh_repo
        self._meeting_repo = meeting_repo
        self._explain_repo = explain_repo
        self._kb_repo = kb_repo
        self._settings_repo = settings_repo
        self._secret_store = secret_store
        self._provider_registry = provider_registry
        self._is_meeting_active_fn = is_meeting_active_fn
        self._map_reduce_threshold = max(100, int(map_reduce_threshold))
        # M21-INT-001: same-meeting concurrent summary requests share one in-flight generation.
        self._summary_inflight: dict[str, asyncio.Task[SummaryRecord]] = {}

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
    ) -> SummaryRecord:
        """Generate (or fetch) a meeting summary.

        M21-INT-001: same-meeting concurrent requests share one in-flight generation
        (single-flight), so a double-click / two-window race costs one LLM call and
        every caller receives the same record. No new contract fields.
        """
        meeting = self._require_meeting(meeting_id)
        self._ensure_meeting_ended(meeting)

        inflight = self._summary_inflight.get(meeting_id)
        if inflight is not None and not inflight.done():
            return await asyncio.shield(inflight)

        if not force_regenerate:
            existing = self._repo.get_summary(meeting_id)
            if existing is not None:
                return existing

        task = asyncio.create_task(
            self._generate_summary_impl(meeting_id, force_regenerate=force_regenerate)
        )
        self._summary_inflight[meeting_id] = task
        try:
            return await asyncio.shield(task)
        finally:
            if self._summary_inflight.get(meeting_id) is task and task.done():
                self._summary_inflight.pop(meeting_id, None)

    async def _generate_summary_impl(
        self,
        meeting_id: str,
        *,
        force_regenerate: bool,
    ) -> SummaryRecord:
        meeting = self._require_meeting(meeting_id)
        self._ensure_meeting_ended(meeting)
        baseline = self._repo.get_summary(meeting_id)
        if not force_regenerate and baseline is not None:
            return baseline

        utterances = self._meeting_repo.list_utterances(meeting_id)
        segments = self._explain_repo.list_segments(meeting_id)
        qas = self._explain_repo.list_qas(meeting_id)

        settings = self._settings_repo.get_settings()
        llm_provider = self._provider_registry.resolve_llm(settings, self._secret_store)

        generated = await generate_meeting_summary(
            meeting=meeting,
            utterances=utterances,
            segments=segments,
            qas=qas,
            llm_provider=llm_provider,
            map_reduce_threshold=self._map_reduce_threshold,
        )

        # Re-verify meeting is still ended before persisting (R4).
        self._ensure_meeting_ended(self._require_meeting(meeting_id))

        # M21-INT-001: a manual edit saved while the model is running must not be
        # overwritten by the in-flight generation (no schema change: compare content).
        current = self._repo.get_summary(meeting_id)
        if baseline is not None and current is not None:
            if current.content_md != baseline.content_md or current.updated_at != baseline.updated_at:
                return current
        if baseline is None and current is not None:
            return current

        saved = self._repo.upsert_summary(
            meeting_id=meeting_id,
            content_md=generated.content_md,
            model=generated.model,
            provider=generated.provider,
            is_mock=generated.is_mock,
            used_map_reduce=generated.used_map_reduce,
        )

        self.record_usage(
            meeting_id=meeting_id,
            kind="llm",
            provider=generated.provider,
            model=generated.model,
            is_mock=generated.is_mock,
            input_tokens=generated.input_tokens,
            output_tokens=generated.output_tokens,
        )
        return saved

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

    def update_summary(self, meeting_id: str, *, content_md: str) -> SummaryRecord:
        self._require_meeting(meeting_id)
        cleaned = content_md.strip()
        if not cleaned:
            raise AppError(
                code=ErrorCode.VALIDATION_ERROR,
                status_code=422,
                message="Summary content_md must not be empty",
            )
        updated = self._repo.update_summary_content(meeting_id, content_md)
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
