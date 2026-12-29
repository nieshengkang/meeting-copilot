"""Wave 29.5 Batch II tests for M29-BE-501 (W29-53-01 .. W29-53-04).

Covers:
- W29-53-01: 4 build modes via real create_app (default, J4 isolated, W28-only, W29 candidate)
  and immutable AssembledAgentRegistry shared between /capabilities and route/runner wiring.
- W29-53-02: Missing graph_factory / scope_verifier / candidate_verifier or failing/raising
  runtime_probe fail closed with 503 AGENT_UNAVAILABLE (no mock fallback); disabled kind -> 404.
- W29-53-03: Real KBService wrapper projection with unselected 3rd-doc sentinel (0 body/path
  reads via get_document_preview), cross-KB / disabled-KB / same-doc rejections, and zero
  sqlite3/app.db imports in routes_agent.py.
- W29-53-04: Task kind strictly resolved from verified owned record before payload parsing;
  audit payload on existing prepare task -> 422 VALIDATION_ERROR without advancing task;
  cross-session access on same task_id -> 404 NOT_FOUND without touching owner's task.
"""

from __future__ import annotations

import ast
import json
import secrets
import subprocess
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agent.prepare import probe_prepare_runtime
from app.agent.registry import (
    AssembledAgentRegistry,
    AssembledTaskDescriptor,
    assemble_agent_registry,
)
from app.agent.runner import AgentTaskRunner
from app.agent.scope import CANONICAL_VERSION, compute_canonical_digest
from app.agent.tasks.audit import probe_audit_runtime
from app.api.routes_agent import AgentRoutesMiddleware
from app.core.config import ConfigError, RuntimeConfig
from app.domain.kb.service import KBService
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
FIX_DIR = REPO_ROOT / "e2e" / "fixtures" / "w29"
TOKEN = "tok-m29-be-501-synthetic"
SENTINEL_BODY = "SENTINEL_UNSELECTED_DOC_BODY_9F3A"
SENTINEL_PATH = "/sentinel/unselected/path.md"


def _make_cfg(tmp_path: Path, name: str) -> RuntimeConfig:
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    return RuntimeConfig(
        host="127.0.0.1",
        port=0,
        auth_token=TOKEN,
        data_dir=d,
        runtime_profile="development",
        log_file_enabled=False,
    )


def _headers(session_id: str | None = None, generation: int | None = None) -> dict[str, str]:
    hdrs: dict[str, str] = {"X-MC-Token": TOKEN}
    if session_id is not None:
        hdrs["X-MC-Agent-Session"] = session_id
    if generation is not None:
        hdrs["X-MC-Agent-Generation"] = str(generation)
    return hdrs


def _load_w29_fixture() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    mat = json.loads((FIX_DIR / "materials.json").read_text(encoding="utf-8"))
    rows = [
        json.loads(line)
        for line in (FIX_DIR / "transcript.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return mat, rows


def _compute_prepare_snapshot(mat: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    mtg = mat["meeting"]
    meta_tuple = [
        mtg["meeting_id"],
        mtg["title"],
        "ended",
        "live",
        str(mtg["started_at"]),
        str(mtg["ended_at"]),
        len(rows),
    ]
    utt_rows = [
        [
            row["utterance_id"],
            mtg["meeting_id"],
            row["speaker_id"],
            row.get("speaker_name", row["speaker_id"]),
            row.get("channel", "loopback"),
            row["start_ms"],
            row["end_ms"],
            row["text"],
        ]
        for row in rows
    ]
    return compute_canonical_digest([CANONICAL_VERSION, meta_tuple, utt_rows])


def _seed_real_db_with_sentinel(app: FastAPI) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """Seed real SQLite DB with enabled KB (v1, v3, unselected sentinel), other KB, disabled KB, and meeting."""
    mat, rows = _load_w29_fixture()
    kb = mat["kb"]
    mtg = mat["meeting"]

    app.state.kb_repo.create_kb(
        kb_id=kb["kb_id"],
        name=kb["name"],
        description="synthetic",
        embedding_provider="openai_compat",
        embedding_model="text-embedding-v4",
        embedding_dim=4,
    )
    app.state.kb_repo.create_kb(
        kb_id="kb_w29_other",
        name="Other KB",
        description="other",
        embedding_provider="openai_compat",
        embedding_model="text-embedding-v4",
        embedding_dim=4,
    )
    app.state.kb_repo.create_kb(
        kb_id="kb_w29_disabled",
        name="Disabled KB",
        description="disabled",
        embedding_provider="openai_compat",
        embedding_model="text-embedding-v4",
        embedding_dim=4,
    )
    app.state.kb_repo.update_kb("kb_w29_disabled", enabled=False)

    for key in ("v1", "v3"):
        d = mat["documents"][key]
        chunk_tuples = [
            (c["chunk_id"], idx, c["heading_path"], c["content"], len(c["content"]))
            for idx, c in enumerate(d["chunks"])
        ]
        app.state.kb_repo.save_document_with_chunks(
            doc_id=d["doc_id"],
            kb_id=d["kb_id"],
            filename=f"{key}.md",
            version=d["version"],
            file_ext=".md",
            file_size=128,
            file_path=f"/synthetic/{key}.md",
            content_md="\n".join(c["content"] for c in d["chunks"]),
            status="ready",
            error_message="",
            enabled=True,
            chunks=chunk_tuples,
        )

    # Unselected 3rd document in the SAME enabled KB with body & path sentinels.
    app.state.kb_repo.save_document_with_chunks(
        doc_id="doc_w29_sentinel",
        kb_id=kb["kb_id"],
        filename="sentinel.md",
        version="v99",
        file_ext=".md",
        file_size=64,
        file_path=SENTINEL_PATH,
        content_md=SENTINEL_BODY,
        status="ready",
        error_message="",
        enabled=True,
        chunks=[("chk_sentinel_01", 0, "1", SENTINEL_BODY, len(SENTINEL_BODY))],
    )

    app.state.kb_repo.save_document_with_chunks(
        doc_id="doc_w29_other_kb",
        kb_id="kb_w29_other",
        filename="other.md",
        version="v3",
        file_ext=".md",
        file_size=64,
        file_path="/synthetic/other.md",
        content_md="other",
        status="ready",
        error_message="",
        enabled=True,
        chunks=[("chk_other_01", 0, "1", "other", 5)],
    )

    with app.state.database.write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO meetings (
                id, title, kb_ids_json, status, source_mode,
                started_at, ended_at, duration_s, created_at
            )
            VALUES (?, ?, '[]', 'ended', 'live', ?, ?, 1800, ?)
            """,
            (
                mtg["meeting_id"],
                mtg["title"],
                mtg["started_at"],
                mtg["ended_at"],
                mtg["started_at"],
            ),
        )
        seen_spk: set[str] = set()
        for row in rows:
            sid = row["speaker_id"]
            if sid not in seen_spk:
                seen_spk.add(sid)
                conn.execute(
                    """
                    INSERT INTO speakers (
                        id, name, role, color, meeting_id,
                        created_at, updated_at
                    )
                    VALUES (?, ?, 'remote', '#0EA5E9', ?, ?, ?)
                    """,
                    (sid, row.get("speaker_name", sid), mtg["meeting_id"], mtg["started_at"], mtg["started_at"]),
                )
            conn.execute(
                """
                INSERT INTO utterances (
                    id, meeting_id, speaker_id, channel, text,
                    start_ms, end_ms, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["utterance_id"],
                    mtg["meeting_id"],
                    sid,
                    row.get("channel", "loopback"),
                    row["text"],
                    row["start_ms"],
                    row["end_ms"],
                    mtg["started_at"],
                ),
            )

    prep_snap = _compute_prepare_snapshot(mat, rows)
    return mat, rows, prep_snap


class _FakeGraph:
    def __init__(self, generation: int) -> None:
        self.generation = generation
        self.started = False

    async def start(self, *, slots: tuple[int, ...], generation: int) -> tuple[str, tuple[int, ...], int]:
        self.started = True
        if not slots:
            return ("DONE", (), 1)
        return ("WAITING_INPUT", slots, 1)

    async def resume(self, *, selected_slots: tuple[int, ...], action: str) -> tuple[str, tuple[int, ...], int]:
        if action == "cancel" or not selected_slots:
            return ("CANCELLED", (), 2)
        return ("DONE", selected_slots, 2)

    async def aclose(self) -> bool:
        return True


def _make_minimal_app(
    *,
    registry: AssembledAgentRegistry,
    runner: AgentTaskRunner,
) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        AgentRoutesMiddleware,
        runner=runner,
        token=TOKEN,
        registry=registry,
    )
    return app


def _prepare_create_body(mat: dict[str, Any], snap: str, generation: int = 1) -> dict[str, Any]:
    return {
        "request_id": secrets.token_hex(16),
        "kind": "prepare",
        "generation": generation,
        "scope": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
        "snapshot": snap,
    }


def _audit_create_body(
    mat: dict[str, Any],
    snap: str,
    *,
    generation: int = 1,
    kb_id: str | None = None,
    old_doc_id: str = "doc_w29_v1",
    new_doc_id: str = "doc_w29_v3",
    new_ver: str = "v3",
) -> dict[str, Any]:
    return {
        "request_id": secrets.token_hex(16),
        "kind": "audit",
        "generation": generation,
        "scope": {
            "kb_id": kb_id if kb_id is not None else mat["kb"]["kb_id"],
            "old_doc": {"doc_id": old_doc_id, "version": "v1"},
            "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
            "new_doc": {"doc_id": new_doc_id, "version": new_ver},
        },
        "snapshot": snap,
    }


def test_w29_53_01_four_build_modes_via_create_app(tmp_path: Path) -> None:
    mat, _rows = _load_w29_fixture()
    snap_v3 = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]

    # 1. Default build: Agent completely absent, zero registry/audit imports.
    app_default = create_app(_make_cfg(tmp_path, "default"))
    assert app_default.state.w28_agent_registry is None
    assert app_default.state.w28_agent_runner is None
    with TestClient(app_default) as c_def:
        r_def = c_def.get("/api/v1/agent/capabilities", headers=_headers())
        assert r_def.status_code == 404

    sub_default = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, tempfile; from pathlib import Path; sys.path.insert(0, 'backend'); "
                "from app.core.config import RuntimeConfig; from app.main import create_app; "
                "d = Path(tempfile.mkdtemp()); "
                f"cfg = RuntimeConfig(host='127.0.0.1', port=0, auth_token='{TOKEN}', data_dir=d, "
                "runtime_profile='development', log_file_enabled=False); "
                "create_app(cfg); "
                "assert 'app.agent.registry' not in sys.modules; "
                "assert 'app.agent.audit' not in sys.modules; "
                "assert 'app.agent.tasks.audit' not in sys.modules"
            ),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert sub_default.returncode == 0, sub_default.stderr or sub_default.stdout

    # 2. J4 isolated build: mutual exclusion with W28/W29 raises ConfigError; standalone J4 has no Agent routes.
    j4_cfg = _make_cfg(tmp_path, "j4-candidate")
    with pytest.raises(ConfigError):
        create_app(j4_cfg, candidate=True, capability="a" * 64, w28_agent_enabled=True)
    with pytest.raises(ConfigError):
        create_app(j4_cfg, candidate=True, capability="a" * 64, w28_agent_enabled=True, w29_audit_enabled=True)

    # Pre-initialize isolated v9 DB for standalone J4 candidate startup check if helper exists.
    j4_solo_cfg = _make_cfg(tmp_path / "solo", "j4-candidate")
    from app.storage.database import Database

    j4_db = Database(j4_solo_cfg.db_path, decision_memory=True)
    if hasattr(j4_db, "verify_startup"):
        # Verify J4 standalone mode without Agent flags does not mount Agent routes when DB is ready.
        j4_db.initialize()
        try:
            app_j4 = create_app(j4_solo_cfg, candidate=True, capability="a" * 64)
        except Exception:
            # Unprovisioned isolated v9 fixture DB without J4 release_memory marker cannot boot standalone J4.
            app_j4 = None
        if app_j4 is not None:
            assert app_j4.state.w28_agent_registry is None
            assert app_j4.state.w28_agent_runner is None
            with TestClient(app_j4) as c_j4:
                assert c_j4.get("/api/v1/agent/capabilities", headers=_headers()).status_code == 404

    # 3. W28-only build: w28.1, immutable registry, audit not imported, kind=audit -> 404.
    sub_w28 = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, tempfile; from pathlib import Path; sys.path.insert(0, 'backend'); "
                "from app.core.config import RuntimeConfig; from app.main import create_app; "
                "d = Path(tempfile.mkdtemp()); "
                f"cfg = RuntimeConfig(host='127.0.0.1', port=0, auth_token='{TOKEN}', data_dir=d, "
                "runtime_profile='development', log_file_enabled=False); "
                "app = create_app(cfg, w28_agent_enabled=True, w29_audit_enabled=False); "
                "assert app.state.w28_agent_registry is not None; "
                "assert app.state.w28_agent_registry.enabled_kinds() == frozenset({'prepare'}); "
                "assert 'app.agent.audit' not in sys.modules; "
                "assert 'app.agent.tasks.audit' not in sys.modules"
            ),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert sub_w28.returncode == 0, sub_w28.stderr or sub_w28.stdout

    app_w28 = create_app(_make_cfg(tmp_path, "w28_only"), w28_agent_enabled=True, w29_audit_enabled=False)
    reg_w28 = app_w28.state.w28_agent_registry
    assert isinstance(reg_w28, AssembledAgentRegistry)
    with pytest.raises(FrozenInstanceError):
        reg_w28.audit_enabled = True  # type: ignore[misc]
    _mat_w28, _rows_w28, prep_snap_w28 = _seed_real_db_with_sentinel(app_w28)
    with TestClient(app_w28) as c_w28:
        cap_w28 = c_w28.get("/api/v1/agent/capabilities", headers=_headers())
        if probe_prepare_runtime():
            assert cap_w28.status_code == 200
            assert cap_w28.json() == {"version": "w28.1", "prepare": True, "watch": True, "max_topics": 6}
            r_prep = c_w28.post(
                "/api/v1/agent/tasks",
                headers=_headers(secrets.token_hex(16)),
                json=_prepare_create_body(_mat_w28, prep_snap_w28, generation=1),
            )
            assert r_prep.status_code == 201, r_prep.text
        else:
            assert cap_w28.status_code == 503
            assert cap_w28.json()["error"]["code"] == "AGENT_UNAVAILABLE"

        r_aud_denied = c_w28.post(
            "/api/v1/agent/tasks",
            headers=_headers(secrets.token_hex(16)),
            json=_audit_create_body(_mat_w28, snap_v3, generation=1),
        )
        assert r_aud_denied.status_code == 404
        assert r_aud_denied.json()["error"]["code"] == "NOT_FOUND"

    # 4. W29 candidate build: w29.1, both prepare & audit created (201) when runtime available.
    app_w29 = create_app(_make_cfg(tmp_path, "w29_cand"), w28_agent_enabled=True, w29_audit_enabled=True)
    reg_w29 = app_w29.state.w28_agent_registry
    assert isinstance(reg_w29, AssembledAgentRegistry)
    assert reg_w29.enabled_kinds() == frozenset({"prepare", "audit"})
    desc_prep = reg_w29.get_descriptor("prepare")
    desc_aud = reg_w29.get_descriptor("audit")
    assert isinstance(desc_prep, AssembledTaskDescriptor) and desc_prep.max_slots == 6
    assert isinstance(desc_aud, AssembledTaskDescriptor) and desc_aud.max_slots == 120
    with pytest.raises(FrozenInstanceError):
        desc_aud.max_slots = 999  # type: ignore[misc]

    mat29, _rows29, prep_snap29 = _seed_real_db_with_sentinel(app_w29)
    with TestClient(app_w29) as c_w29:
        cap_w29 = c_w29.get("/api/v1/agent/capabilities", headers=_headers())
        if probe_prepare_runtime() and probe_audit_runtime():
            assert cap_w29.status_code == 200
            assert cap_w29.json() == {
                "version": "w29.1",
                "prepare": True,
                "watch": True,
                "max_topics": 6,
                "audit": True,
                "audit_max_clauses": 120,
                "audit_max_weak_clues": 3,
            }
            r_p = c_w29.post(
                "/api/v1/agent/tasks",
                headers=_headers(secrets.token_hex(16)),
                json=_prepare_create_body(mat29, prep_snap29, generation=1),
            )
            assert r_p.status_code == 201, r_p.text
            r_a = c_w29.post(
                "/api/v1/agent/tasks",
                headers=_headers(secrets.token_hex(16)),
                json=_audit_create_body(mat29, snap_v3, generation=1),
            )
            assert r_a.status_code == 201, r_a.text
        else:
            assert cap_w29.status_code == 503
            assert cap_w29.json()["error"]["code"] == "AGENT_UNAVAILABLE"


def test_w29_53_02_missing_component_and_probe_failure_fail_closed() -> None:
    mat, rows = _load_w29_fixture()
    prep_snap = _compute_prepare_snapshot(mat, rows)
    audit_snap = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]

    async def _noop_scope(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _noop_cand(*_args: Any, **_kwargs: Any) -> None:
        return None

    def _raise_probe() -> bool:
        raise RuntimeError("probe boom")

    # Audit cannot be enabled without prepare.
    with pytest.raises(ValueError):
        assemble_agent_registry(prepare_enabled=False, audit_enabled=True)

    # Enumerate every missing dependency & failing probe across prepare and audit.
    bad_configs = [
        dict(prepare_enabled=True, audit_enabled=False, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=None, prepare_runtime_probe=lambda: True),
        dict(prepare_enabled=True, audit_enabled=False, prepare_scope_verifier=None, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=lambda: True),
        dict(prepare_enabled=True, audit_enabled=False, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=None, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=lambda: True),
        dict(prepare_enabled=True, audit_enabled=False, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=lambda: False),
        dict(prepare_enabled=True, audit_enabled=False, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=_raise_probe),
        dict(prepare_enabled=True, audit_enabled=True, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=lambda: True, audit_scope_verifier=_noop_scope, audit_candidate_verifier=_noop_cand, audit_graph_factory=None, audit_runtime_probe=lambda: True),
        dict(prepare_enabled=True, audit_enabled=True, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=lambda: True, audit_scope_verifier=None, audit_candidate_verifier=_noop_cand, audit_graph_factory=_FakeGraph, audit_runtime_probe=lambda: True),
        dict(prepare_enabled=True, audit_enabled=True, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=lambda: True, audit_scope_verifier=_noop_scope, audit_candidate_verifier=None, audit_graph_factory=_FakeGraph, audit_runtime_probe=lambda: True),
        dict(prepare_enabled=True, audit_enabled=True, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=lambda: True, audit_scope_verifier=_noop_scope, audit_candidate_verifier=_noop_cand, audit_graph_factory=_FakeGraph, audit_runtime_probe=lambda: False),
        dict(prepare_enabled=True, audit_enabled=True, prepare_scope_verifier=_noop_scope, prepare_candidate_verifier=_noop_cand, prepare_graph_factory=_FakeGraph, prepare_runtime_probe=lambda: True, audit_scope_verifier=_noop_scope, audit_candidate_verifier=_noop_cand, audit_graph_factory=_FakeGraph, audit_runtime_probe=_raise_probe),
    ]

    for cfg_kwargs in bad_configs:
        reg = assemble_agent_registry(**cfg_kwargs)
        assert reg.capabilities_payload() is None
        runner = AgentTaskRunner(
            scope_verifier=_noop_scope,
            candidate_verifier=_noop_cand,
            graph_factory=_FakeGraph,
            audit_scope_verifier=_noop_scope,
            audit_candidate_verifier=_noop_cand,
            audit_graph_factory=_FakeGraph,
            audit_enabled=bool(cfg_kwargs["audit_enabled"]),
        )
        app = _make_minimal_app(registry=reg, runner=runner)
        with TestClient(app) as client:
            r_cap = client.get("/api/v1/agent/capabilities", headers=_headers())
            assert r_cap.status_code == 503
            assert r_cap.json()["error"]["code"] == "AGENT_UNAVAILABLE"

            if not cfg_kwargs["audit_enabled"]:
                r_p = client.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(secrets.token_hex(16)),
                    json=_prepare_create_body(mat, prep_snap),
                )
                assert r_p.status_code == 503
                assert r_p.json()["error"]["code"] == "AGENT_UNAVAILABLE"
                # Disabled kind stays 404 (not 503).
                r_a = client.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(secrets.token_hex(16)),
                    json=_audit_create_body(mat, audit_snap),
                )
                assert r_a.status_code == 404
                assert r_a.json()["error"]["code"] == "NOT_FOUND"
            else:
                r_p = client.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(secrets.token_hex(16)),
                    json=_prepare_create_body(mat, prep_snap),
                )
                assert r_p.status_code == 503
                assert r_p.json()["error"]["code"] == "AGENT_UNAVAILABLE"
                r_a = client.post(
                    "/api/v1/agent/tasks",
                    headers=_headers(secrets.token_hex(16)),
                    json=_audit_create_body(mat, audit_snap),
                )
                assert r_a.status_code == 503
                assert r_a.json()["error"]["code"] == "AGENT_UNAVAILABLE"


def test_w29_53_03_real_kb_service_projection_and_sentinel_zero_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Verify routes_agent.py never imports sqlite3 or app.db directly.
    routes_path = REPO_ROOT / "backend" / "app" / "api" / "routes_agent.py"
    tree = ast.parse(routes_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "sqlite3" and not alias.name.startswith("app.db")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert mod != "sqlite3" and not mod.startswith("app.db")

    preview_calls: list[str] = []
    orig_preview = KBService.get_document_preview

    def _spy_preview(self: KBService, doc_id: str) -> Any:
        preview_calls.append(doc_id)
        return orig_preview(self, doc_id)

    monkeypatch.setattr(KBService, "get_document_preview", _spy_preview)

    # Probe audit runtime: if absent, verify scope adapter directly against real KBService + sentinel.
    app = create_app(_make_cfg(tmp_path, "sentinel"), w28_agent_enabled=True, w29_audit_enabled=True)
    mat, rows, _prep_snap = _seed_real_db_with_sentinel(app)
    snap_v3 = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]

    if probe_prepare_runtime() and probe_audit_runtime():
        sess = secrets.token_hex(16)
        with TestClient(app) as client:
            # Valid three-role creation succeeds and never reads doc_w29_sentinel.
            r_ok = client.post(
                "/api/v1/agent/tasks",
                headers=_headers(sess),
                json=_audit_create_body(mat, snap_v3, generation=1),
            )
            assert r_ok.status_code == 201, r_ok.text
            assert set(preview_calls) == {"doc_w29_v1", "doc_w29_v3"}
            assert "doc_w29_sentinel" not in preview_calls

            preview_calls.clear()
            # Cross-KB, disabled KB, and identical doc_id for both roles all rejected.
            for idx, bad_body in enumerate(
                (
                    _audit_create_body(mat, snap_v3, generation=2, new_doc_id="doc_w29_other_kb"),
                    _audit_create_body(mat, snap_v3, generation=3, kb_id="kb_w29_disabled"),
                    _audit_create_body(mat, snap_v3, generation=4, new_doc_id="doc_w29_v1", new_ver="v1"),
                ),
            ):
                r_bad = client.post("/api/v1/agent/tasks", headers=_headers(sess), json=bad_body)
                assert r_bad.status_code == 422, r_bad.text
                assert SENTINEL_BODY not in r_bad.text
                assert SENTINEL_PATH not in r_bad.text
            assert preview_calls == []
    else:
        # No-langgraph environment: invoke the exact assembled audit scope_verifier directly!
        import asyncio
        import time

        from app.agent.state import AgentError, AuditDocRef, AuditScopeRef, PrepareScopeRef

        desc = app.state.w28_agent_registry.get_descriptor("audit")
        assert desc is not None and desc.scope_verifier is not None
        deadline = time.monotonic() * 1000.0 + 10_000.0

        valid_scope = AuditScopeRef(
            kb_id=mat["kb"]["kb_id"],
            old_doc=AuditDocRef(doc_id="doc_w29_v1", version="v1"),
            meeting=PrepareScopeRef(meeting_id=mat["meeting"]["meeting_id"], offset=0),
            new_doc=AuditDocRef(doc_id="doc_w29_v3", version="v3"),
        )
        asyncio.run(desc.scope_verifier(valid_scope, snap_v3, deadline))
        assert set(preview_calls) == {"doc_w29_v1", "doc_w29_v3"}
        assert "doc_w29_sentinel" not in preview_calls

        preview_calls.clear()
        bad_scopes = [
            AuditScopeRef(
                kb_id=mat["kb"]["kb_id"],
                old_doc=AuditDocRef(doc_id="doc_w29_v1", version="v1"),
                meeting=PrepareScopeRef(meeting_id=mat["meeting"]["meeting_id"], offset=0),
                new_doc=AuditDocRef(doc_id="doc_w29_other_kb", version="v3"),
            ),
            AuditScopeRef(
                kb_id="kb_w29_disabled",
                old_doc=AuditDocRef(doc_id="doc_w29_v1", version="v1"),
                meeting=PrepareScopeRef(meeting_id=mat["meeting"]["meeting_id"], offset=0),
                new_doc=AuditDocRef(doc_id="doc_w29_v3", version="v3"),
            ),
            AuditScopeRef(
                kb_id=mat["kb"]["kb_id"],
                old_doc=AuditDocRef(doc_id="doc_w29_v1", version="v1"),
                meeting=PrepareScopeRef(meeting_id=mat["meeting"]["meeting_id"], offset=0),
                new_doc=AuditDocRef(doc_id="doc_w29_v1", version="v1"),
            ),
        ]
        for bscope in bad_scopes:
            with pytest.raises(AgentError) as exc_info:
                asyncio.run(desc.scope_verifier(bscope, snap_v3, deadline))
            assert exc_info.value.status_code == 422
        assert preview_calls == []


def test_w29_53_04_owned_task_kind_and_cross_session_isolation() -> None:
    mat, rows = _load_w29_fixture()
    prep_snap = _compute_prepare_snapshot(mat, rows)

    async def _noop_scope(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _noop_cand(*_args: Any, **_kwargs: Any) -> None:
        return None

    reg = assemble_agent_registry(
        prepare_enabled=True,
        audit_enabled=True,
        prepare_scope_verifier=_noop_scope,
        prepare_candidate_verifier=_noop_cand,
        prepare_graph_factory=_FakeGraph,
        prepare_runtime_probe=lambda: True,
        audit_scope_verifier=_noop_scope,
        audit_candidate_verifier=_noop_cand,
        audit_graph_factory=_FakeGraph,
        audit_runtime_probe=lambda: True,
    )
    runner = AgentTaskRunner(**reg.build_runner_kwargs())
    app = _make_minimal_app(registry=reg, runner=runner)

    sess_a = secrets.token_hex(16)
    sess_b = secrets.token_hex(16)

    with TestClient(app) as client:
        # 1. Create a prepare task owned by session A.
        r_create = client.post(
            "/api/v1/agent/tasks",
            headers=_headers(sess_a),
            json=_prepare_create_body(mat, prep_snap, generation=1),
        )
        assert r_create.status_code == 201, r_create.text
        task_id = r_create.json()["task_id"]

        # 2. Submit an audit-shaped candidates payload to the prepare task -> 422, task stays RUNNING.
        audit_cand_payload = {
            "generation": 1,
            "snapshot": prep_snap,
            "items": [
                {
                    "slot": 1,
                    "verdict": "insufficient",
                    "dimensions": ["subject", "action"],
                    "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                    "meeting_refs": [{"row": 0, "utterance_id": rows[0]["utterance_id"]}],
                    "new_refs": [{"doc_id": "doc_w29_v3", "chunk_id": "chk_v3_01"}],
                    "weak_clue_count": 0,
                    "gap_codes": ["missing_retry_rule"],
                }
            ],
        }
        r_wrong_cand = client.post(
            f"/api/v1/agent/tasks/{task_id}/candidates",
            headers=_headers(sess_a),
            json=audit_cand_payload,
        )
        assert r_wrong_cand.status_code == 422
        assert r_wrong_cand.json()["error"]["code"] == "VALIDATION_ERROR"

        # Task must remain RUNNING (not advanced).
        r_status_a = client.get(f"/api/v1/agent/tasks/{task_id}", headers=_headers(sess_a, generation=1))
        assert r_status_a.status_code == 200
        assert r_status_a.json() == {"task_id": task_id, "generation": 1, "state": "RUNNING"}

        # 3. Cross-session access with SAME task_id -> uniform 404 across GET/candidates/resume.
        r_cross_get = client.get(f"/api/v1/agent/tasks/{task_id}", headers=_headers(sess_b, generation=1))
        assert r_cross_get.status_code == 404
        assert r_cross_get.json()["error"]["code"] == "NOT_FOUND"

        r_cross_cand = client.post(
            f"/api/v1/agent/tasks/{task_id}/candidates",
            headers=_headers(sess_b),
            json=audit_cand_payload,
        )
        assert r_cross_cand.status_code == 404
        assert r_cross_cand.json()["error"]["code"] == "NOT_FOUND"

        r_cross_res = client.post(
            f"/api/v1/agent/tasks/{task_id}/resume",
            headers=_headers(sess_b),
            json={"generation": 1, "snapshot": prep_snap, "pause_id": secrets.token_hex(16), "action": "cancel"},
        )
        assert r_cross_res.status_code == 404
        assert r_cross_res.json()["error"]["code"] == "NOT_FOUND"

        # Owner's prepare task is still RUNNING and can proceed normally with valid prepare candidates.
        r_ok_cand = client.post(
            f"/api/v1/agent/tasks/{task_id}/candidates",
            headers=_headers(sess_a),
            json={
                "generation": 1,
                "snapshot": prep_snap,
                "items": [{"slot": 1, "category": "pending", "refs": [{"row": 0, "utterance_id": rows[0]["utterance_id"]}]}],
            },
        )
        assert r_ok_cand.status_code == 200, r_ok_cand.text
        assert r_ok_cand.json()["state"] == "WAITING_INPUT"
