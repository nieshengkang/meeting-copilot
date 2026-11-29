"""Unit & integration tests for Wave 11 multi-format KB document parser (M11-BE-001)."""

from __future__ import annotations

import io
import struct
import zipfile
from xml.sax.saxutils import escape as xml_escape

import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError, ErrorCode
from app.domain.kb.parser import (
    MAX_TABLE_DATA_ROWS,
    SUPPORTED_EXTENSIONS,
    parse_document_bytes,
    sanitize_filename,
)


def _col_letter(col_idx_zero: int) -> str:
    n = col_idx_zero + 1
    chars: list[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _build_xlsx_bytes(
    sheets: list[dict[str, object]],
) -> bytes:
    """Build a valid OOXML .xlsx workbook in memory via stdlib zipfile.

    Each sheet dict supports:
    - name: str
    - rows: list[list[object]]  # strings, ints/floats, bools, or ("formula", expr, cached_val)
    - merges: list[str]         # e.g. ["A1:C1", "A3:A4"]
    - start_row: int            # 1-based optional offset
    - start_col: int            # 0-based optional offset
    """
    sheet_entries = []
    rel_entries = []
    override_entries = []
    files: dict[str, bytes] = {}

    for idx, spec in enumerate(sheets, start=1):
        name = str(spec["name"])
        rows = list(spec.get("rows", []))  # type: ignore[arg-type]
        merges = list(spec.get("merges", []))  # type: ignore[arg-type]
        start_row = int(spec.get("start_row", 1))  # type: ignore[arg-type]
        start_col = int(spec.get("start_col", 0))  # type: ignore[arg-type]

        sheet_entries.append(
            f'<sheet name="{xml_escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>'
        )
        rel_entries.append(
            f'<Relationship Id="rId{idx}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )
        override_entries.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )

        row_xml_parts: list[str] = []
        for r_offset, row in enumerate(rows):
            r_num = start_row + r_offset
            cell_xmls: list[str] = []
            for c_offset, val in enumerate(row):
                if val is None or val == "":
                    continue
                ref = f"{_col_letter(start_col + c_offset)}{r_num}"
                if isinstance(val, tuple) and len(val) == 3 and val[0] == "formula":
                    expr = xml_escape(str(val[1]))
                    cached = val[2]
                    if isinstance(cached, (int, float)):
                        cell_xmls.append(f'<c r="{ref}"><f>{expr}</f><v>{cached}</v></c>')
                    else:
                        cell_xmls.append(
                            f'<c r="{ref}" t="str"><f>{expr}</f><v>{xml_escape(str(cached))}</v></c>'
                        )
                elif isinstance(val, bool):
                    cell_xmls.append(f'<c r="{ref}" t="b"><v>{1 if val else 0}</v></c>')
                elif isinstance(val, (int, float)):
                    cell_xmls.append(f'<c r="{ref}"><v>{val}</v></c>')
                else:
                    cell_xmls.append(
                        f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(str(val))}</t></is></c>'
                    )
            if cell_xmls:
                row_xml_parts.append(f'<row r="{r_num}">{"".join(cell_xmls)}</row>')

        merge_xml = ""
        if merges:
            merge_items = "".join(f'<mergeCell ref="{xml_escape(ref)}"/>' for ref in merges)
            merge_xml = f'<mergeCells count="{len(merges)}">{merge_items}</mergeCells>'

        ws_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f"<sheetData>{''.join(row_xml_parts)}</sheetData>"
            f"{merge_xml}"
            "</worksheet>"
        )
        files[f"xl/worksheets/sheet{idx}.xml"] = ws_xml.encode("utf-8")

    files["[Content_Types].xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        f"{''.join(override_entries)}"
        "</Types>"
    ).encode("utf-8")
    files["_rels/.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    ).encode("utf-8")
    files["xl/_rels/workbook.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{''.join(rel_entries)}"
        "</Relationships>"
    ).encode("utf-8")
    files["xl/workbook.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{''.join(sheet_entries)}</sheets>"
        "</workbook>"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, raw in files.items():
            zf.writestr(path, raw)
    return buf.getvalue()


def _biff_rec(rec_id: int, payload: bytes) -> bytes:
    return struct.pack("<HH", rec_id, len(payload)) + payload


def _build_xls_bytes(sheet_name: str, rows: list[list[str]]) -> bytes:
    """Build a minimal valid BIFF8 .xls inside an OLE2 compound file."""
    bof_globals = _biff_rec(0x0809, struct.pack("<HHHHII", 0x0600, 0x0005, 0x0DBB, 0x07CC, 0, 0))
    codepage = _biff_rec(0x0042, struct.pack("<H", 1200))
    name_u16 = sheet_name.encode("utf-16-le")
    bs_placeholder = struct.pack("<IHBB", 0, 0, len(sheet_name), 1) + name_u16
    eof = _biff_rec(0x000A, b"")

    bof_sheet = _biff_rec(0x0809, struct.pack("<HHHHII", 0x0600, 0x0010, 0x0DBB, 0x07CC, 0, 0))
    max_cols = max((len(r) for r in rows), default=0)
    dims = _biff_rec(0x0200, struct.pack("<IIHHH", 0, len(rows), 0, max_cols, 0))
    cells = []
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            val_u16 = val.encode("utf-16-le")
            cells.append(
                _biff_rec(0x0204, struct.pack("<HHHHB", r_idx, c_idx, 0, len(val), 1) + val_u16)
            )
    sheet_stream = bof_sheet + dims + b"".join(cells) + eof

    globals_prefix = bof_globals + codepage
    bs_offset = len(globals_prefix) + 4 + len(bs_placeholder) + len(eof)
    boundsheet = _biff_rec(
        0x0085,
        struct.pack("<IHBB", bs_offset, 0, len(sheet_name), 1) + name_u16,
    )
    wb_stream = globals_prefix + boundsheet + eof + sheet_stream

    if len(wb_stream) < 4096:
        wb_stream += b"\x00" * (4096 - len(wb_stream))
    rem = len(wb_stream) % 512
    if rem:
        wb_stream += b"\x00" * (512 - rem)
    wb_sectors = len(wb_stream) // 512

    dir_sec = wb_sectors
    fat_sec = wb_sectors + 1
    header = bytearray(512)
    header[0:8] = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"
    struct.pack_into("<HHHHHH", header, 24, 0x003E, 0x0003, 0xFFFE, 9, 6, 0)
    struct.pack_into("<IIIIIIII", header, 44, 1, dir_sec, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0)
    fat_entries = [0xFFFFFFFF] * 109
    fat_entries[0] = fat_sec
    for i, val in enumerate(fat_entries):
        struct.pack_into("<I", header, 76 + i * 4, val)

    directory = bytearray(512)
    for slot, (entry_name, obj_type, child, start_sec, size) in enumerate(
        [
            ("Root Entry", 5, 1, 0xFFFFFFFE, 0),
            ("Workbook", 2, 0xFFFFFFFF, 0, len(wb_stream)),
        ]
    ):
        off = slot * 128
        raw_name = (entry_name + "\x00").encode("utf-16-le")
        directory[off : off + len(raw_name)] = raw_name
        struct.pack_into("<HBB", directory, off + 64, len(raw_name), obj_type, 1)
        struct.pack_into("<III", directory, off + 68, 0xFFFFFFFF, 0xFFFFFFFF, child)
        struct.pack_into("<II", directory, off + 116, start_sec, size)

    fat = bytearray(b"\xFF" * 512)
    for s in range(wb_sectors - 1):
        struct.pack_into("<I", fat, s * 4, s + 1)
    struct.pack_into("<I", fat, (wb_sectors - 1) * 4, 0xFFFFFFFE)
    struct.pack_into("<I", fat, dir_sec * 4, 0xFFFFFFFE)
    struct.pack_into("<I", fat, fat_sec * 4, 0xFFFFFFFD)
    return bytes(header) + wb_stream + bytes(directory) + bytes(fat)


def _build_cjk_pdf_bytes(
    pages: list[bytes],
    *,
    outlines: list[tuple[str, int]] | None = None,
    encrypt: bool = False,
) -> bytes:
    """Build a minimal electronic PDF with Unicode ToUnicode CMap, optional outlines, or /Encrypt dict."""
    tounicode = (
        b"/CIDInit /ProcSet findresource begin\n"
        b"12 dict begin\n"
        b"begincmap\n"
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        b"/CMapName /Adobe-Identity-UCS def\n"
        b"/CMapType 2 def\n"
        b"1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        b"1 beginbfrange\n<0000> <FFFF> <0000>\nendbfrange\n"
        b"endcmap\n"
        b"CMapName currentdict /CMap defineresource pop\n"
        b"end\nend\n"
    )
    objs: list[bytes] = []
    # Reserve IDs: 1=Catalog, 2=Pages, 3=Font, 4=DescendantFont, 5=FontDescriptor, 6=ToUnicode
    # Pages start at 7 (2 objs per page: page + content)
    page_obj_ids = [7 + i * 2 for i in range(len(pages))]
    outline_root_id = 7 + len(pages) * 2

    catalog_extra = f" /Outlines {outline_root_id} 0 R" if outlines else ""
    objs.append(f"1 0 obj\n<< /Type /Catalog /Pages 2 0 R{catalog_extra} >>\nendobj\n".encode("ascii"))
    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objs.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>\nendobj\n".encode("ascii"))
    objs.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type0 /BaseFont /SimSun /Encoding /Identity-H "
        b"/DescendantFonts [4 0 R] /ToUnicode 6 0 R >>\nendobj\n"
    )
    objs.append(
        b"4 0 obj\n<< /Type /Font /Subtype /CIDFontType2 /BaseFont /SimSun "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> /FontDescriptor 5 0 R /DW 1000 >>\nendobj\n"
    )
    objs.append(
        b"5 0 obj\n<< /Type /FontDescriptor /FontName /SimSun /Flags 4 /FontBBox [0 -200 1000 900] >>\nendobj\n"
    )
    objs.append(
        f"6 0 obj\n<< /Length {len(tounicode)} >>\nstream\n".encode("ascii") + tounicode + b"\nendstream\nendobj\n"
    )

    for idx, stream in enumerate(pages):
        pid = page_obj_ids[idx]
        cid = pid + 1
        objs.append(
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>\nendobj\n".encode("ascii")
        )
        objs.append(
            f"{cid} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        )

    if outlines:
        first_id = outline_root_id + 1
        last_id = outline_root_id + len(outlines)
        objs.append(
            f"{outline_root_id} 0 obj\n<< /Type /Outlines /First {first_id} 0 R /Last {last_id} 0 R /Count {len(outlines)} >>\nendobj\n".encode("ascii")
        )
        for idx, (title, page_index_zero) in enumerate(outlines):
            oid = first_id + idx
            prev_part = f" /Prev {oid - 1} 0 R" if idx > 0 else ""
            next_part = f" /Next {oid + 1} 0 R" if idx + 1 < len(outlines) else ""
            target_pid = page_obj_ids[page_index_zero]
            title_hex = ("FEFF" + title.encode("utf-16-be").hex().upper())
            objs.append(
                f"{oid} 0 obj\n<< /Title <{title_hex}> /Parent {outline_root_id} 0 R"
                f"{prev_part}{next_part} /Dest [{target_pid} 0 R /Fit] >>\nendobj\n".encode("ascii")
            )

    encrypt_id = None
    if encrypt:
        encrypt_id = 1 + len(objs)
        objs.append(
            f"{encrypt_id} 0 obj\n<< /Filter /Standard /V 1 /R 2 /O <{'00'*32}> /U <{'00'*32}> /P -4 >>\nendobj\n".encode("ascii")
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    encrypt_trailer = f" /Encrypt {encrypt_id} 0 R /ID [<01> <01>]" if encrypt_id else ""
    out.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R{encrypt_trailer} >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _pdf_text_op(text: str, x: int, y: int) -> bytes:
    hex_bytes = text.encode("utf-16-be").hex().upper().encode("ascii")
    return b"BT /F1 11 Tf " + f"{x} {y} Td ".encode("ascii") + b"<" + hex_bytes + b"> Tj ET\n"


@pytest.mark.parametrize(
    ("raw_name", "expected_ext"),
    [
        ("需求说明.DOCX", ".docx"),
        ("spec.MD", ".md"),
        ("需求规格说明书-V2.3.PDF", ".pdf"),
        ("接口字典_v1.4.XLSX", ".xlsx"),
        ("老版数据字典.xls", ".xls"),
        ("错误码清单.CSV", ".csv"),
        ("补充说明.txt", ".txt"),
    ],
)
def test_sanitize_filename_accepts_all_7_supported_formats(raw_name: str, expected_ext: str) -> None:
    safe_name, ext = sanitize_filename(raw_name)
    assert safe_name == raw_name
    assert ext == expected_ext
    assert ext in SUPPORTED_EXTENSIONS


def test_sanitize_filename_returns_legacy_doc_hint() -> None:
    with pytest.raises(AppError) as exc_info:
        sanitize_filename("旧版需求文档.doc")
    err = exc_info.value
    assert err.code == ErrorCode.UNSUPPORTED_FILE_TYPE
    assert err.status_code == 400
    assert "Word/WPS" in err.message
    assert err.details["legacy_doc_hint"] is True
    assert err.details["detected_ext"] == ".doc"
    assert ".xlsx" in err.details["supported_extensions"]


def test_parse_pdf_text_and_table_and_outlines() -> None:
    page1_stream = (
        _pdf_text_op("会员积分总体业务口径 V2.3", 50, 780)
        # Grid table: top=740..700 (pdfminer top=102..142) with 2 rows x 2 cols
        + b"1 w 50 720 300 20 re S 50 700 300 20 re S 200 740 m 200 700 l S\n"
        + _pdf_text_op("等级", 60, 725)
        + _pdf_text_op("有效期", 210, 725)
        + _pdf_text_op("普通会员", 60, 705)
        + _pdf_text_op("滚动12个月", 210, 705)
        + _pdf_text_op("表格后补充约束说明。", 50, 650)
    )
    page2_stream = _pdf_text_op("第二页：异常退款按原比例扣回。", 50, 780)

    # Without outlines -> falls back to '# 第 N 页'
    pdf_no_outline = _build_cjk_pdf_bytes([page1_stream, page2_stream])
    parsed_plain = parse_document_bytes("积分说明书.pdf", ".pdf", pdf_no_outline)
    assert parsed_plain.version == "V2.3"
    assert "# 第 1 页" in parsed_plain.content_md
    assert "# 第 2 页" in parsed_plain.content_md
    assert "| 等级 | 有效期 |" in parsed_plain.content_md
    assert "| 普通会员 | 滚动12个月 |" in parsed_plain.content_md
    assert "表格后补充约束说明。" in parsed_plain.content_md

    # With outlines -> embeds outline heading + page number
    pdf_with_outline = _build_cjk_pdf_bytes(
        [page1_stream, page2_stream],
        outlines=[("第一章 会员等级", 0), ("第二章 退款规则", 1)],
    )
    parsed_outlined = parse_document_bytes("积分说明书.pdf", ".pdf", pdf_with_outline)
    assert "# 第一章 会员等级（第 1 页）" in parsed_outlined.content_md
    assert "# 第二章 退款规则（第 2 页）" in parsed_outlined.content_md


def test_parse_pdf_rejects_encrypted_and_image_only_pdfs() -> None:
    encrypted_pdf = _build_cjk_pdf_bytes([_pdf_text_op("秘密", 50, 780)], encrypt=True)
    with pytest.raises(AppError) as enc_exc:
        parse_document_bytes("locked.pdf", ".pdf", encrypted_pdf)
    assert enc_exc.value.code == ErrorCode.DOC_PARSE_FAILED
    assert enc_exc.value.status_code == 422
    assert enc_exc.value.details["reason"] == "pdf_encrypted"

    blank_pdf = _build_cjk_pdf_bytes([b""])
    with pytest.raises(AppError) as img_exc:
        parse_document_bytes("scanned.pdf", ".pdf", blank_pdf)
    assert img_exc.value.code == ErrorCode.DOC_PARSE_FAILED
    assert img_exc.value.status_code == 422
    assert img_exc.value.details["reason"] == "pdf_image_only"


def test_parse_xlsx_handles_multi_sheet_empty_sheet_formulas_merges_and_banner() -> None:
    xlsx_bytes = _build_xlsx_bytes(
        [
            {"name": "空白表", "rows": []},
            {
                "name": "接口字典",
                "start_row": 2,
                "start_col": 1,
                "rows": [
                    ["接口字段清单 V1.5", None, None],
                    ["分类", "字段名", "限额"],
                    ["风控", "daily_limit", ("formula", "SUM(D3:D4)", 10000)],
                    [None, "single_limit", 2000.0],
                    ["通道", "pipe|col", True],
                ],
                "merges": ["B2:D2", "B4:B5"],
            },
            {
                "name": "错误码",
                "rows": [
                    ["错误码", "含义"],
                    ["E001", "余额不足"],
                ],
            },
        ]
    )

    parsed = parse_document_bytes("核心接口规范.xlsx", ".xlsx", xlsx_bytes)
    assert parsed.version == "V1.5"
    assert "# 空白表" not in parsed.content_md
    assert "# 接口字典" in parsed.content_md
    assert "接口字段清单 V1.5" in parsed.content_md
    # Banner row must NOT be converted into a repeated 3-column table header
    assert "| 接口字段清单 V1.5 |" not in parsed.content_md
    assert "| 分类 | 字段名 | 限额 |" in parsed.content_md
    # Formula cached value & integer float normalization
    assert "| 风控 | daily_limit | 10000 |" in parsed.content_md
    # Vertical merge B4:B5 inherited into row 5
    assert "| 风控 | single_limit | 2000 |" in parsed.content_md
    # Escaped pipe & boolean
    assert r"| 通道 | pipe\|col | TRUE |" in parsed.content_md
    assert "# 错误码" in parsed.content_md
    assert "| E001 | 余额不足 |" in parsed.content_md


def test_parse_xls_legacy_spreadsheet() -> None:
    xls_bytes = _build_xls_bytes(
        "费率配置",
        [
            ["渠道", "费率"],
            ["银联", "0.6%"],
        ],
    )
    parsed = parse_document_bytes("费率_V2.0.xls", ".xls", xls_bytes)
    assert parsed.version == "V2.0"
    assert "# 费率配置" in parsed.content_md
    assert "| 渠道 | 费率 |" in parsed.content_md
    assert "| 银联 | 0.6% |" in parsed.content_md


def test_parse_csv_and_txt_with_utf8_and_gb18030() -> None:
    csv_gbk = "错误码;说明;是否可重试\n1001;账户已冻结|待复核;否\n".encode("gb18030")
    parsed_csv = parse_document_bytes("errors_V1.1.csv", ".csv", csv_gbk)
    assert parsed_csv.version == "V1.1"
    assert "| 错误码 | 说明 | 是否可重试 |" in parsed_csv.content_md
    assert r"| 1001 | 账户已冻结\|待复核 | 否 |" in parsed_csv.content_md

    txt_gbk = "活动规则 V3.0\r\n\r\n用户每日最多参与 3 次抽奖。\r\n".encode("gb18030")
    parsed_txt = parse_document_bytes("readme.txt", ".txt", txt_gbk)
    assert parsed_txt.version == "V3.0"
    assert "用户每日最多参与 3 次抽奖。" in parsed_txt.content_md


def test_table_row_limit_allows_10000_and_rejects_10001() -> None:
    header = "id,val\n"
    ok_rows = "".join(f"{i},v{i}\n" for i in range(MAX_TABLE_DATA_ROWS))
    parsed_ok = parse_document_bytes("limit_ok.csv", ".csv", (header + ok_rows).encode("utf-8"))
    assert f"| {MAX_TABLE_DATA_ROWS - 1} | v{MAX_TABLE_DATA_ROWS - 1} |" in parsed_ok.content_md

    over_rows = ok_rows + f"{MAX_TABLE_DATA_ROWS},extra\n"
    with pytest.raises(AppError) as exc_info:
        parse_document_bytes("limit_over.csv", ".csv", (header + over_rows).encode("utf-8"))
    assert exc_info.value.code == ErrorCode.DOC_PARSE_FAILED
    assert exc_info.value.status_code == 422
    assert exc_info.value.details["reason"] == "table_too_many_rows"
    assert exc_info.value.details["max_rows"] == MAX_TABLE_DATA_ROWS


def test_api_upload_search_and_reparse_for_xlsx_and_pdf(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    xlsx_bytes = _build_xlsx_bytes(
        [
            {
                "name": "错误码清单",
                "rows": [
                    ["错误码", "触发条件", "处理建议"],
                    ["ERR_MARGIN_LOW", "维保比例低于平仓线", "触发强平预警并发送短信通知"],
                ],
            }
        ]
    )
    up_xlsx = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={
            "file": (
                "风控错误码-V1.2.xlsx",
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert up_xlsx.status_code == 201
    xlsx_doc = up_xlsx.json()
    assert xlsx_doc["file_ext"] == ".xlsx"
    assert xlsx_doc["version"] == "V1.2"
    assert xlsx_doc["status"] == "ready"

    # Reparse works cleanly on stored .xlsx
    reparse_resp = client.post(
        f"/api/v1/documents/{xlsx_doc['id']}/reparse",
        headers=auth_headers,
    )
    assert reparse_resp.status_code == 200
    assert reparse_resp.json()["status"] == "ready"

    # Search finds the sheet row with sheet name in heading_path
    search_resp = client.post(
        "/api/v1/kb/search",
        headers=auth_headers,
        json={"query": "ERR_MARGIN_LOW 平仓线 强平预警"},
    )
    assert search_resp.status_code == 200
    hits = search_resp.json()["hits"]
    assert len(hits) >= 1
    assert hits[0]["doc_id"] == xlsx_doc["id"]
    assert hits[0]["heading_path"] == "错误码清单"

    # Encrypted PDF returns structured 422 pdf_encrypted
    encrypted_pdf = _build_cjk_pdf_bytes([_pdf_text_op("测试", 50, 780)], encrypt=True)
    up_enc = client.post(
        "/api/v1/kbs/default/documents/upload",
        headers=auth_headers,
        files={"file": ("encrypted.pdf", encrypted_pdf, "application/pdf")},
    )
    assert up_enc.status_code == 422
    assert up_enc.json()["error"]["code"] == "DOC_PARSE_FAILED"
    assert up_enc.json()["error"]["details"]["reason"] == "pdf_encrypted"
