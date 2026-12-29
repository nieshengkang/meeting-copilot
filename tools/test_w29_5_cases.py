"""Pytest suite for Wave 29.5 Batch I contract cases & oracle (M29-QA-501).

Covers:
- W29-52-01: 7 operations for both prepare & audit, 4 build modes, missing-op mutations rejected.
- W29-52-02: Baseline vs expected separation, 409 subcode swap & deleted state field rejected.
- W29-52-03: slot 7->6, keep_pending->confirmed, double resume, wait ticket renewal rejected; gold isolated.
- W29-52-04: session/ticket alias swaps & synthetic sentinel leaks rejected; zero secrets in oracle.
- Live `create_app` baseline parity across `ordinary`, `w28_only`, `w29_candidate`, `j4_isolated`
  (cleanly asserts fail-closed 503 when optional `langgraph` is absent).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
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


def _load_checker():
    spec = importlib.util.spec_from_file_location("w29_5_check_cases", str(CHECKER_PATH))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["w29_5_check_cases"] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_docs():
    sha = hashlib.sha256(CASES_PATH.read_bytes()).hexdigest()
    cases_doc = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    expected_doc = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    return sha, cases_doc, expected_doc


def test_w29_52_01_02_03_04_baseline_and_13_mutations():
    mod = _load_checker()
    sha, cases_doc, expected_doc = _load_docs()

    verdict = mod.validate_cases_and_expected(
        cases_doc,
        expected_doc,
        cases_sha256=sha,
        repo_root=REPO_ROOT,
    )
    assert verdict["ok"] is True, verdict["errors"]
    assert verdict["summary"]["total_cases"] == 35
    assert verdict["summary"]["expected_entries"] == 35
    assert verdict["summary"]["prepare_ops"] == 6
    assert verdict["summary"]["audit_ops"] == 6

    muts = mod.run_mutations(
        cases_doc,
        expected_doc,
        cases_sha256=sha,
        repo_root=REPO_ROOT,
    )
    assert muts["ok"] is True, muts
    assert muts["detected"] == 13
    assert muts["total"] == 13


def test_w29_52_input_gold_separation_and_zero_sentinels():
    sha, cases_doc, expected_doc = _load_docs()
    assert expected_doc["cases_sha256"] == sha
    assert expected_doc["synthetic_only"] is True
    assert expected_doc["not_b3_holdout"] is True
    assert expected_doc["real_user_data_linkage"] == "NONE"

    # Zero expected verdict keys inside cases.json
    mod = _load_checker()
    assert mod._contains_forbidden_keys(cases_doc, mod.FORBIDDEN_IN_CASES_KEYS) == []

    # Zero raw synthetic sentinels inside expected.json
    blob = json.dumps(expected_doc, ensure_ascii=False)
    for sentinel in cases_doc["synthetic_sentinels"].values():
        assert sentinel not in blob


def test_w29_52_live_create_app_baseline_parity():
    import pytest
    from fastapi.testclient import TestClient
    from app.agent.tasks.audit import probe_audit_runtime
    from app.core.config import ConfigError, RuntimeConfig
    from app.main import create_app

    token = "test-w295-parity-token"
    runtime_ok = probe_audit_runtime()
    _, _, expected_doc = _load_docs()
    obs = expected_doc["observed_baseline"]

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

    with tempfile.TemporaryDirectory(prefix="w295-parity-") as td:
        root = Path(td)

        # 1. ordinary
        with TestClient(create_app(_cfg(root / "ord"))) as c:
            r = c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
            assert r.status_code == obs["ordinary"]["status"] == 404

        # 2. w28_only
        with TestClient(create_app(_cfg(root / "w28"), w28_agent_enabled=True, w29_audit_enabled=False)) as c:
            r = c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
            if runtime_ok:
                assert r.status_code == obs["w28_only"]["caps_status"] == 200
                assert sorted(r.json().keys()) == obs["w28_only"]["caps_keys"]
                assert r.json()["version"] == "w28.1"
                assert r.headers.get("cache-control") == "no-store"
            else:
                assert r.status_code == 503
                assert r.json()["error"]["code"] == "AGENT_UNAVAILABLE"

            r_aud = c.post(
                "/api/v1/agent/tasks",
                headers={"X-MC-Token": token, "X-MC-Agent-Session": "0" * 32},
                json={
                    "request_id": "1" * 32,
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
            assert r_aud.status_code == obs["w28_only"]["audit_create_status"] == 404

        # 3. w29_candidate
        with TestClient(create_app(_cfg(root / "w29"), w28_agent_enabled=True, w29_audit_enabled=True)) as c:
            r_unauth = c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": "invalid"})
            assert r_unauth.status_code == obs["w29_candidate"]["unauth_status"] == 401
            r = c.get("/api/v1/agent/capabilities", headers={"X-MC-Token": token})
            if runtime_ok:
                assert r.status_code == obs["w29_candidate"]["caps_status"] == 200
                assert sorted(r.json().keys()) == obs["w29_candidate"]["caps_keys"]
                assert r.json()["version"] == "w29.1"
                assert r.json()["audit"] is True
                assert r.headers.get("cache-control") == "no-store"
            else:
                assert r.status_code == 503
                assert r.json()["error"]["code"] == "AGENT_UNAVAILABLE"

        # 4. j4_isolated mutual exclusion
        with pytest.raises(ConfigError):
            create_app(_cfg(root / "j4-candidate-w28"), candidate=True, w28_agent_enabled=True)
        with pytest.raises(ConfigError):
            create_app(_cfg(root / "j4-candidate-w29"), candidate=True, w28_agent_enabled=True, w29_audit_enabled=True)
