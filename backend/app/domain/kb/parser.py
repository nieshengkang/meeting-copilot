"""Multi-format document parser (.docx/.md/.pdf/.xlsx/.xls/.csv/.txt), filename sanitizer, and version extractor (Contract 02 Section 2.1)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta
import io
import logging
import math
from pathlib import Path
import re
from typing import Any, Sequence

import docx
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pdfminer.pdfdocument import PDFEncryptionError, PDFNoOutlines, PDFPasswordIncorrect
import pdfplumber
import python_calamine

from app.core.errors import AppError, ErrorCode

# Keep server logs free of harmless PDF font-descriptor warnings while preserving real errors.
logging.getLogger("pdfminer").setLevel(logging.ERROR)

SUPPORTED_EXTENSIONS = frozenset({".docx", ".md", ".pdf", ".xlsx", ".xls", ".csv", ".txt"})
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_TABLE_DATA_ROWS = 10_000

_VERSION_RE = re.compile(r"(?<![A-Za-z0-9])[Vv](\d+(?:\.\d+)*)(?![A-Za-z0-9])")
_HEADING_STYLE_RE = re.compile(r"^(?:heading|标题)\s*([1-6])$", re.IGNORECASE)
_TITLE_STYLES = frozenset({"title", "主标题", "标题"})
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*]')
_TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030")


@dataclass(frozen=True)
class ParsedDocument:
    content_md: str
    version: str


def sanitize_filename(raw_filename: str | None) -> tuple[str, str]:
    """Validate and sanitize an uploaded filename; returns (safe_filename, lower_ext).

    Rejects directory traversal components, empty names, and unsupported extensions.
    """
    if not raw_filename:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FILE_TYPE,
            status_code=400,
            message="Uploaded filename is missing",
        )

    # Strip any path prefix regardless of client OS separator
    normalized = raw_filename.replace("\\", "/")
    basename = normalized.rsplit("/", 1)[-1]
    basename = _CONTROL_CHARS_RE.sub("", basename).strip()
    basename = _WINDOWS_INVALID_CHARS_RE.sub("_", basename).strip(" .")

    if not basename or basename in {".", ".."}:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FILE_TYPE,
            status_code=400,
            message="Uploaded filename is invalid",
        )

    ext = Path(basename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        supported_sorted = sorted(SUPPORTED_EXTENSIONS)
        if ext == ".doc":
            raise AppError(
                code=ErrorCode.UNSUPPORTED_FILE_TYPE,
                status_code=400,
                message="暂不支持旧版 .doc，请在 Word/WPS 中另存为 .docx 或 .pdf 后上传",
                details={
                    "supported_extensions": supported_sorted,
                    "detected_ext": ".doc",
                    "legacy_doc_hint": True,
                },
            )
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FILE_TYPE,
            status_code=400,
            message=(
                f"Unsupported file type {ext or '(none)'!r}; "
                f"supported: {', '.join(supported_sorted)}"
            ),
            details={
                "supported_extensions": supported_sorted,
                "detected_ext": ext,
                "legacy_doc_hint": False,
            },
        )

    return basename, ext


def extract_version(filename: str, content_md: str) -> str:
    """Extract version like 'V2.3' from filename stem or first 500 chars of content."""
    stem = Path(filename).stem
    match = _VERSION_RE.search(stem)
    if match:
        return f"V{match.group(1)}"

    head = content_md[:500]
    match = _VERSION_RE.search(head)
    if match:
        return f"V{match.group(1)}"

    return ""


def _normalize_markdown(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def _clean_cell_text(text: str) -> str:
    """Escape pipes and join multiline cell text for single-line Markdown table rows."""
    lines = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    non_empty = [line for line in lines if line]
    joined = " ".join(non_empty)
    return joined.replace("|", "\\|")


def _build_markdown_table(rows: Sequence[Sequence[str]]) -> str:
    """Render cleaned 2D string rows as a GitHub-Flavored Markdown table."""
    non_empty_rows = [list(r) for r in rows if any(cell for cell in r)]
    if not non_empty_rows:
        return ""

    # Drop columns that are completely empty across all rows so sparse sheets stay compact.
    max_raw_cols = max(len(r) for r in non_empty_rows)
    active_cols = [
        col_idx
        for col_idx in range(max_raw_cols)
        if any(col_idx < len(r) and r[col_idx] for r in non_empty_rows)
    ]
    if not active_cols:
        return ""

    normalized_rows = [
        [r[col_idx] if col_idx < len(r) else "" for col_idx in active_cols]
        for r in non_empty_rows
    ]
    num_cols = len(active_cols)
    header = "| " + " | ".join(normalized_rows[0]) + " |"
    separator = "| " + " | ".join("---" for _ in range(num_cols)) + " |"
    body_lines = ["| " + " | ".join(r) + " |" for r in normalized_rows[1:]]
    return "\n".join([header, separator, *body_lines])


def _decode_text_bytes(data: bytes, *, ext_label: str) -> str:
    if not data:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message=f"Uploaded {ext_label} file is empty",
            details={"reason": "empty_file"},
        )

    for encoding in _TEXT_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue

    raise AppError(
        code=ErrorCode.DOC_PARSE_FAILED,
        status_code=422,
        message=f"Failed to decode {ext_label} file as UTF-8 or GB18030",
        details={"reason": "corrupted_file"},
    )


def _count_table_data_rows(rows: Sequence[Sequence[Any]]) -> int:
    """Count non-header data rows when a table has header + body, else count non-empty rows."""
    if not rows:
        return 0
    return len(rows) - 1 if len(rows) >= 2 else len(rows)


def _raise_too_many_rows(actual_rows: int) -> None:
    raise AppError(
        code=ErrorCode.DOC_PARSE_FAILED,
        status_code=422,
        message=(
            f"表格非空数据行（{actual_rows} 行）超过 {MAX_TABLE_DATA_ROWS} 行上限，"
            "请拆分或筛选核心业务规则表后上传"
        ),
        details={
            "reason": "table_too_many_rows",
            "max_rows": MAX_TABLE_DATA_ROWS,
            "actual_rows": actual_rows,
        },
    )


# ---------------------------------------------------------------------------
# .docx Parser
# ---------------------------------------------------------------------------


def _detect_heading_level(paragraph: Paragraph) -> int | None:
    """Detect heading level (1..6) from Word paragraph style or outlineLvl XML."""
    style_name = (paragraph.style.name or "").strip() if paragraph.style else ""
    if style_name:
        match = _HEADING_STYLE_RE.match(style_name)
        if match:
            return int(match.group(1))
        if style_name.lower() in _TITLE_STYLES:
            return 1

    # Fallback: check XML outlineLvl (0-based: 0 -> H1, 5 -> H6)
    p_pr = paragraph._p.pPr
    if p_pr is not None:
        outline = p_pr.find(qn("w:outlineLvl"))
        if outline is not None:
            val = outline.get(qn("w:val"))
            if val is not None and val.isdigit():
                lvl = int(val) + 1
                if 1 <= lvl <= 6:
                    return lvl
    return None


def _detect_list_prefix(paragraph: Paragraph) -> str | None:
    """Return Markdown list prefix ('- ' or '1. ') if paragraph is a list item."""
    style_name = (paragraph.style.name or "").strip().lower() if paragraph.style else ""
    if "list number" in style_name or "编号" in style_name:
        return "1. "
    if "list bullet" in style_name or "项目符号" in style_name:
        return "- "

    p_pr = paragraph._p.pPr
    if p_pr is not None and p_pr.find(qn("w:numPr")) is not None:
        return "- "

    return None


def _table_to_markdown(table: Table) -> str:
    """Convert a python-docx Table into a standard GitHub-Flavored Markdown table."""
    rows: list[list[str]] = []

    for row in table.rows:
        cells: list[str] = []
        # Deduplicate horizontally merged cells sharing the same underlying <w:tc>
        seen_tc: set[int] = set()
        for cell in row.cells:
            tc_id = id(cell._tc)
            if tc_id in seen_tc:
                cells.append("")
            else:
                seen_tc.add(tc_id)
                cells.append(_clean_cell_text(cell.text))
        if any(c for c in cells):
            rows.append(cells)

    return _build_markdown_table(rows)


def _iter_docx_blocks(document: DocxDocument) -> list[Paragraph | Table]:
    """Iterate paragraphs and tables in exact document body order."""
    blocks: list[Paragraph | Table] = []
    body = document.element.body
    if body is None:
        return blocks
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            blocks.append(Paragraph(child, document))
        elif child.tag == qn("w:tbl"):
            blocks.append(Table(child, document))
    return blocks


def parse_docx_bytes(data: bytes) -> str:
    """Parse .docx bytes into structured Markdown (headings, lists, tables; ignores images)."""
    if not data:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Uploaded .docx file is empty",
            details={"reason": "empty_file"},
        )

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message=f"Failed to parse .docx document: {type(exc).__name__}",
            details={"reason": "corrupted_file"},
        ) from exc

    md_parts: list[str] = []
    prev_was_list = False

    for block in _iter_docx_blocks(document):
        if isinstance(block, Table):
            table_md = _table_to_markdown(block)
            if table_md:
                md_parts.append(table_md)
                prev_was_list = False
            continue

        text = block.text.strip()
        if not text:
            # Pure image paragraphs or empty spacers are intentionally skipped
            continue

        heading_level = _detect_heading_level(block)
        if heading_level is not None:
            md_parts.append(f"{'#' * heading_level} {text}")
            prev_was_list = False
            continue

        list_prefix = _detect_list_prefix(block)
        if list_prefix is not None:
            item_line = f"{list_prefix}{text}"
            if prev_was_list and md_parts:
                md_parts[-1] = f"{md_parts[-1]}\n{item_line}"
            else:
                md_parts.append(item_line)
            prev_was_list = True
            continue

        md_parts.append(text)
        prev_was_list = False

    result = _normalize_markdown("\n\n".join(md_parts))
    if not result:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Parsed .docx document contains no extractable text content",
            details={"reason": "no_extractable_text"},
        )
    return result


# ---------------------------------------------------------------------------
# .md / .txt Parsers
# ---------------------------------------------------------------------------


def parse_markdown_bytes(data: bytes) -> str:
    """Decode and normalize .md bytes."""
    text = _decode_text_bytes(data, ext_label=".md")
    normalized = _normalize_markdown(text)
    if not normalized:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Markdown document contains no valid text content",
            details={"reason": "no_extractable_text"},
        )
    return normalized


def parse_txt_bytes(data: bytes) -> str:
    """Decode and normalize plain .txt bytes."""
    text = _decode_text_bytes(data, ext_label=".txt")
    normalized = _normalize_markdown(text)
    if not normalized:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Text document contains no valid text content",
            details={"reason": "no_extractable_text"},
        )
    return normalized


# ---------------------------------------------------------------------------
# .pdf Parser (electronic text & tables only; zero OCR)
# ---------------------------------------------------------------------------


def _resolve_pdf_dest_page(
    pdf_doc: Any,
    dest: Any,
    action: Any,
    page_id_to_num: dict[int, int],
) -> int | None:
    target = dest
    if target is None and isinstance(action, dict):
        target = action.get("D")
    if isinstance(target, (bytes, str)):
        try:
            target = pdf_doc.get_dest(target)
        except Exception:
            return None
    if isinstance(target, (list, tuple)) and target:
        first = target[0]
        objid = getattr(first, "objid", None)
        if isinstance(objid, int):
            return page_id_to_num.get(objid)
    return None


def _extract_pdf_outlines_by_page(pdf: Any) -> dict[int, list[tuple[int, str]]]:
    """Map 1-based page numbers to [(heading_level, outline_title), ...]."""
    outlines_by_page: dict[int, list[tuple[int, str]]] = {}
    page_id_to_num: dict[int, int] = {}
    for idx, page in enumerate(pdf.pages, start=1):
        page_obj = getattr(page, "page_obj", None)
        pageid = getattr(page_obj, "pageid", None)
        if isinstance(pageid, int):
            page_id_to_num[pageid] = idx

    try:
        raw_outlines = list(pdf.doc.get_outlines())
    except (PDFNoOutlines, Exception):
        return outlines_by_page

    for level, title, dest, action, _se in raw_outlines:
        clean_title = re.sub(r"\s+", " ", (title or "").strip())
        if not clean_title:
            continue
        page_no = _resolve_pdf_dest_page(pdf.doc, dest, action, page_id_to_num)
        if page_no is None:
            continue
        heading_level = min(max(int(level), 1), 4)
        outlines_by_page.setdefault(page_no, []).append((heading_level, clean_title))

    return outlines_by_page


def _group_pdf_lines_into_paragraphs(lines: Sequence[dict[str, Any]]) -> list[tuple[float, str]]:
    """Group pdfplumber text lines into reading-order paragraphs keyed by starting `top`."""
    sorted_lines = sorted(
        (ln for ln in lines if str(ln.get("text", "")).strip()),
        key=lambda ln: (float(ln.get("top", 0.0)), float(ln.get("x0", 0.0))),
    )
    if not sorted_lines:
        return []

    paragraphs: list[tuple[float, str]] = []
    cur_top = float(sorted_lines[0].get("top", 0.0))
    prev_bottom = float(sorted_lines[0].get("bottom", cur_top + 10.0))
    buf: list[str] = [str(sorted_lines[0]["text"]).strip()]

    for ln in sorted_lines[1:]:
        text = str(ln.get("text", "")).strip()
        top = float(ln.get("top", 0.0))
        bottom = float(ln.get("bottom", top + 10.0))
        line_height = max(6.0, bottom - top)
        gap = top - prev_bottom

        if gap > line_height * 0.75:
            paragraphs.append((cur_top, "\n".join(buf)))
            cur_top = top
            buf = [text]
        else:
            buf.append(text)
        prev_bottom = max(prev_bottom, bottom)

    if buf:
        paragraphs.append((cur_top, "\n".join(buf)))
    return paragraphs


def _extract_pdf_page_blocks(page: Any) -> list[str]:
    """Extract tables and non-table prose from a single PDF page in vertical reading order."""
    try:
        found_tables = page.find_tables() or []
    except Exception:
        found_tables = []

    kept_tables: list[tuple[float, str, tuple[float, float, float, float]]] = []
    for tbl in found_tables:
        try:
            raw_rows = tbl.extract() or []
        except Exception:
            continue
        cleaned_rows = [
            [_clean_cell_text(str(cell) if cell is not None else "") for cell in row]
            for row in raw_rows
        ]
        non_empty_rows = [r for r in cleaned_rows if any(c for c in r)]
        if len(non_empty_rows) >= 2 or (len(non_empty_rows) == 1 and sum(bool(c) for c in non_empty_rows[0]) >= 2):
            table_md = _build_markdown_table(non_empty_rows)
            if table_md:
                kept_tables.append((float(tbl.bbox[1]), table_md, tbl.bbox))

    if not kept_tables:
        plain = (page.extract_text() or "").strip()
        if not plain:
            return []
        return [para.strip() for para in re.split(r"\n{2,}", plain) if para.strip()]

    filtered_page = page
    for _top, _md, bbox in kept_tables:
        try:
            filtered_page = filtered_page.outside_bbox(bbox, strict=False)
        except Exception:
            break

    try:
        prose_lines = filtered_page.extract_text_lines(return_chars=False)
    except Exception:
        prose_lines = []

    positioned_blocks: list[tuple[float, str]] = _group_pdf_lines_into_paragraphs(prose_lines)
    if not positioned_blocks:
        fallback_text = (filtered_page.extract_text() or "").strip()
        if fallback_text:
            positioned_blocks.append((0.0, fallback_text))

    for top, table_md, _bbox in kept_tables:
        positioned_blocks.append((top, table_md))

    positioned_blocks.sort(key=lambda item: item[0])
    return [content for _top, content in positioned_blocks if content.strip()]


def parse_pdf_bytes(data: bytes) -> str:
    """Parse electronic text/table PDF bytes into page-anchored Markdown (no OCR)."""
    if not data:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Uploaded .pdf file is empty",
            details={"reason": "empty_file"},
        )

    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            outlines_by_page = _extract_pdf_outlines_by_page(pdf)
            has_outlines = bool(outlines_by_page)
            seen_any_heading = False
            md_parts: list[str] = []
            extracted_content_count = 0

            for page_no, page in enumerate(pdf.pages, start=1):
                blocks = _extract_pdf_page_blocks(page)
                if not blocks:
                    continue

                extracted_content_count += 1
                page_outlines = outlines_by_page.get(page_no)
                if page_outlines:
                    for lvl, title in page_outlines:
                        md_parts.append(f"{'#' * lvl} {title}（第 {page_no} 页）")
                    seen_any_heading = True
                elif not has_outlines or not seen_any_heading:
                    md_parts.append(f"# 第 {page_no} 页")
                    seen_any_heading = True

                md_parts.extend(blocks)
    except AppError:
        raise
    except (PDFPasswordIncorrect, PDFEncryptionError) as exc:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="该 PDF 已加密保护，请移除密码或导出无密码电子版后上传",
            details={"reason": "pdf_encrypted"},
        ) from exc
    except Exception as exc:
        err_lower = str(exc).lower()
        if "password" in err_lower or "encrypt" in err_lower:
            raise AppError(
                code=ErrorCode.DOC_PARSE_FAILED,
                status_code=422,
                message="该 PDF 已加密保护，请移除密码或导出无密码电子版后上传",
                details={"reason": "pdf_encrypted"},
            ) from exc
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message=f"Failed to parse .pdf document: {type(exc).__name__}",
            details={"reason": "corrupted_file"},
        ) from exc

    if extracted_content_count == 0:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="该 PDF 为扫描图片版或无有效可提取文字，请上传可复制文字的电子版文档",
            details={"reason": "pdf_image_only"},
        )

    result = _normalize_markdown("\n\n".join(md_parts))
    if not result:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="该 PDF 为扫描图片版或无有效可提取文字，请上传可复制文字的电子版文档",
            details={"reason": "pdf_image_only"},
        )
    return result


# ---------------------------------------------------------------------------
# .xlsx / .xls / .csv Parsers
# ---------------------------------------------------------------------------


def _format_spreadsheet_cell(val: Any) -> str:
    """Convert calamine cell values (including cached formula outputs) into clean cell strings."""
    if val is None:
        return ""
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return ""
        if val.is_integer():
            return str(int(val))
        return f"{val:.10g}"
    if isinstance(val, datetime):
        if val.hour == 0 and val.minute == 0 and val.second == 0:
            return val.strftime("%Y-%m-%d")
        return val.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, dt_time):
        return val.strftime("%H:%M:%S")
    if isinstance(val, timedelta):
        return str(val)
    return _clean_cell_text(str(val))


def _is_banner_row(row: Sequence[str], remaining_rows: Sequence[Sequence[str]]) -> bool:
    """Return True if a top row has only 1 non-empty value while a later row is multi-column."""
    non_empty = [c for c in row if c]
    if len(non_empty) != 1:
        return False
    return any(sum(bool(c) for c in later) >= 2 for later in remaining_rows[:10])


def _parse_calamine_sheet(sheet: Any) -> tuple[list[str], list[list[str]]]:
    """Extract optional leading banner lines and cleaned rectangular table rows from one sheet."""
    if sheet.start is None or sheet.height <= 0 or sheet.width <= 0:
        return [], []

    # Guard against gigantic sparse sheets before allocating a huge Python list in memory.
    if sheet.height > MAX_TABLE_DATA_ROWS + 5000:
        non_empty_count = 0
        for raw_row in sheet.iter_rows():
            if any(cell is not None and str(cell).strip() != "" for cell in raw_row):
                non_empty_count += 1
                if non_empty_count > MAX_TABLE_DATA_ROWS + 1:
                    _raise_too_many_rows(non_empty_count - 1)

    raw_grid = sheet.to_python(skip_empty_area=True)
    if not raw_grid:
        return [], []

    max_cols = max((len(r) for r in raw_grid), default=0)
    if max_cols == 0:
        return [], []

    grid: list[list[str]] = [
        [_format_spreadsheet_cell(cell) for cell in row] + [""] * (max_cols - len(row))
        for row in raw_grid
    ]

    # Identify leading single-cell title/banner rows before expanding horizontal merges across row 0.
    banner_row_indices: set[int] = set()
    for idx, row in enumerate(grid):
        if not any(row):
            continue
        if _is_banner_row(row, grid[idx + 1 :]):
            banner_row_indices.add(idx)
        else:
            break

    r0, c0 = sheet.start if sheet.start is not None else (0, 0)
    for (rs, cs), (re_, ce) in getattr(sheet, "merged_cell_ranges", ()) or ():
        lr0 = rs - r0
        lc0 = cs - c0
        lr1 = re_ - r0
        lc1 = ce - c0
        if lr0 < 0 or lc0 < 0 or lr0 >= len(grid) or lc0 >= max_cols:
            continue
        anchor = grid[lr0][lc0]
        if not anchor:
            continue
        # Preserve top banner rows as single prose lines rather than repeating across all columns.
        if lr0 in banner_row_indices and lr0 == lr1:
            continue
        for r_idx in range(max(0, lr0), min(len(grid), lr1 + 1)):
            for c_idx in range(max(0, lc0), min(max_cols, lc1 + 1)):
                if not grid[r_idx][c_idx]:
                    grid[r_idx][c_idx] = anchor

    banner_lines: list[str] = []
    table_rows: list[list[str]] = []
    for idx, row in enumerate(grid):
        if not any(row):
            continue
        if idx in banner_row_indices:
            text = " ".join(c for c in row if c)
            if text:
                banner_lines.append(text)
        else:
            table_rows.append(row)

    return banner_lines, table_rows


def parse_spreadsheet_bytes(data: bytes, file_ext: str) -> str:
    """Parse .xlsx / .xls workbook bytes into sheet-headed Markdown tables."""
    if not data:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message=f"Uploaded {file_ext} file is empty",
            details={"reason": "empty_file"},
        )

    try:
        wb = python_calamine.CalamineWorkbook.from_filelike(io.BytesIO(data))
    except Exception as exc:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message=f"Failed to parse {file_ext} spreadsheet: {type(exc).__name__}",
            details={"reason": "corrupted_file"},
        ) from exc

    md_parts: list[str] = []
    total_data_rows = 0

    for sheet_name in wb.sheet_names:
        sheet = wb.get_sheet_by_name(sheet_name)
        banner_lines, table_rows = _parse_calamine_sheet(sheet)
        if not banner_lines and not table_rows:
            continue

        total_data_rows += _count_table_data_rows(table_rows)
        if total_data_rows > MAX_TABLE_DATA_ROWS:
            _raise_too_many_rows(total_data_rows)

        clean_sheet_name = re.sub(r"\s+", " ", sheet_name.strip()) or "Sheet"
        md_parts.append(f"# {clean_sheet_name}")
        md_parts.extend(banner_lines)
        table_md = _build_markdown_table(table_rows)
        if table_md:
            md_parts.append(table_md)

    result = _normalize_markdown("\n\n".join(md_parts))
    if not result:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Spreadsheet contains no extractable non-empty cells",
            details={"reason": "no_extractable_text"},
        )
    return result


def _detect_csv_delimiter(text: str) -> str:
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
        if dialect.delimiter in (",", "\t", ";"):
            return dialect.delimiter
    except csv.Error:
        pass
    first_non_empty = next((ln for ln in sample.splitlines() if ln.strip()), "")
    if "\t" in first_non_empty and "," not in first_non_empty:
        return "\t"
    if ";" in first_non_empty and "," not in first_non_empty:
        return ";"
    return ","


def parse_csv_bytes(data: bytes) -> str:
    """Parse .csv bytes (UTF-8 / GB18030, auto-delimiter) into a Markdown table."""
    text = _decode_text_bytes(data, ext_label=".csv")
    normalized_text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized_text.strip():
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="CSV file contains no valid data rows",
            details={"reason": "no_extractable_text"},
        )

    delimiter = _detect_csv_delimiter(normalized_text)
    reader = csv.reader(io.StringIO(normalized_text), delimiter=delimiter)
    cleaned_rows: list[list[str]] = []
    for raw_row in reader:
        cleaned = [_clean_cell_text(cell) for cell in raw_row]
        if any(c for c in cleaned):
            cleaned_rows.append(cleaned)
            if _count_table_data_rows(cleaned_rows) > MAX_TABLE_DATA_ROWS:
                _raise_too_many_rows(_count_table_data_rows(cleaned_rows))

    table_md = _build_markdown_table(cleaned_rows)
    if not table_md:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="CSV file contains no valid data rows",
            details={"reason": "no_extractable_text"},
        )
    return table_md


# ---------------------------------------------------------------------------
# Unified Dispatch
# ---------------------------------------------------------------------------


def parse_document_bytes(filename: str, file_ext: str, data: bytes) -> ParsedDocument:
    """Parse raw uploaded document bytes into normalized Markdown and extract version metadata."""
    ext = file_ext.lower()
    if ext == ".docx":
        content_md = parse_docx_bytes(data)
    elif ext == ".md":
        content_md = parse_markdown_bytes(data)
    elif ext == ".txt":
        content_md = parse_txt_bytes(data)
    elif ext == ".csv":
        content_md = parse_csv_bytes(data)
    elif ext in {".xlsx", ".xls"}:
        content_md = parse_spreadsheet_bytes(data, ext)
    elif ext == ".pdf":
        content_md = parse_pdf_bytes(data)
    else:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FILE_TYPE,
            status_code=400,
            message=f"Unsupported file type {ext!r}",
            details={
                "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
                "detected_ext": ext,
                "legacy_doc_hint": (ext == ".doc"),
            },
        )

    version = extract_version(filename, content_md)
    return ParsedDocument(content_md=content_md, version=version)
