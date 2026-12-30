"""Application factory and CLI entrypoint (`python -m app.main`)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import socket
import threading
import sys
import time
import weakref
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager

import httpx
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import APP_VERSION
from app.api.routes_connectivity import router as connectivity_router
from app.api.routes_diagnostics import router as diagnostics_router
from app.api.routes_explain import router as explain_router
from app.api.routes_health import router as health_router
from app.api.routes_kb import router as kb_router
from app.api.routes_network import router as network_router
from app.api.routes_realtime import router as realtime_router
from app.api.routes_secrets import router as secrets_router
from app.api.routes_settings import router as settings_router
from app.api.routes_v1enh import router as v1enh_router
from app.api.ws_events import WSConnectionManager
from app.api.ws_events import router as ws_router
from app.core.config import ConfigError, RuntimeConfig
from app.core.errors import AppError, ErrorCode, register_exception_handlers
from app.core.feature_flags import FeatureFlags
from app.core.logging import (
    RecentErrorBufferHandler,
    SecretRedactingFilter,
    attach_handler_to_root,
    configure_logging,
)
from app.core.secrets import InMemorySecretStore
from app.domain.diagnostics.ws_counter import WSEventCounter
from app.domain.explain.explainer import ExplainKBHit, ExplainKBSearchResult
from app.domain.explain.service import ExplainService
from app.domain.kb.relevance import select_effective_hits
from app.domain.kb.service import KBService
from app.domain.realtime.service import RealtimeService
from app.domain.session_state import SessionStateMachine
from app.domain.v1enh.service import V1EnhService
from app.providers.audio_wasapi import WasapiAudioCaptureProvider
from app.providers.base import AudioCaptureProvider, SpeakerDiarizationProvider
from app.providers.diarization import SherpaOnnxDiarizationProvider
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage import release_memory
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.v1enh_repo import V1EnhRepository
from app.storage.vector_store import LanceVectorStore

logger = logging.getLogger(__name__)


class _CountingWSConnectionManager(WSConnectionManager):
    """WSConnectionManager that counts every outgoing frame by event name (CCR-014).

    `backend/app/api/ws_events.py` is outside M18-BE-001's Allowed Modules, so counting is
    injected here at the single send choke point (`_WSClient.send_event`) instead of editing
    the gateway module. Only event names are counted; payloads are never inspected.
    """

    def __init__(self, counter: WSEventCounter) -> None:
        super().__init__()
        self._counter = counter

    def register(self, client: object) -> None:
        original_send = client.send_event  # type: ignore[attr-defined]

        async def _counted_send(event_type: object, payload: dict) -> object:
            result = await original_send(event_type, payload)
            self._counter.increment(event_type)
            return result

        client.send_event = _counted_send  # type: ignore[attr-defined]
        super().register(client)  # type: ignore[arg-type]


def build_ready_line(host: str, port: int, version: str = APP_VERSION) -> str:
    """Serialize the single-line stdout JSON startup handshake (Contract 01 Section 1)."""
    return json.dumps(
        {
            "event": "server.ready",
            "host": host,
            "port": port,
            "version": version,
        },
        separators=(",", ":"),
    )


async def search_effective_hits_for_explain(
    *,
    kb_repo: KBRepository,
    kb_service: KBService,
    query: str,
    kb_ids: Sequence[str] | None,
    meeting_topic: str | None,
    top_k: int,
) -> ExplainKBSearchResult:
    """Explain / ask retrieval path: hybrid search + CCR-016 effective-hit gate.

    ``POST /api/v1/kb/search`` is unaffected and keeps returning every hit with its scores.
    """
    if kb_ids:
        target_kb_ids = []
        for kid in kb_ids:
            kb = kb_repo.get_kb(kid)
            if kb is None:
                raise AppError(
                    code=ErrorCode.KB_NOT_FOUND, status_code=404,
                    message="关联知识库已删除，请检查会议知识库范围。",
                )
            if kb.enabled:
                target_kb_ids.append(kid)
    else:
        target_kb_ids = [kb.id for kb in kb_repo.list_kbs() if kb.enabled]
    chunk_count, _ = kb_repo.get_searchable_generation(target_kb_ids)
    if chunk_count == 0:
        return ExplainKBSearchResult(hits=[], kb_empty=True)

    search_res = await kb_service.search(
        query=query,
        kb_ids=target_kb_ids,
        top_k=top_k,
        meeting_topic=meeting_topic,
        require_vector_index=True,
    )
    relevant = [
        ExplainKBHit(
            chunk_id=h.chunk_id,
            doc_id=h.doc_id,
            kb_id=h.kb_id,
            doc_name=h.doc_name,
            version=h.version,
            heading_path=h.heading_path,
            content=h.content,
            score=h.score,
        )
        for h in select_effective_hits(query, search_res.hits)
    ]
    return ExplainKBSearchResult(hits=relevant, kb_empty=False, is_mock=bool(search_res.is_mock))


def create_app(
    config: RuntimeConfig | None = None,
    *,
    http_transport: httpx.AsyncBaseTransport | None = None,
    audio_provider: AudioCaptureProvider | None = None,
    diarization_provider: SpeakerDiarizationProvider | None = None,
    feature_flags: FeatureFlags | None = None,
    candidate: bool = False,
    official: bool = False,
    capability: str | None = None,
    w28_agent_enabled: bool | None = None,
    w29_audit_enabled: bool | None = None,
    w30_lineage_enabled: bool | None = None,
    w31_validation_enabled: bool | None = None,
    w32_handoff_enabled: bool | None = None,
) -> FastAPI:
    """Create and wire the Meeting Copilot FastAPI application."""
    runtime_config = config or RuntimeConfig.from_env()
    resolved_flags = feature_flags or FeatureFlags.from_runtime_config(runtime_config)
    secret_store = InMemorySecretStore()
    if candidate and runtime_config.data_dir.name != "j4-candidate":
        raise ConfigError("Invalid isolated directory")
    # An already upgraded database always needs lineage and deletion protection,
    # even on an ordinary restart without a desktop grant.
    protected = candidate or release_memory.needs_protection(runtime_config.db_path)
    enabled = (candidate or official) and bool(capability and re.fullmatch("[a-f0-9]{64}", capability))
    if official and (candidate or not runtime_config.is_production or not enabled or not protected):
        raise ConfigError("Invalid desktop memory session")
    if w28_agent_enabled is None:
        try:
            from app.agent import is_w28_agent_build
        except ModuleNotFoundError as exc:
            if exc.name == "app.agent":
                w28_enabled = False
            else:
                raise
        else:
            w28_enabled = is_w28_agent_build()
    else:
        w28_enabled = bool(w28_agent_enabled)
    if not w28_enabled:
        if w29_audit_enabled is True:
            raise ConfigError("Wave 29 audit requires Wave 28 agent mode")
        w29_enabled = False
    elif w29_audit_enabled is None:
        try:
            from app.agent import is_w29_audit_build
        except ModuleNotFoundError as exc:
            if exc.name == "app.agent":
                w29_enabled = False
            else:
                raise
        else:
            w29_enabled = bool(is_w29_audit_build())
    else:
        w29_enabled = bool(w29_audit_enabled)
    if not (w28_enabled and w29_enabled):
        if w30_lineage_enabled is True:
            raise ConfigError("Wave 30 lineage requires Wave 28 agent and Wave 29 audit modes")
        w30_enabled = False
    elif w30_lineage_enabled is None:
        try:
            from app.agent import is_w30_lineage_build
        except ModuleNotFoundError as exc:
            if exc.name == "app.agent":
                w30_enabled = False
            else:
                raise
        else:
            w30_enabled = bool(is_w30_lineage_build())
    else:
        w30_enabled = bool(w30_lineage_enabled)
    if not (w28_enabled and w29_enabled and w30_enabled):
        if w31_validation_enabled is True:
            raise ConfigError(
                "Wave 31 validation requires Wave 28 agent, Wave 29 audit, and Wave 30 lineage modes"
            )
        w31_enabled = False
    elif w31_validation_enabled is None:
        try:
            from app.agent import is_w31_validation_build
        except ModuleNotFoundError as exc:
            if exc.name == "app.agent":
                w31_enabled = False
            else:
                raise
        else:
            w31_enabled = bool(is_w31_validation_build())
    else:
        w31_enabled = bool(w31_validation_enabled)
    if not (w28_enabled and w29_enabled and w30_enabled and w31_enabled):
        if w32_handoff_enabled is True:
            raise ConfigError(
                "Wave 32 handoff requires Wave 28 agent, Wave 29 audit, Wave 30 lineage, and Wave 31 validation modes"
            )
        w32_enabled = False
    elif w32_handoff_enabled is None:
        try:
            from app.agent import is_w32_handoff_build
        except ModuleNotFoundError as exc:
            if exc.name == "app.agent":
                w32_enabled = False
            else:
                raise
        else:
            w32_enabled = bool(is_w32_handoff_build())
    else:
        w32_enabled = bool(w32_handoff_enabled)
    if w28_enabled and (candidate or official):
        raise ConfigError("Wave 28 agent cannot run alongside J4 memory mode")
    database = Database(runtime_config.db_path, decision_memory=protected,
                        sign_sources=enabled and runtime_config.runtime_profile == "production")
    settings_repo = SettingsRepository(database)
    kb_repo = KBRepository(database)
    meeting_repo = MeetingRepository(database)
    explain_repo = ExplainRepository(database)
    v1enh_repo = V1EnhRepository(database)
    vector_store = LanceVectorStore(runtime_config.lancedb_dir)
    provider_registry = ProviderRegistry(
        http_transport=http_transport,
        allow_mock=resolved_flags.mock_providers,
        system_proxy_state=runtime_config.system_proxy_state,
        system_proxy_url=runtime_config.system_proxy_url,
    )

    # Holder so V1EnhService can query RealtimeService active status without circular construction
    realtime_holder: list[RealtimeService] = []
    memory = None
    if enabled:
        from app.domain.decision_memory.service import Memory

        memory = Memory(database)

    w30_tracker_holder: list[object] = []
    w32_receipt_holder: list[object] = []

    def on_delete(mid: str) -> None:
        if memory is not None:
            memory.invalidate()
        explain_service.invalidate_meeting(mid)
        if w30_tracker_holder:
            w30_tracker_holder[0].invalidate_meeting(mid)  # type: ignore[attr-defined]
        if w32_receipt_holder:
            w32_receipt_holder[0].revoke_meeting(mid)  # type: ignore[attr-defined]

    v1enh_service = V1EnhService(
        v1enh_repo=v1enh_repo,
        meeting_repo=meeting_repo,
        explain_repo=explain_repo,
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=provider_registry,
        summary_evidence_fn=lambda row: explain_service.verified_sources.resolve(row),
        on_meeting_deleted=on_delete,
        is_meeting_active_fn=lambda mid: bool(
            realtime_holder and realtime_holder[0].is_meeting_active(mid)
        ),
    )

    kb_service = KBService(
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=provider_registry,
        vector_store=vector_store,
        kb_files_dir=runtime_config.kb_files_dir,
        usage_recorder=v1enh_service.record_usage,
    )
    session_state = SessionStateMachine()
    ws_event_counter = WSEventCounter()
    ws_manager = _CountingWSConnectionManager(ws_event_counter)
    resolved_audio_provider: AudioCaptureProvider = audio_provider or WasapiAudioCaptureProvider()
    resolved_diarization_provider: SpeakerDiarizationProvider = (
        diarization_provider or SherpaOnnxDiarizationProvider()
    )

    # Ensure database schema exists even when tests call TestClient without lifespan context
    database.initialize()

    async def _kb_search_for_explain(
        query: str,
        kb_ids: Sequence[str] | None,
        meeting_topic: str | None,
        top_k: int,
    ) -> ExplainKBSearchResult:
        return await search_effective_hits_for_explain(
            kb_repo=kb_repo,
            kb_service=kb_service,
            query=query,
            kb_ids=kb_ids,
            meeting_topic=meeting_topic,
            top_k=top_k,
        )

    explain_service = ExplainService(
        explain_repo=explain_repo,
        meeting_repo=meeting_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=provider_registry,
        kb_search_fn=_kb_search_for_explain,
        event_sink=ws_manager.broadcast_event,
        usage_recorder=v1enh_service.record_usage,
    )

    def _lookup_kb_enabled(kb_id: str) -> bool | None:
        kb = kb_repo.get_kb(kb_id)
        return kb.enabled if kb is not None else None

    realtime_service = RealtimeService(
        meeting_repo=meeting_repo,
        settings_repo=settings_repo,
        secret_store=secret_store,
        provider_registry=provider_registry,
        audio_provider=resolved_audio_provider,
        feature_flags=resolved_flags,
        runtime_profile=runtime_config.runtime_profile,
        event_sink=ws_manager.broadcast_event,
        on_utterance_final=explain_service.on_utterance_final,
        on_session_ending=explain_service.on_session_ending,
        hotwords_provider=v1enh_service.get_active_hotwords_for_asr,
        kb_lookup_fn=_lookup_kb_enabled,
        usage_recorder=v1enh_service.record_usage,
        diarization_provider=resolved_diarization_provider,
    )
    realtime_holder.append(realtime_service)

    w28_registry = None
    w28_runner = None
    w30_tracker = None
    w32_receipt_store = None
    if w28_enabled:
        from app.agent.prepare import create_prepare_graph, probe_prepare_runtime
        from app.agent.registry import assemble_agent_registry
        from app.agent.runner import AgentTaskRunner
        from app.agent.scope import ReadOnlyScopeAdapter

        w28_scope = ReadOnlyScopeAdapter(
            list_meetings=v1enh_service.list_meetings,
            list_meeting_utterances=realtime_service.list_meeting_utterances,
        )
        if w29_enabled and w30_enabled:
            from app.agent.dependencies import SelectionDependencyTracker
            from app.agent.scope import ReadOnlyAuditScopeAdapter, ReadOnlyLineageScopeAdapter
            from app.agent.tasks.audit import create_audit_graph, probe_audit_runtime
            from app.agent.tasks.lineage import create_lineage_graph, probe_lineage_runtime

            w30_tracker = SelectionDependencyTracker()
            w30_tracker_holder.append(w30_tracker)
            w29_scope = ReadOnlyAuditScopeAdapter(
                list_meetings=v1enh_service.list_meetings,
                list_meeting_utterances=realtime_service.list_meeting_utterances,
                list_knowledge_bases=kb_service.list_kbs,
                list_kb_documents=kb_service.list_documents,
                get_document_detail=kb_service.get_document_preview,
            )
            w30_scope = ReadOnlyLineageScopeAdapter(
                list_meetings=v1enh_service.list_meetings,
                list_meeting_utterances=realtime_service.list_meeting_utterances,
            )
            validation_kwargs: dict[str, object] = {}
            handoff_kwargs: dict[str, object] = {}
            if w31_enabled:
                from app.agent.scope import ReadOnlyValidationScopeAdapter
                from app.agent.tasks.validation import (
                    create_validation_graph,
                    probe_validation_runtime,
                )

                w31_scope = ReadOnlyValidationScopeAdapter(
                    list_meetings=v1enh_service.list_meetings,
                    list_meeting_utterances=realtime_service.list_meeting_utterances,
                    list_knowledge_bases=kb_service.list_kbs,
                    list_kb_documents=kb_service.list_documents,
                    get_document_detail=kb_service.get_document_preview,
                )
                validation_kwargs = {
                    "validation_enabled": True,
                    "validation_scope_verifier": w31_scope.verify_scope,
                    "validation_reread_scope_verifier": w31_scope.verify_reread_scope,
                    "validation_candidate_verifier": w31_scope.verify_candidates,
                    "validation_graph_factory": create_validation_graph,
                    "validation_runtime_probe": probe_validation_runtime,
                }
                if w32_enabled:
                    from app.agent.receipts import HandoffReceiptStore
                    from app.agent.scope import ReadOnlyHandoffScopeAdapter
                    from app.agent.tasks.handoff import (
                        create_handoff_graph,
                        probe_handoff_runtime,
                    )

                    w32_receipt_store = HandoffReceiptStore()
                    w32_receipt_holder.append(w32_receipt_store)
                    w32_scope = ReadOnlyHandoffScopeAdapter(
                        list_meetings=v1enh_service.list_meetings,
                        list_meeting_utterances=realtime_service.list_meeting_utterances,
                        list_knowledge_bases=kb_service.list_kbs,
                        list_kb_documents=kb_service.list_documents,
                        get_document_detail=kb_service.get_document_preview,
                    )
                    handoff_kwargs = {
                        "handoff_enabled": True,
                        "handoff_scope_verifier": w32_scope.verify_scope,
                        "handoff_reread_scope_verifier": w32_scope.verify_reread_scope,
                        "handoff_candidate_verifier": w32_scope.verify_candidates,
                        "handoff_graph_factory": create_handoff_graph,
                        "handoff_runtime_probe": probe_handoff_runtime,
                        "handoff_receipt_store": w32_receipt_store,
                    }
            w28_registry = assemble_agent_registry(
                prepare_enabled=True,
                audit_enabled=True,
                lineage_enabled=True,
                prepare_scope_verifier=w28_scope.verify_scope,
                prepare_candidate_verifier=w28_scope.verify_candidates,
                prepare_graph_factory=create_prepare_graph,
                prepare_runtime_probe=probe_prepare_runtime,
                audit_scope_verifier=w29_scope.verify_scope,
                audit_candidate_verifier=w29_scope.verify_candidates,
                audit_graph_factory=create_audit_graph,
                audit_runtime_probe=probe_audit_runtime,
                lineage_scope_verifier=w30_scope.verify_scope,
                lineage_reread_scope_verifier=w30_scope.verify_reread_scope,
                lineage_candidate_verifier=w30_scope.verify_candidates,
                lineage_graph_factory=create_lineage_graph,
                lineage_runtime_probe=probe_lineage_runtime,
                dependency_tracker=w30_tracker,
                **validation_kwargs,  # type: ignore[arg-type]
                **handoff_kwargs,  # type: ignore[arg-type]
            )
        elif w29_enabled:
            from app.agent.scope import ReadOnlyAuditScopeAdapter
            from app.agent.tasks.audit import create_audit_graph, probe_audit_runtime

            w29_scope = ReadOnlyAuditScopeAdapter(
                list_meetings=v1enh_service.list_meetings,
                list_meeting_utterances=realtime_service.list_meeting_utterances,
                list_knowledge_bases=kb_service.list_kbs,
                list_kb_documents=kb_service.list_documents,
                get_document_detail=kb_service.get_document_preview,
            )
            w28_registry = assemble_agent_registry(
                prepare_enabled=True,
                audit_enabled=True,
                prepare_scope_verifier=w28_scope.verify_scope,
                prepare_candidate_verifier=w28_scope.verify_candidates,
                prepare_graph_factory=create_prepare_graph,
                prepare_runtime_probe=probe_prepare_runtime,
                audit_scope_verifier=w29_scope.verify_scope,
                audit_candidate_verifier=w29_scope.verify_candidates,
                audit_graph_factory=create_audit_graph,
                audit_runtime_probe=probe_audit_runtime,
            )
        else:
            w28_registry = assemble_agent_registry(
                prepare_enabled=True,
                audit_enabled=False,
                prepare_scope_verifier=w28_scope.verify_scope,
                prepare_candidate_verifier=w28_scope.verify_candidates,
                prepare_graph_factory=create_prepare_graph,
                prepare_runtime_probe=probe_prepare_runtime,
            )
        w28_runner = AgentTaskRunner(**w28_registry.build_runner_kwargs())

    secret_filter = SecretRedactingFilter(
        secret_values_provider=lambda: [
            runtime_config.auth_token,
            *([capability] if capability else []),
            *secret_store.iter_secret_values(),
        ]
    )
    # In-memory ring buffer of recent WARNING+ records for the diagnostics bundle.
    error_buffer = RecentErrorBufferHandler()
    error_buffer.addFilter(secret_filter)
    attach_handler_to_root(error_buffer)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database.initialize()
        try:
            kb_consistency = kb_service.recover_after_restart()
            if not kb_consistency.ok:
                logger.warning(
                    "Knowledge base consistency audit found %d issue(s) at startup; reindex required",
                    len(kb_consistency.issues),
                )
        except Exception:
            logger.exception("Knowledge base startup recovery failed")
        orphaned_meetings = meeting_repo.finalize_orphaned_meetings()
        if orphaned_meetings:
            logger.warning(
                "Marked %d orphaned meeting(s) as ended after backend restart",
                orphaned_meetings,
            )
        app.state.started_at = time.monotonic()
        try:
            yield
        finally:
            await realtime_service.shutdown()
            if w28_runner is not None:
                await w28_runner.shutdown()
            try:
                await asyncio.to_thread(resolved_audio_provider.shutdown)
            except Exception:
                logger.exception("Audio capture provider shutdown failed")
            await explain_service.shutdown()
            await provider_registry.aclose()

    app = FastAPI(
        title="Meeting Copilot Local Core",
        version=APP_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    app.state.config = runtime_config
    app.state.feature_flags = resolved_flags
    app.state.secret_store = secret_store
    app.state.secret_filter = secret_filter
    app.state.error_buffer = error_buffer
    app.state.ws_event_counter = ws_event_counter
    # Detach the per-app buffer handler once the app object is garbage-collected.
    weakref.finalize(app, logging.getLogger().removeHandler, error_buffer)
    app.state.database = database
    app.state.settings_repo = settings_repo
    app.state.kb_repo = kb_repo
    app.state.meeting_repo = meeting_repo
    app.state.explain_repo = explain_repo
    app.state.v1enh_repo = v1enh_repo
    app.state.vector_store = vector_store
    app.state.kb_service = kb_service
    app.state.provider_registry = provider_registry
    app.state.audio_provider = resolved_audio_provider
    app.state.diarization_provider = resolved_diarization_provider
    app.state.explain_service = explain_service
    app.state.realtime_service = realtime_service
    app.state.v1enh_service = v1enh_service
    app.state.session_state = session_state
    app.state.ws_manager = ws_manager
    app.state.w28_agent_registry = w28_registry
    app.state.w28_agent_runner = w28_runner
    app.state.w30_dependency_tracker = w30_tracker
    app.state.w32_handoff_receipt_store = w32_receipt_store
    app.state.started_at = time.monotonic()

    cors_allow_headers = ["Content-Type", "X-MC-Token", "Accept"]
    if w28_enabled:
        cors_allow_headers.extend(["X-MC-Agent-Session", "X-MC-Agent-Generation"])
        from app.api.routes_agent import AgentAccessLogFilter, AgentRoutesMiddleware

        access_logger = logging.getLogger("uvicorn.access")
        access_filter = AgentAccessLogFilter()
        access_logger.addFilter(access_filter)
        weakref.finalize(app, access_logger.removeFilter, access_filter)
        # Registered BEFORE CORSMiddleware so Starlette runs CORSMiddleware outermost
        # and AgentRoutesMiddleware immediately after preflight, before FastAPI routing.
        app.add_middleware(
            AgentRoutesMiddleware,
            runner=w28_runner,
            token=runtime_config.auth_token,
            registry=w28_registry,
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["null"],
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_credentials=False,
        allow_methods=["GET", "PUT", "PATCH", "POST", "DELETE", "OPTIONS"],
        allow_headers=cors_allow_headers,
        expose_headers=["Content-Disposition"],
    )

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(settings_router)
    app.include_router(secrets_router)
    app.include_router(connectivity_router)
    if memory is not None:
        from app.api.routes_decision_memory import MemoryRoutes

        app.add_middleware(MemoryRoutes, service=memory,
                           token=runtime_config.auth_token, capability=capability)
    app.include_router(network_router)
    app.include_router(kb_router)
    app.include_router(realtime_router)
    app.include_router(explain_router)
    app.include_router(v1enh_router)
    app.include_router(diagnostics_router)
    app.include_router(ws_router)

    return app


class _ReadySignalingServer(uvicorn.Server):
    """Uvicorn server subclass that emits `server.ready` JSON once sockets are bound."""

    def __init__(
        self,
        config: uvicorn.Config,
        *,
        on_ready: Callable[[str, int], None],
    ) -> None:
        super().__init__(config)
        self._on_ready = on_ready

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if not self.started:
            return
        bound_host = self.config.host
        bound_port = self.config.port
        if self.servers:
            for srv in self.servers:
                if srv.sockets:
                    sockname = srv.sockets[0].getsockname()
                    bound_host = str(sockname[0])
                    bound_port = int(sockname[1])
                    break
        self._on_ready(bound_host, bound_port)


def _pipe_capability(stream) -> str | None:
    frames = []

    def read():
        try:
            with stream:
                frames.append(stream.read(71))
        except (ValueError, OSError):
            pass

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(timeout=2)
    if reader.is_alive() or not frames:
        return None
    frame = re.fullmatch(rb"J4/1 ([a-f0-9]{64})\n", frames[0])
    return frame[1].decode() if frame else None


def run_server(
    config: RuntimeConfig | None = None, *, candidate: bool = False, desktop_grant: str | None = None,
) -> None:
    """Start the local uvicorn server on 127.0.0.1 and emit stdout readiness JSON."""
    runtime_config = config or RuntimeConfig.from_env()
    if desktop_grant is not None:
        app = create_app(runtime_config, official=True, capability=desktop_grant)
    elif candidate:
        app = create_app(runtime_config, candidate=True, capability=_pipe_capability(sys.stdin.buffer))
    else:
        app = create_app(runtime_config)
    configure_logging(
        level=runtime_config.log_level,
        secret_filter=app.state.secret_filter,
        file_enabled=runtime_config.log_file_enabled,
        log_dir=runtime_config.logs_dir,
        extra_handlers=[app.state.error_buffer],
    )

    if len(runtime_config.auth_token) < 32:
        logger.warning("MC_AUTH_TOKEN is shorter than 32 characters; use high-entropy tokens in production")

    def _emit_ready(host: str, port: int) -> None:
        sys.stdout.write(build_ready_line(host, port, APP_VERSION) + "\n")
        sys.stdout.flush()

    uv_config = uvicorn.Config(
        app=app,
        host=runtime_config.host,
        port=runtime_config.port,
        log_config=None,
        access_log=not candidate and desktop_grant is None,
    )
    server = _ReadySignalingServer(uv_config, on_ready=_emit_ready)
    server.run()


def main() -> None:
    try:
        config = RuntimeConfig.from_env()
    except ConfigError as exc:
        sys.stderr.write(f"Configuration error: {exc}\n")
        sys.stderr.flush()
        raise SystemExit(2) from exc

    if sys.argv[1:] == ["--j4-candidate"]:
        run_server(config, candidate=True)
    else:
        run_server(config)


if __name__ == "__main__":
    main()
