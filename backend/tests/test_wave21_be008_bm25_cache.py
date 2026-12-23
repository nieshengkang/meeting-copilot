"""M21-BE-008 (Wave 21) — 缓存分词和 BM25 索引回归与并发/失效测试。

覆盖：
- AC-1：同一代次连续查询复用缓存不重复分词；上传、覆盖、更新启停、删除、重建后立即生效；跨库不串内容。
- AC-2：缓存路径与未缓存 `bm25_rank` 得分/排序完全一致。
- 并发冷建合并（single-flight）与有界 LRU 淘汰。
"""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.core.secrets import InMemorySecretStore
from app.domain.kb.search import BoundedBM25Cache, bm25_rank, build_bm25_entry, score_bm25_entry
from app.domain.kb.service import KBService
from app.providers.registry import ProviderRegistry
from app.storage.database import Database
from app.storage.kb_repo import KBRepository, SearchCandidateChunk
from app.storage.settings_repo import SettingsRepository
from app.storage.vector_store import LanceVectorStore


def _cand(chunk_id: str, doc_id: str, kb_id: str, content: str, heading: str = "规则") -> SearchCandidateChunk:
    return SearchCandidateChunk(
        chunk_id=chunk_id,
        doc_id=doc_id,
        kb_id=kb_id,
        doc_name="doc.md",
        version="V1.0",
        heading_path=heading,
        content=content,
        chunk_index=0,
        char_count=len(content),
    )


def _make_kb_service(tmp_path: Path) -> KBService:
    db = Database(tmp_path / "be008.db")
    db.initialize()
    return KBService(
        kb_repo=KBRepository(db),
        settings_repo=SettingsRepository(db),
        secret_store=InMemorySecretStore(),
        provider_registry=ProviderRegistry(),
        vector_store=LanceVectorStore(tmp_path / "lancedb"),
        kb_files_dir=tmp_path / "kb_files",
    )


def test_bm25_cache_parity_with_uncached_rank() -> None:
    cands = [
        _cand("c1", "d1", "default", "用户签收后 7 天内可申请无条件退款，原路退回。", "退款期限"),
        _cand("c2", "d1", "default", "电子发票应在订单完成后 30 天内开具。", "开票时限"),
        _cand("c3", "d2", "default", "会员积分按滚动 12 个月到期清零。", "积分规则"),
        _cand("c4", "d2", "default", "大额转账超过 300ms 触发拦截转人工复核。", "风控规则"),
    ]
    entry = build_bm25_entry(cands)
    for query in ("退款 7 天", "滚动 12 个月 积分", "电子发票 补开", "300ms 拦截"):
        assert score_bm25_entry(query, entry, top_n=5) == bm25_rank(query, cands, top_n=5)


def test_bm25_cache_coalesces_concurrent_cold_builds_and_evicts_lru() -> None:
    cache = BoundedBM25Cache(max_entries=2, max_bytes=10 * 1024 * 1024)
    sample = [_cand("c1", "d1", "k1", "积分滚动 12 个月过期")]
    build_calls = 0
    call_lock = threading.Lock()

    def _slow_build():
        nonlocal build_calls
        with call_lock:
            build_calls += 1
        time.sleep(0.05)
        return build_bm25_entry(sample)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: cache.get_or_build((("k1",), "gen1"), _slow_build), range(6)))

    assert build_calls == 1
    assert all(r is results[0] for r in results)
    assert cache.stats()["builds"] == 1
    assert cache.stats()["hits"] == 5

    # Evict LRU when exceeding max_entries=2
    cache.get_or_build((("k2",), "gen2"), lambda: build_bm25_entry(sample))
    cache.get_or_build((("k3",), "gen3"), lambda: build_bm25_entry(sample))
    assert cache.stats()["entries"] == 2
    assert cache.stats()["evictions"] == 1


def test_kb_service_search_reuses_cache_and_invalidates_on_all_mutations(tmp_path: Path) -> None:
    svc = _make_kb_service(tmp_path)

    # Empty KB short-circuits without building BM25 cache
    empty_res = asyncio.run(svc.search(query="积分过期"))
    assert empty_res.hits == []
    assert svc.bm25_cache_stats()["builds"] == 0

    kb_b = svc.create_kb(name="库B")
    doc1 = asyncio.run(
        svc.upload_document(
            kb_id="default",
            raw_filename="refund_v1.md",
            file_bytes="# 退款规则\n\n用户签收后 7 天内可申请无条件退款。".encode("utf-8"),
            conflict_policy="overwrite",
        )
    )
    asyncio.run(
        svc.upload_document(
            kb_id=kb_b.kb.id,
            raw_filename="secret_b.md",
            file_bytes="# 专属规则\n\n库B独有口令：星河计划。".encode("utf-8"),
            conflict_policy="overwrite",
        )
    )

    # Cold search builds once; repeated identical-generation searches hit cache
    res1 = asyncio.run(svc.search(query="退款", kb_ids=["default"], top_k=3))
    res2 = asyncio.run(svc.search(query="7 天 退款", kb_ids=["default"], top_k=3))
    assert len(res1.hits) >= 1 and len(res2.hits) >= 1
    assert all(h.kb_id == "default" for h in res1.hits)
    assert all("星河计划" not in h.content for h in res1.hits)
    stats_after_warm = svc.bm25_cache_stats()
    assert stats_after_warm["builds"] == 1
    assert stats_after_warm["hits"] >= 1

    # Cross-KB search never leaks across scopes
    res_b = asyncio.run(svc.search(query="星河计划", kb_ids=[kb_b.kb.id], top_k=3))
    assert any("星河计划" in h.content for h in res_b.hits)
    assert all(h.kb_id == kb_b.kb.id for h in res_b.hits)

    # Overwrite invalidates immediately
    asyncio.run(
        svc.upload_document(
            kb_id="default",
            raw_filename="refund_v1.md",
            file_bytes="# 退款规则\n\n用户签收后 15 天内可申请闪电退货。".encode("utf-8"),
            conflict_policy="overwrite",
        )
    )
    res_overwrite = asyncio.run(svc.search(query="闪电退货", kb_ids=["default"], top_k=3))
    assert any("闪电退货" in h.content for h in res_overwrite.hits)

    # Disable document invalidates immediately
    svc.update_document(doc1.document.id, enabled=False)
    res_disabled = asyncio.run(svc.search(query="闪电退货", kb_ids=["default"], top_k=3))
    assert res_disabled.hits == []

    # Re-enable + reindex + delete all visible immediately
    svc.update_document(doc1.document.id, enabled=True)
    asyncio.run(svc.reindex_kb("default"))
    res_reindexed = asyncio.run(svc.search(query="闪电退货", kb_ids=["default"], top_k=3))
    assert any("闪电退货" in h.content for h in res_reindexed.hits)

    svc.delete_document(doc1.document.id)
    res_deleted = asyncio.run(svc.search(query="闪电退货", kb_ids=["default"], top_k=3))
    assert res_deleted.hits == []


def test_bm25_cache_drops_stale_write_on_concurrent_invalidate_and_cleans_up_on_error() -> None:
    cache = BoundedBM25Cache(max_entries=4, max_bytes=10 * 1024 * 1024)
    sample = [_cand("c1", "d1", "k1", "初始规则文本")]
    started = threading.Event()
    release = threading.Event()

    def _stale_builder():
        started.set()
        release.wait(timeout=2.0)
        return build_bm25_entry(sample)

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut = pool.submit(cache.get_or_build, (("k1",), "gen_race"), _stale_builder)
        assert started.wait(timeout=2.0)
        cache.invalidate()
        release.set()
        res = fut.result(timeout=2.0)

    assert len(res.chunk_ids) == 1
    assert cache.stats()["entries"] == 0

    # Exception in builder cleans up inflight and wakes waiters cleanly
    fail_event = threading.Event()

    def _failing_builder():
        fail_event.set()
        time.sleep(0.03)
        raise RuntimeError("boom")

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [
            pool.submit(cache.get_or_build, (("k1",), "gen_err"), _failing_builder)
            for _ in range(3)
        ]
        assert fail_event.wait(timeout=2.0)
        errors = 0
        for f in futs:
            try:
                f.result(timeout=2.0)
            except RuntimeError:
                errors += 1
    assert errors >= 1
    # Subsequent call for the same key succeeds (no deadlock / leaked inflight)
    recovered = cache.get_or_build((("k1",), "gen_err"), lambda: build_bm25_entry(sample))
    assert len(recovered.chunk_ids) == 1


def test_searchable_generation_changes_on_same_second_equal_length_overwrite(tmp_path: Path) -> None:
    svc = _make_kb_service(tmp_path)
    repo = svc._kb_repo
    asyncio.run(
        svc.upload_document(
            kb_id="default",
            raw_filename="same_len.md",
            file_bytes="# 标题甲\n\n退款期限为七天内。".encode("utf-8"),
            conflict_policy="overwrite",
        )
    )
    cnt1, fp1 = repo.get_searchable_generation(("default",))
    asyncio.run(
        svc.upload_document(
            kb_id="default",
            raw_filename="same_len.md",
            file_bytes="# 标题乙\n\n退款期限为十天内。".encode("utf-8"),
            conflict_policy="overwrite",
        )
    )
    cnt2, fp2 = repo.get_searchable_generation(("default",))
    assert cnt1 == cnt2 == 1
    assert fp1 != fp2
