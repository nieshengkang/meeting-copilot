"""Mock providers for CI and offline/no-key development (Anti-Fake compliant)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
import hashlib
import json
import math
import re
import time
from typing import Any

from app.core.errors import AppError, ErrorCode
from app.providers.audio_resampler import FRAME_DURATION_MS, compute_pcm_rms
from app.providers.base import (
    ASRErrorCallback,
    ASRProvider,
    ASRSession,
    ASRStatusCallback,
    ASRTranscriptCallback,
    ASRTranscriptEvent,
    AudioCaptureProvider,
    AudioChannel,
    AudioDeviceInfo,
    AudioDeviceInventory,
    BoundedPCMFrameBuffer,
    ConnectivityResult,
    EmbeddingBatchResult,
    EmbeddingProvider,
    LLMCompletionBudget,
    LLMCompletionResponse,
    LLMProvider,
)

MOCK_EMBEDDING_DIM = 64
_ASCII_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def _extract_ngram_features(text: str) -> list[tuple[str, float]]:
    """Extract deterministic Chinese/English n-gram features for Mock Embedding."""
    normalized = text.strip().lower()
    if not normalized:
        return [("__empty__", 1.0)]

    features: list[tuple[str, float]] = []

    # English / alphanumeric word tokens and character 3-grams
    for word in _ASCII_TOKEN_RE.findall(normalized):
        features.append((f"w:{word}", 1.5))
        if len(word) >= 3:
            for idx in range(len(word) - 2):
                features.append((f"c3:{word[idx : idx + 3]}", 0.5))

    # CJK character unigrams and bigrams
    for run in _CJK_RUN_RE.findall(normalized):
        for ch in run:
            features.append((f"zh1:{ch}", 1.0))
        for idx in range(len(run) - 1):
            features.append((f"zh2:{run[idx : idx + 2]}", 1.8))

    if not features:
        features.append((f"raw:{normalized}", 1.0))

    return features


def _deterministic_mock_vector(text: str, dim: int = MOCK_EMBEDDING_DIM) -> list[float]:
    """Hash-project text features into a deterministic L2-normalized vector."""
    vec = [0.0] * dim
    for feat, weight in _extract_ngram_features(text):
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


class MockASRSession(ASRSession):
    """Simulated single-channel streaming ASR session (always `is_mock=True`)."""

    def __init__(
        self,
        *,
        channel: AudioChannel,
        on_transcript: ASRTranscriptCallback,
        on_status: ASRStatusCallback | None = None,
        on_error: ASRErrorCallback | None = None,
        emit_frame_transcripts: bool = False,
        segment_frames: int = 25,
        hotwords: Sequence[str] | None = None,
    ) -> None:
        self._channel = channel
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._on_error = on_error
        self._emit_frame_transcripts = emit_frame_transcripts
        self._segment_frames = max(2, int(segment_frames))
        self._hotwords: list[str] = [str(w).strip() for w in (hotwords or ()) if str(w).strip()][:100]

        self._status = "idle"
        self._paused = False
        self._ring_buffer = BoundedPCMFrameBuffer()
        self._frames_received = 0
        self._segment_start_ms = 0
        self._segment_frame_count = 0
        self._segment_active_frames = 0
        self._partial_emitted = False
        self._segment_index = 0

    @property
    def channel(self) -> AudioChannel:
        return self._channel

    @property
    def is_mock(self) -> bool:
        return True

    @property
    def status(self) -> str:
        return self._status

    @property
    def frames_received(self) -> int:
        return self._frames_received

    @property
    def hotwords(self) -> list[str]:
        return list(self._hotwords)

    async def _set_status(self, new_status: str) -> None:
        self._status = new_status
        if self._on_status is not None:
            await self._on_status(self._channel, new_status)

    async def start(self) -> None:
        self._paused = False
        await self._set_status("connected")
        if len(self._ring_buffer) > 0:
            for buffered in self._ring_buffer.drain():
                await self._process_frame(buffered)

    async def send_frame(self, pcm_frame: bytes, *, timeline_ms: int | None = None) -> None:
        _ = timeline_ms
        if self._paused:
            return
        if self._status != "connected":
            self._ring_buffer.push(pcm_frame)
            return
        await self._process_frame(pcm_frame)

    async def _process_frame(self, pcm_frame: bytes) -> None:
        self._frames_received += 1
        if not self._emit_frame_transcripts:
            return

        if self._segment_frame_count == 0:
            self._segment_start_ms = (self._frames_received - 1) * FRAME_DURATION_MS

        self._segment_frame_count += 1
        if compute_pcm_rms(pcm_frame) >= 0.005:
            self._segment_active_frames += 1

        now_ms = self._frames_received * FRAME_DURATION_MS
        halfway = max(1, self._segment_frames // 2)
        if not self._partial_emitted and self._segment_frame_count >= halfway:
            self._partial_emitted = True
            self._segment_index += 1
            await self._on_transcript(
                ASRTranscriptEvent(
                    channel=self._channel,
                    is_final=False,
                    text=f"[模拟转写] 正在识别第 {self._segment_index} 段 PCM 音频...",
                    start_ms=self._segment_start_ms,
                    end_ms=now_ms,
                    is_mock=True,
                )
            )

        if self._segment_frame_count >= self._segment_frames:
            await self._flush_segment(now_ms)

    async def _flush_segment(self, end_ms: int) -> None:
        if self._segment_frame_count <= 0:
            return
        if not self._partial_emitted:
            self._segment_index += 1
            await self._on_transcript(
                ASRTranscriptEvent(
                    channel=self._channel,
                    is_final=False,
                    text=f"[模拟转写] 正在识别第 {self._segment_index} 段 PCM 音频...",
                    start_ms=self._segment_start_ms,
                    end_ms=end_ms,
                    is_mock=True,
                )
            )

        duration_ms = max(FRAME_DURATION_MS, end_ms - self._segment_start_ms)
        await self._on_transcript(
            ASRTranscriptEvent(
                channel=self._channel,
                is_final=True,
                text=(
                    f"[模拟转写] 第 {self._segment_index} 段 PCM 音频已识别"
                    f"（{self._segment_frame_count} 帧 / {duration_ms}ms）"
                ),
                start_ms=self._segment_start_ms,
                end_ms=end_ms,
                is_mock=True,
            )
        )
        self._segment_frame_count = 0
        self._segment_active_frames = 0
        self._partial_emitted = False

    async def pause(self) -> None:
        self._paused = True
        await self._set_status("paused")

    async def resume(self) -> None:
        self._paused = False
        await self._set_status("connected")

    async def stop(self) -> None:
        if self._emit_frame_transcripts and self._segment_frame_count > 0:
            await self._flush_segment(self._frames_received * FRAME_DURATION_MS)
        self._paused = False
        self._ring_buffer.clear()
        await self._set_status("idle")


class MockASRProvider(ASRProvider):
    """Simulated ASR provider; always reports is_mock=True."""

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def is_mock(self) -> bool:
        return True

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        start = time.perf_counter()
        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        return ConnectivityResult(
            target="asr",
            provider=self.provider_name,
            ok=True,
            latency_ms=latency_ms,
            message="Mock ASR provider ready (simulated mode, not real remote API)",
            is_mock=True,
        )

    def create_session(
        self,
        *,
        channel: AudioChannel,
        on_transcript: ASRTranscriptCallback,
        on_status: ASRStatusCallback | None = None,
        on_error: ASRErrorCallback | None = None,
        emit_frame_transcripts: bool = False,
        hotwords: Sequence[str] | None = None,
    ) -> ASRSession:
        return MockASRSession(
            channel=channel,
            on_transcript=on_transcript,
            on_status=on_status,
            on_error=on_error,
            emit_frame_transcripts=emit_frame_transcripts,
            hotwords=hotwords,
        )


class MockLLMProvider(LLMProvider):
    """Simulated LLM provider; always reports is_mock=True."""

    def __init__(self, *, model: str = "mock-gpt") -> None:
        self._model = model.strip() or "mock-gpt"

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return True

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        start = time.perf_counter()
        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        return ConnectivityResult(
            target="llm",
            provider=self.provider_name,
            ok=True,
            latency_ms=latency_ms,
            message="Mock LLM provider ready (simulated mode, not real remote API)",
            is_mock=True,
        )

    @staticmethod
    def build_explain_sections(
        *,
        raw_text: str,
        speaker_name: str = "他人",
        meeting_title: str = "",
        kb_hits: Sequence[Any] = (),
        kb_empty: bool = False,
    ) -> dict[str, str]:
        """Generate deterministic, readable 4-section Chinese explanation from segment & KB hits."""
        cleaned = raw_text.strip() or "（空发言）"
        topic = (meeting_title or "").strip() or "当前需求评审"
        short_focus = cleaned[:28] + ("…" if len(cleaned) > 28 else "")

        talk = (
            f"【{speaker_name}】用大白话来说：{cleaned}"
            f"（即围绕「{topic}」明确了该环节的核心执行规则与业务口径）。"
        )
        logic = (
            f"- 触发条件与输入：围绕「{short_focus}」校验前置状态与输入参数\n"
            f"- 核心处理规则：{cleaned}\n"
            "- 边界与异常兜底：需同步确认存量数据兼容、逆向回滚与状态一致性"
        )
        if not kb_hits:
            if kb_empty:
                relation = "知识库中未找到相关内容（导入 PRD 可获得历史对比）"
            else:
                relation = "知识库中未找到相关内容"
        else:
            first = kb_hits[0]
            doc_name = getattr(first, "doc_name", "") or "历史PRD"
            heading = getattr(first, "heading_path", "") or "相关章节"
            snippet = (getattr(first, "snippet", None) or getattr(first, "content", "") or "").strip()
            snippet_short = snippet[:80] + ("…" if len(snippet) > 80 else "")
            cite_tags = " ".join(f"[#{idx}]" for idx in range(1, len(kb_hits) + 1))
            relation = (
                f"对比历史 PRD（{doc_name} › {heading}）：原文档规定「{snippet_short}」，"
                f"当前发言在此基础上做了规则调整或细化 {cite_tags}。"
            )

        questions = (
            f"1. 针对「{short_focus}」，存量历史数据或老用户如何平滑迁移？\n"
            "2. 出现退款、撤销或异常重试等逆向场景时，该规则的边界怎么处理？"
        )
        return {
            "talk": talk,
            "logic": logic,
            "relation": relation,
            "questions": questions,
        }

    @staticmethod
    def build_ask_answer(
        *,
        question: str,
        selected_text: str | None = None,
        segment_text: str | None = None,
        kb_hits: Sequence[Any] = (),
        kb_empty: bool = False,
    ) -> str:
        """Generate deterministic Chinese follow-up answer combining meeting context and KB hits."""
        q_clean = question.strip()
        focus_part = f"（针对选中内容「{selected_text.strip()}」）" if selected_text and selected_text.strip() else ""
        ctx_part = f"结合当前会议发言「{segment_text.strip()[:60]}」，" if segment_text and segment_text.strip() else ""

        if kb_hits:
            first = kb_hits[0]
            doc_name = getattr(first, "doc_name", "") or "历史PRD"
            heading = getattr(first, "heading_path", "") or "相关章节"
            snippet = (getattr(first, "snippet", None) or getattr(first, "content", "") or "").strip()
            snippet_short = snippet[:80] + ("…" if len(snippet) > 80 else "")
            cite_tags = " ".join(f"[#{idx}]" for idx in range(1, len(kb_hits) + 1))
            kb_part = (
                f"对照知识库《{doc_name}》（{heading}）记载：「{snippet_short}」{cite_tags}。"
            )
        else:
            if kb_empty:
                kb_part = "知识库中未找到相关内容（导入 PRD 可获得历史对比）。"
            else:
                kb_part = "知识库中未找到相关内容。"

        return (
            f"关于追问「{q_clean}」{focus_part}：\n"
            f"1. **规则解读**：{ctx_part}{kb_part}\n"
            "2. **开发与测试建议**：建议在评审现场确认存量数据迁移口径、接口字段兼容性以及异常回滚策略。"
        )

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        timeout_ms: int = 15000,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        user_content = "\n".join(
            str(m.get("content", "")) for m in messages if isinstance(m, dict)
        ).strip()
        text = f"[模拟回答] 已收到问题并基于本地上下文完成分析：{user_content[:80]}"
        mid = max(1, len(text) // 2)
        yield text[:mid]
        yield text[mid:]

    async def complete_chat_response(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        response_format: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        timeout_ms: int = 60000,
        temperature: float = 0.1,
        budget: LLMCompletionBudget | None = None,
    ) -> LLMCompletionResponse:
        """Deterministic non-streaming Mock response (`is_mock=True`, never runs tools)."""
        _ = (tools, tool_choice, timeout_ms, temperature)
        clean_contents: list[str] = []
        for item in messages:
            if not isinstance(item, Mapping):
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Non-streaming chat messages require string role and plain text content",
                )
            role = item.get("role")
            content = item.get("content")
            if not isinstance(role, str) or not role.strip() or not isinstance(content, str):
                raise AppError(
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=422,
                    message="Non-streaming chat messages require string role and plain text content",
                )
            clean_contents.append(content)
        if budget is not None:
            if budget.remaining_seconds() <= 0.0:
                raise AppError(
                    code=ErrorCode.PROVIDER_TIMEOUT,
                    status_code=504,
                    message="LLM non-streaming total budget exhausted before request",
                    details={"network": {"mode": "mock", "stage": "total_budget"}},
                )
            budget.window_requests += 1
        user_content = "\n".join(clean_contents).strip()
        if isinstance(response_format, Mapping) and response_format.get("type") == "json_object":
            content = json.dumps({"items": []}, ensure_ascii=False)
        else:
            content = f"[模拟回答] 已收到问题并基于本地上下文完成分析：{user_content[:80]}"
        return LLMCompletionResponse(
            content=content,
            tool_calls=(),
            finish_reason="stop",
            usage=None,
            provider=self.provider_name,
            model=self.model_name,
            is_mock=True,
        )


class MockEmbeddingProvider(EmbeddingProvider):
    """Simulated Embedding provider; always reports is_mock=True."""

    def __init__(self, *, model: str = "mock-embed") -> None:
        self._model = model.strip() or "mock-embed"

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def is_mock(self) -> bool:
        return True

    async def test_connectivity(self, timeout_ms: int = 5000) -> ConnectivityResult:
        start = time.perf_counter()
        latency_ms = max(1, int((time.perf_counter() - start) * 1000))
        return ConnectivityResult(
            target="embedding",
            provider=self.provider_name,
            ok=True,
            latency_ms=latency_ms,
            message="Mock Embedding provider ready (simulated mode, not real remote API)",
            is_mock=True,
        )

    async def embed_texts(
        self,
        texts: list[str],
        *,
        timeout_ms: int = 30000,
    ) -> EmbeddingBatchResult:
        vectors = [_deterministic_mock_vector(text, MOCK_EMBEDDING_DIM) for text in texts]
        return EmbeddingBatchResult(
            vectors=vectors,
            dim=MOCK_EMBEDDING_DIM,
            provider=self.provider_name,
            model=self._model,
            is_mock=True,
        )


class MockAudioCaptureProvider(AudioCaptureProvider):
    """Simulated audio device provider for CI and headless environments."""

    @property
    def is_mock(self) -> bool:
        return True

    def list_devices(self) -> list[dict[str, str]]:
        return [
            {"id": "default", "name": "Mock Loopback Output (Simulated)", "kind": "output"},
            {"id": "default", "name": "Mock Microphone Input (Simulated)", "kind": "input"},
        ]

    def list_device_inventory(self) -> AudioDeviceInventory:
        return AudioDeviceInventory(
            outputs=[
                AudioDeviceInfo(
                    id="default",
                    name="跟随系统默认输出设备",
                    is_default=True,
                    is_loopback=True,
                    sample_rate=48000,
                    channels=2,
                )
            ],
            inputs=[
                AudioDeviceInfo(
                    id="default",
                    name="跟随系统默认麦克风",
                    is_default=True,
                    is_loopback=False,
                    sample_rate=48000,
                    channels=1,
                )
            ],
            backend="mock",
            is_mock=True,
        )
