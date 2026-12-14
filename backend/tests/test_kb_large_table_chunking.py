"""Unit tests for Wave 11 oversized Markdown table chunking & header repetition (M11-BE-002)."""

from __future__ import annotations

from app.domain.kb.chunker import (
    HEADING_PATH_SEPARATOR,
    MAX_SINGLE_TABLE_ROW_CHARS,
    MAX_TABLE_CHUNK_CHARS,
    chunk_markdown,
)


def test_table_under_or_equal_1200_chars_is_not_split() -> None:
    header = "| 编号 | 规则名 | 说明 |"
    sep = "| --- | --- | --- |"
    rows = [f"| R{i:02d} | 规则{i:02d} | 校验参数满足风控阈值要求并记录日志 |" for i in range(1, 29)]
    table = "\n".join([header, sep, *rows])
    assert 800 < len(table) <= MAX_TABLE_CHUNK_CHARS

    md = f"# 交易规则\n\n## 风控矩阵\n\n{table}"
    chunks = chunk_markdown(md)
    assert len(chunks) == 1
    assert chunks[0].content == table
    assert chunks[0].heading_path == f"交易规则{HEADING_PATH_SEPARATOR}风控矩阵"


def test_oversized_table_splits_on_row_boundary_and_repeats_header() -> None:
    header = "| 错误码 | 模块 | 触发条件 | 前端处理提示 |"
    sep = "| --- | --- | --- | --- |"
    rows = [
        f"| ERR_{i:03d} | 融资融券 | 第 {i:03d} 条风控维保比例校验失败且当日可用额度不足 | 弹窗提示客户补充担保品或降低委托金额 |"
        for i in range(1, 81)
    ]
    big_table = "\n".join([header, sep, *rows])
    assert len(big_table) > 4000

    md = f"# 错误码清单\n\n{big_table}"
    chunks = chunk_markdown(md)

    assert len(chunks) >= 4
    recovered_rows: list[str] = []
    for idx, chunk in enumerate(chunks):
        assert chunk.chunk_index == idx
        assert chunk.heading_path == "错误码清单"
        assert chunk.char_count <= MAX_TABLE_CHUNK_CHARS
        lines = chunk.content.split("\n")
        assert lines[0] == header
        assert lines[1] == sep
        assert len(lines) >= 3
        recovered_rows.extend(lines[2:])

    # Every single data row preserved intact in exact order without duplication or loss
    assert recovered_rows == rows


def test_oversized_single_table_row_stays_in_solo_chunk_and_caps_extreme_rows() -> None:
    header = "| 字段名 | 详细业务规则说明 |"
    sep = "| --- | --- |"
    long_row_1500 = "| rule_long | " + ("维保比例低于平仓线时需立即冻结新开仓权限并触发追保通知；" * 60) + " |"
    assert len(long_row_1500) > MAX_TABLE_CHUNK_CHARS
    assert len(long_row_1500) < MAX_SINGLE_TABLE_ROW_CHARS

    extreme_row_9000 = "| rule_huge | " + ("复杂枚举与历史兼容逻辑说明内容；" * 600) + " |"
    assert len(extreme_row_9000) > MAX_SINGLE_TABLE_ROW_CHARS

    normal_row = "| rule_short | 正常短行规则 |"
    md = f"# 资产权限\n\n{header}\n{sep}\n{normal_row}\n{long_row_1500}\n{extreme_row_9000}\n{normal_row}"

    chunks = chunk_markdown(md)
    assert len(chunks) == 4
    for chunk in chunks:
        lines = chunk.content.split("\n")
        assert lines[0] == header
        assert lines[1] == sep
        # Column count preserved cleanly (2 columns -> 3 unescaped/outer pipes)
        for data_line in lines[2:]:
            assert data_line.startswith("| ") and data_line.endswith(" |")

    assert "rule_long" in chunks[1].content
    assert chunks[1].char_count > MAX_TABLE_CHUNK_CHARS
    assert "rule_huge" in chunks[2].content
    assert chunks[2].char_count <= MAX_SINGLE_TABLE_ROW_CHARS
    assert chunks[2].content.endswith("... |")


def test_wide_40_column_header_still_makes_monotonic_progress() -> None:
    cols = [f"col_{i:02d}_header_name_extra" for i in range(48)]
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    assert len(header) + 1 + len(sep) > MAX_TABLE_CHUNK_CHARS

    row1 = "| " + " | ".join(f"v1_{i}" for i in range(48)) + " |"
    row2 = "| " + " | ".join(f"v2_{i}" for i in range(48)) + " |"
    md = f"# 宽表\n\n{header}\n{sep}\n{row1}\n{row2}"

    chunks = chunk_markdown(md)
    assert len(chunks) == 2
    assert "v1_0" in chunks[0].content
    assert "v2_0" in chunks[1].content


def test_prose_mixed_with_oversized_table_preserves_order_and_escaped_pipes() -> None:
    intro = "前置段落：" + "介绍业务背景与评审目标。" * 15
    header = "| 状态 | 表达式 | 动作 |"
    sep = "| --- | --- | --- |"
    rows = [
        rf"| S{i:02d} | A \| B \| C_{i:02d} | 执行第 {i:02d} 项风控审批校验动作并通知关联方 |"
        for i in range(1, 35)
    ]
    outro = "后置段落：" + "总结评审遗留风险项。" * 15
    md = f"# 混排章节\n\n{intro}\n\n{header}\n{sep}\n" + "\n".join(rows) + f"\n\n{outro}"

    chunks = chunk_markdown(md)
    assert chunks[0].content == intro
    assert chunks[-1].content == outro
    table_chunks = chunks[1:-1]
    assert len(table_chunks) >= 2
    for tc in table_chunks:
        assert tc.content.startswith(f"{header}\n{sep}\n")
        assert r"\|" in tc.content


def _huge_header(repeat: int) -> str:
    return "| 需求总览 | " + ("超长列名与口径说明内容；" * repeat) + " |"


def test_oversized_header_is_emitted_once_and_rows_repeat_compact_header() -> None:
    header = _huge_header(400)
    sep = "| --- | --- |"
    header_prefix = f"{header}\n{sep}"
    assert MAX_SINGLE_TABLE_ROW_CHARS // 2 < len(header_prefix) < MAX_SINGLE_TABLE_ROW_CHARS
    rows = [f"| R{i:02d} | 第 {i:02d} 条正常数据行 |" for i in range(1, 4)]
    md = "# 巨型表头\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)

    # 1) The full header is preserved once, in its own chunk.
    header_chunk = chunks[0]
    header_lines = header_chunk.content.split("\n")
    assert header_lines[0] == header
    assert header_lines[1] == sep
    assert header_chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS

    # 2) Every data sub-chunk repeats a compact column-label header and keeps its row intact.
    data_chunks = chunks[1:]
    assert len(data_chunks) == len(rows)
    recovered_rows: list[str] = []
    for chunk in data_chunks:
        lines = chunk.content.split("\n")
        compact_header = lines[0]
        assert lines[1] == sep
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
        assert compact_header.count("|") == header.count("|")
        assert len(compact_header) < len(header)
        assert "..." in compact_header
        assert compact_header.startswith("| 需求总览 |")
        recovered_rows.extend(lines[2:])
    assert recovered_rows == rows


def test_header_longer_than_single_row_cap_is_capped_in_its_own_chunk() -> None:
    header = _huge_header(600)
    sep = "| --- | --- |"
    assert len(f"{header}\n{sep}") > MAX_SINGLE_TABLE_ROW_CHARS
    rows = ["| R01 | 正常数据行 |", "| R02 | 另一条数据行 |"]
    md = "# 超上限表头\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)

    header_chunk = chunks[0]
    assert header_chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
    assert header_chunk.content.split("\n")[1] == sep
    assert header_chunk.content.split("\n")[0].count("|") == header.count("|")

    assert len(chunks) == 1 + len(rows)
    for chunk in chunks[1:]:
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
        assert chunk.content.split("\n")[1] == sep
    assert "正常数据行" in chunks[1].content
    assert "另一条数据行" in chunks[2].content


def test_header_only_table_is_capped_at_single_row_limit() -> None:
    header = _huge_header(600)
    sep = "| --- | --- |"
    md = f"# 单行卡片\n\n{header}\n{sep}"

    chunks = chunk_markdown(md)
    assert len(chunks) == 1
    assert chunks[0].char_count <= MAX_SINGLE_TABLE_ROW_CHARS
    assert chunks[0].content.split("\n")[1] == sep
    assert chunks[0].content.split("\n")[0].count("|") == header.count("|")


def test_moderate_header_still_repeats_the_full_header() -> None:
    header = "| " + " | ".join(f"col_{i:02d}_header_name_extra" for i in range(48)) + " |"
    sep = "| " + " | ".join("---" for _ in range(48)) + " |"
    header_prefix = f"{header}\n{sep}"
    assert MAX_TABLE_CHUNK_CHARS < len(header_prefix) <= MAX_SINGLE_TABLE_ROW_CHARS // 2
    rows = [
        "| " + " | ".join(f"v1_{i}" for i in range(48)) + " |",
        "| " + " | ".join(f"v2_{i}" for i in range(48)) + " |",
    ]
    md = "# 宽表\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)
    assert len(chunks) == 2
    for chunk in chunks:
        lines = chunk.content.split("\n")
        assert lines[0] == header
        assert lines[1] == sep
    assert "v1_0" in chunks[0].content
    assert "v2_0" in chunks[1].content
