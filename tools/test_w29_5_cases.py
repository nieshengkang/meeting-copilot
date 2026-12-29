"""Pytest suite for Wave 29.5 Batch I contract cases & oracle (M29-QA-501).

Covers:
- W29-52-01..04 + 21 independent single-fault mutations + real temp-dir gold isolation scan.
- Direct cross-check against `app.agent.state` enums (`AgentErrorCode`, `TaskState`) and DTO
  `to_dict().keys()` (zero self-fulfilling invented codes/fields).
- Input/gold separation, sentinel injection verification, and zero sentinel/hex32/hex64 leaks.
- Live `create_app` baseline parity across all 4 build modes (`ordinary`, `w28_only`,
  `w29_candidate`, `j4_isolated`) AND full 7-operation `audit` lifecycle on synthetic SQLite DB
  when optional `langgraph` is installed (clean fail-closed 503 assertion when absent).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import secrets
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

CHECKER_PATH = REPO_ROOT / "tools/eval/w29_5/check_cases.py"
CASES_PATH = REPO_ROOT / "e2e/fixtures/w29_5/cases.json"
EXPECTED_PATH = REPO_ROOT / "tools/eval/w29_5/gold/expected.json"
W29_FIX_DIR = REPO_ROOT / "e2e/fixtures/w29"


def _load_checker():
    spec = importlib.util.spec_from_file_location("w29_5_check_cases", str(CHECKER_PATH))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["w29_5_check_cases"] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_docs():
    sha = hashlib.sha256(CASES_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    cases_doc = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    expected_doc = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    return sha, cases_doc, expected_doc


def _seed_synthetic_w29_db(app):
    mat = json.loads((W29_FIX_DIR / "materials.json").read_text(encoding="utf-8"))
    rows = [
        json.loads(line)
        for line in (W29_FIX_DIR / "transcript.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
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
    with app.state.database.write_transaction() as conn:
        conn.execute(
            """
            INSERT INTO meetings (
                id, title, kb_ids_json, status, source_mode,
                started_at, ended_at, duration_s, created_at
            )
            VALUES (?, ?, '[]', 'ended', 'live', ?, ?, 1800, ?)
            """,
            (mtg["meeting_id"], mtg["title"], mtg["started_at"], mtg["ended_at"], mtg["started_at"]),
        )
        seen_spk: set[str] = set()
        for row in rows:
            sid = row["speaker_id"]
            if sid not in seen_spk:
                seen_spk.add(sid)
                conn.execute(
                    """
                    INSERT INTO speakers (id, name, role, color, meeting_id, created_at, updated_at)
                    VALUES (?, ?, 'remote', '#0EA5E9', ?, ?, ?)
                    """,
                    (sid, row.get("speaker_name", sid), mtg["meeting_id"], mtg["started_at"], mtg["started_at"]),
                )
            conn.execute(
                """
                INSERT INTO utterances (id, meeting_id, speaker_id, channel, text, start_ms, end_ms, created_at)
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
    return mat, rows


def test_w29_52_01_02_03_04_baseline_and_21_mutations(tmp_path: Path):
    mod = _load_checker()
    sha, cases_doc, expected_doc = _load_docs()

    verdict = mod.validate_cases_and_expected(cases_doc, expected_doc, cases_sha256=sha, repo_root=REPO_ROOT)
    assert verdict["ok"] is True, verdict["errors"]
    assert verdict["summary"]["total_cases"] == 35
    assert verdict["summary"]["expected_entries"] == 35
    assert verdict["summary"]["observed_entries"] == 35
    assert verdict["summary"]["prepare_ops"] == 6
    assert verdict["summary"]["audit_ops"] == 6
    assert verdict["summary"]["approved_corrections"] == 2

    muts = mod.run_mutations(cases_doc, expected_doc, cases_sha256=sha, repo_root=REPO_ROOT)
    assert muts["ok"] is True, muts
    assert muts["detected"] == 21
    assert muts["total"] == 21

    # Real temp-directory product leak detection across expanded scan targets (electron/scripts/entry_packaged)
    leak_file = tmp_path / "frontend" / "electron" / "leak.ts"
    leak_file.parent.mkdir(parents=True, exist_ok=True)
    leak_file.write_text("const p = 'tools/eval/w29_5/gold/expected.json';\n", encoding="utf-8")
    hits = mod._scan_gold_in_product(tmp_path)
    assert hits == ["PRODUCT_READS_GOLD:frontend/electron/leak.ts"]

    leak_py = tmp_path / "backend" / "entry_packaged.py"
    leak_py.parent.mkdir(parents=True, exist_ok=True)
    leak_py.write_text("REF = ('w29_5', 'expected.json')\n", encoding="utf-8")
    hits2 = mod._scan_gold_in_product(tmp_path)
    assert "PRODUCT_READS_GOLD:backend/entry_packaged.py" in hits2


def test_w29_52_state_dto_and_error_enum_cross_check():
    from app.agent.state import (
        AgentErrorCode,
        AuditResumedResult,
        CreateTaskResult,
        ReleasedResult,
        ResumedResult,
        StatusResult,
        SubmittedResult,
        TaskState,
        TerminalResult,
    )

    _, _, expected_doc = _load_docs()
    valid_codes = {e.value for e in AgentErrorCode}
    valid_states = {s.value for s in TaskState}

    for cid, rec in expected_doc["expected_by_case"].items():
        if "error_code" in rec:
            assert rec["error_code"] in valid_codes, f"{cid}: unknown AgentErrorCode {rec['error_code']}"
        if "state" in rec:
            assert rec["state"] in valid_states, f"{cid}: unknown TaskState {rec['state']}"

    # Cross-check closed DTO to_dict() keys 1-to-1
    exp = expected_doc["expected_by_case"]
    create_keys = sorted(CreateTaskResult("t", 1, "RUNNING", "s").to_dict().keys())
    assert exp["W295-C06"]["required_fields"] == create_keys
    assert exp["W295-C15"]["required_fields"] == create_keys

    submit_keys = sorted(SubmittedResult("t", 1, "WAITING_INPUT").to_dict().keys())
    assert "slots" not in submit_keys
    for cid in ("W295-C07", "W295-C16", "W295-C17"):
        assert exp[cid]["required_fields"] == submit_keys

    status_wait_keys = sorted(StatusResult("t", 1, "WAITING_INPUT", "p", 1000, (7,)).to_dict().keys())
    assert "remaining_ms" in status_wait_keys
    assert "expires_in_s" not in status_wait_keys
    assert exp["W295-C09"]["required_fields"] == status_wait_keys
    assert exp["W295-C20"]["required_fields"] == status_wait_keys

    resumed_keys = sorted(ResumedResult("t", 1, "DONE", (1, 6)).to_dict().keys())
    assert exp["W295-C10"]["required_fields"] == resumed_keys

    audit_resumed_keys = sorted(AuditResumedResult("t", 1, "DONE", "keep_pending", (7,)).to_dict().keys())
    assert exp["W295-C21"]["required_fields"] == audit_resumed_keys

    terminal_keys = sorted(TerminalResult("t", 1, "EXPIRED").to_dict().keys())
    assert exp["W295-C34"]["required_fields"] == terminal_keys

    released_keys = sorted(ReleasedResult(True).to_dict().keys())
    assert exp["W295-C13"]["required_fields"] == released_keys
    assert exp["W295-C24"]["required_fields"] == released_keys


def test_w29_52_input_gold_separation_and_zero_sentinels():
    mod = _load_checker()
    sha, cases_doc, expected_doc = _load_docs()
    assert expected_doc["cases_sha256"] == sha
    assert mod._contains_forbidden_keys(cases_doc, mod.FORBIDDEN_IN_CASES_KEYS) == []

    # All declared sentinels must actually appear inside case inputs
    all_inputs = json.dumps([c["input"] for c in cases_doc["cases"]], ensure_ascii=False)
    for sentinel in cases_doc["synthetic_sentinels"].values():
        assert sentinel in all_inputs

    # Zero sentinels / raw hex values / hex32-64 patterns inside oracle outputs
    for sec in ("expected_by_case", "observed_by_case"):
        blob = json.dumps(expected_doc[sec], ensure_ascii=False)
        for sentinel in cases_doc["synthetic_sentinels"].values():
            assert sentinel not in blob
        for hx in cases_doc["sample_raw_hex"].values():
            assert hx not in blob
        assert mod.HEX_LEAK_RE.search(blob) is None


def test_w29_52_live_create_app_full_lifecycle_parity():
    import pytest
    from fastapi.testclient import TestClient
    from app.agent.tasks.audit import probe_audit_runtime
    from app.core.config import ConfigError, RuntimeConfig
    from app.main import create_app

    token = "test-w295-parity-token"
    runtime_ok = probe_audit_runtime()
    _, _, expected_doc = _load_docs()
    obs = expected_doc["observed_baseline"]
    exp = expected_doc["expected_by_case"]

    def _cfg(d: Path) -> RuntimeConfig:
        d.mkdir(parents=True, exist_ok=True)
        return RuntimeConfig(
            host="127.0.0.1",
            port=0,
            auth_token=token,
            data_dir=d,
            runtime_profile="development",
            log_file_enabled=False,
        )

    def _hdr(sess: str | None = None, gen: int | None = None) -> dict[str, str]:
        h = {"X-MC-Token": token}
        if sess is not None:
            h["X-MC-Agent-Session"] = sess
        if gen is not None:
            h["X-MC-Agent-Generation"] = str(gen)
        return h

    with tempfile.TemporaryDirectory(prefix="w295-parity-") as td:
        root = Path(td)

        # 1. ordinary
        with TestClient(create_app(_cfg(root / "ord"))) as c:
            r = c.get("/api/v1/agent/capabilities", headers=_hdr())
            assert r.status_code == obs["ordinary"]["status"] == 404
            assert sorted(r.json().keys()) == obs["ordinary"]["keys"]

        # 2. w28_only
        with TestClient(create_app(_cfg(root / "w28"), w28_agent_enabled=True, w29_audit_enabled=False)) as c:
            r = c.get("/api/v1/agent/capabilities", headers=_hdr())
            if runtime_ok:
                assert r.status_code == 200
                assert sorted(r.json().keys()) == exp["W295-C02"]["required_fields"]
                assert r.json()["version"] == "w28.1"
                assert r.headers.get("cache-control") == "no-store"
            else:
                assert r.status_code == 503
                assert r.json()["error"]["code"] == "AGENT_UNAVAILABLE"

            r_aud = c.post(
                "/api/v1/agent/tasks",
                headers=_hdr(secrets.token_hex(16)),
                json={
                    "request_id": secrets.token_hex(16),
                    "kind": "audit",
                    "generation": 1,
                    "scope": {
                        "kb_id": "kb_x",
                        "old_doc": {"doc_id": "d1", "version": "v1"},
                        "meeting": {"meeting_id": "m1", "offset": 0},
                        "new_doc": {"doc_id": "d2", "version": "v3"},
                    },
                    "snapshot": "2" * 64,
                },
            )
            assert r_aud.status_code == 404
            assert r_aud.json()["error"]["code"] == "NOT_FOUND"

        # 3. w29_candidate (+ full 7-operation audit lifecycle when langgraph available)
        app_w29 = create_app(_cfg(root / "w29"), w28_agent_enabled=True, w29_audit_enabled=True)
        mat, _rows = _seed_synthetic_w29_db(app_w29)
        snap_v3 = mat["comparisons"]["v1_vs_v3"]["snapshot_sha256"]
        sess_a = secrets.token_hex(16)
        sess_b = secrets.token_hex(16)

        with TestClient(app_w29) as c:
            r_unauth = c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": "invalid"})
            assert r_unauth.status_code == 401
            assert r_unauth.json()["error"]["code"] == "UNAUTHORIZED"
            assert r_unauth.headers.get("cache-control") == "no-store"

            r_caps = c.get("/api/v1/agent/capabilities", headers=_hdr())
            if not runtime_ok:
                assert r_caps.status_code == 503
                assert r_caps.json()["error"]["code"] == "AGENT_UNAVAILABLE"
            else:
                assert r_caps.status_code == 200
                assert sorted(r_caps.json().keys()) == exp["W295-C03"]["required_fields"]
                assert r_caps.json()["version"] == "w29.1"
                assert r_caps.json()["audit"] is True
                assert r_caps.headers.get("cache-control") == "no-store"

                # POST /tasks -> 201 RUNNING with exact CreateTaskResult keys
                created = c.post(
                    "/api/v1/agent/tasks",
                    headers=_hdr(sess_a),
                    json={
                        "request_id": secrets.token_hex(16),
                        "kind": "audit",
                        "generation": 1,
                        "scope": {
                            "kb_id": mat["kb"]["kb_id"],
                            "old_doc": {"doc_id": "doc_w29_v1", "version": "v1"},
                            "meeting": {"meeting_id": mat["meeting"]["meeting_id"], "offset": 0},
                            "new_doc": {"doc_id": "doc_w29_v3", "version": "v3"},
                        },
                        "snapshot": snap_v3,
                    },
                )
                assert created.status_code == 201, created.text
                c_body = created.json()
                assert sorted(c_body.keys()) == exp["W295-C15"]["required_fields"]
                assert c_body["state"] == "RUNNING"
                task_id = c_body["task_id"]

                # Empty audit candidates -> 422 VALIDATION_ERROR
                empty_sub = c.post(
                    f"/api/v1/agent/tasks/{task_id}/candidates",
                    headers=_hdr(sess_a),
                    json={"generation": 1, "snapshot": snap_v3, "items": []},
                )
                assert empty_sub.status_code == 422
                assert empty_sub.json()["error"]["code"] == "VALIDATION_ERROR"

                # Cross-session GET -> 404 NOT_FOUND
                x_get = c.get(f"/api/v1/agent/tasks/{task_id}", headers=_hdr(sess_b, 1))
                assert x_get.status_code == 404
                assert x_get.json()["error"]["code"] == "NOT_FOUND"

                # Submit 7 items (slot 7 insufficient) -> 200 WAITING_INPUT WITHOUT slots field
                items = [
                    {
                        "slot": i,
                        "verdict": "verified" if i < 7 else "insufficient",
                        "dimensions": ["subject", "action", "condition", "metric", "polarity", "sequence"] if i < 7 else ["subject", "action"],
                        "old_refs": [{"doc_id": "doc_w29_v1", "chunk_id": "chk_v1_01"}],
                        "meeting_refs": [{"row": 2, "utterance_id": "utt_w29_03"}],
                        "new_refs": [{"doc_id": "doc_w29_v3", "chunk_id": "chk_v3_01"}],
                        "weak_clue_count": 0,
                        "gap_codes": [] if i < 7 else ["missing_scope_subject"],
                    }
                    for i in range(1, 8)
                ]
                sub = c.post(
                    f"/api/v1/agent/tasks/{task_id}/candidates",
                    headers=_hdr(sess_a),
                    json={"generation": 1, "snapshot": snap_v3, "items": items},
                )
                assert sub.status_code == 200, sub.text
                assert sorted(sub.json().keys()) == exp["W295-C16"]["required_fields"]
                assert sub.json()["state"] == "WAITING_INPUT"
                assert "slots" not in sub.json()

                # GET /tasks/{id} -> 200 WAITING_INPUT with remaining_ms and slots=[7]
                st = c.get(f"/api/v1/agent/tasks/{task_id}", headers=_hdr(sess_a, 1))
                assert st.status_code == 200, st.text
                st_body = st.json()
                assert sorted(st_body.keys()) == exp["W295-C20"]["required_fields"]
                assert st_body["state"] == "WAITING_INPUT"
                assert st_body["slots"] == [7]
                assert isinstance(st_body["remaining_ms"], int) and st_body["remaining_ms"] > 0

                # POST /tasks/{id}/resume (keep_pending) -> 200 DONE pending_slots=[7]
                res = c.post(
                    f"/api/v1/agent/tasks/{task_id}/resume",
                    headers=_hdr(sess_a),
                    json={
                        "generation": 1,
                        "snapshot": snap_v3,
                        "pause_id": st_body["pause_id"],
                        "action": "keep_pending",
                    },
                )
                assert res.status_code == 200, res.text
                r_body = res.json()
                assert sorted(r_body.keys()) == exp["W295-C21"]["required_fields"]
                assert r_body["state"] == "DONE"
                assert r_body["action"] == "keep_pending"
                assert r_body["pending_slots"] == [7]

                # POST /tasks/{id}/cancel on terminal -> 200 DONE (preserves terminal state)
                can = c.post(
                    f"/api/v1/agent/tasks/{task_id}/cancel",
                    headers=_hdr(sess_a),
                    json={"generation": 1},
                )
                assert can.status_code == 200, can.text
                assert can.json()["state"] == "DONE"

                # DELETE /tasks/{id} -> 200 {"released": true}
                dele = c.delete(f"/api/v1/agent/tasks/{task_id}", headers=_hdr(sess_a, 1))
                assert dele.status_code == 200, dele.text
                assert sorted(dele.json().keys()) == exp["W295-C24"]["required_fields"]
                assert dele.json()["released"] is True

        # 4. j4_isolated mutual exclusion
        with pytest.raises(ConfigError):
            create_app(_cfg(root / "j4-candidate-w28"), candidate=True, w28_agent_enabled=True)
        with pytest.raises(ConfigError):
            create_app(_cfg(root / "j4-candidate-w29"), candidate=True, w28_agent_enabled=True, w29_audit_enabled=True)
