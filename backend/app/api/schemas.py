"""Pydantic schemas aligned with docs/04-api/01-Local-Core-Contract-v0.1.md."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _IgnoreExtraModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    uptime_ms: int = Field(ge=0)


class AudioSettings(_IgnoreExtraModel):
    output_device_id: str = Field(default="default", min_length=1)
    input_device_id: str = Field(default="default", min_length=1)
    mic_enabled: bool = True
    remote_diarization_enabled: bool = True
    diarization_match_threshold: float = Field(default=0.54, ge=0.40, le=0.75)
    asr_max_sentence_silence_ms: int = Field(default=500, ge=250, le=1200)


class ASRSettingsInput(_IgnoreExtraModel):
    provider: str = Field(default="mock", min_length=1)
    app_id: str = ""
    engine: str = Field(default="16k_zh", min_length=1)
    hotwords_enabled: bool = False


class ASRSettingsResponse(ASRSettingsInput):
    has_credentials: bool


class LLMProfileInput(_IgnoreExtraModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    base_url: str = ""
    model: str = ""


class LLMProfileResponse(LLMProfileInput):
    has_api_key: bool


class LLMSettingsInput(_IgnoreExtraModel):
    primary_profile_id: str = Field(min_length=1)
    fallback_profile_id: str | None = None
    profiles: list[LLMProfileInput] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_profile_refs(self) -> LLMSettingsInput:
        ids = [p.id for p in self.profiles]
        if len(ids) != len(set(ids)):
            raise ValueError("LLM profile IDs must be unique")
        if self.primary_profile_id not in ids:
            raise ValueError(
                f"primary_profile_id {self.primary_profile_id!r} must exist in profiles"
            )
        if self.fallback_profile_id is not None and self.fallback_profile_id not in ids:
            raise ValueError(
                f"fallback_profile_id {self.fallback_profile_id!r} must exist in profiles"
            )
        return self


class LLMSettingsResponse(BaseModel):
    primary_profile_id: str
    fallback_profile_id: str | None
    profiles: list[LLMProfileResponse]


class EmbeddingSettingsInput(_IgnoreExtraModel):
    provider: str = Field(default="mock", min_length=1)
    base_url: str = ""
    model: str = ""


class EmbeddingSettingsResponse(EmbeddingSettingsInput):
    has_api_key: bool


class ExplainSettings(_IgnoreExtraModel):
    auto_explain: bool = False
    verbosity: Literal["concise", "standard", "detailed"] = "standard"
    explain_self: bool = False
    pause_seconds: float = Field(default=2.0, ge=0.5, le=30.0)
    max_chars: int = Field(default=150, ge=20, le=2000)
    max_seconds: int = Field(default=45, ge=5, le=300)


class NetworkSettingsInput(_IgnoreExtraModel):
    mode: Literal["auto", "direct", "system", "custom"] = "auto"
    proxy_url: str = Field(default="", max_length=512)
    proxy_username: str = Field(default="", max_length=256)
    no_proxy: str = Field(default="localhost,127.0.0.1", max_length=2048)

    @field_validator("proxy_url")
    @classmethod
    def _validate_proxy_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        parsed = urlparse(cleaned)
        try:
            hostname = parsed.hostname
            _port = parsed.port
        except ValueError as exc:
            raise ValueError("proxy_url has an invalid host or port") from exc
        if parsed.scheme.lower() not in {"http", "https", "socks5", "socks5h"} or not hostname:
            raise ValueError("proxy_url must be a valid http(s) or socks5 URL")
        if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
            raise ValueError("proxy_url must not embed username or password")
        return cleaned


class NetworkSettingsResponse(NetworkSettingsInput):
    has_proxy_password: bool = False


class SettingsUpdateRequest(_IgnoreExtraModel):
    audio: AudioSettings
    asr: ASRSettingsInput
    llm: LLMSettingsInput
    embedding: EmbeddingSettingsInput
    explain: ExplainSettings
    network: NetworkSettingsInput | None = None


class SettingsResponse(BaseModel):
    audio: AudioSettings
    asr: ASRSettingsResponse
    llm: LLMSettingsResponse
    embedding: EmbeddingSettingsResponse
    explain: ExplainSettings
    network: NetworkSettingsResponse


class ASRSecretsInput(_IgnoreExtraModel):
    secret_id: str = ""
    secret_key: str = ""


class RuntimeSecretsRequest(_IgnoreExtraModel):
    asr: ASRSecretsInput | None = None
    llm_keys: dict[str, str] | None = None
    embedding_api_key: str | None = None
    proxy_password: str | None = None


class RuntimeSecretsResponse(BaseModel):
    synced: bool = True
    asr_configured: bool
    llm_key_count: int = Field(ge=0)
    embedding_configured: bool
    proxy_configured: bool


class ConnectivityTestRequest(_IgnoreExtraModel):
    target: Literal["asr", "llm", "embedding"]
    profile_id: str | None = None
    timeout_ms: int = Field(default=5000, ge=100, le=60000)


class ConnectivityTestResponse(BaseModel):
    target: Literal["asr", "llm", "embedding"]
    provider: str
    ok: bool
    latency_ms: int = Field(ge=0)
    message: str
    is_mock: bool


class NetworkDiagnoseRequest(_IgnoreExtraModel):
    timeout_ms: int = Field(default=5000, ge=500, le=30000)


class NetworkProxyInfoResponse(BaseModel):
    configured: bool
    source: str
    url: str
    has_credentials: bool = False


class NetworkCheckResponse(BaseModel):
    id: str
    service: Literal["llm", "embedding", "asr", "proxy"]
    stage: Literal["config", "dns", "tcp", "https", "websocket"]
    status: Literal["ok", "failed", "skipped"]
    latency_ms: int = Field(ge=0)
    code: str | None = None
    message: str
    advice: str = ""
    via: Literal["direct", "proxy", "none"] = "direct"


class NetworkDiagnoseResponse(BaseModel):
    mode: Literal["auto", "direct", "system", "custom"]
    proxy: NetworkProxyInfoResponse
    ok: bool
    checks: list[NetworkCheckResponse]


class WSEventType(str, Enum):
    """WebSocket event types (Contract 01 Section 4.1 & 4.2)."""

    # M1 active events
    STATUS = "status"
    PING = "ping"
    PONG = "pong"
    CONTROL = "control"
    ERROR = "error"

    # Reserved M3~M4 events (type declarations only in M1)
    TRANSCRIPT_PARTIAL = "transcript.partial"
    TRANSCRIPT_FINAL = "transcript.final"
    SEGMENT_CREATED = "segment.created"
    EXPLAIN_DELTA = "explain.delta"
    EXPLAIN_DONE = "explain.done"
    ASK_DELTA = "ask.delta"
    ASK_DONE = "ask.done"
    UTTERANCE_SPEAKER_UPDATED = "utterance.speaker_updated"
    SPEAKER_UPDATED = "speaker.updated"


class WSIncomingFrame(_IgnoreExtraModel):
    type: str = Field(min_length=1)
    ts_ms: int | None = None
    seq: int | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class WSPingPayload(_IgnoreExtraModel):
    client_ts_ms: int | None = None


class WSControlPayload(_IgnoreExtraModel):
    action: Literal["start", "pause", "resume", "stop", "toggle_mic", "explain_now"]
    meeting_title: str | None = None
    kb_ids: list[str] | None = None
    mic_enabled: bool | None = None
    source_mode: Literal["live", "replay", "mock"] | None = None


class WSOutgoingFrame(BaseModel):
    type: str
    ts_ms: int
    seq: int
    payload: dict[str, Any]


# ---------------------------------------------------------------------------
# M2 Knowledge Base Schemas (Contract 02 Section 4)
# ---------------------------------------------------------------------------


class ActiveEmbeddingResponse(BaseModel):
    provider: str
    model: str
    is_mock: bool


class KBSummaryResponse(BaseModel):
    id: str
    name: str
    description: str
    enabled: bool
    doc_count: int = Field(ge=0)
    chunk_count: int = Field(ge=0)
    embedding_provider: str
    embedding_model: str
    embedding_dim: int = Field(ge=0)
    needs_reindex: bool
    created_at: str
    updated_at: str


class KBListResponse(BaseModel):
    items: list[KBSummaryResponse]
    active_embedding: ActiveEmbeddingResponse


class KBCreateRequest(_IgnoreExtraModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)


class KBUpdateRequest(_IgnoreExtraModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None


class KBDeleteResponse(BaseModel):
    deleted: bool = True
    kb_id: str


class KBReindexResponse(BaseModel):
    kb_id: str
    reindexed_docs: int = Field(ge=0)
    reindexed_chunks: int = Field(ge=0)
    embedding_dim: int = Field(ge=0)
    is_mock: bool


class KBDocumentResponse(BaseModel):
    id: str
    kb_id: str
    filename: str
    version: str
    file_ext: str
    file_size: int = Field(ge=0)
    status: Literal["processing", "ready", "failed"]
    error_message: str
    chunk_count: int = Field(ge=0)
    enabled: bool
    created_at: str
    updated_at: str


class KBDocumentUploadResponse(KBDocumentResponse):
    is_mock: bool


class KBDocumentListResponse(BaseModel):
    items: list[KBDocumentResponse]


class KBChunkResponse(BaseModel):
    id: str
    chunk_index: int = Field(ge=0)
    heading_path: str
    content: str
    char_count: int = Field(ge=0)


class KBDocumentPreviewResponse(BaseModel):
    document: KBDocumentResponse
    content_md: str
    chunks: list[KBChunkResponse]


class KBDocumentUpdateRequest(_IgnoreExtraModel):
    enabled: bool | None = None
    version: str | None = Field(default=None, max_length=64)


class KBDocumentDeleteResponse(BaseModel):
    deleted: bool = True
    doc_id: str


class KBSearchRequest(_IgnoreExtraModel):
    query: str = Field(min_length=1)
    kb_ids: list[str] | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    meeting_topic: str | None = None
    terms: list[str] | None = None


class KBSearchHitResponse(BaseModel):
    chunk_id: str
    doc_id: str
    kb_id: str
    doc_name: str
    version: str
    heading_path: str
    content: str
    score: float
    vector_score: float
    bm25_score: float


class KBSearchResponse(BaseModel):
    query: str
    effective_query: str
    latency_ms: int = Field(ge=0)
    is_mock: bool
    embedding_provider: str
    embedding_model: str
    hits: list[KBSearchHitResponse]


# ---------------------------------------------------------------------------
# M3 Realtime Audio, Meetings, Speakers, Utterances & Replay (Contract 03)
# ---------------------------------------------------------------------------


class AudioDeviceResponse(BaseModel):
    id: str
    name: str
    is_default: bool
    is_loopback: bool
    sample_rate: int = Field(gt=0)
    channels: int = Field(ge=1)


class AudioDevicesResponse(BaseModel):
    outputs: list[AudioDeviceResponse]
    inputs: list[AudioDeviceResponse]
    backend: Literal["wasapi", "mock"]
    is_mock: bool


class MeetingSummaryResponse(BaseModel):
    id: str
    title: str
    kb_ids: list[str]
    status: str
    source_mode: str
    started_at: str
    ended_at: str | None
    duration_s: int = Field(ge=0)
    created_at: str


class CurrentMeetingResponse(BaseModel):
    meeting: MeetingSummaryResponse | None


class MeetingKbScopeUpdateRequest(_IgnoreExtraModel):
    kb_ids: list[str]


class MeetingKbScopeResponse(BaseModel):
    meeting_id: str
    kb_ids: list[str]


class UtteranceResponse(BaseModel):
    utterance_id: str
    meeting_id: str
    speaker_id: str
    speaker_name: str
    speaker_color: str
    channel: Literal["loopback", "mic"]
    text: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    speaker_confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    created_at: str


class UtteranceListResponse(BaseModel):
    meeting_id: str
    items: list[UtteranceResponse]


class SpeakerRenameRequest(_IgnoreExtraModel):
    name: str = Field(min_length=1, max_length=64)


class SpeakerResponse(BaseModel):
    id: str
    name: str
    role: str
    color: str
    created_at: str
    updated_at: str
    meeting_id: str | None = None
    is_persistent: bool = False
    has_voiceprint: bool = False
    sample_duration_ms: int = Field(default=0, ge=0)


class SpeakerListResponse(BaseModel):
    items: list[SpeakerResponse]


class UtteranceSpeakerUpdateRequest(_IgnoreExtraModel):
    target_speaker_id: str | None = None
    new_speaker_name: str | None = Field(default=None, max_length=64)
    rebind_voiceprint: bool = False

    @model_validator(mode="after")
    def _validate_exactly_one(self) -> UtteranceSpeakerUpdateRequest:
        target = (self.target_speaker_id or "").strip()
        new_name = (self.new_speaker_name or "").strip()
        if bool(target) == bool(new_name):
            raise ValueError(
                "Provide exactly one of target_speaker_id or new_speaker_name"
            )
        return self


class VoiceprintClearResponse(BaseModel):
    cleared: bool = True
    speaker_id: str | None = None
    cleared_count: int = Field(default=0, ge=0)
    # Schema v7: number of per-utterance voiceprint vectors removed alongside.
    utterance_voiceprint_count: int = Field(default=0, ge=0)


class ReclusterSuggestionResponse(BaseModel):
    """One read-only re-clustering suggestion for a single utterance (CCR-018)."""

    utterance_id: str
    current_speaker_id: str
    current_speaker_name: str
    suggested_speaker_id: str
    suggested_speaker_name: str
    is_new_speaker: bool
    confidence: float = Field(ge=0.0, le=1.0)
    text_snippet: str


class ReclusterSuggestResponse(BaseModel):
    meeting_id: str
    cluster_count: int = Field(ge=0)
    utterance_count: int = Field(ge=0)
    match_threshold: float = Field(ge=0.0, le=1.0)
    suggestions: list[ReclusterSuggestionResponse]


class ReclusterAssignment(_IgnoreExtraModel):
    utterance_id: str = Field(min_length=1)
    speaker_id: str = Field(min_length=1)


class ReclusterApplyRequest(_IgnoreExtraModel):
    assignments: list[ReclusterAssignment] = Field(min_length=1)


class ReclusterApplyResponse(BaseModel):
    meeting_id: str
    applied: bool = True
    updated_count: int = Field(ge=0)
    created_speakers: list[SpeakerResponse]
    removed_speaker_ids: list[str]
    speakers: list[SpeakerResponse]


class ReplayAcceptedResponse(BaseModel):
    meeting_id: str
    source_mode: Literal["replay"] = "replay"
    is_mock: bool
    frame_count: int = Field(ge=0)
    duration_ms: int = Field(ge=0)


# ---------------------------------------------------------------------------
# M4 Semantic Segments, RAG Explanations & Follow-up Ask (Contract 04 §3)
# ---------------------------------------------------------------------------


class CitationItemResponse(BaseModel):
    citation_index: int = Field(ge=1)
    chunk_id: str
    doc_id: str
    kb_id: str
    doc_name: str
    version: str
    heading_path: str
    snippet: str
    score: float


class ExplanationSectionsResponse(BaseModel):
    talk: str
    logic: str
    relation: str
    questions: str


class ExplanationItemResponse(BaseModel):
    segment_id: str
    verbosity: Literal["concise", "standard", "detailed"]
    sections: ExplanationSectionsResponse
    content_md: str
    citations: list[CitationItemResponse]
    model: str
    provider: str
    is_mock: bool
    used_fallback: bool
    latency_ms: int = Field(ge=0)
    feedback: int
    error_message: str | None = None


class SegmentItemResponse(BaseModel):
    segment_id: str
    meeting_id: str
    seq_num: int = Field(ge=1)
    speaker_id: str
    speaker_name: str
    speaker_color: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    raw_text: str
    utterance_ids: list[str]
    is_merged: bool
    status: Literal["pending", "streaming", "done", "failed"]
    explanation: ExplanationItemResponse | None = None


class SegmentListResponse(BaseModel):
    meeting_id: str
    items: list[SegmentItemResponse]


class ExplainNowRequest(_IgnoreExtraModel):
    utterance_id: str | None = None
    text: str | None = None


class ExplainNowAcceptedResponse(BaseModel):
    segment_id: str
    meeting_id: str
    is_merged: bool
    status: Literal["pending", "streaming", "done", "failed"] = "pending"


class SegmentRegenerateRequest(_IgnoreExtraModel):
    verbosity: Literal["concise", "standard", "detailed"] | None = None


class SegmentRegenerateAcceptedResponse(BaseModel):
    segment_id: str
    status: Literal["streaming", "pending"] = "streaming"


class SegmentFeedbackRequest(_IgnoreExtraModel):
    feedback: Literal[-1, 0, 1]


class SegmentFeedbackResponse(BaseModel):
    segment_id: str
    feedback: Literal[-1, 0, 1]


class MeetingAskRequest(_IgnoreExtraModel):
    question: str = Field(min_length=1, max_length=2000)
    selected_text: str | None = None
    segment_id: str | None = None


class MeetingAskAcceptedResponse(BaseModel):
    ask_id: str
    meeting_id: str
    segment_id: str | None = None
    selected_text: str | None = None
    question: str
    status: Literal["streaming", "done", "failed"] = "streaming"
    is_mock: bool


class MeetingQAItemResponse(BaseModel):
    ask_id: str
    meeting_id: str
    segment_id: str | None = None
    selected_text: str | None = None
    question: str
    answer_md: str
    citations: list[CitationItemResponse]
    model: str
    provider: str
    is_mock: bool
    status: Literal["streaming", "done", "failed"]
    error_message: str | None = None
    created_at: str


class MeetingQAListResponse(BaseModel):
    meeting_id: str
    items: list[MeetingQAItemResponse]


# ---------------------------------------------------------------------------
# M5 Summary, History Search, Glossary & Usage Schemas (Contract 05 §3)
# ---------------------------------------------------------------------------


SummaryTemplateId = Literal["prd_review", "weekly_sync", "tech_design", "brief_followup"]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SummaryGenerateRequest(_StrictModel):
    force_regenerate: bool = False
    template_id: SummaryTemplateId | None = None
    expected_revision: int | None = None
    confirm_overwrite: bool = False

    @field_validator("force_regenerate", "confirm_overwrite", mode="before")
    @classmethod
    def _validate_strict_bool(cls, value: Any) -> Any:
        if not isinstance(value, bool):
            raise ValueError("must be a boolean")
        return value

    @field_validator("expected_revision", mode="before")
    @classmethod
    def _validate_expected_revision(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("expected_revision must be a non-negative integer")
        return value


class SummaryUpdateRequest(_StrictModel):
    content_md: str = Field(min_length=1)
    expected_revision: int

    @field_validator("expected_revision", mode="before")
    @classmethod
    def _validate_expected_revision(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError("expected_revision must be a positive integer")
        return value


class SummaryResponse(BaseModel):
    meeting_id: str
    content_md: str
    model: str
    provider: str
    is_mock: bool
    used_map_reduce: bool
    template_id: str
    revision: int = Field(ge=1)
    created_at: str
    updated_at: str


class MeetingHistoryItemResponse(BaseModel):
    id: str
    title: str
    status: str
    source_mode: str
    started_at: str
    ended_at: str | None
    duration_s: int = Field(ge=0)
    speaker_count: int = Field(ge=0)
    utterance_count: int = Field(ge=0)
    segment_count: int = Field(ge=0)
    has_summary: bool


class MeetingHistoryListResponse(BaseModel):
    items: list[MeetingHistoryItemResponse]
    total: int = Field(ge=0)


class MeetingSearchHitResponse(BaseModel):
    meeting_id: str
    meeting_title: str
    started_at: str
    hit_type: Literal["utterance", "explanation"]
    utterance_id: str | None = None
    segment_id: str | None = None
    speaker_name: str
    start_ms: int = Field(ge=0)
    snippet: str


class MeetingSearchResponse(BaseModel):
    query: str
    items: list[MeetingSearchHitResponse]


class MeetingDeleteResponse(BaseModel):
    deleted: bool = True
    meeting_id: str


class KBTermItemResponse(BaseModel):
    id: str
    kb_id: str
    term: str
    definition: str
    source_chunk_id: str | None = None
    source_doc_id: str | None = None
    source_doc_name: str = ""
    source_heading_path: str = ""
    created_at: str
    updated_at: str


class KBTermListResponse(BaseModel):
    kb_id: str
    items: list[KBTermItemResponse]


class KBTermCreateRequest(_IgnoreExtraModel):
    term: str = Field(min_length=1, max_length=64)
    definition: str = Field(default="", max_length=500)
    source_chunk_id: str | None = None


class KBTermUpdateRequest(_IgnoreExtraModel):
    term: str | None = Field(default=None, min_length=1, max_length=64)
    definition: str | None = Field(default=None, max_length=500)


class KBTermDeleteResponse(BaseModel):
    deleted: bool = True
    term_id: str


class KBTermExtractResponse(BaseModel):
    kb_id: str
    extracted_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    is_mock: bool
    items: list[KBTermItemResponse]


class ActiveTermsResponse(BaseModel):
    items: list[KBTermItemResponse]
    hotwords: list[str]


class MeetingUsageSummaryResponse(BaseModel):
    meeting_id: str
    asr_duration_s: float = Field(ge=0.0)
    llm_input_tokens: int = Field(ge=0)
    llm_output_tokens: int = Field(ge=0)
    embedding_tokens: int = Field(ge=0)
    estimated_cost_cny: float = Field(ge=0.0)
    has_mock_usage: bool


class TotalUsageSummaryResponse(BaseModel):
    meeting_count: int = Field(ge=0)
    asr_duration_s: float = Field(ge=0.0)
    llm_input_tokens: int = Field(ge=0)
    llm_output_tokens: int = Field(ge=0)
    embedding_tokens: int = Field(ge=0)
    estimated_cost_cny: float = Field(ge=0.0)
    has_mock_usage: bool


class UsageSummaryResponse(BaseModel):
    meeting: MeetingUsageSummaryResponse | None = None
    total: TotalUsageSummaryResponse


class UsageWindowResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    range: str
    from_: str | None = Field(default=None, alias="from", serialization_alias="from")
    to: str
    tz_offset_minutes: int = Field(ge=-720, le=840)


class UnitPriceRefResponse(BaseModel):
    basis: Literal["provider_table", "generic", "mock"]
    label: str
    unit: Literal["hour", "1k_tokens", "mock"]
    cny_per_unit: float | None = Field(default=None, ge=0.0)
    input_cny_per_1k: float | None = Field(default=None, ge=0.0)
    output_cny_per_1k: float | None = Field(default=None, ge=0.0)
    updated_at: str


class ProviderUsageItemResponse(BaseModel):
    kind: Literal["asr", "llm", "embedding"]
    provider: str
    model: str
    is_mock: bool
    record_count: int = Field(ge=0)
    audio_s: float = Field(ge=0.0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    estimated_cost_cny: float = Field(ge=0.0)
    unit_price_ref: UnitPriceRefResponse


class ProviderUsageTotalResponse(BaseModel):
    record_count: int = Field(ge=0)
    asr_duration_s: float = Field(ge=0.0)
    llm_input_tokens: int = Field(ge=0)
    llm_output_tokens: int = Field(ge=0)
    embedding_tokens: int = Field(ge=0)
    estimated_cost_cny: float = Field(ge=0.0)
    has_mock_usage: bool


class UsageByProviderResponse(BaseModel):
    window: UsageWindowResponse
    pricing_updated_at: str
    items: list[ProviderUsageItemResponse]
    total: ProviderUsageTotalResponse


class DailyUsageItemResponse(BaseModel):
    date: str
    asr_audio_s: float = Field(ge=0.0)
    llm_input_tokens: int = Field(ge=0)
    llm_output_tokens: int = Field(ge=0)
    embedding_tokens: int = Field(ge=0)
    estimated_cost_cny: float = Field(ge=0.0)
    has_mock_usage: bool


class UsageDailyResponse(BaseModel):
    window: UsageWindowResponse
    days: list[DailyUsageItemResponse]


# ---------------------------------------------------------------------------
# Wave 22 Structured Action Items Schemas (Contract 05 §3.6, CCR-024 G1-08)
# Strict validation: forbid extra fields, reject bool-as-int, never echo raw input.
# ---------------------------------------------------------------------------


def _require_non_bool_nonneg_int(val: Any) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError("must be a non-negative integer")
    return val


class _StrictActionModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActionItemResponse(BaseModel):
    id: str
    meeting_id: str
    title: str
    owner_speaker_id: str | None = None
    owner_name: str
    due_text: str
    priority: Literal["high", "medium", "low"]
    status: Literal["open", "done", "cancelled"]
    source_utterance_id: str | None = None
    source_start_ms: int | None = None
    evidence_quote: str
    evidence_status: Literal["verified", "unverified"]
    origin: Literal["ai", "manual"]
    edited_by_user: bool
    model: str
    provider: str
    is_mock: bool
    created_at: str
    updated_at: str
    action_revision: int = Field(ge=0)


class ActionItemWithMeetingResponse(ActionItemResponse):
    meeting_title: str
    started_at: str
    source_mode: str


class MeetingActionItemsResponse(BaseModel):
    meeting_id: str
    action_revision: int = Field(ge=0)
    items: list[ActionItemResponse]


class ActionItemsListResponse(BaseModel):
    items: list[ActionItemWithMeetingResponse]
    total: int = Field(ge=0)


class ActionItemExtractRequest(_StrictActionModel):
    request_id: str
    expected_revision: int
    replace_mode: Literal["keep_edited", "replace_all"] = "keep_edited"
    confirm_replace: bool = False

    @field_validator("expected_revision", mode="before")
    @classmethod
    def _validate_expected_revision(cls, v: Any) -> int:
        return _require_non_bool_nonneg_int(v)

    @field_validator("confirm_replace", mode="before")
    @classmethod
    def _validate_confirm_replace(cls, v: Any) -> bool:
        if not isinstance(v, bool):
            raise ValueError("must be a boolean")
        return v

    @field_validator("request_id", mode="before")
    @classmethod
    def _validate_request_id(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("must be a valid UUID string")
        return v


class ActionItemsExtractResponse(BaseModel):
    meeting_id: str
    action_revision: int = Field(ge=0)
    outcome: Literal["updated", "unchanged", "empty"]
    extracted_count: int = Field(ge=0)
    kept_count: int = Field(ge=0)
    is_mock: bool
    items: list[ActionItemResponse]


class ActionItemCreateRequest(_StrictActionModel):
    request_id: str
    expected_revision: int
    title: str
    owner_name: str = ""
    owner_speaker_id: str | None = None
    due_text: str = ""
    priority: Literal["high", "medium", "low"] = "medium"
    source_utterance_id: str | None = None

    @field_validator("expected_revision", mode="before")
    @classmethod
    def _validate_expected_revision(cls, v: Any) -> int:
        return _require_non_bool_nonneg_int(v)

    @field_validator("request_id", "title", mode="before")
    @classmethod
    def _validate_required_str(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("must be a non-empty string")
        return v

    @field_validator("owner_name", "due_text", mode="before")
    @classmethod
    def _validate_optional_str(cls, v: Any) -> str:
        if not isinstance(v, str):
            raise ValueError("must be a string")
        return v


class ActionItemPatchRequest(_StrictActionModel):
    expected_revision: int
    title: str | None = None
    owner_name: str | None = None
    owner_speaker_id: str | None = None
    due_text: str | None = None
    priority: Literal["high", "medium", "low"] | None = None
    status: Literal["open", "done", "cancelled"] | None = None

    @field_validator("expected_revision", mode="before")
    @classmethod
    def _validate_expected_revision(cls, v: Any) -> int:
        return _require_non_bool_nonneg_int(v)


class ActionItemDeleteResponse(BaseModel):
    deleted: bool = True
    id: str
    action_revision: int = Field(ge=0)
