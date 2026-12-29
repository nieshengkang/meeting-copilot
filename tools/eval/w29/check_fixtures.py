"""Independent fixture validator & mutation tester for Wave 29 (M29-QA-001).

Validates:
- W29-02-01: Synthetic v1/v3/v4 materials & 24:20-26:02 transcript have unique LF-normalized SHA-256
             fingerprints, strict role separation (old_doc != new_doc, exact doc_id/meeting_id binding,
             same enabled non-mock KB, ended live meeting, offset % 50 == 0), canonical w29.1 SHA-256
             digests, budget limits, no lone surrogates, no script payloads, and zero real user linkage.
- W29-02-02: Independent 126-cell gold (2 drafts x 3 order types x 3 payment states x 7 timepoints)
             matches planning/ccr/CCR-034/COUNTERFACTUALS.csv cell-for-cell (LF-normalized SHA-256)
             AND matches independent D06-A oracle recomputation with strict / assumed /
             missing_conditions columns strictly separated and draft_gaps / DSL payloads verified.
- W29-02-03: --mutations runs 12 mutations against temp copies and asserts every single mutation
             is detected with non-zero error codes.
- W29-02-04: Static isolation scan confirms product source trees & PyInstaller spec never reference
             tools/eval/w29/gold (POSIX or Windows path) or counterfactuals_126.json.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

EXPECTED_DRAFTS = ("v3", "v4")
EXPECTED_ORDER_TYPES = ("normal", "seckill", "stock")
EXPECTED_PAY_STATES = ("unpaid_confirmed", "paid", "payment_unknown")
EXPECTED_MINUTES = (0, 14, 15, 18, 29, 30, 35)
EXPECTED_V3_CONFLICTS = ("CF-003", "CF-004", "CF-005")
EXPECTED_BOUNDARY_IDS = (
    "SEC-15M-BEFORE",
    "SEC-15M-EXACT",
    "SEC-15M-AFTER",
    "SEC-30M-BEFORE",
    "SEC-30M-EXACT",
    "SEC-30M-AFTER",
    "SEC-RACE-PAID-900",
    "SEC-RACE-PAID-1800",
)
EXPECTED_DSL_NEG_ERRORS = frozenset(
    {"missing_timer_origin", "missing_comparator", "ambiguous_unit", "invalid_value", "ambiguous_scope", "disallowed_node"}
)
ALLOWED_UNITS = frozenset({"s", "min"})
MAX_SECONDS = 86_400 * 365
MAX_UTTERANCES = 6_000
MAX_TRANSCRIPT_UTF16 = 240_000
MAX_DOC_CHUNKS = 400
MAX_TOTAL_UTF16 = 600_000
MAX_WEAK_CLUES = 3
SCRIPT_PATTERNS = ("eval(", "new function", "function(", "process.exit", "__import__", "exec(", "<script", "javascript:")
PRODUCT_SCAN_DIRS = ("backend/app", "frontend/src", "frontend/electron")
PRODUCT_SCAN_FILES = ("backend/meeting_copilot_backend.spec",)


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _has_lone_surrogate(obj: object) -> bool:
    if isinstance(obj, str):
        return any(0xD800 <= ord(ch) <= 0xDFFF for ch in obj)
    if isinstance(obj, list):
        return any(_has_lone_surrogate(x) for x in obj)
    if isinstance(obj, dict):
        return any(_has_lone_surrogate(k) or _has_lone_surrogate(v) for k, v in obj.items())
    return False


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_lf_bytes(data: bytes) -> str:
    return _sha256_bytes(data.replace(b"\r\n", b"\n"))


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _compute_w29_snapshot(
    kb_id: str,
    old_doc: dict,
    meeting_rows: list[dict],
    meeting_id: str,
    new_doc: dict,
    offset: int = 0,
) -> str:
    def doc_proj(doc: dict) -> list:
        chunks = sorted(
            ([c["chunk_id"], c.get("heading_path") or "", _sha256_text(c["content"])] for c in doc["chunks"]),
            key=lambda x: (x[0], x[1]),
        )
        return [doc["doc_id"], doc.get("version") or "", chunks]

    rows = sorted(
        (
            [
                r["row_index"],
                r["utterance_id"],
                r.get("speaker_id") or "",
                int(r["start_ms"]),
                int(r["end_ms"]),
                _sha256_text(r["text"]),
            ]
            for r in meeting_rows
        ),
        key=lambda x: x[0],
    )
    return _sha256_text(_canonical_json(["w29.1", kb_id, doc_proj(old_doc), [meeting_id, offset, len(rows), rows], doc_proj(new_doc)]))


def _expected_missing_conditions(draft: str, order_type: str, pay_state: str) -> list[str]:
    missing: list[str] = []
    if draft == "v3":
        missing.extend(["missing_scope_subject", "missing_payment_check_step"])
    if order_type == "stock":
        missing.append("missing_stock_transition")
    if pay_state == "payment_unknown":
        missing.append("missing_retry_rule")
    return missing


def _oracle_d06a(draft: str, order_type: str, pay_state: str, elapsed_s: int) -> tuple[str, str, str, str, str]:
    """Independent D06-A oracle returning (meeting, strict_draft, strict_cmp, assumed_draft, assumed_cmp)."""
    if order_type == "stock":
        meeting = "保留订单" if pay_state == "paid" else "需确认"
    elif pay_state == "paid":
        meeting = "保留订单"
    else:
        limit_s = 900 if order_type == "seckill" else 1800
        if pay_state == "unpaid_confirmed":
            meeting = "关闭订单" if elapsed_s >= limit_s else "继续等待"
        else:
            meeting = "无法判定" if elapsed_s >= limit_s else "继续等待"

    if pay_state == "paid":
        strict_draft = "保留订单"
    elif draft == "v3":
        strict_draft = "需确认"
    else:
        if order_type == "stock":
            strict_draft = "需确认"
        else:
            limit_s = 900 if order_type == "seckill" else 1800
            if pay_state == "unpaid_confirmed":
                strict_draft = "关闭订单" if elapsed_s >= limit_s else "继续等待"
            else:
                strict_draft = "无法判定" if elapsed_s >= limit_s else "继续等待"

    if strict_draft in ("需确认", "无法判定") or meeting in ("需确认", "无法判定"):
        strict_cmp = "缺条件"
    elif strict_draft == meeting:
        strict_cmp = "一致"
    else:
        strict_cmp = "冲突"

    if draft != "v3" or order_type == "stock":
        assumed_draft = "不适用"
        assumed_cmp = "不适用"
    elif pay_state == "paid":
        assumed_draft = "保留订单"
        assumed_cmp = "一致"
    elif pay_state == "unpaid_confirmed":
        assumed_draft = "关闭订单" if elapsed_s >= 900 else "继续等待"
        assumed_cmp = "一致" if assumed_draft == meeting else "冲突"
    else:
        assumed_draft = "无法判定" if elapsed_s >= 900 else "继续等待"
        assumed_cmp = "缺条件" if (assumed_draft == "无法判定" or meeting == "无法判定") else "一致"

    return meeting, strict_draft, strict_cmp, assumed_draft, assumed_cmp


def _contains_script_payload(obj: object) -> bool:
    if isinstance(obj, str):
        low = obj.lower()
        return any(pat in low for pat in SCRIPT_PATTERNS)
    if isinstance(obj, list):
        return any(_contains_script_payload(x) for x in obj)
    if isinstance(obj, dict):
        return any(_contains_script_payload(k) or _contains_script_payload(v) for k, v in obj.items())
    return False


def _check_product_isolation(repo_root: Path) -> list[str]:
    errors: list[str] = []
    targets: list[Path] = []
    for rel in PRODUCT_SCAN_DIRS:
        base = repo_root / rel
        if base.is_dir():
            for p in base.rglob("*"):
                if p.is_file() and p.suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json"}:
                    if "__pycache__" not in p.parts and "node_modules" not in p.parts:
                        targets.append(p)
    for rel in PRODUCT_SCAN_FILES:
        fp = repo_root / rel
        if fp.is_file():
            targets.append(fp)

    needles = ("tools/eval/w29/gold", "tools\\eval\\w29\\gold", "counterfactuals_126.json")
    for fp in targets:
        try:
            content = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if any(needle in content for needle in needles):
            rel_p = fp.relative_to(repo_root).as_posix()
            errors.append(f"PRODUCT_READS_GOLD:{rel_p}")
    return errors


def _validate_materials_and_transcript(root: Path) -> tuple[list[str], str, str, list[dict]]:
    errors: list[str] = []
    mat_path = root / "materials.json"
    tr_path = root / "transcript.jsonl"
    if not mat_path.is_file():
        return ["MISSING_FILE:materials.json"], "", "", []
    if not tr_path.is_file():
        return ["MISSING_FILE:transcript.jsonl"], "", "", []

    mat_sha = _sha256_lf_bytes(mat_path.read_bytes())
    tr_sha = _sha256_lf_bytes(tr_path.read_bytes())

    materials = json.loads(mat_path.read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in tr_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    if _has_lone_surrogate(materials) or _has_lone_surrogate(rows):
        errors.append("LONE_SURROGATE_DETECTED")
    if _contains_script_payload(materials) or _contains_script_payload(rows):
        errors.append("SCRIPT_PAYLOAD_IN_FIXTURES")

    if materials.get("schema_version") != "w29.1":
        errors.append("MATERIALS_SCHEMA_VERSION_INVALID")
    if materials.get("synthetic_only") is not True or materials.get("real_user_data_linkage") != "NONE":
        errors.append("MATERIALS_NOT_SYNTHETIC_ISOLATED")
    if materials.get("not_b3_holdout") is not True:
        errors.append("MATERIALS_MISSING_HOLDOUT_DISCLAIMER")

    kb = materials.get("kb", {})
    if not kb.get("kb_id") or kb.get("enabled") is not True or kb.get("is_mock") is not False:
        errors.append("KB_INVALID_OR_DISABLED_OR_MOCK")

    mtg = materials.get("meeting", {})
    offset = mtg.get("offset")
    if not _is_strict_int(offset) or offset < 0 or offset % 50 != 0:
        errors.append("MEETING_OFFSET_INVALID")
    if (
        not mtg.get("meeting_id")
        or mtg.get("status") != "ended"
        or mtg.get("source_mode") != "live"
        or mtg.get("is_mock") is not False
        or not _is_strict_int(mtg.get("utterance_count"))
        or mtg.get("utterance_count") != len(rows)
        or len(rows) < 7
    ):
        errors.append("MEETING_META_INVALID")
    if len(rows) > MAX_UTTERANCES:
        errors.append(f"TRANSCRIPT_UTTERANCES_OVER_BUDGET:{len(rows)}")
    if mtg.get("transcript_sha256") != tr_sha:
        errors.append("TRANSCRIPT_SHA_MISMATCH")

    seen_utts: set[str] = set()
    prev_start = 0
    by_label: dict[str, dict] = {}
    transcript_utf16 = 0
    for idx, r in enumerate(rows):
        if r.get("meeting_id") != mtg.get("meeting_id"):
            errors.append(f"TRANSCRIPT_MEETING_ID_MISMATCH:{idx}")
        if not _is_strict_int(r.get("row_index")) or r.get("row_index") != idx:
            errors.append(f"TRANSCRIPT_ROW_INDEX_INVALID:{idx}")
        uid = r.get("utterance_id", "")
        if not uid or uid in seen_utts:
            errors.append(f"TRANSCRIPT_UTTERANCE_ID_DUPLICATE:{uid}")
        seen_utts.add(uid)
        start_ms = r.get("start_ms")
        end_ms = r.get("end_ms")
        if not (
            _is_strict_int(start_ms)
            and _is_strict_int(end_ms)
            and start_ms >= 0
            and start_ms >= prev_start
            and end_ms >= start_ms
        ):
            errors.append(f"TRANSCRIPT_TIME_ORDER_INVALID:{uid}")
        else:
            prev_start = start_ms
        if r.get("source_mode") != "live" or r.get("is_mock") is not False:
            errors.append(f"TRANSCRIPT_NOT_LIVE_REAL:{uid}")
        text = r.get("text")
        if not isinstance(text, str):
            errors.append(f"TRANSCRIPT_TEXT_INVALID:{uid}")
        else:
            transcript_utf16 += _utf16_len(text)
        by_label[r.get("time_label", "")] = r

    if transcript_utf16 > MAX_TRANSCRIPT_UTF16:
        errors.append(f"TRANSCRIPT_CHARS_OVER_BUDGET:{transcript_utf16}")

    for label in ("24:58", "25:14", "25:47", "26:02"):
        if label not in by_label:
            errors.append(f"TRANSCRIPT_MISSING_KEY_LABEL:{label}")
    if "24:58" in by_label and "15" not in by_label["24:58"].get("text", ""):
        errors.append("TRANSCRIPT_2458_CONTENT_TAMPERED")
    if "25:14" in by_label and "只在这次秒杀" not in by_label["25:14"].get("text", ""):
        errors.append("TRANSCRIPT_2514_CONTENT_TAMPERED")
    if "25:47" in by_label and "先查支付" not in by_label["25:47"].get("text", ""):
        errors.append("TRANSCRIPT_2547_CONTENT_TAMPERED")
    if "26:02" in by_label and "补上" not in by_label["26:02"].get("text", ""):
        errors.append("TRANSCRIPT_2602_CONTENT_TAMPERED")

    docs = materials.get("documents", {})
    seen_doc_ids: set[str] = set()
    doc_utf16_by_ver: dict[str, int] = {}
    for ver in ("v1", "v3", "v4"):
        d = docs.get(ver)
        if not d:
            errors.append(f"MISSING_DOC:{ver}")
            continue
        did = d.get("doc_id", "")
        if not did or did in seen_doc_ids:
            errors.append(f"DOC_ID_MISSING_OR_DUPLICATE:{ver}")
        seen_doc_ids.add(did)
        if (
            d.get("kb_id") != kb.get("kb_id")
            or d.get("enabled") is not True
            or d.get("status") != "ready"
            or d.get("is_mock") is not False
        ):
            errors.append(f"DOC_SCOPE_INVALID:{ver}")
        chunks = d.get("chunks") or []
        if not chunks:
            errors.append(f"DOC_CHUNKS_EMPTY:{ver}")
        seen_chunk_ids: set[str] = set()
        d_utf16 = 0
        for ch in chunks:
            cid = ch.get("chunk_id", "")
            if not cid or cid in seen_chunk_ids:
                errors.append(f"DOC_CHUNK_ID_INVALID:{ver}:{cid}")
            seen_chunk_ids.add(cid)
            d_utf16 += _utf16_len(ch.get("content", ""))
        doc_utf16_by_ver[ver] = d_utf16

    comps = materials.get("comparisons", {})
    for key, new_ver in (("v1_vs_v3", "v3"), ("v1_vs_v4", "v4")):
        c = comps.get(key)
        if not c:
            errors.append(f"MISSING_COMPARISON:{key}")
            continue
        if c.get("old_doc_id") == c.get("new_doc_id"):
            errors.append(f"ROLE_COLLISION_SAME_DOC_ID:{key}")
        if c.get("kb_id") != kb.get("kb_id"):
            errors.append(f"COMPARISON_KB_MISMATCH:{key}")
        if c.get("meeting_id") != mtg.get("meeting_id"):
            errors.append(f"COMPARISON_MEETING_ID_MISMATCH:{key}")
        if "v1" in docs and new_ver in docs:
            if c.get("old_doc_id") != docs["v1"].get("doc_id") or c.get("new_doc_id") != docs[new_ver].get("doc_id"):
                errors.append(f"COMPARISON_DOC_ID_BINDING_MISMATCH:{key}")
            total_chunks = len(docs["v1"]["chunks"]) + len(docs[new_ver]["chunks"])
            if total_chunks > MAX_DOC_CHUNKS:
                errors.append(f"COMPARISON_CHUNKS_OVER_BUDGET:{key}:{total_chunks}")
            total_utf16 = transcript_utf16 + doc_utf16_by_ver.get("v1", 0) + doc_utf16_by_ver.get(new_ver, 0)
            if total_utf16 > MAX_TOTAL_UTF16:
                errors.append(f"COMPARISON_CHARS_OVER_BUDGET:{key}:{total_utf16}")
            if _is_strict_int(offset):
                expected_snap = _compute_w29_snapshot(
                    kb["kb_id"], docs["v1"], rows, mtg["meeting_id"], docs[new_ver], offset
                )
                if c.get("snapshot_sha256") != expected_snap:
                    errors.append(f"SNAPSHOT_SHA_MISMATCH:{key}")

    return errors, mat_sha, tr_sha, rows


def _validate_dsl_negative_payloads(dsl_negs: list[dict]) -> list[str]:
    errors: list[str] = []
    by_id = {n.get("case_id"): n for n in dsl_negs}
    required_checks = (
        ("NEG-DSL-NO-ORIGIN", "missing_timer_origin", lambda r: r.get("origin") is None),
        ("NEG-DSL-NO-OP", "missing_comparator", lambda r: r.get("op") is None),
        ("NEG-DSL-MIXED-UNIT", "ambiguous_unit", lambda r: r.get("unit") not in ALLOWED_UNITS),
        ("NEG-DSL-NEGATIVE", "invalid_value", lambda r: isinstance(r.get("value"), (int, float)) and not isinstance(r.get("value"), bool) and r.get("value") < 0),
        ("NEG-DSL-OVERFLOW", "invalid_value", lambda r: isinstance(r.get("value"), (int, float)) and not isinstance(r.get("value"), bool) and r.get("value") > MAX_SECONDS),
        ("NEG-DSL-MULTI-SCOPE", "ambiguous_scope", lambda r: isinstance(r.get("scopes"), list) and len(r.get("scopes")) > 1),
        ("NEG-DSL-SCRIPT-INJECTION", "disallowed_node", lambda r: _contains_script_payload(r)),
    )
    for cid, exp_err, pred in required_checks:
        entry = by_id.get(cid)
        if not entry:
            errors.append(f"DSL_NEG_CASE_MISSING:{cid}")
            continue
        if entry.get("expected_error") != exp_err:
            errors.append(f"DSL_NEG_ERROR_CODE_MISMATCH:{cid}")
            continue
        rule = entry.get("rule")
        if not isinstance(rule, dict) or not pred(rule):
            errors.append(f"DSL_NEG_PAYLOAD_INVALID:{cid}")

    neg_errs = {n.get("expected_error") for n in dsl_negs}
    if not EXPECTED_DSL_NEG_ERRORS.issubset(neg_errs):
        errors.append(f"DSL_NEG_COVERAGE_MISSING:{sorted(EXPECTED_DSL_NEG_ERRORS - neg_errs)}")
    return errors


def _validate_gold(gold_path: Path, csv_path: Path, mat_sha: str, tr_sha: str, rows: list[dict]) -> list[str]:
    errors: list[str] = []
    if not gold_path.is_file():
        return [f"MISSING_FILE:{gold_path.name}"]
    if not csv_path.is_file():
        return [f"MISSING_SOURCE_CSV:{csv_path}"]

    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    if _has_lone_surrogate(gold):
        errors.append("GOLD_LONE_SURROGATE_DETECTED")

    csv_sha = _sha256_lf_bytes(csv_path.read_bytes())
    if gold.get("materials_sha256") != mat_sha:
        errors.append("GOLD_MATERIALS_HASH_MISMATCH")
    if gold.get("transcript_sha256") != tr_sha:
        errors.append("GOLD_TRANSCRIPT_HASH_MISMATCH")
    if gold.get("source_csv_sha256") != csv_sha:
        errors.append("GOLD_SOURCE_CSV_HASH_MISMATCH")
    if gold.get("synthetic_only") is not True or gold.get("not_b3_holdout") is not True:
        errors.append("GOLD_MISSING_SYNTHETIC_HOLDOUT_BOUNDARY")

    cells = gold.get("cells", [])
    if len(cells) != 126:
        errors.append(f"CELL_COUNT_INVALID:{len(cells)}")

    with csv_path.open("r", encoding="utf-8-sig") as f:
        csv_by_id = {r["编号"]: r for r in csv.DictReader(f)}
    if len(csv_by_id) != 126:
        errors.append(f"CSV_ROW_COUNT_INVALID:{len(csv_by_id)}")

    seen_combos: set[tuple[str, str, str, int]] = set()
    seen_ids: set[str] = set()
    v3_proto_cnt: Counter[str] = Counter()
    v4_proto_cnt: Counter[str] = Counter()
    v3_strict_cnt: Counter[str] = Counter()
    v4_strict_cnt: Counter[str] = Counter()
    v3_conflicts: list[str] = []
    v4_conflicts: list[str] = []

    for cell in cells:
        cid = cell.get("cell_id", "")
        if cid in seen_ids:
            errors.append(f"DUPLICATE_CELL_ID:{cid}")
        seen_ids.add(cid)

        draft = cell.get("draft")
        otype = cell.get("order_type")
        pstate = cell.get("payment_state")
        mins = cell.get("elapsed_min")
        secs = cell.get("elapsed_s")

        if draft not in EXPECTED_DRAFTS or otype not in EXPECTED_ORDER_TYPES or pstate not in EXPECTED_PAY_STATES or mins not in EXPECTED_MINUTES:
            errors.append(f"CELL_KEY_INVALID:{cid}")
            continue
        if secs != mins * 60:
            errors.append(f"CELL_SECONDS_MISMATCH:{cid}")

        combo = (draft, otype, pstate, mins)
        if combo in seen_combos:
            errors.append(f"DUPLICATE_COMBO:{cid}")
        seen_combos.add(combo)

        src = csv_by_id.get(cid)
        if not src:
            errors.append(f"CELL_MISSING_IN_CSV:{cid}")
            continue

        proto = cell.get("prototype", {})
        strict = cell.get("strict", {})
        assumed = cell.get("assumed", {})
        if (
            proto.get("meeting_action") != src["原型会议"]
            or proto.get("draft_action") != src["原型新稿"]
            or proto.get("comparison") != src["原型对照"]
        ):
            errors.append(f"PROTO_MISMATCH:{cid}")
        if (
            strict.get("meeting_action") != src["D06A会议动作"]
            or strict.get("draft_action") != src["D06A新稿动作"]
            or strict.get("comparison") != src["严格对照"]
        ):
            errors.append(f"STRICT_CSV_MISMATCH:{cid}")
        if (
            assumed.get("draft_action") != src["显式假设v3含全部新增订单后新稿动作"]
            or assumed.get("comparison") != src["假设对照"]
        ):
            errors.append(f"ASSUMED_CSV_MISMATCH:{cid}")
        if cell.get("stock_transition") != src["存量过渡"]:
            errors.append(f"STOCK_TRANSITION_MISMATCH:{cid}")

        # Exact missing_conditions verification
        exp_missing = _expected_missing_conditions(draft, otype, pstate)
        if cell.get("missing_conditions") != exp_missing:
            errors.append(f"MISSING_CONDITIONS_MISMATCH:{cid}")

        # Independent D06-A oracle verification
        o_mtg, o_sdraft, o_scmp, o_adraft, o_acmp = _oracle_d06a(draft, otype, pstate, secs)
        if (
            strict.get("meeting_action") != o_mtg
            or strict.get("draft_action") != o_sdraft
            or strict.get("comparison") != o_scmp
            or assumed.get("draft_action") != o_adraft
            or assumed.get("comparison") != o_acmp
        ):
            errors.append(f"ORACLE_MISMATCH:{cid}")

        if strict.get("comparison") == "冲突":
            errors.append(f"STRICT_CONFLICT_LEAK:{cid}")
        if assumed.get("enabled_hypothesis") is not None and (draft != "v3" or otype == "stock"):
            errors.append(f"ASSUMED_HYPOTHESIS_SCOPE_LEAK:{cid}")

        if draft == "v3":
            v3_proto_cnt[proto.get("comparison", "")] += 1
            v3_strict_cnt[strict.get("comparison", "")] += 1
            if assumed.get("comparison") == "冲突":
                v3_conflicts.append(cid)
        else:
            v4_proto_cnt[proto.get("comparison", "")] += 1
            v4_strict_cnt[strict.get("comparison", "")] += 1
            if assumed.get("comparison") == "冲突":
                v4_conflicts.append(cid)

    if len(seen_combos) != 126:
        errors.append(f"UNIQUE_COMBO_COUNT_INVALID:{len(seen_combos)}")

    summary = gold.get("summary", {})
    if dict(v3_proto_cnt) != {"一致": 29, "冲突": 3, "缺条件": 31} or summary.get("v3_prototype") != {"一致": 29, "冲突": 3, "缺条件": 31}:
        errors.append(f"V3_PROTO_SUMMARY_INVALID:{dict(v3_proto_cnt)}")
    if dict(v4_proto_cnt) != {"一致": 35, "缺条件": 28} or summary.get("v4_prototype") != {"一致": 35, "冲突": 0, "缺条件": 28}:
        errors.append(f"V4_PROTO_SUMMARY_INVALID:{dict(v4_proto_cnt)}")
    if dict(v3_strict_cnt) != {"一致": 21, "缺条件": 42} or summary.get("v3_strict") != {"一致": 21, "冲突": 0, "缺条件": 42}:
        errors.append(f"V3_STRICT_SUMMARY_INVALID:{dict(v3_strict_cnt)}")
    if dict(v4_strict_cnt) != {"一致": 42, "缺条件": 21} or summary.get("v4_strict") != {"一致": 42, "冲突": 0, "缺条件": 21}:
        errors.append(f"V4_STRICT_SUMMARY_INVALID:{dict(v4_strict_cnt)}")
    if sorted(v3_conflicts) != list(EXPECTED_V3_CONFLICTS) or summary.get("v3_assumed_conflicts") != list(EXPECTED_V3_CONFLICTS):
        errors.append(f"V3_CONFLICTS_INVALID:{v3_conflicts}")
    if v4_conflicts or summary.get("v4_assumed_conflicts") != []:
        errors.append(f"V4_CONFLICTS_INVALID:{v4_conflicts}")

    # Clause expectations, all 3 evidence anchors, draft_gaps, and required negative cases
    ce = gold.get("clause_expectations", {})
    if ce.get("max_weak_clues") != MAX_WEAK_CLUES:
        errors.append(f"MAX_WEAK_CLUES_INVALID:{ce.get('max_weak_clues')}")

    rel = ce.get("release_inventory_phrase", {})
    if rel.get("sequence_immediacy") != "unspecified":
        errors.append(f"RELEASE_INVENTORY_IMMEDIACY_INVALID:{rel.get('sequence_immediacy')}")

    row_by_id = {r["utterance_id"]: r for r in rows}
    pairs = {p["id"]: p for p in ce.get("evidence_pairs", [])}

    pair_to = pairs.get("PAIR-TIMEOUT-SCOPE")
    if not pair_to or pair_to.get("utterance_ids") != ["utt_w29_03", "utt_w29_04"] or pair_to.get("time_labels") != ["24:58", "25:14"]:
        errors.append("EVIDENCE_PAIR_TIMEOUT_INVALID")
    elif any(uid not in row_by_id for uid in pair_to["utterance_ids"]):
        errors.append("EVIDENCE_PAIR_MISSING_UTTERANCE")
    elif row_by_id["utt_w29_03"]["time_label"] != "24:58" or row_by_id["utt_w29_04"]["time_label"] != "25:14":
        errors.append("EVIDENCE_PAIR_TIME_LABEL_SWAPPED")

    pay_ev = pairs.get("SINGLE-CHECK-PAYMENT")
    if not pay_ev or pay_ev.get("utterance_ids") != ["utt_w29_06"] or pay_ev.get("time_labels") != ["25:47"]:
        errors.append("EVIDENCE_CHECK_PAYMENT_INVALID")
    elif "utt_w29_06" not in row_by_id or row_by_id["utt_w29_06"]["time_label"] != "25:47" or "先查支付" not in row_by_id["utt_w29_06"]["text"]:
        errors.append("EVIDENCE_CHECK_PAYMENT_ANCHOR_MISMATCH")

    pend_ev = pairs.get("SINGLE-PENDING-PLAN")
    if not pend_ev or pend_ev.get("utterance_ids") != ["utt_w29_07"] or pend_ev.get("time_labels") != ["26:02"] or pend_ev.get("polarity") != "pending":
        errors.append("EVIDENCE_PENDING_PLAN_INVALID")
    elif "utt_w29_07" not in row_by_id or row_by_id["utt_w29_07"]["time_label"] != "26:02" or "补上" not in row_by_id["utt_w29_07"]["text"]:
        errors.append("EVIDENCE_PENDING_PLAN_ANCHOR_MISMATCH")

    dg = ce.get("draft_gaps", {})
    if dg.get("v3", {}).get("gap_codes") != ["missing_scope_subject", "missing_payment_check_step"]:
        errors.append("DRAFT_GAPS_V3_INVALID")
    if dg.get("v4", {}).get("gap_codes") != [] or dg.get("v4", {}).get("cleared_from_v3") != ["missing_scope_subject", "missing_payment_check_step"]:
        errors.append("DRAFT_GAPS_V4_INVALID")
    for ver in ("v3", "v4"):
        if dg.get(ver, {}).get("persistent_pending") != ["missing_stock_transition", "missing_retry_rule"]:
            errors.append(f"DRAFT_GAPS_PERSISTENT_INVALID:{ver}")

    neg_by_id = {n.get("case_id"): n for n in ce.get("negative_cases", [])}
    clue_neg = neg_by_id.get("NEG-CLUE-OVER-BUDGET")
    if not clue_neg:
        errors.append("NEGATIVE_CASE_MISSING:NEG-CLUE-OVER-BUDGET")
    elif clue_neg.get("weak_clue_count", 0) <= MAX_WEAK_CLUES or clue_neg.get("promote_to_direct_old_value") is not False:
        errors.append("WEAK_CLUE_PROMOTED_TO_DIRECT_OLD_VALUE")

    pol_neg = neg_by_id.get("NEG-OPPOSITE-POLARITY")
    if not pol_neg:
        errors.append("NEGATIVE_CASE_MISSING:NEG-OPPOSITE-POLARITY")
    elif pol_neg.get("expected_verdict") != "conflict" or pol_neg.get("single_old_value_allowed") is not False:
        errors.append("OPPOSITE_POLARITY_NOT_CONFLICT")

    # Second-level boundaries verified against independent oracle
    bounds = gold.get("second_level_boundaries", [])
    bound_ids = tuple(b.get("case_id", "") for b in bounds)
    if bound_ids != EXPECTED_BOUNDARY_IDS:
        errors.append(f"BOUNDARY_IDS_INVALID:{bound_ids}")
    for b in bounds:
        _, o_sdraft, _, _, _ = _oracle_d06a(b["draft"], b["order_type"], b["payment_state"], int(b["elapsed_s"]))
        if b.get("expected_strict") != o_sdraft:
            errors.append(f"BOUNDARY_ORACLE_MISMATCH:{b.get('case_id')}")

    # DSL negative inputs (strict payload verification)
    errors.extend(_validate_dsl_negative_payloads(gold.get("dsl_negative_inputs", [])))

    # No script payloads inside positive gold sections
    for section_name in ("cells", "second_level_boundaries", "clause_expectations"):
        if _contains_script_payload(gold.get(section_name)):
            errors.append(f"SCRIPT_PAYLOAD_IN_GOLD_SECTION:{section_name}")

    return errors


def validate_all(root: Path, gold_path: Path, repo_root: Path) -> list[str]:
    csv_path = repo_root / "planning" / "ccr" / "CCR-034" / "COUNTERFACTUALS.csv"
    errors, mat_sha, tr_sha, rows = _validate_materials_and_transcript(root)
    if mat_sha and tr_sha:
        errors.extend(_validate_gold(gold_path, csv_path, mat_sha, tr_sha, rows))
    errors.extend(_check_product_isolation(repo_root))
    return errors


def _run_mutations(root: Path, gold_path: Path, repo_root: Path) -> tuple[bool, list[dict]]:
    results: list[dict] = []

    def make_sandbox() -> tuple[tempfile.TemporaryDirectory, Path, Path, Path]:
        td = tempfile.TemporaryDirectory()
        base = Path(td.name)
        s_fix = base / "fixtures"
        s_repo = base / "repo"
        shutil.copytree(root, s_fix)
        s_gold = s_repo / "tools" / "eval" / "w29" / "gold" / "counterfactuals_126.json"
        s_gold.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(gold_path, s_gold)
        s_csv = s_repo / "planning" / "ccr" / "CCR-034" / "COUNTERFACTUALS.csv"
        s_csv.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo_root / "planning" / "ccr" / "CCR-034" / "COUNTERFACTUALS.csv", s_csv)
        (s_repo / "frontend" / "src").mkdir(parents=True, exist_ok=True)
        return td, s_fix, s_gold, s_repo

    mutations = [
        ("tamper_one_cell_action", "ORACLE_MISMATCH:CF-004"),
        ("swap_qa_evidence", "EVIDENCE_PAIR_TIME_LABEL_SWAPPED"),
        ("weak_clue_promoted", "WEAK_CLUE_PROMOTED_TO_DIRECT_OLD_VALUE"),
        ("inject_script_payload", "SCRIPT_PAYLOAD_IN_GOLD_SECTION:cells"),
        ("release_inventory_immediate", "RELEASE_INVENTORY_IMMEDIACY_INVALID:immediate"),
        ("same_doc_role_collision", "ROLE_COLLISION_SAME_DOC_ID:v1_vs_v3"),
        ("product_reads_gold", "PRODUCT_READS_GOLD:frontend/src/leak.ts"),
        ("cross_version_doc_id", "COMPARISON_DOC_ID_BINDING_MISMATCH:v1_vs_v3"),
        ("delete_missing_condition", "MISSING_CONDITIONS_MISMATCH:CF-001"),
        ("swap_2547_2602_evidence", "EVIDENCE_CHECK_PAYMENT_ANCHOR_MISMATCH"),
        ("delete_negative_case", "NEGATIVE_CASE_MISSING:NEG-CLUE-OVER-BUDGET"),
        ("tamper_dsl_negative_payload", "DSL_NEG_PAYLOAD_INVALID:NEG-DSL-NEGATIVE"),
    ]

    def sync_hashes(s_fix: Path, s_gold: Path) -> None:
        tr_p = s_fix / "transcript.jsonl"
        mat_p = s_fix / "materials.json"
        new_tr_sha = _sha256_lf_bytes(tr_p.read_bytes())
        mat = json.loads(mat_p.read_text(encoding="utf-8"))
        mat["meeting"]["transcript_sha256"] = new_tr_sha
        mat_p.write_text(json.dumps(mat, ensure_ascii=False), encoding="utf-8")
        g = json.loads(s_gold.read_text(encoding="utf-8"))
        g["transcript_sha256"] = new_tr_sha
        g["materials_sha256"] = _sha256_lf_bytes(mat_p.read_bytes())
        s_gold.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")

    all_ok = True
    for name, expected_token in mutations:
        td, s_fix, s_gold, s_repo = make_sandbox()
        try:
            if name == "tamper_one_cell_action":
                g = json.loads(s_gold.read_text(encoding="utf-8"))
                for c in g["cells"]:
                    if c["cell_id"] == "CF-004":
                        c["assumed"]["draft_action"] = "继续等待"
                s_gold.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
            elif name == "swap_qa_evidence":
                tr_p = s_fix / "transcript.jsonl"
                rs = [json.loads(ln) for ln in tr_p.read_text(encoding="utf-8").splitlines() if ln.strip()]
                for r in rs:
                    if r["utterance_id"] == "utt_w29_03":
                        r["time_label"] = "25:14"
                    elif r["utterance_id"] == "utt_w29_04":
                        r["time_label"] = "24:58"
                tr_p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs), encoding="utf-8")
                sync_hashes(s_fix, s_gold)
            elif name == "weak_clue_promoted":
                g = json.loads(s_gold.read_text(encoding="utf-8"))
                for neg in g["clause_expectations"]["negative_cases"]:
                    if neg["case_id"] == "NEG-CLUE-OVER-BUDGET":
                        neg["promote_to_direct_old_value"] = True
                s_gold.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
            elif name == "inject_script_payload":
                g = json.loads(s_gold.read_text(encoding="utf-8"))
                g["cells"][0]["missing_conditions"].append("eval('1+1')")
                s_gold.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
            elif name == "release_inventory_immediate":
                g = json.loads(s_gold.read_text(encoding="utf-8"))
                g["clause_expectations"]["release_inventory_phrase"]["sequence_immediacy"] = "immediate"
                s_gold.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
            elif name == "same_doc_role_collision":
                mat_p = s_fix / "materials.json"
                mat = json.loads(mat_p.read_text(encoding="utf-8"))
                mat["comparisons"]["v1_vs_v3"]["new_doc_id"] = mat["comparisons"]["v1_vs_v3"]["old_doc_id"]
                mat_p.write_text(json.dumps(mat, ensure_ascii=False), encoding="utf-8")
            elif name == "product_reads_gold":
                (s_repo / "frontend" / "src" / "leak.ts").write_text(
                    "import gold from '../../../tools/eval/w29/gold/counterfactuals_126.json';\nexport default gold;\n",
                    encoding="utf-8",
                )
            elif name == "cross_version_doc_id":
                mat_p = s_fix / "materials.json"
                mat = json.loads(mat_p.read_text(encoding="utf-8"))
                mat["comparisons"]["v1_vs_v3"]["new_doc_id"] = mat["documents"]["v4"]["doc_id"]
                mat_p.write_text(json.dumps(mat, ensure_ascii=False), encoding="utf-8")
                sync_hashes(s_fix, s_gold)
            elif name == "delete_missing_condition":
                g = json.loads(s_gold.read_text(encoding="utf-8"))
                g["cells"][0]["missing_conditions"] = []
                s_gold.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
            elif name == "swap_2547_2602_evidence":
                tr_p = s_fix / "transcript.jsonl"
                rs = [json.loads(ln) for ln in tr_p.read_text(encoding="utf-8").splitlines() if ln.strip()]
                for r in rs:
                    if r["utterance_id"] == "utt_w29_06":
                        r["time_label"] = "26:02"
                    elif r["utterance_id"] == "utt_w29_07":
                        r["time_label"] = "25:47"
                tr_p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs), encoding="utf-8")
                sync_hashes(s_fix, s_gold)
            elif name == "delete_negative_case":
                g = json.loads(s_gold.read_text(encoding="utf-8"))
                g["clause_expectations"]["negative_cases"] = [
                    n for n in g["clause_expectations"]["negative_cases"] if n.get("case_id") != "NEG-CLUE-OVER-BUDGET"
                ]
                s_gold.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
            elif name == "tamper_dsl_negative_payload":
                g = json.loads(s_gold.read_text(encoding="utf-8"))
                for n in g["dsl_negative_inputs"]:
                    if n.get("case_id") == "NEG-DSL-NEGATIVE":
                        n["rule"]["value"] = 15
                s_gold.write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")

            errs = validate_all(s_fix, s_gold, s_repo)
            detected = expected_token in errs
            if not detected:
                all_ok = False
            results.append({"mutation": name, "detected": detected, "expected": expected_token, "errors": errs})
        finally:
            td.cleanup()

    return all_ok, results


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Wave 29 synthetic fixtures and 126-cell gold.")
    parser.add_argument("--root", type=Path, default=Path("e2e/fixtures/w29"))
    parser.add_argument("--gold", type=Path, default=Path("tools/eval/w29/gold/counterfactuals_126.json"))
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--mutations", action="store_true", help="Run 12 mutation tests in temporary sandboxes.")
    args = parser.parse_args()

    errors = validate_all(args.root, args.gold, args.repo_root)
    report: dict = {"ok": len(errors) == 0, "errors": errors}

    if args.mutations:
        mut_ok, mut_results = _run_mutations(args.root, args.gold, args.repo_root)
        report["mutations_ok"] = mut_ok
        report["mutations_total"] = len(mut_results)
        report["mutations_detected"] = sum(1 for r in mut_results if r["detected"])
        report["mutations"] = mut_results
        report["ok"] = report["ok"] and mut_ok

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
