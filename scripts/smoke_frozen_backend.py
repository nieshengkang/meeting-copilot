"""Real end-to-end smoke verification for frozen PyInstaller `meeting-copilot-backend.exe`."""

from __future__ import annotations

from collections import deque
import io
import json
import os
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import docx
import httpx
import websockets.sync.client


def _expected_pricing_updated_at() -> str | None:
    """Read `PRICING_UPDATED_AT` from the backend source so this smoke never goes stale."""
    usage_py = (
        Path(__file__).resolve().parents[1] / "backend" / "app" / "domain" / "v1enh" / "usage.py"
    )
    try:
        text = usage_py.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'PRICING_UPDATED_AT\s*=\s*"(\d{4}-\d{2}-\d{2})"', text)
    return match.group(1) if match else None


def _make_sample_docx_bytes() -> bytes:
    doc = docx.Document()
    doc.add_heading("融资融券盯市模块", level=1)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "需求类型"
    table.cell(0, 1).text = "业务需求"
    table.cell(1, 0).text = "需求具体描述"
    table.cell(1, 1).text = "每日默认在15:00之前（包含15:00）选择“盘中口径”，15:00之后选择“盘后口径”。"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_pdf_bytes() -> bytes:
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
    text_hex = "电子版PDF融资维保追保线规则：低于130%触发强制平仓预警。".encode("utf-16-be").hex().upper().encode("ascii")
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


def _make_sample_xlsx_bytes() -> bytes:
    rows = [["错误码", "触发条件", "处理策略"]]
    for i in range(1, 36):
        rows.append([f"E{i:03d}", f"冻结冒烟规则编号{i:03d}校验阈值不达标", f"阻断第{i:03d}笔委托并弹窗提示"])
    row_xml = []
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            col = chr(ord("A") + c_idx)
            cells.append(f'<c r="{col}{r_idx}" t="inlineStr"><is><t>{xml_escape(val)}</t></is></c>')
        row_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(row_xml)}</sheetData>"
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
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="风控错误码" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def main() -> int:
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print("Usage: python scripts/smoke_frozen_backend.py <path-to-meeting-copilot-backend.exe>", file=sys.stderr)
        return 2

    exe_path = Path(sys.argv[1]).resolve()
    if not exe_path.is_file():
        print(f"[FAIL] Backend executable not found: {exe_path}", file=sys.stderr)
        return 1

    token = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="mc-frozen-smoke-") as tmp_dir:
        env = os.environ.copy()
        env.update(
            {
                "MC_HOST": "127.0.0.1",
                "MC_PORT": "0",
                "MC_AUTH_TOKEN": token,
                "MC_DATA_DIR": tmp_dir,
                "MC_LOG_LEVEL": "INFO",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "NO_PROXY": "127.0.0.1,localhost",
                "no_proxy": "127.0.0.1,localhost",
            }
        )
        t0 = time.perf_counter()
        proc = subprocess.Popen(
            [str(exe_path)],
            cwd=str(exe_path.parent),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

        # Continuously drain stdout & stderr on daemon threads so Windows 4KB pipe buffers
        # never stall the child process and readline() never defeats the startup timeout.
        stdout_q: queue.Queue[str | None] = queue.Queue()
        stderr_ring: deque[str] = deque(maxlen=80)
        stderr_lock = threading.Lock()

        def _drain_stdout() -> None:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    stdout_q.put(line)
            finally:
                stdout_q.put(None)

        def _drain_stderr() -> None:
            assert proc.stderr is not None
            for line in proc.stderr:
                cleaned = line.strip()
                if cleaned:
                    with stderr_lock:
                        stderr_ring.append(cleaned)

        t_out = threading.Thread(target=_drain_stdout, daemon=True)
        t_err = threading.Thread(target=_drain_stderr, daemon=True)
        t_out.start()
        t_err.start()

        def _format_stderr() -> str:
            with stderr_lock:
                return "\n".join(stderr_ring)

        try:
            ready_info = None
            deadline = time.perf_counter() + 25.0
            while time.perf_counter() < deadline:
                remaining = max(0.05, deadline - time.perf_counter())
                try:
                    line = stdout_q.get(timeout=min(0.25, remaining))
                except queue.Empty:
                    if proc.poll() is not None:
                        break
                    continue
                if line is None:
                    break
                stripped = line.strip()
                if stripped.startswith("{") and stripped.endswith("}"):
                    try:
                        obj = json.loads(stripped)
                        if obj.get("event") == "server.ready":
                            ready_info = obj
                            break
                    except json.JSONDecodeError:
                        pass

            if not ready_info:
                err_text = _format_stderr()
                code = proc.poll()
                print(
                    f"[FAIL] Did not receive server.ready handshake (exit_code={code}).\n"
                    f"Recent stderr:\n{err_text}",
                    file=sys.stderr,
                )
                return 1

            if ready_info.get("host") != "127.0.0.1":
                print(
                    f"[FAIL] Security violation: non-loopback host in server.ready: {ready_info.get('host')!r}",
                    file=sys.stderr,
                )
                return 1

            boot_s = time.perf_counter() - t0
            base_url = f"http://{ready_info['host']}:{ready_info['port']}"
            headers = {"X-MC-Token": token}
            print(f"[PASS] server.ready in {boot_s:.2f}s -> {base_url} (version={ready_info.get('version')})")

            with httpx.Client(base_url=base_url, timeout=15.0, trust_env=False) as client:
                # 1. Health check
                r_health = client.get("/api/v1/health")
                assert r_health.status_code == 200 and r_health.json().get("status") == "ok", r_health.text
                print("[PASS] GET /api/v1/health -> 200 ok")

                # 2. Audio devices (verifies pyaudiowpatch / soxr imports cleanly)
                r_dev = client.get("/api/v1/audio/devices", headers=headers)
                assert r_dev.status_code == 200, r_dev.text
                print(f"[PASS] GET /api/v1/audio/devices -> 200 (backend={r_dev.json().get('backend')})")

                # 2.1 Speaker/voiceprint API + WS diarization backend status
                r_speakers = client.get("/api/v1/speakers", headers=headers)
                assert r_speakers.status_code == 200, r_speakers.text
                assert isinstance(r_speakers.json().get("items"), list), r_speakers.json()
                print(
                    f"[PASS] GET /api/v1/speakers -> 200 (items={len(r_speakers.json()['items'])})"
                )

                ws_url = (
                    f"ws://{ready_info['host']}:{ready_info['port']}"
                    f"/ws/events?token={token}"
                )
                with websockets.sync.client.connect(ws_url, open_timeout=10) as ws:
                    first = json.loads(ws.recv(timeout=10))
                assert first.get("type") == "status", first
                diarization_backend = first["payload"].get("diarization_backend")
                assert diarization_backend == "sherpa_onnx", first["payload"]
                print("[PASS] WS status.diarization_backend -> sherpa_onnx")

                # 3. Upload real .docx -> exercises python-docx, lxml, jieba, numpy, lancedb, pyarrow
                docx_bytes = _make_sample_docx_bytes()
                r_up = client.post(
                    "/api/v1/kbs/default/documents/upload",
                    headers=headers,
                    files={
                        "file": (
                            "smoke_prd_V2.3.docx",
                            docx_bytes,
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                )
                assert r_up.status_code in (200, 201), r_up.text
                doc_info = r_up.json()
                assert doc_info.get("status") == "ready" and doc_info.get("chunk_count", 0) >= 1, doc_info
                print(f"[PASS] POST .docx upload -> status=ready, chunks={doc_info.get('chunk_count')}")

                # 4. Hybrid search (BM25 + LanceDB vector)
                r_search = client.post(
                    "/api/v1/kb/search",
                    headers=headers,
                    json={"query": "15:00 盘中口径 盘后口径", "kb_ids": ["default"], "top_k": 3},
                )
                assert r_search.status_code == 200, r_search.text
                hits = r_search.json().get("hits", [])
                assert hits and "15:00" in hits[0].get("content", ""), hits
                print(f"[PASS] POST /api/v1/kb/search -> {len(hits)} hit(s), Top-1 contains 15:00 rule")

                # 5. Upload real .pdf -> exercises pdfplumber / pdfminer / pypdfium2 in frozen bundle
                pdf_bytes = _make_sample_pdf_bytes()
                r_pdf = client.post(
                    "/api/v1/kbs/default/documents/upload",
                    headers=headers,
                    files={"file": ("smoke_margin_V1.0.pdf", pdf_bytes, "application/pdf")},
                )
                assert r_pdf.status_code in (200, 201), r_pdf.text
                pdf_doc = r_pdf.json()
                assert pdf_doc.get("status") == "ready" and pdf_doc.get("chunk_count", 0) >= 1, pdf_doc
                r_pdf_search = client.post(
                    "/api/v1/kb/search",
                    headers=headers,
                    json={"query": "130% 强制平仓预警", "kb_ids": ["default"], "top_k": 3},
                )
                assert r_pdf_search.status_code == 200, r_pdf_search.text
                pdf_hits = r_pdf_search.json().get("hits", [])
                assert any(h.get("doc_id") == pdf_doc["id"] and "第 1 页" in h.get("heading_path", "") for h in pdf_hits), pdf_hits
                print(f"[PASS] POST .pdf upload & search -> status=ready, chunks={pdf_doc.get('chunk_count')}")

                # 6. Upload real oversized .xlsx -> exercises python-calamine + multi-chunk header repeat
                xlsx_bytes = _make_sample_xlsx_bytes()
                r_xlsx = client.post(
                    "/api/v1/kbs/default/documents/upload",
                    headers=headers,
                    files={
                        "file": (
                            "smoke_errors_V1.0.xlsx",
                            xlsx_bytes,
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        )
                    },
                )
                assert r_xlsx.status_code in (200, 201), r_xlsx.text
                xlsx_doc = r_xlsx.json()
                assert xlsx_doc.get("status") == "ready" and xlsx_doc.get("chunk_count", 0) >= 2, xlsx_doc
                r_xlsx_prev = client.get(f"/api/v1/documents/{xlsx_doc['id']}", headers=headers)
                assert r_xlsx_prev.status_code == 200, r_xlsx_prev.text
                xlsx_chunks = r_xlsx_prev.json().get("chunks", [])
                assert all(c["content"].startswith("| 错误码 | 触发条件 | 处理策略 |") for c in xlsx_chunks), xlsx_chunks
                r_xlsx_search = client.post(
                    "/api/v1/kb/search",
                    headers=headers,
                    json={"query": "E035 冻结冒烟规则编号035", "kb_ids": ["default"], "top_k": 3},
                )
                assert r_xlsx_search.status_code == 200, r_xlsx_search.text
                xlsx_hits = r_xlsx_search.json().get("hits", [])
                assert any(h.get("doc_id") == xlsx_doc["id"] and h.get("heading_path") == "风控错误码" for h in xlsx_hits), xlsx_hits
                print(f"[PASS] POST .xlsx upload & multi-chunk table search -> status=ready, chunks={xlsx_doc.get('chunk_count')}")

                # 6.5 Wave 16 export endpoints (M17-QA-001): transcript SRT/VTT/TXT/MD + summary
                #     MD/DOCX/HTML + 401. Runs before the ASR settings check so the replay keeps
                #     the default Mock ASR / Mock LLM providers of this smoke.
                export_started = time.perf_counter()
                replay_script = {
                    "title": "冻结冒烟导出",
                    "utterances": [
                        {
                            "text": "这次积分过期改成滚动12个月，和V2的自然年清零不一样。",
                            "channel": "loopback",
                            "start_ms": 0,
                            "end_ms": 1200,
                        },
                        {
                            "text": "那存量积分怎么迁移？",
                            "channel": "loopback",
                            "start_ms": 1400,
                            "end_ms": 2600,
                        },
                    ],
                }
                r_replay = client.post(
                    "/api/v1/meetings/replay",
                    headers=headers,
                    files={
                        "file": (
                            "smoke_export.json",
                            json.dumps(replay_script, ensure_ascii=False).encode("utf-8"),
                            "application/json",
                        )
                    },
                    data={"speed": "20.0"},
                )
                assert r_replay.status_code == 202, r_replay.text
                export_meeting_id = r_replay.json()["meeting_id"]

                export_utterances: list[dict] = []
                export_deadline = time.perf_counter() + 30.0
                while time.perf_counter() < export_deadline and len(export_utterances) < 2:
                    r_utts = client.get(
                        f"/api/v1/meetings/{export_meeting_id}/utterances", headers=headers
                    )
                    assert r_utts.status_code == 200, r_utts.text
                    export_utterances = r_utts.json().get("items", [])
                    if len(export_utterances) < 2:
                        time.sleep(0.5)
                assert len(export_utterances) >= 2, export_utterances

                for export_fmt in ("srt", "vtt", "txt", "md"):
                    r_exp = client.get(
                        f"/api/v1/meetings/{export_meeting_id}/transcript/export",
                        params={"format": export_fmt},
                        headers=headers,
                    )
                    assert r_exp.status_code == 200, (export_fmt, r_exp.status_code, r_exp.text[:300])
                    assert "滚动12个月" in r_exp.text, (export_fmt, r_exp.text[:200])
                    if export_fmt in ("srt", "vtt"):
                        assert "-->" in r_exp.text, (export_fmt, r_exp.text[:200])

                r_sum = client.post(
                    f"/api/v1/meetings/{export_meeting_id}/summary", headers=headers, json={}
                )
                assert r_sum.status_code == 200, r_sum.text[:400]
                for export_fmt in ("md", "docx", "html"):
                    r_exp = client.get(
                        f"/api/v1/meetings/{export_meeting_id}/summary/export",
                        params={"format": export_fmt},
                        headers=headers,
                    )
                    assert r_exp.status_code == 200, (export_fmt, r_exp.status_code, r_exp.text[:300])
                    if export_fmt == "docx":
                        assert r_exp.content[:2] == b"PK", r_exp.content[:8]
                        assert "wordprocessingml" in r_exp.headers.get("content-type", "")
                    if export_fmt == "html":
                        assert "<html" in r_exp.text and "<script" not in r_exp.text

                r_unauth = client.get(
                    f"/api/v1/meetings/{export_meeting_id}/transcript/export",
                    params={"format": "srt"},
                )
                assert r_unauth.status_code == 401, r_unauth.status_code
                print(
                    "[PASS] GET transcript/export (srt/vtt/txt/md) & summary/export "
                    f"(md/docx/html) & 401 verified in {time.perf_counter() - export_started:.2f}s"
                )
                assert time.perf_counter() - export_started < 15.0, "export check exceeded 15s (AC-3)"
                # 7. Wave 12 ASR settings persistence & normalization (Volcengine Seed-ASR & DashScope Qwen3-Realtime)
                cur_settings = client.get("/api/v1/settings", headers=headers).json()
                cur_settings["asr"] = {
                    "provider": "volcengine",
                    "app_id": "248000111",
                    "engine": "seedasr_twopass",
                    "hotwords_enabled": True,
                }
                r_volc_cfg = client.put("/api/v1/settings", headers=headers, json=cur_settings)
                assert r_volc_cfg.status_code == 200, r_volc_cfg.text
                assert r_volc_cfg.json()["asr"]["provider"] == "volcengine", r_volc_cfg.json()
                assert r_volc_cfg.json()["asr"]["engine"] == "seedasr_twopass", r_volc_cfg.json()

                cur_settings["asr"] = {
                    "provider": "dashscope",
                    "app_id": "",
                    "engine": "qwen3-asr-flash-realtime",
                    "hotwords_enabled": True,
                }
                r_qwen_cfg = client.put("/api/v1/settings", headers=headers, json=cur_settings)
                assert r_qwen_cfg.status_code == 200, r_qwen_cfg.text
                assert r_qwen_cfg.json()["asr"]["engine"] == "qwen3-asr-flash-realtime", r_qwen_cfg.json()
                print("[PASS] PUT /api/v1/settings -> Volcengine Seed-ASR & DashScope Qwen3-Realtime verified")

                # 8. Wave 14 usage insights endpoints (/usage/by-provider & /usage/daily)
                r_bp = client.get(
                    "/api/v1/usage/by-provider",
                    params={"range": "30d", "tz_offset_minutes": 480, "include_mock": "true"},
                    headers=headers,
                )
                assert r_bp.status_code == 200, r_bp.text
                bp_payload = r_bp.json()
                expected_pricing_date = _expected_pricing_updated_at()
                if expected_pricing_date is not None:
                    assert bp_payload.get("pricing_updated_at") == expected_pricing_date, bp_payload
                else:
                    assert isinstance(bp_payload.get("pricing_updated_at"), str), bp_payload
                assert isinstance(bp_payload.get("items"), list), bp_payload

                r_daily = client.get(
                    "/api/v1/usage/daily",
                    params={"range": "7d", "tz_offset_minutes": 480, "include_mock": "true"},
                    headers=headers,
                )
                assert r_daily.status_code == 200, r_daily.text
                daily_payload = r_daily.json()
                assert len(daily_payload.get("days", [])) == 7, daily_payload
                print("[PASS] GET /api/v1/usage/by-provider & /api/v1/usage/daily verified")

            print("[OK] Frozen PyInstaller backend passed all smoke checks!")
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            t_out.join(timeout=2)
            t_err.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(main())
