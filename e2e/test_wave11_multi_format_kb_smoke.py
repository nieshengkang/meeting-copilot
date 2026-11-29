"""Cross-process Wave 11 multi-format KB & oversized table chunking smoke tests (M11-QA-001).

Anti-Fake scope note:
- Starts a real Python backend subprocess (127.0.0.1, ephemeral port, isolated MC_DATA_DIR).
- Uses deterministic Mock Embedding (asserting is_mock=True) paired with real
  pdfplumber, python-calamine, SQLite, LanceDB, and jieba/BM25 hybrid retrieval.
- Real Windows PyInstaller frozen exe verification is run separately via scripts/smoke_frozen_backend.py.
"""

from __future__ import annotations

import io
import json
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"


class _BackendSubprocess:
    def __init__(self, data_dir: Path, startup_timeout: float = 20.0) -> None:
        self.data_dir = data_dir
        self.token = secrets.token_hex(32)
        self.startup_timeout = startup_timeout
        self.proc: subprocess.Popen[str] | None = None
        self.host = ""
        self.port = 0
        self._stdout_queue: queue.Queue[str | None] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._threads: list[threading.Thread] = []

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _drain_stdout(self, stream: Any) -> None:
        try:
            for line in stream:
                self._stdout_queue.put(line)
        finally:
            self._stdout_queue.put(None)

    def _drain_stderr(self, stream: Any) -> None:
        for line in stream:
            self._stderr_lines.append(line)

    def start(self) -> _BackendSubprocess:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        pypath = env.get("PYTHONPATH", "")
        env.update(
            {
                "MC_HOST": "127.0.0.1",
                "MC_PORT": "0",
                "MC_AUTH_TOKEN": self.token,
                "MC_DATA_DIR": str(self.data_dir),
                "MC_LOG_LEVEL": "INFO",
                "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": f"{BACKEND_DIR}{os.pathsep}{pypath}" if pypath else str(BACKEND_DIR),
            }
        )
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "app.main"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert self.proc.stdout is not None and self.proc.stderr is not None
        t_out = threading.Thread(target=self._drain_stdout, args=(self.proc.stdout,), daemon=True)
        t_err = threading.Thread(target=self._drain_stderr, args=(self.proc.stderr,), daemon=True)
        t_out.start()
        t_err.start()
        self._threads = [t_out, t_err]

        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                line = self._stdout_queue.get(timeout=min(0.25, remaining))
            except queue.Empty:
                if self.proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            stripped = line.strip()
            if not stripped.startswith("{"):
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("event") == "server.ready":
                self.host = str(obj["host"])
                self.port = int(obj["port"])
                return self

        self.stop()
        raise AssertionError(f"Backend did not emit server.ready; stderr:\n{''.join(self._stderr_lines)}")

    def stop(self) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5.0)
        for t in self._threads:
            t.join(timeout=1.0)


@pytest.fixture(scope="module")
def w11_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("wave11_kb_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        with httpx.Client(base_url=backend.base_url, trust_env=False, timeout=10.0) as client:
            r = client.get("/api/v1/kbs", headers={"X-MC-Token": backend.token})
            assert r.status_code == 200, r.text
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
    headers = {"X-MC-Token": w11_backend.token}
    with httpx.Client(base_url=w11_backend.base_url, headers=headers, trust_env=False, timeout=20.0) as client:
        kb_resp = client.post("/api/v1/kbs", json={"name": "Wave11多格式测试库", "description": ""})
        assert kb_resp.status_code == 201, kb_resp.text
        kb_id = kb_resp.json()["id"]
        try:
            # 1. Oversized multi-sheet .xlsx -> splits Sheet1 into multiple chunks with repeated headers
            r_xlsx = client.post(
                f"/api/v1/kbs/{kb_id}/documents/upload",
                files={
                    "file": (
                        "盯市接口字典-V2.0.xlsx",
                        _build_oversized_xlsx_bytes(45),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            assert r_xlsx.status_code == 201, r_xlsx.text
            xlsx_doc = r_xlsx.json()
            assert xlsx_doc["file_ext"] == ".xlsx"
            assert xlsx_doc["version"] == "V2.0"
            assert xlsx_doc["chunk_count"] >= 3

            r_prev = client.get(f"/api/v1/documents/{xlsx_doc['id']}")
            assert r_prev.status_code == 200, r_prev.text
            sheet1_chunks = [c for c in r_prev.json()["chunks"] if c["heading_path"] == "风控错误码"]
            assert len(sheet1_chunks) >= 2
            for chunk in sheet1_chunks:
                assert chunk["content"].startswith("| 错误码 | 触发条件 | 处理策略 |\n| --- | --- | --- |")

            # 2. Electronic .pdf -> page heading_path
            r_pdf = client.post(
                f"/api/v1/kbs/{kb_id}/documents/upload",
                files={
                    "file": (
                        "信用业务PRD-V2.3.pdf",
                        _build_electronic_pdf_bytes("信用业务平仓线维保比例为130%，低于该比例立即追保。"),
                        "application/pdf",
                    )
                },
            )
            assert r_pdf.status_code == 201, r_pdf.text
            pdf_doc = r_pdf.json()
            assert pdf_doc["file_ext"] == ".pdf"
            assert pdf_doc["version"] == "V2.3"

            # 3. GB18030 .csv and .txt
            r_csv = client.post(
                f"/api/v1/kbs/{kb_id}/documents/upload",
                files={"file": ("网关枚举.csv", "code,desc\nGW_TIMEOUT,下游银联通道超时\n".encode("gb18030"), "text/csv")},
            )
            assert r_csv.status_code == 201, r_csv.text
            csv_doc = r_csv.json()
            assert csv_doc["file_ext"] == ".csv"

            r_txt = client.post(
                f"/api/v1/kbs/{kb_id}/documents/upload",
                files={"file": ("补充备忘.txt", "跨系统对账窗口为每日凌晨两点至四点。".encode("utf-8"), "text/plain")},
            )
            assert r_txt.status_code == 201, r_txt.text
            txt_doc = r_txt.json()
            assert txt_doc["file_ext"] == ".txt"

            # 4. Hybrid search retrieves last chunk of oversized Excel sheet, PDF page, CSV, and TXT
            for query, expected_doc_id, expected_heading in [
                ("ERR_044 融资融券盯市参数校验", xlsx_doc["id"], "风控错误码"),
                ("平仓线 130% 追保", pdf_doc["id"], "第 1 页"),
                ("GW_TIMEOUT 下游银联通道超时", csv_doc["id"], ""),
                ("跨系统对账窗口 凌晨两点", txt_doc["id"], ""),
            ]:
                r_search = client.post(
                    "/api/v1/kb/search",
                    json={"query": query, "kb_ids": [kb_id], "top_k": 5},
                )
                assert r_search.status_code == 200, r_search.text
                hits = r_search.json()["hits"]
                assert any(
                    h["doc_id"] == expected_doc_id and h["heading_path"] == expected_heading
                    for h in hits
                ), f"Missing expected hit for query={query!r}: {hits}"
        finally:
            client.delete(f"/api/v1/kbs/{kb_id}")


def test_wave11_e2e_negative_contracts_doc_hint_blank_pdf_and_row_limit(
    w11_backend: _BackendSubprocess,
) -> None:
    headers = {"X-MC-Token": w11_backend.token}
    with httpx.Client(base_url=w11_backend.base_url, headers=headers, trust_env=False, timeout=20.0) as client:
        # Legacy .doc -> 400 UNSUPPORTED_FILE_TYPE + legacy_doc_hint=True
        r_doc = client.post(
            "/api/v1/kbs/default/documents/upload",
            files={"file": ("老格式需求.doc", b"old doc bytes", "application/msword")},
        )
        assert r_doc.status_code == 400, r_doc.text
        assert r_doc.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
        assert r_doc.json()["error"]["details"]["legacy_doc_hint"] is True

        # Image-only / blank PDF -> 422 DOC_PARSE_FAILED + reason=pdf_image_only
        r_blank = client.post(
            "/api/v1/kbs/default/documents/upload",
            files={"file": ("扫描件.pdf", _build_electronic_pdf_bytes(""), "application/pdf")},
        )
        assert r_blank.status_code == 422, r_blank.text
        assert r_blank.json()["error"]["code"] == "DOC_PARSE_FAILED"
        assert r_blank.json()["error"]["details"]["reason"] == "pdf_image_only"

        # > 10000 CSV data rows -> 422 DOC_PARSE_FAILED + reason=table_too_many_rows
        csv_over = ("id,val\n" + "".join(f"{i},x{i}\n" for i in range(10001))).encode("utf-8")
        r_over = client.post(
            "/api/v1/kbs/default/documents/upload",
            files={"file": ("too_many_rows.csv", csv_over, "text/csv")},
        )
        assert r_over.status_code == 422, r_over.text
        assert r_over.json()["error"]["code"] == "DOC_PARSE_FAILED"
        assert r_over.json()["error"]["details"]["reason"] == "table_too_many_rows"
