"""M21-BE-007 离线评测（纯合成、纯规则；非真实模型）。

评估 `validate_citation_references` 在固定小样本上的预期行为：
- 正样本：事实与原文一致（含原文同款数字/单位/日期/版本/否定）→ 保留 [#1]，不标待核对。
- 反样本：数字/单位/日期/版本/否定冲突 → 摘除 [#1]，句尾标「（引用校验未通过，待核对）」。
- 越界编号： [#0] / [#99] → 摘除并标待核对。
本评测只覆盖指定规则检查，不代表语义支持度，也不代表真实 LLM 表现。
"""

from __future__ import annotations

import json
import sys

from app.domain.explain.evidence import CITATION_UNVERIFIED_NOTE, validate_citation_references
from app.storage.explain_repo import CitationRecord


def _cite(source: str, index: int = 1) -> CitationRecord:
    return CitationRecord(
        citation_index=index,
        chunk_id="chk_eval",
        doc_id="doc_eval",
        kb_id="kb_default",
        doc_name="合成评测原文.md",
        version="V1.0",
        heading_path="合成评测 › 条款",
        snippet=source,
        score=0.9,
    )


PAIRS = [
    ("金额", "单笔退款金额最高 500 元。", "单笔退款金额最高 500 元 [#1]。", "单笔退款金额最高 1000 元 [#1]。"),
    ("天数", "签收后 7 天内可申请无理由退款。", "签收后 7 天内可申请无理由退款 [#1]。", "签收后 30 天内可申请无理由退款 [#1]。"),
    ("比例", "按订单金额的 10% 收取手续费。", "按订单金额的 10% 收取手续费 [#1]。", "按订单金额的 20% 收取手续费 [#1]。"),
    ("版本", "《退款规则》V2.0 规定本规则自发布之日起执行。", "《退款规则》V2.0 规定本规则自发布之日起执行 [#1]。", "《退款规则》V1.0 规定本规则自发布之日起执行 [#1]。"),
    ("日期", "本规则自 2025-01-01 起生效。", "本规则自 2025-01-01 起生效 [#1]。", "本规则自 2026-01-01 起生效 [#1]。"),
    ("否定", "定制类商品不支持 7 天无理由退货。", "定制类商品不支持 7 天无理由退货 [#1]。", "定制类商品支持 7 天无理由退货 [#1]。"),
]


def main() -> int:
    results = []
    for topic, source, good, bad in PAIRS:
        good_audit = validate_citation_references(good, [_cite(source)], source_texts=[source])
        bad_audit = validate_citation_references(bad, [_cite(source)], source_texts=[source])
        results.append({
            "topic": topic,
            "good_flagged": good_audit.flagged,
            "bad_flagged": bad_audit.flagged,
            "good_keeps_marker": "[#1]" in good_audit.text,
            "bad_marker_removed": "[#1]" not in bad_audit.text,
            "bad_has_note": CITATION_UNVERIFIED_NOTE in bad_audit.text,
        })
    out_of_range = []
    for marker in ("[#0]", "[#99]"):
        text = f"本年度市场推广预算为 1000 元 {marker}。"
        audit = validate_citation_references(text, [_cite("签收后 7 天内可申请无理由退款。")], source_texts=["签收后 7 天内可申请无理由退款。"])
        out_of_range.append({"marker": marker, "flagged": audit.flagged, "removed": marker not in audit.text, "note": CITATION_UNVERIFIED_NOTE in audit.text})
    payload = {
        "mode": "MOCK/synthetic_rule_eval",
        "note": "仅验证指定规则检查；语义支持度需另行盲审，不宣称消除全部幻觉",
        "pair_count": len(PAIRS),
        "pair_pass": sum(1 for r in results if not r["good_flagged"] and r["bad_flagged"] and r["good_keeps_marker"] and r["bad_marker_removed"] and r["bad_has_note"]),
        "out_of_range_pass": sum(1 for r in out_of_range if r["flagged"] and r["removed"] and r["note"]),
        "results": results,
        "out_of_range": out_of_range,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    ok = payload["pair_pass"] == len(PAIRS) and payload["out_of_range_pass"] == len(out_of_range)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
