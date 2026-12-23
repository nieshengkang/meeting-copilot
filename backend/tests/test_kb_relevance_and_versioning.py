"""Unit + integration tests for the CCR-016 effective-hit gate and OD-038 version-aware ranking.

Wave 17 / M17-BE-002 (relevance) and M17-BE-004 (versioning).
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.domain.kb import relevance, versioning
from app.domain.kb.search import HybridSearchHit
from app.main import search_effective_hits_for_explain


def _hit(
    chunk_id: str,
    *,
    doc_name: str = "积分体系-PRD-V2.0.md",
    version: str = "V2.0",
    heading_path: str = "",
    content: str = "",
    score: float = 0.03,
    vector: float = 0.1,
    bm25: float = 0.0,
    kb_id: str = "default",
) -> HybridSearchHit:
    return HybridSearchHit(
        chunk_id=chunk_id,
        doc_id=f"doc_{chunk_id}",
        kb_id=kb_id,
        doc_name=doc_name,
        version=version,
        heading_path=heading_path,
        content=content,
        score=score,
        vector_score=vector,
        bm25_score=bm25,
    )


# ---------------------------------------------------------------------------
# relevance (CCR-016)
# ---------------------------------------------------------------------------


def test_extract_content_terms_drops_stopwords_short_tokens_and_duplicates() -> None:
    terms = relevance.extract_content_terms("V1.0 的积分过期是自然年清零还是滚动清零？")
    assert "积分" in terms
    assert "过期" in terms
    assert "滚动" in terms
    assert "v1" in terms  # version token kept (alphanumeric, length >= 2)
    assert "的" not in terms and "是" not in terms and "还是" not in terms
    assert all(len(term) >= relevance.MIN_TERM_LENGTH for term in terms)
    assert len(terms) == len(set(terms))  # de-duplicated


def test_extract_content_terms_alphanumeric_and_empty_queries() -> None:
    terms = relevance.extract_content_terms("T+0 实时结算 E035 异常")
    assert "实时" in terms and "结算" in terms and "e035" in terms
    assert "t" not in terms and "0" not in terms  # single characters dropped
    assert relevance.extract_content_terms("怎么 多少 哪些") == ()  # all stop words
    assert relevance.extract_content_terms("") == ()


def test_count_term_hits_uses_word_boundaries_for_alphanumeric_terms() -> None:
    assert relevance.count_term_hits(["v2"], "规则 V2.0 过期") == 1
    assert relevance.count_term_hits(["v2"], "规则 v20 过期") == 0
    assert relevance.count_term_hits(["积分", "过期"], "积分过期策略") == 2
    assert relevance.count_term_hits(["积分", "过期"], "退款规则") == 0
    assert relevance.count_term_hits(["积分"], "") == 0


def test_evaluate_hit_vector_branch_threshold() -> None:
    terms = relevance.extract_content_terms("积分 过期 策略")
    below = relevance.evaluate_hit(
        terms=terms, text="无关", bm25_score=0.0, vector_score=0.599, max_bm25_score=0.0
    )
    assert (below.effective, below.vector_pass, below.lexical_pass) == (False, False, False)
    at = relevance.evaluate_hit(
        terms=terms, text="无关", bm25_score=0.0, vector_score=0.60, max_bm25_score=0.0
    )
    assert (at.effective, at.vector_pass, at.lexical_pass) == (True, True, False)


def test_evaluate_hit_lexical_branch_requires_two_terms_and_ratio() -> None:
    terms = relevance.extract_content_terms("积分 过期 策略")
    assert len(terms) == 3
    strong = relevance.evaluate_hit(
        terms=terms, text="积分过期策略说明", bm25_score=1.0, vector_score=0.1, max_bm25_score=1.0
    )
    assert (strong.effective, strong.lexical_pass, strong.term_hits) == (True, True, 3)
    one_term = relevance.evaluate_hit(
        terms=terms, text="积分说明", bm25_score=1.0, vector_score=0.1, max_bm25_score=1.0
    )
    assert (one_term.effective, one_term.lexical_pass, one_term.term_hits) == (False, False, 1)
    below_ratio = relevance.evaluate_hit(
        terms=terms, text="积分过期策略", bm25_score=0.34, vector_score=0.1, max_bm25_score=1.0
    )
    assert below_ratio.effective is False
    at_ratio = relevance.evaluate_hit(
        terms=terms, text="积分过期策略", bm25_score=0.35, vector_score=0.1, max_bm25_score=1.0
    )
    assert at_ratio.effective is True


def test_evaluate_hit_boundary_cases() -> None:
    # single content term: the lexical branch can never pass
    single = relevance.evaluate_hit(
        terms=("积分",), text="积分规则", bm25_score=5.0, vector_score=0.1, max_bm25_score=5.0
    )
    assert (single.effective, single.lexical_pass) == (False, False)
    # all stop words: no terms at all
    empty = relevance.evaluate_hit(
        terms=(), text="积分过期策略", bm25_score=5.0, vector_score=0.1, max_bm25_score=5.0
    )
    assert (empty.effective, empty.lexical_pass, empty.term_hits) == (False, False, 0)
    # vector high but lexical zero: effective through the vector branch only
    vector_only = relevance.evaluate_hit(
        terms=("积分", "过期"),
        text="无关内容",
        bm25_score=0.0,
        vector_score=0.9,
        max_bm25_score=0.0,
    )
    assert (vector_only.effective, vector_only.vector_pass, vector_only.lexical_pass) == (
        True,
        True,
        False,
    )
    # no candidates (max bm25 == 0): lexical branch disabled
    no_candidates = relevance.evaluate_hit(
        terms=("积分", "过期"),
        text="积分过期",
        bm25_score=0.0,
        vector_score=0.1,
        max_bm25_score=0.0,
    )
    assert no_candidates.effective is False


def test_select_effective_hits_preserves_order_and_filters() -> None:
    hits = [
        _hit("c1", heading_path="A › 1", content="积分过期策略", vector=0.9, bm25=2.0),
        _hit("c2", heading_path="A › 2", content="无关", vector=0.05, bm25=0.0),
        _hit("c3", heading_path="A › 3", content="积分过期策略", vector=0.10, bm25=2.0),
        _hit("c4", heading_path="A › 4", content="积分过期策略", vector=0.10, bm25=0.5),
    ]
    selected = relevance.select_effective_hits("积分 过期 策略", hits)
    assert [hit.chunk_id for hit in selected] == ["c1", "c3"]  # c4 fails the score ratio
    assert relevance.select_effective_hits("积分 过期 策略", []) == []


def test_explain_path_applies_gate_while_kb_search_is_unchanged(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    md = (
        "# 积分体系 PRD V2.0\n\n## 2. 业务规则\n\n### 2.2 过期策略\n\n"
        "积分自获得之日起滚动12个月过期，到期前7天提醒。\n"
    ).encode("utf-8")
    resp = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("积分体系-PRD-V2.0.md", md, "text/markdown")},
    )
    assert resp.status_code in (200, 201), resp.text

    app = client.app

    def _explain(query: str):
        return asyncio.run(
            search_effective_hits_for_explain(
                kb_repo=app.state.kb_repo,
                kb_service=app.state.kb_service,
                query=query,
                kb_ids=None,
                meeting_topic=None,
                top_k=5,
            )
        )

    answerable = _explain("积分过期策略")
    assert answerable.kb_empty is False
    assert answerable.hits and "积分" in answerable.hits[0].content

    unrelated_query = "直播间打赏礼物怎么分成"
    raw = client.post(
        "/api/v1/kb/search", headers=auth_headers, json={"query": unrelated_query, "top_k": 5}
    ).json()["hits"]
    gated = _explain(unrelated_query)
    assert len(raw) >= 1  # the search test page keeps returning hits
    assert len(gated.hits) <= len(raw)
    # an unrelated query has no lexical term hits, so anything kept passed the vector branch
    assert all(hit.vector_score >= relevance.VECTOR_THRESHOLD for hit in gated.hits)


# ---------------------------------------------------------------------------
# versioning (OD-038)
# ---------------------------------------------------------------------------


def test_parse_and_canonical_version_keys() -> None:
    assert versioning.parse_version_key("V2.3") == (2, 3)
    assert versioning.parse_version_key("v2") == (2,)
    assert versioning.parse_version_key("2.0") == (2, 0)
    assert versioning.parse_version_key("V2.3.1") == (2, 3, 1)
    assert versioning.parse_version_key("") is None
    assert versioning.parse_version_key("abc") is None
    assert versioning.canonical_version_key((2, 0)) == (2,)
    assert versioning.canonical_version_key((2, 3)) == (2, 3)
    assert versioning.canonical_version_key((0, 0)) == (0,)
    assert versioning.canonical_version_key(None) is None


def test_normalize_doc_family() -> None:
    assert versioning.normalize_doc_family("积分体系-PRD-V2.0.md") == "积分体系-prd"
    assert versioning.normalize_doc_family("积分体系 PRD V2.3.docx") == "积分体系 prd"
    assert versioning.normalize_doc_family("结算对账-PRD-V2.0-V2.3.md") == "结算对账-prd"
    assert versioning.normalize_doc_family("PRDv1.2.md") == "prd"
    assert versioning.normalize_doc_family("error_E035.md") == "error_e035"  # code, not a version
    assert versioning.normalize_doc_family("规则2.md") == "规则2"  # no separator / v prefix
    assert versioning.normalize_doc_family(r"docs\会员等级-PRD-V1.0.md") == "会员等级-prd"


def test_extract_query_versions() -> None:
    assert versioning.extract_query_versions("V1.0 的积分过期") == frozenset({(1, 0)})
    assert versioning.extract_query_versions("v2 和 V2.0") == frozenset({(2,), (2, 0)})
    assert versioning.extract_query_versions("T+7 工作日结算") == frozenset()
    assert versioning.extract_query_versions("v20 规则") == frozenset({(20,)})
    assert versioning.extract_query_versions("") == frozenset()


def test_apply_version_weights_explicit_version_wins() -> None:
    hits = [
        _hit("c3", doc_name="积分体系-PRD-V3.0.md", version="V3.0", score=0.0325),
        _hit("c2", doc_name="积分体系-PRD-V2.0.md", version="V2.0", score=0.0325),
    ]
    weighted = versioning.apply_version_weights(hits, "V2.0 存量积分迁移")
    assert [hit.chunk_id for hit in weighted] == ["c2", "c3"]
    assert weighted[0].score == round(0.0325 * versioning.EXPLICIT_VERSION_BOOST, 6)
    assert weighted[1].score == round(0.0325 * versioning.EXPLICIT_SUPERSEDED_FACTOR, 6)
    # both versions stay in the result (demoted, never dropped)
    assert len(weighted) == 2
    # an explicit version wins even when its base score is clearly lower
    lopsided = [
        _hit("c3", doc_name="积分体系-PRD-V3.0.md", version="V3.0", score=0.0360),
        _hit("c2", doc_name="积分体系-PRD-V2.0.md", version="V2.0", score=0.0325),
    ]
    assert [hit.chunk_id for hit in versioning.apply_version_weights(lopsided, "V2.0 迁移")] == [
        "c2",
        "c3",
    ]
    # "V2" and "V2.0" are the same version
    assert [hit.chunk_id for hit in versioning.apply_version_weights(hits, "v2 的规则")] == [
        "c2",
        "c3",
    ]


def test_apply_version_weights_highest_version_breaks_near_ties_only() -> None:
    near_tie = [
        _hit("c2", doc_name="积分体系-PRD-V2.0.md", version="V2.0", score=0.03250),
        _hit("c3", doc_name="积分体系-PRD-V3.0.md", version="V3.0", score=0.03245),
        _hit("c1", doc_name="积分体系-PRD-V1.0.md", version="V1.0", score=0.03240),
    ]
    weighted = versioning.apply_version_weights(near_tie, "积分过期策略")
    assert [hit.chunk_id for hit in weighted] == ["c3", "c2", "c1"]

    # a clearly more relevant older-version chunk keeps its place (default weights are gentle)
    clear_gap = [
        _hit("c2", doc_name="积分体系-PRD-V2.0.md", version="V2.0", score=0.0325),
        _hit("c3", doc_name="积分体系-PRD-V3.0.md", version="V3.0", score=0.0300),
    ]
    weighted_gap = versioning.apply_version_weights(clear_gap, "积分过期策略")
    assert [hit.chunk_id for hit in weighted_gap] == ["c2", "c3"]
    assert weighted_gap[0].score == round(0.0325 * versioning.SUPERSEDED_VERSION_FACTOR, 6)
    assert weighted_gap[1].score == round(0.0300 * versioning.PREFERRED_VERSION_BOOST, 6)


def test_apply_version_weights_leaves_single_version_and_other_families_untouched() -> None:
    hits = [
        _hit("a", doc_name="风控规则-PRD-V1.0.md", version="V1.0", score=0.0500),
        _hit("b", doc_name="积分体系-PRD-V2.0.md", version="V2.0", score=0.0325),
    ]
    weighted = versioning.apply_version_weights(hits, "积分过期策略")
    assert [hit.chunk_id for hit in weighted] == ["a", "b"]
    assert [hit.score for hit in weighted] == [0.05, 0.0325]  # untouched

    # a boosted hit must not overtake a clearly stronger hit from another family
    mixed = [
        _hit("x", doc_name="风控规则-PRD-V1.0.md", version="V1.0", score=0.0500),
        _hit("y", doc_name="积分体系-PRD-V2.0.md", version="V2.0", score=0.0325),
        _hit("z", doc_name="积分体系-PRD-V3.0.md", version="V3.0", score=0.0320),
    ]
    weighted_mixed = versioning.apply_version_weights(mixed, "积分过期策略")
    assert [hit.chunk_id for hit in weighted_mixed] == ["x", "y", "z"]


def test_apply_version_weights_unparsable_versions_and_edge_sizes() -> None:
    unparsable = [
        _hit("a", doc_name="说明.md", version="", score=0.03),
        _hit("b", doc_name="说明-2.md", version="", score=0.02),
    ]
    assert [hit.chunk_id for hit in versioning.apply_version_weights(unparsable, "规则")] == [
        "a",
        "b",
    ]
    mixed = [
        _hit("a", doc_name="说明.md", version="", score=0.03),
        _hit("b", doc_name="说明-V2.0.md", version="V2.0", score=0.03),
    ]
    assert [hit.chunk_id for hit in versioning.apply_version_weights(mixed, "规则")] == ["b", "a"]
    assert versioning.apply_version_weights([], "规则") == []
    single = [_hit("a")]
    assert versioning.apply_version_weights(single, "规则") == single


def test_kb_search_prefers_explicit_then_highest_version(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    def _md(version: str) -> bytes:
        return (
            f"# 积分体系 PRD {version}\n\n## 2. 业务规则\n\n### 2.2 过期策略\n\n"
            "积分自获得之日起滚动12个月过期，到期前7天提醒。\n"
        ).encode("utf-8")

    for version in ("V1.0", "V2.0"):
        resp = client.post(
            "/api/v1/kbs/default/documents/upload",
            headers=auth_headers,
            files={"file": (f"积分体系-PRD-{version}.md", _md(version), "text/markdown")},
        )
        assert resp.status_code in (200, 201), resp.text

    explicit = client.post(
        "/api/v1/kb/search", headers=auth_headers, json={"query": "V1.0 积分过期策略", "top_k": 5}
    ).json()["hits"]
    assert explicit and explicit[0]["doc_name"] == "积分体系-PRD-V1.0.md"

    latest = client.post(
        "/api/v1/kb/search", headers=auth_headers, json={"query": "积分过期策略", "top_k": 5}
    ).json()["hits"]
    assert latest and latest[0]["doc_name"] == "积分体系-PRD-V2.0.md"
    assert {hit["doc_name"] for hit in latest} >= {
        "积分体系-PRD-V1.0.md",
        "积分体系-PRD-V2.0.md",
    }
    # scores are still exposed and ordered
    assert all(
        latest[i]["score"] >= latest[i + 1]["score"] for i in range(len(latest) - 1)
    )


@pytest.mark.parametrize("query", ["积分过期策略", "V1.0 积分过期策略"])
def test_kb_search_response_fields_are_unchanged(
    client: TestClient,
    auth_headers: dict[str, str],
    query: str,
) -> None:
    resp = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={
            "file": (
                "积分体系-PRD-V2.0.md",
                "# 积分体系 PRD V2.0\n\n## 2. 业务规则\n\n积分滚动12个月过期。\n".encode("utf-8"),
                "text/markdown",
            )
        },
    )
    assert resp.status_code in (200, 201), resp.text
    hits = client.post(
        "/api/v1/kb/search", headers=auth_headers, json={"query": query, "top_k": 5}
    ).json()["hits"]
    assert hits
    assert set(hits[0]) == {
        "chunk_id",
        "doc_id",
        "kb_id",
        "doc_name",
        "version",
        "heading_path",
        "content",
        "score",
        "vector_score",
        "bm25_score",
    }


def test_min_term_hits_scales_with_query_length() -> None:
    """CCR-017: ``max(2, ceil(0.25 x term_count))``."""
    assert relevance.min_term_hits(0) == 2
    assert relevance.min_term_hits(1) == 2
    assert relevance.min_term_hits(8) == 2
    assert relevance.min_term_hits(9) == 3
    assert relevance.min_term_hits(12) == 3
    assert relevance.min_term_hits(20) == 5
    assert relevance.min_term_hits(30) == 8


def test_evaluate_hit_lexical_branch_scales_for_transcript_style_queries() -> None:
    """CCR-017: a long query needs a proportional share of its content terms."""
    terms = (
        "积分", "过期", "清零", "抵扣", "退款", "迁移", "审核", "发放", "冻结", "解冻",
        "订单", "支付", "渠道", "结算", "对账", "发票", "税率", "补贴", "活动", "库存",
    )
    assert relevance.min_term_hits(len(terms)) == 5
    weak = relevance.evaluate_hit(
        terms=terms, text=" ".join(terms[:3]), bm25_score=1.0, vector_score=0.1, max_bm25_score=1.0
    )
    assert (weak.effective, weak.lexical_pass, weak.term_hits) == (False, False, 3)
    strong = relevance.evaluate_hit(
        terms=terms, text=" ".join(terms[:5]), bm25_score=1.0, vector_score=0.1, max_bm25_score=1.0
    )
    assert (strong.effective, strong.lexical_pass, strong.term_hits) == (True, True, 5)
    # The vector branch is unaffected by the lexical threshold.
    vector_only = relevance.evaluate_hit(
        terms=terms, text=" ".join(terms[:3]), bm25_score=1.0, vector_score=0.60, max_bm25_score=1.0
    )
    assert (vector_only.effective, vector_only.vector_pass, vector_only.lexical_pass) == (True, True, False)
def test_select_effective_hits_scales_for_long_queries() -> None:
    """CCR-017 end-to-end: a 20-term query needs 5 distinct content-term hits."""
    query = "积分 过期 清零 抵扣 退款 迁移 审核 发放 冻结 解冻 订单 支付 渠道 结算 对账 发票 税率 补贴 活动 库存"
    terms = relevance.extract_content_terms(query)
    assert len(terms) == 20
    weak = _hit("weak", content="积分 过期 清零", bm25=5.0, vector=0.1)
    strong = _hit("strong", content="积分 过期 清零 抵扣 退款", bm25=6.0, vector=0.1)
    noise = _hit("noise", content="无关内容", bm25=1.0, vector=0.1)
    selected = relevance.select_effective_hits(query, [weak, strong, noise])
    assert [h.chunk_id for h in selected] == ["strong"]
