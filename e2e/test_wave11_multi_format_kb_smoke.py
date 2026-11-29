"""Cross-process Wave 11 multi-format KB & oversized table chunking smoke tests (M11-QA-001).

Anti-Fake scope note:
- Starts a real Python backend subprocess (127.0.0.1, ephemeral port, isolated MC_DATA_DIR).
- Uses deterministic Mock Embedding & Mock LLM (asserting is_mock=True) paired with real
  pdfplumber, python-calamine, SQLite, LanceDB, and jieba/BM25 hybrid retrieval.
- Real Windows PyInstaller frozen exe verification is run separately via scripts/smoke_frozen_backend.py.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from xml.sax.saxutils import escape as xml_escape

import pytest

from e2e.test_m2_kb_smoke import (
    _BackendSubprocess,
    _create_temp_kb,
    _delete_kb_ignore_404,
    _http_json,
    _http_multipart_upload,
)


@pytest.fixture(scope="module")
def w11_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("wave11_kb_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        status, _body, raw = _http_json(
            f"{backend.base_url}/api/v1/kbs", token=backend.token
        )
        assert status == 200, f"Expected 200 on /api/v1/kbs, got {status}: {raw}"
        yield backend
    finally:
        backend.stop()


def _build_oversized_xlsx_bytes(row_count: int = 45) -> bytes:
    rows = [["错误码", "触发条件", "处理策略"]]
    for i in range(1, row_count + 1):
        rows.append(
            [
                f"ERR_{i:03d}",
                f"第{i:03d}条融资融券盯市参数校验未通过且可用担保品不足",
                f"立即拦截第{i:03d}类委托并向客户端弹出追保提示",
            ]
        )
    row_xml: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            col = chr(ord("A") + c_idx)
            cells.append(f'<c r="{col}{r_idx}" t="inlineStr"><is><t>{xml_escape(val)}</t></is></c>')
        row_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    sheet1_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(row_xml)}</sheetData>"
        "</worksheet>"
    )
    sheet2_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1"><c r="A1" t="inlineStr"><is><t>状态</t></is></c><c r="B1" t="inlineStr"><is><t>含义</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>FROZEN</t></is></c><c r="B2" t="inlineStr"><is><t>账户已冻结禁止提现</t></is></c></row>'
        "</sheetData>"
        "</worksheet>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="风控错误码" sheetId="1" r:id="rId1"/><sheet name="状态枚举" sheetId="2" r:id="rId2"/></sheets>'
            "</workbook>",
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml)
    return buf.getvalue()


def _build_electronic_pdf_bytes(text: str) -> bytes:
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
    text_hex = text.encode("utf-16-be").hex().upper().encode("ascii")
    stream = b"BT /F1 11 Tf 50 780 Td <" + text_hex + b"> Tj ET\n"
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 7 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type0 /BaseFont /SimSun /Encoding /Identity-H /DescendantFonts [5 0 R] /ToUnicode 6 0 R >>\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /CIDFontType2 /BaseFont /SimSun /CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> /FontDescriptor 8 0 R /DW 1000 >>\nendobj\n",
        f"6 0 obj\n<< /Length {len(tounicode)} >>\nstream\n".encode("ascii") + tounicode + b"\nendstream\nendobj\n",
        f"7 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream\nendobj\n",
        b"8 0 obj\n<< /Type /FontDescriptor /FontName /SimSun /Flags 4 /FontBBox [0 -200 1000 900] >>\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def test_wave11_e2e_xlsx_pdf_csv_txt_upload_oversized_table_and_search(
    w11_backend: _BackendSubprocess,
) -> None:
    kb = _create_temp_kb(w11_backend, name="Wave11多格式测试库")
    kb_id = kb["id"]
    upload_url = f"{w11_backend.base_url}/api/v1/kbs/{kb_id}/documents/upload"
    try:
        # 1. Oversized multi-sheet .xlsx -> splits Sheet1 into multiple chunks with repeated headers
        status, xlsx_doc, raw = _http_multipart_upload(
            upload_url,
            token=w11_backend.token,
            filename="盯市接口字典-V2.0.xlsx",
            file_bytes=_build_oversized_xlsx_bytes(45),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        assert status == 201, f"XLSX upload failed: {status} {raw}"
        assert xlsx_doc["file_ext"] == ".xlsx"
        assert xlsx_doc["version"] == "V2.0"
        assert xlsx_doc["chunk_count"] >= 3, xlsx_doc

        status, xlsx_preview, raw = _http_json(
            f"{w11_backend.base_url}/api/v1/documents/{xlsx_doc['id']}",
            token=w11_backend.token,
        )
        assert status == 200, raw
        sheet1_chunks = [c for c in xlsx_preview["chunks"] if c["heading_path"] == "风控错误码"]
        assert len(sheet1_chunks) >= 2
        for c in sheet1_chunks:
            assert c["content"].startswith("| 错误码 | 触发条件 | 处理策略 |\n| --- | --- | --- |")

        # 2. Electronic .pdf -> page heading_path
        status, pdf_doc, raw = _http_multipart_upload(
            upload_url,
            token=w11_backend.token,
            filename="信用业务PRD-V2.3.pdf",
            file_bytes=_build_electronic_pdf_bytes("信用业务平仓线维保比例为130%，低于该比例立即追保。"),
            content_type="application/pdf",
        )
        assert status == 201, f"PDF upload failed: {status} {raw}"
        assert pdf_doc["file_ext"] == ".pdf"
        assert pdf_doc["version"] == "V2.3"

        # 3. GB18030 .csv and .txt
        status, csv_doc, raw = _http_multipart_upload(
            upload_url,
            token=w11_backend.token,
            filename="网关枚举.csv",
            file_bytes="code,desc\nGW_TIMEOUT,下游银联通道超时\n".encode("gb18030"),
            content_type="text/csv",
        )
        assert status == 201, f"CSV upload failed: {status} {raw}"
        assert csv_doc["file_ext"] == ".csv"

        status, txt_doc, raw = _http_multipart_upload(
            upload_url,
            token=w11_backend.token,
            filename="补充备忘.txt",
            file_bytes="跨系统对账窗口为每日凌晨两点至四点。".encode("utf-8"),
            content_type="text/plain",
        )
        assert status == 201, f"TXT upload failed: {status} {raw}"
        assert txt_doc["file_ext"] == ".txt"

        # 4. Hybrid search retrieves last chunk of oversized Excel sheet, PDF page, and CSV
        for query, expected_doc_id, expected_heading in [
            ("ERR_044 融资融券盯市参数校验", xlsx_doc["id"], "风控错误码"),
            ("平仓线 130% 追保", pdf_doc["id"], "第 1 页"),
            ("GW_TIMEOUT 下游银联通道超时", csv_doc["id"], ""),
            ("跨系统对账窗口 凌晨两点", txt_doc["id"], ""),
        ]:
            status, search_body, raw = _http_json(
                f"{w11_backend.base_url}/api/v1/kb/search",
                method="POST",
                token=w11_backend.token,
                payload={"query": query, "kb_ids": [kb_id], "top_k": 5},
            )
            assert status == 200, raw
            hits = search_body["hits"]
            assert any(
                h["doc_id"] == expected_doc_id and h["heading_path"] == expected_heading
                for h in hits
            ), f"Missing expected hit for query={query!r}: {hits}"
    finally:
        _delete_kb_ignore_404(w11_backend, kb_id)


def test_wave11_e2e_negative_contracts_doc_hint_blank_pdf_and_row_limit(
    w11_backend: _BackendSubprocess,
) -> None:
    upload_url = f"{w11_backend.base_url}/api/v1/kbs/default/documents/upload"

    # Legacy .doc -> 400 UNSUPPORTED_FILE_TYPE + legacy_doc_hint=True
    status, body, raw = _http_multipart_upload(
        upload_url,
        token=w11_backend.token,
        filename="老格式需求.doc",
        file_bytes=b"old doc bytes",
        content_type="application/msword",
    )
    assert status == 400, raw
    assert body["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    assert body["error"]["details"]["legacy_doc_hint"] is True

    # Image-only / blank PDF -> 422 DOC_PARSE_FAILED + reason=pdf_image_only
    status, body, raw = _http_multipart_upload(
        upload_url,
        token=w11_backend.token,
        filename="扫描件.pdf",
        file_bytes=_build_electronic_pdf_bytes(""),
        content_type="application/pdf",
    )
    assert status == 422, raw
    assert body["error"]["code"] == "DOC_PARSE_FAILED"
    assert body["error"]["details"]["reason"] == "pdf_image_only"

    # > 10000 CSV data rows -> 422 DOC_PARSE_FAILED + reason=table_too_many_rows
    csv_over = ("id,val\n" + "".join(f"{i},x{i}\n" for i in range(10001))).encode("utf-8")
    status, body, raw = _http_multipart_upload(
        upload_url,
        token=w11_backend.token,
        filename="too_many_rows.csv",
        file_bytes=csv_over,
        content_type="text/csv",
    )
    assert status == 422, raw
    assert body["error"]["code"] == "DOC_PARSE_FAILED"
    assert body["error"]["details"]["reason"] == "table_too_many_rows"
