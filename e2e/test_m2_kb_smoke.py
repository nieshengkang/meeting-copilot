"""Cross-process M2 Knowledge Base & Hybrid Search contract smoke tests.

Verifies Contract 02 (docs/04-api/02-Knowledge-Base-Contract-v0.1.md) against a real
Python backend subprocess bound to 127.0.0.1 with an OS-assigned port (MC_PORT=0)
and an isolated temporary MC_DATA_DIR.

Anti-Fake scope note:
- Uses the deterministic 64-dim Mock Embedding provider (asserting is_mock == True)
  paired with real SQLite + LanceDB + jieba/BM25 hybrid search.
- Does NOT exercise real remote cloud Embedding/LLM/ASR API keys, real Windows WASAPI
  audio capture, or Electron DPAPI safeStorage.
- If GET /api/v1/kbs returns 404 (meaning M2-BE-001 has not been merged into the
  current branch yet), all tests explicitly pytest.skip rather than reporting a fake pass.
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
import urllib.error
import urllib.request
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_MAIN = BACKEND_DIR / "app" / "main.py"

pytestmark = pytest.mark.skipif(
    not BACKEND_MAIN.is_file(),
    reason=(
        "backend/app/main.py not present in this branch yet "
        "(Anti-Fake: backend skeleton missing; skipping real subprocess smoke)"
    ),
)

_M2_NOT_MERGED_SKIP_REASON = (
    "M2 KB endpoints not merged on this branch yet — runs full on develop/M2-BE-001"
)

# Bypass Windows system HTTP_PROXY / HTTPS_PROXY when talking to 127.0.0.1
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_request(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, str], Any, str]:
    req_headers: dict[str, str] = {"Accept": "application/json"}
    if token is not None:
        req_headers["X-MC-Token"] = token
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            try:
                parsed = json.loads(raw) if raw.strip() else None
            except json.JSONDecodeError:
                parsed = None
            return resp.status, resp_headers, parsed, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        try:
            parsed = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, resp_headers, parsed, raw


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any, str]:
    headers: dict[str, str] = {}
    data: bytes | None = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    status, _resp_headers, parsed, raw = _http_request(
        url,
        method=method,
        token=token,
        headers=headers,
        data=data,
        timeout=timeout,
    )
    return status, parsed, raw


def _http_multipart_upload(
    url: str,
    *,
    token: str,
    filename: str,
    file_bytes: bytes,
    content_type: str,
    fields: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[int, Any, str]:
    boundary = f"----MeetingCopilotM2Smoke{secrets.token_hex(8)}"
    parts: list[bytes] = []

    if fields:
        for key, value in fields.items():
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{key}"\r\n'
                    "\r\n"
                    f"{value}\r\n"
                ).encode("utf-8")
            )

    safe_filename = filename.replace('"', "")
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{safe_filename}"\r\n'
            f"Content-Type: {content_type}\r\n"
            "\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)

    status, _resp_headers, parsed, raw = _http_request(
        url,
        method="POST",
        token=token,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        data=body,
        timeout=timeout,
    )
    return status, parsed, raw


def _extract_doc_list(body: Any) -> list[dict[str, Any]]:
    if isinstance(body, dict) and isinstance(body.get("items"), list):
        return body["items"]
    if isinstance(body, list):
        return body
    raise AssertionError(f"Unexpected documents list payload shape: {body!r}")


def _build_minimal_docx_bytes(
    *,
    title: str,
    sections: list[tuple[int, str, list[str]]],
    table_heading: tuple[int, str],
    table_rows: list[list[str]],
    trailing_section: tuple[int, str, list[str]],
) -> bytes:
    """Build a spec-compliant OOXML .docx using pure Python stdlib zipfile.

    Includes standard Word styles (Heading1/Heading2/Heading3/Normal) and a
    multi-row <w:tbl> so mammoth / python-docx preserve heading levels and tables.
    """
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        "</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    doc_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        "</Relationships>"
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="Heading 1"/>'
        '<w:basedOn w:val="Normal"/>'
        '<w:pPr><w:outlineLvl w:val="0"/></w:pPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading2">'
        '<w:name w:val="Heading 2"/>'
        '<w:basedOn w:val="Normal"/>'
        '<w:pPr><w:outlineLvl w:val="1"/></w:pPr>'
        "</w:style>"
        '<w:style w:type="paragraph" w:styleId="Heading3">'
        '<w:name w:val="Heading 3"/>'
        '<w:basedOn w:val="Normal"/>'
        '<w:pPr><w:outlineLvl w:val="2"/></w:pPr>'
        "</w:style>"
        "</w:styles>"
    )

    def _p(text: str, style_id: str | None = None) -> str:
        ppr = f'<w:pPr><w:pStyle w:val="{style_id}"/></w:pPr>' if style_id else ""
        return f'<w:p>{ppr}<w:r><w:t xml:space="preserve">{xml_escape(text)}</w:t></w:r></w:p>'

    def _tbl(rows: list[list[str]]) -> str:
        tr_chunks: list[str] = []
        for idx, row in enumerate(rows):
            tr_pr = "<w:trPr><w:tblHeader/></w:trPr>" if idx == 0 else ""
            cells = "".join(f"<w:tc>{_p(cell)}</w:tc>" for cell in row)
            tr_chunks.append(f"<w:tr>{tr_pr}{cells}</w:tr>")
        return "<w:tbl><w:tblPr/>" + "".join(tr_chunks) + "</w:tbl>"

    body_parts: list[str] = [_p(title, "Heading1")]
    for level, heading, paragraphs in sections:
        body_parts.append(_p(heading, f"Heading{level}"))
        for para in paragraphs:
            body_parts.append(_p(para))

    tbl_level, tbl_title = table_heading
    body_parts.append(_p(tbl_title, f"Heading{tbl_level}"))
    body_parts.append(_tbl(table_rows))

    tail_level, tail_title, tail_paras = trailing_section
    body_parts.append(_p(tail_title, f"Heading{tail_level}"))
    for para in tail_paras:
        body_parts.append(_p(para))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + "".join(body_parts)
        + "<w:sectPr/>"
        "</w:body>"
        "</w:document>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", doc_rels_xml.encode("utf-8"))
        zf.writestr("word/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()


class _BackendSubprocess:
    """Launch backend/app/main.py with MC_PORT=0 and await server.ready JSON handshake."""

    def __init__(self, data_dir: Path, token: str | None = None, startup_timeout: float = 20.0) -> None:
        self.data_dir = data_dir
        self.token = token or secrets.token_hex(32)
        self.startup_timeout = startup_timeout
        self.proc: subprocess.Popen[str] | None = None
        self.handshake: dict[str, Any] = {}
        self.host: str = ""
        self.port: int = 0
        self.version: str = ""
        self._stdout_lines: list[str] = []
        self._stderr_lines: list[str] = []
        self._stdout_queue: queue.Queue[str | None] = queue.Queue()
        self._threads: list[threading.Thread] = []

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stdout_text(self) -> str:
        return "".join(self._stdout_lines)

    def stderr_text(self) -> str:
        return "".join(self._stderr_lines)

    def _drain_stdout(self, stream: Any) -> None:
        try:
            for line in stream:
                self._stdout_lines.append(line)
                self._stdout_queue.put(line)
        finally:
            self._stdout_queue.put(None)

    def _drain_stderr(self, stream: Any) -> None:
        for line in stream:
            self._stderr_lines.append(line)

    def start(self) -> _BackendSubprocess:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        existing_pypath = env.get("PYTHONPATH", "")
        pypath_parts = [str(BACKEND_DIR)]
        if existing_pypath:
            pypath_parts.append(existing_pypath)
        env.update(
            {
                "MC_HOST": "127.0.0.1",
                "MC_PORT": "0",
                "MC_AUTH_TOKEN": self.token,
                "MC_DATA_DIR": str(self.data_dir),
                "MC_LOG_LEVEL": "INFO",
                "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": os.pathsep.join(pypath_parts),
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
        assert self.proc.stdout is not None
        assert self.proc.stderr is not None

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
                candidate = json.loads(stripped)
            except json.JSONDecodeError:
                continue

            if isinstance(candidate, dict) and candidate.get("event") == "server.ready":
                self.handshake = candidate
                self.host = str(candidate["host"])
                self.port = int(candidate["port"])
                self.version = str(candidate.get("version", ""))
                return self

        self.stop()
        raise AssertionError(
            "Backend failed to emit server.ready handshake within timeout.\n"
            f"exit_code={self.proc.returncode if self.proc else None}\n"
            f"stdout:\n{self.stdout_text()}\n"
            f"stderr:\n{self.stderr_text()}"
        )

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
        for thread in self._threads:
            thread.join(timeout=1.0)


@pytest.fixture(scope="module")
def kb_backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[_BackendSubprocess]:
    data_dir = tmp_path_factory.mktemp("m2_kb_smoke_data")
    backend = _BackendSubprocess(data_dir).start()
    try:
        status, _body, raw = _http_json(
            f"{backend.base_url}/api/v1/kbs", token=backend.token
        )
        if status == 404:
            backend.stop()
            pytest.skip(_M2_NOT_MERGED_SKIP_REASON)
        assert status == 200, f"Unexpected status probing GET /api/v1/kbs: {status} {raw}"
        yield backend
    finally:
        backend.stop()


def _create_temp_kb(backend: _BackendSubprocess, name: str, description: str = "") -> dict[str, Any]:
    status, body, raw = _http_json(
        f"{backend.base_url}/api/v1/kbs",
        method="POST",
        token=backend.token,
        payload={"name": name, "description": description},
    )
    assert status == 201, f"POST /api/v1/kbs failed: {status} {raw}"
    assert isinstance(body, dict) and body.get("id"), raw
    return body


def _delete_kb_ignore_404(backend: _BackendSubprocess, kb_id: str) -> None:
    _http_json(
        f"{backend.base_url}/api/v1/kbs/{kb_id}",
        method="DELETE",
        token=backend.token,
    )


def _sample_chinese_markdown() -> str:
    intro_prose = (
        "会员积分体系用于在核心业务场景中激励高价值用户持续复购与活跃。"
        "本版本重点明确了积分发放口径、退款扣减优先级、风控冻结以及跨年度过期清零规则，"
        "所有前后端与结算对账模块必须以本需求文档为准。"
    ) * 3
    after_table_prose = (
        "对于大额兑换订单，系统在扣减可用积分前需完成实时风控校验，若检测到异常批量刷分行为，"
        "需自动进入人工复核队列并冻结待生效积分，复核通过后再恢复兑换资格。"
    ) * 3
    return (
        "# 积分体系 V2.3\n\n"
        "## 1. 业务规则\n\n"
        f"{intro_prose}\n\n"
        "### 1.2 过期策略\n\n"
        "积分过期统一采用滚动12个月清零策略，而不是自然年清零。"
        "每笔发放积分自入账之日起满365天自动失效，系统会在到期前30天通过站内信与短信提醒用户。\n\n"
        "## 2. 等级权益表\n\n"
        "以下表格定义了各会员等级的积分倍率、过期规则及单日兑换上限，解析分块时必须保持完整：\n\n"
        "| 会员等级 | 积分倍率 | 有效期策略 | 单日兑换上限 |\n"
        "| --- | --- | --- | --- |\n"
        "| TBL_MD_ROW1_青铜会员 | 1.0x | 滚动12个月 | 5000积分 |\n"
        "| TBL_MD_ROW2_白银会员 | 1.2x | 滚动12个月 | 10000积分 |\n"
        "| TBL_MD_ROW3_黄金会员 | 1.5x | 滚动12个月 | 20000积分 |\n"
        "| TBL_MD_ROW4_铂金会员 | 1.8x | 滚动12个月 | 50000积分 |\n"
        "| TBL_MD_ROW5_钻石会员 | 2.0x | 滚动12个月 | 100000积分 |\n"
        "| TBL_MD_ROW6_黑卡会员 | 2.5x | 滚动18个月 | 200000积分 |\n"
        "| TBL_MD_ROW7_黑金会员 | 3.0x | 滚动24个月 | 500000积分 |\n\n"
        f"{after_table_prose}\n"
    )


def _sample_chinese_docx_bytes() -> bytes:
    return _build_minimal_docx_bytes(
        title="会员等级与风控规范 V3.1",
        sections=[
            (
                2,
                "1. 风控审核流程",
                [
                    (
                        "渠道风控引擎在积分兑换与大额权益核销前执行实时拦截与评分。"
                        "当单账号在10分钟内触发多次高额兑换或设备指纹命中灰名单时，必须触发二次验证。"
                    )
                    * 3
                ],
            )
        ],
        table_heading=(3, "1.1 渠道限额对照表"),
        table_rows=[
            ["渠道名称", "单笔上限", "日累计上限", "风控策略"],
            ["DOCX_TBL_ROW1_小程序渠道", "2000", "10000", "低风险自动放行"],
            ["DOCX_TBL_ROW2_App主站渠道", "5000", "30000", "设备指纹校验"],
            ["DOCX_TBL_ROW3_H5活动页渠道", "1000", "5000", "短信验证码拦截"],
            ["DOCX_TBL_ROW4_线下门店POS", "3000", "15000", "门店白名单放行"],
            ["DOCX_TBL_ROW5_客服代客通道", "8000", "40000", "主管双人复核"],
            ["DOCX_TBL_ROW6_企业大客户渠道", "50000", "200000", "专属额度与人工审核"],
        ],
        trailing_section=(
            2,
            "2. 异常处理与白名单豁免",
            [
                (
                    "命中风控拦截的订单允许由运营同学提交白名单豁免申请，经风控负责人审批后生效。"
                    "所有豁免记录均需留存审计日志并同步至周度复盘报表。"
                )
                * 2
            ],
        ),
    )


def test_m2_kb_auth_and_cors_preflight_allows_origin_null_token_and_patch(
    kb_backend: _BackendSubprocess,
) -> None:
    # 1. M2 endpoints must reject unauthenticated requests with 401 UNAUTHORIZED
    status, body, raw = _http_json(f"{kb_backend.base_url}/api/v1/kbs")
    assert status == 401, f"Expected 401 without token on /api/v1/kbs, got {status}: {raw}"
    assert isinstance(body, dict) and body.get("error", {}).get("code") == "UNAUTHORIZED", raw

    # 2. CORS OPTIONS preflight from packaged Electron file:// renderer (Origin: null)
    #    must allow X-MC-Token and PATCH (used by PATCH /api/v1/kbs/{id} & /documents/{id})
    status, resp_headers, _body, raw = _http_request(
        f"{kb_backend.base_url}/api/v1/kbs/default",
        method="OPTIONS",
        headers={
            "Origin": "null",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "X-MC-Token, Content-Type",
        },
    )
    assert status == 200, f"CORS OPTIONS preflight failed: {status} headers={resp_headers} raw={raw}"
    assert resp_headers.get("access-control-allow-origin") == "null", resp_headers
    allowed_methods = {
        m.strip().upper()
        for m in resp_headers.get("access-control-allow-methods", "").split(",")
        if m.strip()
    }
    assert "PATCH" in allowed_methods, f"PATCH not in Access-Control-Allow-Methods: {resp_headers}"
    allowed_headers = {
        h.strip().lower()
        for h in resp_headers.get("access-control-allow-headers", "").split(",")
        if h.strip()
    }
    assert "x-mc-token" in allowed_headers, (
        f"X-MC-Token not in Access-Control-Allow-Headers: {resp_headers}"
    )


def test_m2_default_kb_exists_and_second_kb_create_patch_delete(
    kb_backend: _BackendSubprocess,
) -> None:
    status, listing, raw = _http_json(
        f"{kb_backend.base_url}/api/v1/kbs", token=kb_backend.token
    )
    assert status == 200, f"GET /api/v1/kbs failed: {status} {raw}"
    items = listing["items"]
    default_kbs = [kb for kb in items if kb["id"] == "default"]
    assert len(default_kbs) == 1, f"Default KB missing from {items}"
    assert default_kbs[0]["enabled"] is True
    assert listing["active_embedding"]["is_mock"] is True

    created = _create_temp_kb(kb_backend, name="积分需求库", description="初始描述")
    kb_id = created["id"]
    try:
        assert kb_id != "default"
        assert created["name"] == "积分需求库"

        status, patched, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kbs/{kb_id}",
            method="PATCH",
            token=kb_backend.token,
            payload={
                "name": "积分需求库-已更新",
                "description": "包含 V2.3 与 V3.1 规范",
                "enabled": False,
            },
        )
        assert status == 200, f"PATCH /api/v1/kbs/{kb_id} failed: {status} {raw}"
        assert patched["name"] == "积分需求库-已更新"
        assert patched["description"] == "包含 V2.3 与 V3.1 规范"
        assert patched["enabled"] is False

        status, listing_after, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kbs", token=kb_backend.token
        )
        assert status == 200, raw
        matched = [kb for kb in listing_after["items"] if kb["id"] == kb_id]
        assert len(matched) == 1
        assert matched[0]["name"] == "积分需求库-已更新"
        assert matched[0]["enabled"] is False
    finally:
        status, deleted, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kbs/{kb_id}",
            method="DELETE",
            token=kb_backend.token,
        )
        assert status == 200, f"DELETE /api/v1/kbs/{kb_id} failed: {status} {raw}"
        assert deleted["deleted"] is True
        assert deleted["kb_id"] == kb_id


def test_m2_upload_md_and_docx_version_heading_path_and_table_integrity(
    kb_backend: _BackendSubprocess,
) -> None:
    kb = _create_temp_kb(kb_backend, name="解析分块测试库")
    kb_id = kb["id"]
    try:
        # 1. Upload real Chinese Markdown file
        md_bytes = _sample_chinese_markdown().encode("utf-8")
        status, md_doc, raw = _http_multipart_upload(
            f"{kb_backend.base_url}/api/v1/kbs/{kb_id}/documents/upload",
            token=kb_backend.token,
            filename="积分体系PRD-V2.3.md",
            file_bytes=md_bytes,
            content_type="text/markdown; charset=utf-8",
        )
        assert status == 201, f"Markdown upload failed: {status} {raw}"
        assert md_doc["status"] == "ready", md_doc
        assert md_doc["version"] == "V2.3", md_doc
        assert md_doc["chunk_count"] >= 2, md_doc
        assert md_doc.get("is_mock") is True, md_doc

        status, md_preview, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/documents/{md_doc['id']}",
            token=kb_backend.token,
        )
        assert status == 200, f"GET /api/v1/documents/{md_doc['id']} failed: {status} {raw}"
        md_chunks = md_preview["chunks"]
        assert len(md_chunks) == md_doc["chunk_count"]
        assert any("›" in (c.get("heading_path") or "") for c in md_chunks), md_chunks

        md_table_chunks = [c for c in md_chunks if "TBL_MD_ROW1_青铜会员" in c["content"]]
        assert len(md_table_chunks) >= 1, f"Table start row not found in MD chunks: {md_chunks}"
        for tbl_chunk in md_table_chunks:
            assert "会员等级" in tbl_chunk["content"], tbl_chunk
            assert "TBL_MD_ROW4_铂金会员" in tbl_chunk["content"], tbl_chunk
            assert "TBL_MD_ROW7_黑金会员" in tbl_chunk["content"], (
                f"Markdown table was split across chunks! chunk={tbl_chunk}"
            )

        # 2. Upload dynamically generated valid OOXML .docx file
        docx_bytes = _sample_chinese_docx_bytes()
        status, docx_doc, raw = _http_multipart_upload(
            f"{kb_backend.base_url}/api/v1/kbs/{kb_id}/documents/upload",
            token=kb_backend.token,
            filename="风控规范-V3.1.docx",
            file_bytes=docx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        assert status == 201, f"DOCX upload failed: {status} {raw}"
        assert docx_doc["status"] == "ready", docx_doc
        assert docx_doc["version"] == "V3.1", docx_doc
        assert docx_doc["chunk_count"] >= 2, docx_doc
        assert docx_doc.get("is_mock") is True, docx_doc

        status, docx_preview, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/documents/{docx_doc['id']}",
            token=kb_backend.token,
        )
        assert status == 200, f"GET /api/v1/documents/{docx_doc['id']} failed: {status} {raw}"
        docx_chunks = docx_preview["chunks"]
        assert len(docx_chunks) == docx_doc["chunk_count"]
        assert any("›" in (c.get("heading_path") or "") for c in docx_chunks), docx_chunks

        docx_table_chunks = [c for c in docx_chunks if "DOCX_TBL_ROW1_小程序渠道" in c["content"]]
        assert len(docx_table_chunks) >= 1, (
            f"DOCX table start row not found in chunks: {docx_chunks}"
        )
        for tbl_chunk in docx_table_chunks:
            assert "|" in tbl_chunk["content"], f"DOCX table not rendered as Markdown: {tbl_chunk}"
            assert "DOCX_TBL_ROW4_线下门店POS" in tbl_chunk["content"], tbl_chunk
            assert "DOCX_TBL_ROW6_企业大客户渠道" in tbl_chunk["content"], (
                f"DOCX table was split across chunks! chunk={tbl_chunk}"
            )
    finally:
        _delete_kb_ignore_404(kb_backend, kb_id)


def test_m2_duplicate_filename_conflict_overwrite_and_keep_new_version(
    kb_backend: _BackendSubprocess,
) -> None:
    kb = _create_temp_kb(kb_backend, name="同名冲突测试库")
    kb_id = kb["id"]
    upload_url = f"{kb_backend.base_url}/api/v1/kbs/{kb_id}/documents/upload"
    filename = "结算对账规则-V1.0.md"
    try:
        # 1. Initial upload
        v1_md = "# 结算对账规则 V1.0\n\n## 1. 结算周期\n\n初始约定为T+7工作日完成商家打款。\n"
        status, orig_doc, raw = _http_multipart_upload(
            upload_url,
            token=kb_backend.token,
            filename=filename,
            file_bytes=v1_md.encode("utf-8"),
            content_type="text/markdown; charset=utf-8",
        )
        assert status == 201, f"Initial upload failed: {status} {raw}"
        orig_id = orig_doc["id"]

        # 2. Duplicate upload with default conflict_policy (ask) -> 409 DOC_CONFLICT
        status, conflict_body, raw = _http_multipart_upload(
            upload_url,
            token=kb_backend.token,
            filename=filename,
            file_bytes=v1_md.encode("utf-8"),
            content_type="text/markdown; charset=utf-8",
        )
        assert status == 409, f"Expected 409 DOC_CONFLICT, got {status}: {raw}"
        assert conflict_body["error"]["code"] == "DOC_CONFLICT", conflict_body
        assert conflict_body["error"]["details"]["existing_doc_id"] == orig_id, conflict_body

        # 3. Overwrite policy replaces existing document cleanly
        v2_md = "# 结算对账规则 V1.2\n\n## 1. 结算周期\n\n覆盖后缩短为T+3工作日完成打款。\n"
        status, overwritten_doc, raw = _http_multipart_upload(
            upload_url,
            token=kb_backend.token,
            filename=filename,
            file_bytes=v2_md.encode("utf-8"),
            content_type="text/markdown; charset=utf-8",
            fields={"conflict_policy": "overwrite"},
        )
        assert status == 201, f"Overwrite upload failed: {status} {raw}"
        assert overwritten_doc["status"] == "ready", overwritten_doc

        status, docs_body, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kbs/{kb_id}/documents",
            token=kb_backend.token,
        )
        assert status == 200, raw
        docs_after_overwrite = _extract_doc_list(docs_body)
        assert len(docs_after_overwrite) == 1, docs_after_overwrite

        status, overwritten_preview, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/documents/{overwritten_doc['id']}",
            token=kb_backend.token,
        )
        assert status == 200, raw
        assert "T+3工作日" in overwritten_preview["content_md"]
        assert "T+7工作日" not in overwritten_preview["content_md"]

        # 4. keep_new_version creates a second distinct document
        v3_md = "# 结算对账规则 V1.3\n\n## 1. 结算周期\n\n保留新版本：支持T+0实时结算试点。\n"
        status, new_ver_doc, raw = _http_multipart_upload(
            upload_url,
            token=kb_backend.token,
            filename=filename,
            file_bytes=v3_md.encode("utf-8"),
            content_type="text/markdown; charset=utf-8",
            fields={"conflict_policy": "keep_new_version"},
        )
        assert status == 201, f"keep_new_version upload failed: {status} {raw}"
        assert new_ver_doc["status"] == "ready", new_ver_doc
        assert new_ver_doc["id"] != overwritten_doc["id"], new_ver_doc

        status, docs_body_after_keep, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kbs/{kb_id}/documents",
            token=kb_backend.token,
        )
        assert status == 200, raw
        docs_after_keep = _extract_doc_list(docs_body_after_keep)
        assert len(docs_after_keep) == 2, docs_after_keep
        doc_ids = {d["id"] for d in docs_after_keep}
        assert overwritten_doc["id"] in doc_ids and new_ver_doc["id"] in doc_ids
    finally:
        _delete_kb_ignore_404(kb_backend, kb_id)


def test_m2_hybrid_search_citation_disable_reindex_and_delete_cleanup(
    kb_backend: _BackendSubprocess,
) -> None:
    kb = _create_temp_kb(kb_backend, name="混合检索测试库")
    kb_id = kb["id"]
    upload_url = f"{kb_backend.base_url}/api/v1/kbs/{kb_id}/documents/upload"
    try:
        # Upload target MD + secondary DOCX so KB retains a ready doc during disable/delete
        status, md_doc, raw = _http_multipart_upload(
            upload_url,
            token=kb_backend.token,
            filename="积分过期策略-V2.3.md",
            file_bytes=_sample_chinese_markdown().encode("utf-8"),
            content_type="text/markdown; charset=utf-8",
        )
        assert status == 201, f"Upload MD failed: {status} {raw}"
        md_doc_id = md_doc["id"]

        status, docx_doc, raw = _http_multipart_upload(
            upload_url,
            token=kb_backend.token,
            filename="渠道风控手册-V3.1.docx",
            file_bytes=_sample_chinese_docx_bytes(),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        assert status == 201, f"Upload DOCX failed: {status} {raw}"
        assert docx_doc["status"] == "ready"

        # 1. Hybrid search hits target MD chunk with is_mock=True + vector_score & bm25_score
        search_payload = {
            "query": "积分过期是自然年清零还是滚动12个月",
            "kb_ids": [kb_id],
            "top_k": 5,
            "meeting_topic": "会员积分 V2 评审",
            "terms": ["滚动12个月", "自然年清零"],
        }
        status, search_resp, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kb/search",
            method="POST",
            token=kb_backend.token,
            payload=search_payload,
        )
        assert status == 200, f"POST /api/v1/kb/search failed: {status} {raw}"
        assert search_resp["is_mock"] is True, search_resp
        assert isinstance(search_resp["hits"], list) and len(search_resp["hits"]) >= 1, search_resp

        md_hits = [h for h in search_resp["hits"] if h["doc_id"] == md_doc_id]
        assert len(md_hits) >= 1, f"Expected target MD doc {md_doc_id} in hits: {search_resp}"
        top_hit = md_hits[0]
        assert top_hit["kb_id"] == kb_id
        assert top_hit["version"] == "V2.3"
        assert isinstance(top_hit["vector_score"], (int, float))
        assert isinstance(top_hit["bm25_score"], (int, float))
        assert isinstance(top_hit["score"], (int, float))
        assert isinstance(top_hit["chunk_id"], str) and top_hit["chunk_id"]

        # Locate cited chunk_id via GET /api/v1/documents/{doc_id}
        status, preview, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/documents/{top_hit['doc_id']}",
            token=kb_backend.token,
        )
        assert status == 200, raw
        chunk_ids = {c["id"] for c in preview["chunks"]}
        assert top_hit["chunk_id"] in chunk_ids, (
            f"Cited chunk_id {top_hit['chunk_id']!r} not found in document chunks {chunk_ids}"
        )

        # 2. Disable document -> search must no longer return it
        status, patched_doc, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/documents/{md_doc_id}",
            method="PATCH",
            token=kb_backend.token,
            payload={"enabled": False},
        )
        assert status == 200, f"PATCH /api/v1/documents/{md_doc_id} failed: {status} {raw}"
        assert patched_doc["enabled"] is False

        status, search_disabled, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kb/search",
            method="POST",
            token=kb_backend.token,
            payload=search_payload,
        )
        assert status == 200, raw
        disabled_doc_ids = [h["doc_id"] for h in search_disabled["hits"]]
        assert md_doc_id not in disabled_doc_ids, (
            f"Disabled doc {md_doc_id} still returned in search hits: {search_disabled}"
        )

        # 3. Reindex KB succeeds
        status, reindex_resp, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kbs/{kb_id}/reindex",
            method="POST",
            token=kb_backend.token,
        )
        assert status == 200, f"POST /api/v1/kbs/{kb_id}/reindex failed: {status} {raw}"
        assert reindex_resp["kb_id"] == kb_id
        assert reindex_resp["reindexed_docs"] >= 1
        assert reindex_resp["reindexed_chunks"] >= 1
        assert reindex_resp["embedding_dim"] > 0
        assert reindex_resp["is_mock"] is True

        # 4. Delete document -> original file on disk, preview, and search hits all cleared
        kb_files_dir = kb_backend.data_dir / "kb_files" / kb_id
        disk_before = list(kb_files_dir.glob(f"{md_doc_id}*"))
        assert len(disk_before) == 1, (
            f"Expected persisted source file under {kb_files_dir}, found: {disk_before}"
        )

        status, delete_resp, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/documents/{md_doc_id}",
            method="DELETE",
            token=kb_backend.token,
        )
        assert status == 200, f"DELETE /api/v1/documents/{md_doc_id} failed: {status} {raw}"
        assert delete_resp["deleted"] is True
        assert delete_resp["doc_id"] == md_doc_id

        disk_after = list(kb_files_dir.glob(f"{md_doc_id}*"))
        assert disk_after == [], (
            f"Deleted doc source file still present on disk: {disk_after}"
        )

        status, missing_body, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/documents/{md_doc_id}",
            token=kb_backend.token,
        )
        assert status == 404, f"Expected 404 after deleting doc, got {status}: {raw}"
        assert missing_body["error"]["code"] == "DOC_NOT_FOUND", missing_body

        status, search_deleted, raw = _http_json(
            f"{kb_backend.base_url}/api/v1/kb/search",
            method="POST",
            token=kb_backend.token,
            payload=search_payload,
        )
        assert status == 200, raw
        assert md_doc_id not in [h["doc_id"] for h in search_deleted["hits"]]
    finally:
        _delete_kb_ignore_404(kb_backend, kb_id)
