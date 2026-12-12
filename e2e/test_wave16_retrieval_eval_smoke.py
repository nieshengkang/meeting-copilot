"""Wave 16 retrieval evaluation smoke test (M16-QA-001).

Runs ``tools/eval/retrieval_eval.py --embedding mock`` as a subprocess against a
throwaway data directory and asserts the harness produces a well-formed report.

Anti-Fake scope:
- Mock Embedding only (``is_mock=true``, deterministic 64-dim n-gram hash projection).
  Real cloud Embedding / LLM / ASR keys are NOT_EXECUTED.
- The harness drives the real FastAPI application in-process; this smoke test does
  not start the packaged desktop app or touch real audio hardware.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
EVAL_SCRIPT = REPO_ROOT / "tools" / "eval" / "retrieval_eval.py"

pytestmark = pytest.mark.skipif(
    not EVAL_SCRIPT.is_file(),
    reason="tools/eval/retrieval_eval.py not present in this branch yet",
)


def _clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("MC_EVAL_")}
    # Deterministic child stdout encoding regardless of the host console code page.
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def test_wave16_retrieval_eval_mock_end_to_end(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    proc = subprocess.run(
        [sys.executable, str(EVAL_SCRIPT), "--embedding", "mock", "--out-dir", str(out_dir)],
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        check=False,
    )
    assert proc.returncode == 0, f"eval failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
    assert "[eval] reports written" in proc.stdout

    report_path = out_dir / "report.json"
    markdown_path = out_dir / "report.md"
    assert report_path.is_file(), "report.json missing"
    assert markdown_path.is_file(), "report.md missing"
    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert report["embedding"]["mode"] == "mock"
    assert report["embedding"]["is_mock"] is True
    assert report["embedding"]["provider"] == "mock"

    corpus = report["corpus"]
    assert corpus["document_count"] >= 12
    assert corpus["chunk_count"] >= corpus["document_count"]
    assert all(doc["is_mock"] is True for doc in corpus["documents"])

    golden = report["golden_set"]
    assert 30 <= golden["total"] <= 60
    assert set(golden["by_type"]) == {"single_hop", "multi_hop", "no_hit"}
    assert all(count > 0 for count in golden["by_type"].values())

    details = report["details"]
    assert len(details) == golden["total"]
    no_hit_details = [d for d in details if d["type"] == "no_hit"]
    answerable = [d for d in details if d["type"] != "no_hit"]
    assert len(no_hit_details) == golden["by_type"]["no_hit"]
    assert all(d["expected"] == [] for d in no_hit_details)
    assert all(len(d["expected"]) >= 1 for d in answerable)

    for view in ("raw", "explain"):
        metrics = report["views"][view]["answerable"]
        assert metrics["count"] == len(answerable)
        for key in ("recall@1", "recall@3", "recall@5", "hit_rate@1", "hit_rate@3", "hit_rate@5", "mrr", "citation_coverage"):
            assert 0.0 <= metrics[key] <= 1.0, f"{view}.{key}={metrics[key]}"
        assert report["views"][view]["no_hit"]["count"] == len(no_hit_details)

    # Wave 17 (review H3): the no_hit summary is split by query style (short / transcript).
    by_style = report["views"]["explain"]["no_hit"].get("by_style", {})
    assert set(by_style) <= {"short", "transcript"}, by_style
    assert sum(section["count"] for section in by_style.values()) == len(no_hit_details)
    for section in by_style.values():
        assert 0.0 <= section["explain_leak_rate"] <= 1.0

    # no_hit class must never contribute to recall / MRR denominators.
    assert report["views"]["raw"]["answerable"]["count"] == golden["total"] - golden["by_type"]["no_hit"]

    markdown = markdown_path.read_text(encoding="utf-8")
    assert "Anti-Fake" in markdown
    assert "recall@5" in markdown


def test_wave16_retrieval_eval_rejects_openai_without_env(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(EVAL_SCRIPT),
            "--embedding",
            "openai",
            "--out-dir",
            str(tmp_path / "out"),
        ],
        cwd=str(REPO_ROOT),
        env=_clean_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert proc.returncode == 2, f"expected config error, got {proc.returncode}:\n{proc.stdout}\n{proc.stderr}"
    assert "MC_EVAL_EMBEDDING_API_KEY" in proc.stderr
    assert not (tmp_path / "out" / "report.json").exists()
