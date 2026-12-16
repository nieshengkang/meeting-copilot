"""Unit tests for Wave 11 oversized Markdown table chunking & header repetition (M11-BE-002)."""

from __future__ import annotations

from collections import Counter

from app.domain.kb.chunker import (
    HEADING_PATH_SEPARATOR,
    MAX_SINGLE_TABLE_ROW_CHARS,
    MAX_TABLE_CHUNK_CHARS,
    _split_escaped_pipe_cells,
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


def _columns(line: str) -> int:
    return len(_split_escaped_pipe_cells(line))


def test_oversized_header_puts_full_header_on_first_row_and_compact_header_on_rest() -> None:
    header = _huge_header(400)
    sep = "| --- | --- |"
    header_prefix = f"{header}\n{sep}"
    assert MAX_SINGLE_TABLE_ROW_CHARS // 2 < len(header_prefix) < MAX_SINGLE_TABLE_ROW_CHARS
    rows = [f"| R{i:02d} | 第 {i:02d} 条正常数据行 |" for i in range(1, 4)]
    md = "# 巨型表头\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)
    assert len(chunks) == len(rows)

    # 1) The first sub-chunk carries the untouched full header together with the first data row,
    #    so no header-only (zero-data-row) chunk is created.
    first_lines = chunks[0].content.split("\n")
    assert first_lines[0] == header
    assert first_lines[1] == sep
    assert first_lines[2:] == [rows[0]]
    assert chunks[0].char_count <= MAX_SINGLE_TABLE_ROW_CHARS

    # 2) Following sub-chunks repeat a compact column-label header and keep their row intact.
    recovered_rows = list(first_lines[2:])
    for chunk in chunks[1:]:
        lines = chunk.content.split("\n")
        compact_header = lines[0]
        assert lines[1] == sep
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
        assert _columns(compact_header) == _columns(header)
        assert len(compact_header) < len(header)
        assert "..." in compact_header
        assert compact_header.startswith("| 需求总览 |")
        recovered_rows.extend(lines[2:])
    assert recovered_rows == rows


def test_header_longer_than_single_row_cap_is_shortened_on_the_first_row_chunk() -> None:
    header = _huge_header(600)
    sep = "| --- | --- |"
    assert len(f"{header}\n{sep}") > MAX_SINGLE_TABLE_ROW_CHARS
    rows = ["| R01 | 正常数据行 |", "| R02 | 另一条数据行 |"]
    md = "# 超上限表头\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)
    assert len(chunks) == len(rows)
    for chunk in chunks:
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
        lines = chunk.content.split("\n")
        assert lines[1] == sep
        assert _columns(lines[0]) == _columns(header)

    first_header = chunks[0].content.split("\n")[0]
    rest_header = chunks[1].content.split("\n")[0]
    assert first_header != header  # shortened, column count preserved
    assert len(rest_header) < len(first_header)  # compact header on the rest
    assert "正常数据行" in chunks[0].content
    assert "另一条数据行" in chunks[1].content


def test_header_only_table_is_capped_at_single_row_limit() -> None:
    header = _huge_header(600)
    sep = "| --- | --- |"
    md = f"# 单行卡片\n\n{header}\n{sep}"

    chunks = chunk_markdown(md)
    assert len(chunks) == 1
    assert chunks[0].char_count <= MAX_SINGLE_TABLE_ROW_CHARS
    lines = chunks[0].content.split("\n")
    assert lines[1] == sep
    assert _columns(lines[0]) == _columns(header)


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


def test_header_prefix_at_threshold_keeps_old_behaviour() -> None:
    sep = "| --- | --- |"
    cell = "a" * (MAX_SINGLE_TABLE_ROW_CHARS // 2 - 1 - len(sep) - 4)
    header = f"| {cell} |"
    assert len(f"{header}\n{sep}") == MAX_SINGLE_TABLE_ROW_CHARS // 2
    rows = ["| R01 | 数据行一 |", "| R02 | 数据行二 |"]

    chunks = chunk_markdown("# 阈值\n\n" + "\n".join([header, sep, *rows]))
    assert len(chunks) == len(rows)
    for chunk in chunks:
        assert chunk.content.split("\n")[0] == header

    header_over = f"| {cell}a |"
    assert len(f"{header_over}\n{sep}") == MAX_SINGLE_TABLE_ROW_CHARS // 2 + 1
    chunks_over = chunk_markdown("# 阈值上\n\n" + "\n".join([header_over, sep, *rows]))
    assert len(chunks_over) == len(rows)
    assert chunks_over[0].content.split("\n")[0] == header_over
    assert chunks_over[1].content.split("\n")[0] != header_over
    assert _columns(chunks_over[1].content.split("\n")[0]) == _columns(header_over)


def test_very_wide_table_is_split_into_column_groups() -> None:
    num_cols = 500
    header = "| " + " | ".join(f"列{i:03d}_名称说明" for i in range(num_cols)) + " |"
    sep = "| " + " | ".join("---" for _ in range(num_cols)) + " |"
    rows = [
        "| " + " | ".join(f"r{r}_c{i:03d}" for i in range(num_cols)) + " |"
        for r in range(1, 4)
    ]
    md = "# 超宽表\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)
    assert len(chunks) > 1

    header_groups: list[list[str]] = []
    group_row_keys: list[list[str]] = []
    data_cells: list[str] = []
    for chunk in chunks:
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
        lines = chunk.content.split("\n")
        assert _columns(lines[0]) <= 99
        assert lines[1].startswith("| ---")
        assert 1 <= len(lines[2:]) <= len(rows)
        header_cells = _split_escaped_pipe_cells(lines[0])
        if not header_groups or header_groups[-1] != header_cells:
            header_groups.append(header_cells)
            group_row_keys.append([])
        for data_line in lines[2:]:
            cells = _split_escaped_pipe_cells(data_line)
            group_row_keys[-1].append(cells[0])
            data_cells.extend(cells)

    # Every group repeats the first column as the row identifier.
    assert all(group[0] == "列000_名称说明" for group in header_groups)
    # Every other column is covered exactly once, in order.
    other_columns = [cell for group in header_groups for cell in group[1:]]
    assert other_columns == [f"列{i:03d}_名称说明" for i in range(1, num_cols)]
    # Row order inside each group is preserved and no row is lost.
    assert all(keys == ["r1_c000", "r2_c000", "r3_c000"] for keys in group_row_keys)
    # Key cells repeat per group; every other cell appears exactly once.
    counts = Counter(data_cells)
    for r in range(1, 4):
        assert counts[f"r{r}_c000"] == len(header_groups)
        for i in range(1, num_cols):
            assert counts[f"r{r}_c{i:03d}"] == 1


def test_header_only_wide_table_groups_are_capped() -> None:
    num_cols = 1500
    header = "| " + " | ".join("列" + "x" * 94 for _ in range(num_cols)) + " |"
    sep = "| " + " | ".join("---" for _ in range(num_cols)) + " |"
    md = f"# 仅表头宽表\n\n{header}\n{sep}"

    chunks = chunk_markdown(md)
    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS


def test_long_separator_row_never_pushes_a_chunk_past_the_cap() -> None:
    header = "| 列A | 列B | 列C |"
    sep = "| " + " | ".join("-" * 2500 for _ in range(3)) + " |"
    assert len(sep) > MAX_SINGLE_TABLE_ROW_CHARS
    rows = ["| a1 | b1 | c1 |", "| a2 | b2 | c2 |"]
    md = "# 长分隔行\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)
    for chunk in chunks:
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
    joined = "\n".join(chunk.content for chunk in chunks)
    for cell in ("a1", "b1", "c1", "a2", "b2", "c2"):
        assert cell in joined


def test_malformed_separator_column_count_still_respects_the_cap() -> None:
    num_cols = 300
    header = "| " + " | ".join(f"列{i:03d}" for i in range(num_cols)) + " |"
    sep = "| " + " | ".join("---" for _ in range(num_cols - 1)) + " |"  # one column short
    rows = ["| " + " | ".join(f"v{i:03d}" for i in range(num_cols)) + " |"]
    md = "# 畸形分隔行\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)
    for chunk in chunks:
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
    joined = "\n".join(chunk.content for chunk in chunks)
    assert "v000" in joined
    assert f"v{num_cols - 1:03d}" in joined


def test_rows_with_inconsistent_column_counts_are_padded_not_dropped() -> None:
    num_cols = 300
    header = "| " + " | ".join(f"列{i:03d}" for i in range(num_cols)) + " |"
    sep = "| " + " | ".join("---" for _ in range(num_cols)) + " |"
    short_row = "| " + " | ".join(f"s{i:03d}" for i in range(num_cols - 1)) + " |"
    long_row = "| " + " | ".join(f"l{i:03d}" for i in range(num_cols + 1)) + " |"
    md = "# 列数不一致\n\n" + "\n".join([header, sep, short_row, long_row])

    chunks = chunk_markdown(md)
    for chunk in chunks:
        assert chunk.char_count <= MAX_SINGLE_TABLE_ROW_CHARS
    joined = "\n".join(chunk.content for chunk in chunks)
    for i in range(num_cols - 1):
        assert f"s{i:03d}" in joined
    for i in range(num_cols + 1):
        assert f"l{i:03d}" in joined


def test_first_chunk_keeps_the_full_header_when_the_first_row_is_short() -> None:
    num_cols = 50
    header = "| " + " | ".join("列" + "x" * 104 for _ in range(num_cols)) + " |"
    sep = "| " + " | ".join("---" for _ in range(num_cols)) + " |"
    assert len(f"{header}\n{sep}") > MAX_SINGLE_TABLE_ROW_CHARS // 2
    first_row = "| " + " | ".join("v" for _ in range(num_cols)) + " |"
    assert len(first_row) < 300
    md = "# 短首行\n\n" + "\n".join([header, sep, first_row])

    chunks = chunk_markdown(md)
    assert chunks[0].content.split("\n")[0] == header
    assert chunks[0].char_count <= MAX_SINGLE_TABLE_ROW_CHARS


def test_compact_header_keeps_column_count_with_escaped_pipes() -> None:
    header = "| 需求\\|总览 | " + ("超长列名与口径说明内容；" * 400) + " |"
    sep = "| --- | --- |"
    rows = ["| R01 | 正常数据行 |", "| R02 | 另一条数据行 |"]
    md = "# 转义管道\n\n" + "\n".join([header, sep, *rows])

    chunks = chunk_markdown(md)
    assert len(chunks) == 2
    assert _columns(chunks[0].content.split("\n")[0]) == 2
    compact_header = chunks[1].content.split("\n")[0]
    assert _columns(compact_header) == 2
    assert "..." in compact_header
    assert "正常数据行" in chunks[0].content
    assert "另一条数据行" in chunks[1].content
