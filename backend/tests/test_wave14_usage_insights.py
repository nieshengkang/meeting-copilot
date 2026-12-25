"""Wave 14 backend unit & API tests for usage insights (CCR-006 / Decision 17)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.feature_flags import FeatureFlags
from app.core.secrets import InMemorySecretStore
from app.domain.realtime.service import RealtimeService
from app.domain.v1enh.service import V1EnhService
from app.domain.v1enh.usage import (
    PRICING_UPDATED_AT,
    compute_usage_window,
    estimate_cost_cny,
    record_usage_entry,
    resolve_unit_price_ref,
)
from app.providers.registry import ProviderRegistry
from app.storage.database import SCHEMA_VERSION, Database
from app.storage.explain_repo import ExplainRepository
from app.storage.kb_repo import KBRepository
from app.storage.meeting_repo import MeetingRepository
from app.storage.settings_repo import SettingsRepository
from app.storage.v1enh_repo import V1EnhRepository


def _build_v1enh_service(tmp_path: Path) -> tuple[Database, V1EnhRepository, MeetingRepository, V1EnhService]:
    db = Database(tmp_path / "wave14_unit.db")
    db.initialize()
    v1enh_repo = V1EnhRepository(db)
    meeting_repo = MeetingRepository(db)
    explain_repo = ExplainRepository(db)
    kb_repo = KBRepository(db)
    settings_repo = SettingsRepository(db)
    secrets = InMemorySecretStore()
    registry = ProviderRegistry(allow_mock=True)
    service = V1EnhService(
        v1enh_repo=v1enh_repo,
        meeting_repo=meeting_repo,
        explain_repo=explain_repo,
        kb_repo=kb_repo,
        settings_repo=settings_repo,
        secret_store=secrets,
        provider_registry=registry,
    )
    return db, v1enh_repo, meeting_repo, service


def test_schema_version_unchanged_and_created_at_index_exists(tmp_path: Path) -> None:
    db = Database(tmp_path / "idx_check.db")
    db.initialize()
    # Wave 14 introduced no migration (stays v6); Wave 18 bumped to v7; Wave 22 (CCR-024) bumped to v8.
    assert SCHEMA_VERSION == 8
    with db.connection() as conn:
        indexes = {
            str(row["name"])
            for row in conn.execute("PRAGMA index_list(usage_records)").fetchall()
        }
    assert "idx_usage_records_created_at" in indexes


def test_provider_reference_pricing_table_and_fallback_rates() -> None:
    # Volcengine ASR 2.0 (`seedasr_*`): ¥1.00 / hour
    volc_ref = resolve_unit_price_ref(kind="asr", provider="volcengine", model="seedasr_twopass")
    assert volc_ref.basis == "provider_table"
    assert volc_ref.cny_per_unit == pytest.approx(1.0)
    assert volc_ref.updated_at == PRICING_UPDATED_AT
    assert estimate_cost_cny(
        kind="asr", is_mock=False, audio_ms=3_600_000, provider="volcengine", model="seedasr_twopass"
    ) == pytest.approx(1.0, rel=1e-6)

    # Volcengine ASR 1.0 (`bigmodel_*`, historical model price): ¥4.50 / hour
    volc10_ref = resolve_unit_price_ref(kind="asr", provider="volcengine", model="bigmodel_twopass")
    assert volc10_ref.basis == "provider_table"
    assert volc10_ref.cny_per_unit == pytest.approx(4.5)
    assert estimate_cost_cny(
        kind="asr", is_mock=False, audio_ms=3_600_000, provider="volcengine", model="bigmodel_twopass"
    ) == pytest.approx(4.5, rel=1e-6)

    # DashScope paraformer-realtime-v2: ¥0.864 / hour (0.00024 CNY / second)
    ds_asr_ref = resolve_unit_price_ref(kind="asr", provider="dashscope", model="paraformer-realtime-v2")
    assert ds_asr_ref.basis == "provider_table"
    assert ds_asr_ref.cny_per_unit == pytest.approx(0.864)
    assert estimate_cost_cny(
        kind="asr", is_mock=False, audio_ms=3_600_000, provider="dashscope", model="paraformer-realtime-v2"
    ) == pytest.approx(0.864, rel=1e-6)

    # DashScope fun-asr-realtime / qwen3-asr-flash-realtime: ¥1.188 / hour (0.00033 CNY / second)
    for ds_model in ("fun-asr-realtime", "qwen3-asr-flash-realtime"):
        assert resolve_unit_price_ref(
            kind="asr", provider="dashscope", model=ds_model
        ).cny_per_unit == pytest.approx(1.188)
        assert estimate_cost_cny(
            kind="asr", is_mock=False, audio_ms=3_600_000, provider="dashscope", model=ds_model
        ) == pytest.approx(1.188, rel=1e-6)

    # Tencent realtime ASR: ¥3.20 / hour (pay-as-you-go, 0~299 h/day tier)
    tc_asr_ref = resolve_unit_price_ref(kind="asr", provider="tencent", model="16k_zh")
    assert tc_asr_ref.basis == "provider_table"
    assert tc_asr_ref.cny_per_unit == pytest.approx(3.2)
    assert estimate_cost_cny(
        kind="asr", is_mock=False, audio_ms=3_600_000, provider="tencent", model="16k_zh"
    ) == pytest.approx(3.2, rel=1e-6)

    # Generic ASR fallback for unrecognized providers: ¥0.144 / hour
    gen_asr_ref = resolve_unit_price_ref(kind="asr", provider="acme-asr", model="unknown")
    assert gen_asr_ref.basis == "generic"
    assert estimate_cost_cny(
        kind="asr", is_mock=False, audio_ms=3_600_000, provider="acme-asr", model="unknown"
    ) == pytest.approx(0.144, rel=1e-6)

    # DashScope qwen-plus LLM (both dashscope and qwen preset provider IDs): input 0.0008 / output 0.002 per 1K
    qwen_ref = resolve_unit_price_ref(kind="llm", provider="dashscope", model="qwen-plus-latest")
    assert qwen_ref.basis == "provider_table"
    qwen_alias_ref = resolve_unit_price_ref(kind="llm", provider="qwen", model="qwen-plus")
    assert qwen_alias_ref.basis == "provider_table"
    assert estimate_cost_cny(
        kind="llm", is_mock=False, input_tokens=10_000, output_tokens=5_000, provider="qwen", model="qwen-plus"
    ) == pytest.approx(0.018, rel=1e-6)

    # Unrecognized LLM falls back to generic 0.002 / 0.006 per 1K
    ds_llm_ref = resolve_unit_price_ref(kind="llm", provider="openai_compat", model="deepseek-chat")
    assert ds_llm_ref.basis == "generic"
    assert estimate_cost_cny(
        kind="llm", is_mock=False, input_tokens=1000, output_tokens=500, provider="openai_compat", model="deepseek-chat"
    ) == pytest.approx(0.005, rel=1e-6)

    # DashScope text-embedding-v3 / v4 (dashscope & qwen aliases): 0.0005 / 1K
    emb_ref = resolve_unit_price_ref(kind="embedding", provider="dashscope", model="text-embedding-v4")
    assert emb_ref.basis == "provider_table"
    emb_qwen_ref = resolve_unit_price_ref(kind="embedding", provider="qwen", model="text-embedding-v4")
    assert emb_qwen_ref.basis == "provider_table"
    assert estimate_cost_cny(
        kind="embedding", is_mock=False, input_tokens=10_000, provider="qwen", model="text-embedding-v4"
    ) == pytest.approx(0.005, rel=1e-6)

    # Generic embedding fallback: 0.0005 / 1K
    gen_emb_ref = resolve_unit_price_ref(kind="embedding", provider="ollama", model="bge-m3")
    assert gen_emb_ref.basis == "generic"
    assert estimate_cost_cny(
        kind="embedding", is_mock=False, input_tokens=10_000, provider="ollama", model="bge-m3"
    ) == pytest.approx(0.005, rel=1e-6)

    # Mock ALWAYS costs 0.0 regardless of provider/model
    mock_ref = resolve_unit_price_ref(kind="asr", provider="volcengine", model="seedasr_twopass", is_mock=True)
    assert mock_ref.basis == "mock"
    assert estimate_cost_cny(
        kind="asr", is_mock=True, audio_ms=3_600_000, provider="volcengine", model="seedasr_twopass"
    ) == 0.0


def test_timezone_window_bucketing_zero_fill_and_mock_isolation(tmp_path: Path) -> None:
    _, repo, _, service = _build_v1enh_service(tmp_path)
    frozen_now = datetime(2026, 12, 6, 7, 30, 0, tzinfo=timezone.utc)  # 2026-12-06 15:30 UTC+8

    # Record at 2026-12-05T16:30:00Z -> UTC+8 is 2026-12-06 00:30, UTC+0 is 2026-12-05 16:30!
    record_usage_entry(
        repo,
        meeting_id=None,
        kind="asr",
        provider="volcengine",
        model="seedasr_twopass",
        is_mock=False,
        audio_ms=3_600_000,
        created_at="2026-12-05T16:30:00Z",
    )
    # Historical record with pre-existing persisted cost (must NOT be recalculated)
    repo.record_usage(
        record_id="usg_hist_fixed",
        meeting_id=None,
        kind="asr",
        provider="dashscope",
        model="paraformer-realtime-v2",
        is_mock=False,
        audio_ms=3_600_000,
        estimated_cost_cny=0.144,
        created_at="2026-12-04T08:00:00Z",
    )
    # Mock record on 2026-12-03
    record_usage_entry(
        repo,
        meeting_id=None,
        kind="llm",
        provider="mock",
        model="mock-gpt",
        is_mock=True,
        input_tokens=5000,
        output_tokens=2000,
        created_at="2026-12-03T06:00:00Z",
    )

    # Check UTC+8 bucketing & 7d zero-fill
    daily_cn = service.get_daily_usage(
        range_key="7d", tz_offset_minutes=480, include_mock=False, now_utc=frozen_now
    )
    assert len(daily_cn.days) == 7
    assert [d.date for d in daily_cn.days] == [
        "2026-11-30",
        "2026-12-01",
        "2026-12-02",
        "2026-12-03",
        "2026-12-04",
        "2026-12-05",
        "2026-12-06",
    ]
    by_date_cn = {d.date: d for d in daily_cn.days}
    assert by_date_cn["2026-12-06"].estimated_cost_cny == pytest.approx(1.0)
    assert by_date_cn["2026-12-05"].estimated_cost_cny == 0.0
    assert by_date_cn["2026-12-04"].estimated_cost_cny == pytest.approx(0.144)  # NOT recalculated!
    assert by_date_cn["2026-12-03"].llm_input_tokens == 0  # Mock excluded

    # Check UTC+0 bucketing: 2026-12-05T16:30:00Z falls on 2026-12-05!
    daily_utc = service.get_daily_usage(
        range_key="7d", tz_offset_minutes=0, include_mock=True, now_utc=frozen_now
    )
    by_date_utc = {d.date: d for d in daily_utc.days}
    assert by_date_utc["2026-12-05"].estimated_cost_cny == pytest.approx(1.0)
    assert by_date_utc["2026-12-06"].estimated_cost_cny == 0.0
    assert by_date_utc["2026-12-03"].llm_input_tokens == 5000
    assert by_date_utc["2026-12-03"].estimated_cost_cny == 0.0
    assert by_date_utc["2026-12-03"].has_mock_usage is True

    # Check 30d & month lengths
    _, _, dates_30 = compute_usage_window(range_key="30d", tz_offset_minutes=480, now_utc=frozen_now)
    _, _, dates_month = compute_usage_window(range_key="month", tz_offset_minutes=480, now_utc=frozen_now)
    assert len(dates_30) == 30
    assert len(dates_month) == 6
    assert dates_month[0] == "2026-12-01"
    assert dates_month[-1] == "2026-12-06"

    # Check provider breakdown keeps historical cost intact & sorts by cost DESC
    prov_real = service.get_usage_by_provider(
        range_key="30d", tz_offset_minutes=480, include_mock=False, now_utc=frozen_now
    )
    assert len(prov_real.items) == 2
    assert prov_real.items[0].provider == "volcengine"
    assert prov_real.items[0].estimated_cost_cny == pytest.approx(1.0)
    assert prov_real.items[1].provider == "dashscope"
    assert prov_real.items[1].estimated_cost_cny == pytest.approx(0.144)
    assert prov_real.items[1].unit_price_ref.basis == "provider_table"
    assert prov_real.total.estimated_cost_cny == pytest.approx(1.144)
    assert prov_real.total.has_mock_usage is False


def test_realtime_dual_channel_asr_records_one_entry_per_active_channel(tmp_path: Path) -> None:
    db = Database(tmp_path / "dual_asr.db")
    db.initialize()
    meeting_repo = MeetingRepository(db)
    settings_repo = SettingsRepository(db)
    secrets = InMemorySecretStore()
    registry = ProviderRegistry(allow_mock=True)

    recorded: list[dict[str, object]] = []

    def _capture_usage(**kwargs: object) -> None:
        recorded.append(dict(kwargs))

    svc = RealtimeService(
        meeting_repo=meeting_repo,
        settings_repo=settings_repo,
        secret_store=secrets,
        provider_registry=registry,
        feature_flags=FeatureFlags(),
        runtime_profile="development",
        usage_recorder=_capture_usage,
    )

    async def _run() -> None:
        # 1. Dual channel (loopback + mic) -> 2 ASR usage records
        await svc.handle_control(
            action="start", meeting_title="双路会议", source_mode="mock", mic_enabled=True
        )
        await asyncio.sleep(0.05)
        await svc.handle_control(action="stop")
        assert len(recorded) == 2
        assert all(r["kind"] == "asr" and int(r["audio_ms"]) > 0 for r in recorded)  # type: ignore[arg-type]

        # 2. Single channel (loopback only, mic disabled) -> 1 ASR usage record
        recorded.clear()
        await svc.handle_control(
            action="start", meeting_title="单路会议", source_mode="mock", mic_enabled=False
        )
        await asyncio.sleep(0.05)
        await svc.handle_control(action="stop")
        assert len(recorded) == 1
        assert recorded[0]["kind"] == "asr"

    asyncio.run(_run())


def test_usage_insights_api_auth_validation_breakdown_daily_and_cascade(
    app_factory: Callable[..., FastAPI],
    auth_headers: dict[str, str],
) -> None:
    app = app_factory()
    with TestClient(app) as client:
        # 1. Auth required
        assert client.get("/api/v1/usage/by-provider").status_code == 401
        assert client.get("/api/v1/usage/daily").status_code == 401

        # 2. Query param validation (422)
        assert (
            client.get("/api/v1/usage/daily", params={"range": "all"}, headers=auth_headers).status_code
            == 422
        )
        assert (
            client.get(
                "/api/v1/usage/by-provider",
                params={"tz_offset_minutes": 999},
                headers=auth_headers,
            ).status_code
            == 422
        )

        # 3. Seed realistic multi-provider + mock usage records via app state services
        v1enh_svc: V1EnhService = app.state.v1enh_service
        meeting_repo: MeetingRepository = app.state.meeting_repo
        meeting_repo.create_meeting(
            meeting_id="mtg_w14_1",
            title="Wave 14 评审",
            kb_ids=["default"],
            source_mode="live",
            status="ended",
        )
        v1enh_svc.record_usage(
            meeting_id="mtg_w14_1",
            kind="asr",
            provider="volcengine",
            model="seedasr_twopass",
            is_mock=False,
            audio_ms=3_600_000,
        )
        v1enh_svc.record_usage(
            meeting_id="mtg_w14_1",
            kind="llm",
            provider="dashscope",
            model="qwen-plus",
            is_mock=False,
            input_tokens=10_000,
            output_tokens=5_000,
        )
        v1enh_svc.record_usage(
            meeting_id="mtg_w14_1",
            kind="llm",
            provider="openai_compat",
            model="deepseek-chat",
            is_mock=False,
            input_tokens=2_000,
            output_tokens=1_000,
        )
        v1enh_svc.record_usage(
            meeting_id="mtg_w14_1",
            kind="asr",
            provider="mock",
            model="mock-asr",
            is_mock=True,
            audio_ms=60_000,
        )

        # 4. /usage/by-provider default (include_mock=false)
        bp = client.get(
            "/api/v1/usage/by-provider",
            params={"range": "30d", "tz_offset_minutes": 480},
            headers=auth_headers,
        )
        assert bp.status_code == 200, bp.text
        bp_data = bp.json()
        assert bp_data["pricing_updated_at"] == PRICING_UPDATED_AT
        assert bp_data["window"]["range"] == "30d"
        assert bp_data["window"]["from"] is not None
        assert bp_data["window"]["tz_offset_minutes"] == 480
        assert len(bp_data["items"]) == 3
        assert all(not item["is_mock"] for item in bp_data["items"])
        assert bp_data["items"][0]["provider"] == "volcengine"
        assert bp_data["items"][0]["unit_price_ref"]["basis"] == "provider_table"
        assert bp_data["items"][2]["provider"] == "openai_compat"
        assert bp_data["items"][2]["unit_price_ref"]["basis"] == "generic"
        assert bp_data["total"]["estimated_cost_cny"] == pytest.approx(1.0 + 0.018 + 0.01, rel=1e-4)

        # include_mock=true brings in mock row with 0.0 cost
        bp_mock = client.get(
            "/api/v1/usage/by-provider",
            params={"range": "all", "include_mock": "true"},
            headers=auth_headers,
        )
        assert bp_mock.status_code == 200
        bm = bp_mock.json()
        assert bm["window"]["from"] is None
        assert len(bm["items"]) == 4
        assert bm["items"][-1]["is_mock"] is True
        assert bm["items"][-1]["estimated_cost_cny"] == 0.0
        assert bm["items"][-1]["unit_price_ref"]["basis"] == "mock"
        assert bm["total"]["has_mock_usage"] is True

        # 5. /usage/daily returns exact 7 days and reflects today's totals
        dl = client.get(
            "/api/v1/usage/daily",
            params={"range": "7d", "tz_offset_minutes": 480},
            headers=auth_headers,
        )
        assert dl.status_code == 200, dl.text
        dl_data = dl.json()
        assert len(dl_data["days"]) == 7
        assert sum(d["estimated_cost_cny"] for d in dl_data["days"]) == pytest.approx(
            1.028, rel=1e-4
        )

        # 6. Existing /usage/summary contract remains intact
        summary = client.get(
            "/api/v1/usage/summary",
            params={"meeting_id": "mtg_w14_1"},
            headers=auth_headers,
        )
        assert summary.status_code == 200
        s_data = summary.json()
        assert set(s_data.keys()) == {"meeting", "total"}
        assert s_data["meeting"]["meeting_id"] == "mtg_w14_1"
        assert s_data["meeting"]["estimated_cost_cny"] == pytest.approx(1.028, rel=1e-4)

        # 7. Deleting meeting cascades usage_records (OD-022)
        del_resp = client.delete("/api/v1/meetings/mtg_w14_1", headers=auth_headers)
        assert del_resp.status_code == 200
        bp_after = client.get("/api/v1/usage/by-provider", headers=auth_headers).json()
        assert bp_after["items"] == []
        assert bp_after["total"]["estimated_cost_cny"] == 0.0
