"""Document parser (.docx / .md), filename sanitizer, and version extractor (Contract 02 Section 2.1)."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

import docx
from docx.document import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.errors import AppError, ErrorCode

SUPPORTED_EXTENSIONS = frozenset({".docx", ".md"})
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB

_VERSION_RE = re.compile(r"(?<![A-Za-z0-9])[Vv](\d+(?:\.\d+)*)(?![A-Za-z0-9])")
_HEADING_STYLE_RE = re.compile(r"^(?:heading|标题)\s*([1-6])$", re.IGNORECASE)
_TITLE_STYLES = frozenset({"title", "主标题", "标题"})
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*]')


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
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FILE_TYPE,
            status_code=400,
            message=f"Unsupported file type {ext or '(none)'!r}; only .docx and .md are supported",
            details={"supported_extensions": sorted(SUPPORTED_EXTENSIONS)},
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
    # Collapse 3+ consecutive newlines to 2
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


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


def _clean_cell_text(text: str) -> str:
    """Escape pipes and join multiline cell text for single-line Markdown table rows."""
    lines = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    non_empty = [line for line in lines if line]
    joined = " ".join(non_empty)
    return joined.replace("|", "\\|")


def _table_to_markdown(table: Table) -> str:
    """Convert a python-docx Table into a standard GitHub-Flavored Markdown table."""
    rows: list[list[str]] = []
    max_cols = 0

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
            max_cols = max(max_cols, len(cells))

    if not rows or max_cols == 0:
        return ""

    padded = [r + [""] * (max_cols - len(r)) for r in rows]
    header = "| " + " | ".join(padded[0]) + " |"
    separator = "| " + " | ".join("---" for _ in range(max_cols)) + " |"
    body_lines = ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join([header, separator, *body_lines])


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
        )

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message=f"Failed to parse .docx document: {type(exc).__name__}",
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
        )
    return result


def parse_markdown_bytes(data: bytes) -> str:
    """Decode and normalize .md bytes."""
    if not data:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Uploaded .md file is empty",
        )

    text: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if text is None:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Failed to decode .md file as UTF-8 or GB18030",
        )

    normalized = _normalize_markdown(text)
    if not normalized:
        raise AppError(
            code=ErrorCode.DOC_PARSE_FAILED,
            status_code=422,
            message="Markdown document contains no valid text content",
        )
    return normalized


def parse_document_bytes(filename: str, file_ext: str, data: bytes) -> ParsedDocument:
    """Parse raw .docx or .md bytes and extract metadata version."""
    ext = file_ext.lower()
    if ext == ".docx":
        content_md = parse_docx_bytes(data)
    elif ext == ".md":
        content_md = parse_markdown_bytes(data)
    else:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FILE_TYPE,
            status_code=400,
            message=f"Unsupported file type {ext!r}",
        )

    version = extract_version(filename, content_md)
    return ParsedDocument(content_md=content_md, version=version)
