"""Unit tests for M2 document parser, version extractor, and semantic chunker (AC-3, AC-4)."""

from __future__ import annotations

import io

import docx
import pytest

from app.core.errors import AppError, ErrorCode
from app.domain.kb.chunker import (
    HEADING_PATH_SEPARATOR,
    MAX_CHUNK_CHARS,
    MIN_CHUNK_CHARS,
    OVERLAP_CHARS,
    chunk_markdown,
)
from app.domain.kb.parser import (
    extract_version,
    parse_document_bytes,
    sanitize_filename,
)


def _make_sample_docx_bytes(
    *,
    headings_and_paragraphs: list[tuple[str, str]],
    table_rows: list[list[str]] | None = None,
) -> bytes:
    document = docx.Document()
    for kind, text in headings_and_paragraphs:
        if kind.startswith("h"):
            level = int(kind[1:])
            document.add_heading(text, level=level)
        elif kind == "bullet":
            document.add_paragraph(text, style="List Bullet")
        elif kind == "number":
            document.add_paragraph(text, style="List Number")
        else:
            document.add_paragraph(text)

    if table_rows:
        cols = max(len(r) for r in table_rows)
        tbl = document.add_table(rows=len(table_rows), cols=cols)
        for r_idx, row in enumerate(table_rows):
            for c_idx, val in enumerate(row):
                tbl.cell(r_idx, c_idx).text = val

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("raw_name", "expected_name", "expected_ext"),
    [
        ("积分体系PRD-V2.3.docx", "积分体系PRD-V2.3.docx", ".docx"),
        ("spec.MD", "spec.MD", ".md"),
        ("../../etc/passwd/guide.md", "guide.md", ".md"),
        (r"C:\Users\Admin\Desktop\会议需求_V1.0.DOCX", "会议需求_V1.0.DOCX", ".docx"),
    ],
)
def test_sanitize_filename_strips_paths_and_validates_extension(
    raw_name: str,
    expected_name: str,
    expected_ext: str,
) -> None:
    safe_name, ext = sanitize_filename(raw_name)
    assert safe_name == expected_name
    assert ext == expected_ext


@pytest.mark.parametrize("bad_name", ["", None, "legacy.doc", "archive.zip", "slides.pptx", "../.."])
def test_sanitize_filename_rejects_unsupported_types(bad_name: str | None) -> None:
    with pytest.raises(AppError) as exc_info:
        sanitize_filename(bad_name)
    assert exc_info.value.code == ErrorCode.UNSUPPORTED_FILE_TYPE
    assert exc_info.value.status_code == 400


@pytest.mark.parametrize(
    ("filename", "content", "expected"),
    [
        ("积分体系PRD-V2.3.docx", "# 积分体系\n正文", "V2.3"),
        ("meeting_spec_v1.0.md", "# Spec", "V1.0"),
        ("需求说明.md", "# 会员积分规则 V3.2.1\n详细规则如下", "V3.2.1"),
        ("需求说明.md", "前文" * 300 + " V9.9", ""),  # beyond first 500 chars
        ("ipv4_network_guide.md", "使用 IPv4 地址 127.0.0.1", ""),  # no false positive on IPv4
        ("no_version.md", "没有任何版本号的文档内容", ""),
    ],
)
def test_extract_version_from_filename_and_head(
    filename: str,
    content: str,
    expected: str,
) -> None:
    assert extract_version(filename, content) == expected


def test_parse_docx_preserves_headings_lists_and_markdown_table() -> None:
    raw = _make_sample_docx_bytes(
        headings_and_paragraphs=[
            ("h1", "积分体系 V2.3"),
            ("h2", "1. 规则总览"),
            ("p", "会员消费可获得积分，积分用于兑换权益。"),
            ("bullet", "普通会员按 1:1 累计积分"),
            ("bullet", "VIP 会员按 1:2 累计积分"),
            ("h2", "2. 等级与过期策略"),
        ],
        table_rows=[
            ["会员等级", "积分倍率", "过期规则", "备注"],
            ["普通会员", "1x", "滚动12个月", "按月清理"],
            ["白金会员", "2x", "自然年清零", "次年1月1日 | 短信提醒"],
        ],
    )

    parsed = parse_document_bytes("积分体系PRD.docx", ".docx", raw)
    assert parsed.version == "V2.3"
    assert "# 积分体系 V2.3" in parsed.content_md
    assert "## 1. 规则总览" in parsed.content_md
    assert "- 普通会员按 1:1 累计积分" in parsed.content_md
    assert "| 会员等级 | 积分倍率 | 过期规则 | 备注 |" in parsed.content_md
    assert "| --- | --- | --- | --- |" in parsed.content_md
    assert r"次年1月1日 \| 短信提醒" in parsed.content_md


def test_parse_corrupted_docx_and_empty_md_raise_422() -> None:
    with pytest.raises(AppError) as exc1:
        parse_document_bytes("broken.docx", ".docx", b"not-a-valid-zip-docx")
    assert exc1.value.code == ErrorCode.DOC_PARSE_FAILED
    assert exc1.value.status_code == 422

    with pytest.raises(AppError) as exc2:
        parse_document_bytes("empty.md", ".md", b"   \n\t  ")
    assert exc2.value.code == ErrorCode.DOC_PARSE_FAILED
    assert exc2.value.status_code == 422


def test_chunk_markdown_tracks_nested_heading_paths() -> None:
    md = (
        "# 积分体系 V2\n\n"
        "## 3. 规则\n\n"
        "### 3.1 获取规则\n\n"
        "用户下单完成后立即发放积分。\n\n"
        "### 3.2 过期策略\n\n"
        "积分采用滚动12个月清零机制。\n\n"
        "## 4. 异常处理\n\n"
        "退款时按比例扣回已发放积分。\n"
    )
    chunks = chunk_markdown(md)
    assert len(chunks) == 3
    assert [c.chunk_index for c in chunks] == [0, 1, 2]
    assert chunks[0].heading_path == f"积分体系 V2{HEADING_PATH_SEPARATOR}3. 规则{HEADING_PATH_SEPARATOR}3.1 获取规则"
    assert chunks[1].heading_path == f"积分体系 V2{HEADING_PATH_SEPARATOR}3. 规则{HEADING_PATH_SEPARATOR}3.2 过期策略"
    assert chunks[2].heading_path == f"积分体系 V2{HEADING_PATH_SEPARATOR}4. 异常处理"
    for chunk in chunks:
        assert chunk.char_count == len(chunk.content)


def test_chunk_markdown_respects_length_bounds_and_50_char_overlap() -> None:
    sentences = [
        f"第{i:02d}条积分结算规则说明：用户在完成交易并确认收货后，系统将在24小时内发放对应积分。"
        for i in range(1, 55)
    ]
    long_body = "".join(sentences)
    md = f"# 会员积分\n\n## 详细条款\n\n{long_body}"

    chunks = chunk_markdown(md)
    assert len(chunks) >= 3

    # Every non-final chunk in prose must respect 300..800 chars
    for chunk in chunks[:-1]:
        assert MIN_CHUNK_CHARS <= chunk.char_count <= MAX_CHUNK_CHARS
        assert chunk.heading_path == f"会员积分{HEADING_PATH_SEPARATOR}详细条款"

    assert chunks[-1].char_count <= MAX_CHUNK_CHARS

    # Consecutive chunks within the same section must share exact 50-char overlap
    for prev, curr in zip(chunks, chunks[1:], strict=False):
        assert prev.content[-OVERLAP_CHARS:] == curr.content[:OVERLAP_CHARS]


def test_chunk_markdown_keeps_medium_tables_intact_between_800_and_1200_chars() -> None:
    header = "| 字段名 | 类型 | 是否必填 | 说明 |"
    sep = "| --- | --- | --- | --- |"
    rows = [
        f"| field_{i:02d} | string | 是 | 用于记录第{i:02d}项核心业务配置参数与风控校验规则，严禁截断表格 |"
        for i in range(1, 16)
    ]
    medium_table = "\n".join([header, sep, *rows])
    assert MAX_CHUNK_CHARS < len(medium_table) <= 1200

    intro = "前置说明段落：" + "这是积分接口字段定义前的业务背景介绍。" * 25
    outro = "后置说明段落：" + "以上字段均需在评审会上与后端和测试逐一确认。" * 25
    md = f"# 接口设计\n\n## 字段表\n\n{intro}\n\n{medium_table}\n\n{outro}"

    chunks = chunk_markdown(md)

    table_chunks = [c for c in chunks if header in c.content]
    assert len(table_chunks) == 1
    table_chunk = table_chunks[0]
    # Medium table (<= 1200 chars) preserved intact in a single chunk even though > 800 chars
    assert medium_table in table_chunk.content
    assert table_chunk.char_count > MAX_CHUNK_CHARS

    # Ensure NO other chunk contains a partial table row
    for chunk in chunks:
        if chunk.chunk_index == table_chunk.chunk_index:
            continue
        assert "| field_" not in chunk.content
        assert sep not in chunk.content
