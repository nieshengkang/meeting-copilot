"""Self-contained Meeting Copilot AI R&D Panorama generator (zero external skill dependencies)."""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parent
DEFAULT_TEMPLATE_DIR = DEFAULT_ROOT / "docs" / "diagram" / "canvas"
ZONE = timezone(timedelta(hours=8))
CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SECRET_RES = [
    re.compile(r"(?i)\b(?:sk|pk|ak|rk)-[A-Za-z0-9_\-]{12,}\b"),
    re.compile(r"(?i)\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKID[A-Za-z0-9]{12,}\b"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|secret|password|passwd|access[_-]?token|auth[_-]?token|token)\s*[:=]\s*[\"']?)([^\s\"',;&)]{6,})"),
    re.compile(r"https?://[^/\s:@]+:[^/\s@]+@"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{6,}\b"),
]
TEXT_EXTS = {
    ".md", ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json",
    ".yaml", ".yml", ".toml", ".css", ".html", ".svg", ".csv", ".ps1",
    ".cmd", ".bat", ".txt", ".spec", ".cfg", ".ini", ".sh",
}
KIND_MAP = {
    ".md": "文档", ".py": "后端/脚本", ".ts": "前端/TS", ".tsx": "界面组件",
    ".js": "脚本", ".jsx": "界面组件", ".css": "样式", ".html": "页面",
    ".svg": "矢量图标", ".png": "截图/图标", ".webp": "图片", ".jpg": "图片",
    ".jpeg": "图片", ".json": "配置/数据", ".yaml": "配置", ".yml": "工作流/配置",
    ".csv": "台账/表格", ".ps1": "运维脚本", ".cmd": "启动器", ".bat": "启动器",
    ".toml": "配置", ".spec": "打包配置", ".txt": "文本",
}
TASK_STATUS_LABELS = {
    "DONE": "已完成", "REVIEW": "评审中", "IN_REVIEW": "评审中",
    "PLANNING_REVIEW": "规划评审", "IN_PROGRESS": "进行中", "READY": "可开工",
    "BLOCKED": "受阻", "BACKLOG": "待排期", "CANDIDATE": "候选待排",
    "SUPERSEDED": "已替代",
}
STATUS_META = {
    "ALL": {"label": "全部", "icon": "◈", "color": "#2563eb", "bg": "#eff6ff"},
    "DONE": {"label": "已完成", "icon": "✓", "color": "#0d9488", "bg": "#e6f8f5"},
    "REVIEW": {"label": "评审中", "icon": "◎", "color": "#7c3aed", "bg": "#f3eeff"},
    "IN_PROGRESS": {"label": "进行中", "icon": "▸", "color": "#0284c7", "bg": "#e0f2fe"},
    "READY": {"label": "可开工", "icon": "◆", "color": "#2563eb", "bg": "#eff6ff"},
    "BLOCKED": {"label": "受阻", "icon": "⚠", "color": "#d97706", "bg": "#fff7ed"},
    "BACKLOG": {"label": "待排期", "icon": "○", "color": "#64748b", "bg": "#f1f5f9"},
    "SUPERSEDED": {"label": "已替代", "icon": "⇄", "color": "#94a3b8", "bg": "#f1f5f9"},
}
STATUS_ORDER = ["DONE", "REVIEW", "IN_PROGRESS", "READY", "BLOCKED", "BACKLOG", "SUPERSEDED"]
STATUS_ALIAS = {"IN_REVIEW": "REVIEW", "PLANNING_REVIEW": "REVIEW", "CANDIDATE": "BACKLOG"}


def clean(text: str) -> str:
    s = str(text or "")
    for pat in SECRET_RES:
        if pat.groups >= 2:
            s = pat.sub(r"\1***", s)
        elif pat.groups == 1:
            s = pat.sub(r"\1***", s)
        else:
            s = pat.sub("***", s)
    return s


def now_bj() -> str:
    return datetime.now(ZONE).strftime("%Y-%m-%d %H:%M:%S")


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".canvas-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        for attempt in range(8):
            try:
                tmp_path.replace(path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(min(0.05 * 2**attempt, 0.8))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def run_git(repo: Path, *args: str, timeout: int = 90) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"}
    out = subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.hooksPath=NUL", *args],
        cwd=str(repo),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=True,
        creationflags=CREATION_FLAGS,
    )
    return out.stdout.decode("utf-8", errors="replace").rstrip("\r\n")


def sha256_file(path: Path) -> str:
    ext = path.suffix.lower()
    raw = path.read_bytes()
    if ext in TEXT_EXTS:
        # Normalize CRLF/CR to LF so Windows checkout vs git archive never causes false drift.
        raw = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(raw).hexdigest()


def load_config(template_dir: Path) -> dict[str, Any]:
    cfg_path = template_dir / "project-config.json"
    if not cfg_path.is_file():
        raise FileNotFoundError(f"缺少配置文件：{cfg_path}")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def load_baseline(template_dir: Path) -> dict[str, str]:
    bp = template_dir / "evidence-baseline.json"
    if not bp.is_file():
        return {}
    try:
        data = json.loads(bp.read_text(encoding="utf-8"))
        return data.get("hashes", {}) if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def is_excluded(rel_path: str, exclude_res: list[re.Pattern[str]]) -> bool:
    return any(p.search(rel_path) for p in exclude_res)


def classify_stage(rel_path: str, stage_defs: list[dict[str, Any]]) -> int:
    for idx, sd in enumerate(stage_defs):
        for pat in sd.get("compiled", []):
            if pat.search(rel_path):
                return idx + 1
    return len(stage_defs)


def infer_kind(rel_path: str, ext: str) -> str:
    if rel_path.startswith("docs/00-ssot/"):
        return "基线"
    if rel_path.startswith("docs/01-prd/"):
        return "PRD/裁决"
    if rel_path.startswith("docs/04-api/"):
        return "契约"
    if rel_path.startswith("docs/03-database/"):
        return "数据库"
    if rel_path.startswith("planning/ccr/"):
        return "CCR"
    if rel_path.startswith("planning/progress/"):
        if re.search(r"RELEASE_NOTES", rel_path, re.I):
            return "交付"
        if re.search(r"(ACCEPTANCE|REPORT|CHECK|VERIFICATION|E2E-REPORT|CLOSEOUT|SPIKE)", rel_path, re.I):
            return "验收证据"
        if ext in (".png", ".webp", ".jpg", ".jpeg"):
            return "截图"
        return "过程资料"
    if rel_path.startswith("frontend/src/assets/"):
        return "素材"
    if rel_path.startswith("backend/tests/") or rel_path.startswith("frontend/tests/") or rel_path.startswith("e2e/"):
        return "测试"
    if rel_path.startswith("frontend/electron/"):
        return "桌面壳层"
    if rel_path.startswith("backend/app/api/"):
        return "接口层"
    if rel_path.startswith("backend/app/domain/"):
        return "领域逻辑"
    if rel_path.startswith("backend/app/providers/"):
        return "AI/设备适配"
    if rel_path.startswith("backend/app/storage/"):
        return "存储层"
    if rel_path.startswith("backend/app/mcp/"):
        return "MCP"
    if rel_path.startswith("design-system/"):
        return "概念稿"
    if rel_path.startswith(".github/workflows/"):
        return "CI 配置"
    return KIND_MAP.get(ext, "文件")


def extract_title_desc(file_path: Path, rel_path: str, kind: str) -> tuple[str, str, tuple[str, int, str]]:
    name = file_path.name
    ext = file_path.suffix.lower()
    ev = (rel_path, 1, name)
    if ext not in TEXT_EXTS or file_path.stat().st_size > 400_000:
        return name, f"{kind} · {rel_path}", ev
    try:
        raw = file_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return name, f"{kind} · {rel_path}", ev
    lines = raw.splitlines()
    title = ""
    desc = ""
    if ext == ".md":
        for idx, line in enumerate(lines[:40], 1):
            st = line.strip()
            if st.startswith("# "):
                title = clean(st[2:].strip())[:48]
                ev = (rel_path, idx, clean(st)[:100])
                continue
            if title and st and not st.startswith(("#", ">", "|", "-", "*", "`", "!")):
                desc = clean(re.sub(r"[*_`]", "", st))[:110]
                break
        if not title:
            title = file_path.stem
        if not desc:
            desc = f"{kind} · 点击查看原文"
    elif ext == ".py":
        m = re.match(r'^\s*(?:"""|\'\'\')(.+?)(?:"""|\'\'\')', raw, re.S)
        if m:
            first = m.group(1).strip().splitlines()[0].strip()
            title = clean(first)[:48]
            desc = f"Python 模块：{clean(m.group(1).strip().replace(chr(10), ' '))[:95]}"
            ev = (rel_path, 1, clean(first)[:100])
        else:
            title = name
            desc = f"{kind}模块（{rel_path}）"
    elif ext in (".ts", ".tsx", ".js", ".jsx"):
        m = re.search(r"export\s+(?:default\s+)?(?:function|class|const)\s+([A-Za-z0-9_]+)", raw)
        title = m.group(1) if m else name
        desc = f"{kind} · {rel_path}"
        if m:
            ev = (rel_path, raw[:m.start()].count("\n") + 1, clean(m.group(0))[:80])
    elif ext in (".yml", ".yaml"):
        m = re.search(r"^name:\s*(.+)$", raw, re.M)
        title = clean(m.group(1).strip()) if m else name
        desc = f"{kind} · {rel_path}"
    else:
        title = name
        desc = f"{kind} · {rel_path}"
    return clean(title) or name, clean(desc) or f"{kind}", ev


def inventory(root: Path, cfg: dict[str, Any]) -> list[Path]:
    # Local scans must not traverse ignored environments, snapshot trees or release packages.
    exclude = [re.compile(p, re.I) for p in cfg.get("excludePatterns", [])]
    if (root / ".git").exists():
        names = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
        paths = (root / name for name in sorted(set(names)) if name)
    else:
        paths = sorted(root.rglob("*"))
    resolved = root.resolve()
    safe_dirs = {}
    files = []
    for fp in paths:
        if is_excluded(fp.relative_to(root).as_posix(), exclude) or not fp.is_file() or fp.is_symlink():
            continue
        if fp.parent not in safe_dirs:
            safe_dirs[fp.parent] = fp.parent.resolve().is_relative_to(resolved)
        if safe_dirs[fp.parent]:
            files.append(fp)
    return files


def scan_files(
    source_root: Path,
    cfg: dict[str, Any],
    dirty_paths: set[str],
) -> tuple[list[dict[str, Any]], list[list[Any]], dict[str, int]]:
    stage_defs = []
    for sd in cfg.get("workflowStages", []):
        stage_defs.append({**sd, "compiled": [re.compile(p, re.I) for p in sd.get("patterns", [])]})

    aliases = cfg.get("aliases", {})
    files: list[dict[str, Any]] = []
    path_to_idx: dict[str, int] = {}

    all_paths = inventory(source_root, cfg)
    for fp in all_paths:
        if not fp.is_file():
            continue
        rel = fp.relative_to(source_root).as_posix()
        st = fp.stat()
        ext = fp.suffix.lower()
        stage_i = classify_stage(rel, stage_defs)
        kind = infer_kind(rel, ext)
        title, desc, ev = extract_title_desc(fp, rel, kind)
        if rel in aliases:
            title = aliases[rel]
        mtime = datetime.fromtimestamp(st.st_mtime, ZONE).strftime("%Y-%m-%d %H:%M:%S")
        idx = len(files)
        path_to_idx[rel] = idx
        files.append({
            "i": stage_i,
            "t": title,
            "d": desc,
            "k": kind,
            "path": rel,
            "size": st.st_size,
            "local": rel in dirty_paths,
            "modified": mtime,
            "ev": list(ev),
        })

    # Extract lightweight direct links (markdown links + python/ts imports + CI refs)
    links: list[list[Any]] = []
    seen_edges: set[tuple[int, int, str]] = set()
    md_link_re = re.compile(r"\[[^\]]+\]\(([^)#?\s]+)(?:[?#][^)]*)?\)")
    py_imp_re = re.compile(r"^\s*(?:from|import)\s+(app\.[A-Za-z0-9_.]+)", re.M)
    ts_imp_re = re.compile(r"""from\s+['"](\.[^'"]+)['"]""")
    ci_ref_re = re.compile(r"((?:backend|frontend|tools|e2e|scripts|docs|planning)/[A-Za-z0-9_./\-]+\.[A-Za-z0-9]+)")

    def add_link(a: int, b: int, label: str, ev: list[Any]) -> None:
        if a == b or len(links) >= 120000:
            return
        key = (a, b, label)
        if key in seen_edges:
            return
        seen_edges.add(key)
        links.append([a, b, label, ev])

    for idx, f in enumerate(files):
        rel = f["path"]
        ext = Path(rel).suffix.lower()
        if ext not in (".md", ".py", ".ts", ".tsx", ".yml", ".yaml") or f["size"] > 220_000:
            continue
        try:
            text = (source_root / rel).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        parent = Path(rel).parent
        if ext == ".md":
            for m in md_link_re.finditer(text):
                target = m.group(1)
                if re.match(r"^(https?:|mailto:|file:|#)", target, re.I):
                    continue
                norm = os.path.normpath((parent / target).as_posix()).replace("\\", "/")
                if norm in path_to_idx:
                    line_no = text[:m.start()].count("\n") + 1
                    add_link(idx, path_to_idx[norm], "文档引用", [rel, line_no, clean(m.group(0))[:90]])
        elif ext == ".py":
            for m in re.finditer(r"^\s*from\s+(\.+)([\w.]*)\s+import\s+(\w+)", text, re.M):
                base = parent
                for _ in m[1][1:]:
                    base = base.parent
                module = base / m[2].replace(".", "/")
                for name in (module / m[3], module, module / "__init__"):
                    cand = name.as_posix() + ".py"
                    if cand in path_to_idx:
                        add_link(idx, path_to_idx[cand], "代码依赖", [rel, text[:m.start()].count("\n")+1, clean(m[0].strip())[:90]])
                        break
            for m in py_imp_re.finditer(text):
                mod = m.group(1).replace(".", "/")
                for cand in (f"backend/{mod}.py", f"backend/{mod}/__init__.py"):
                    if cand in path_to_idx:
                        line_no = text[:m.start()].count("\n") + 1
                        add_link(idx, path_to_idx[cand], "代码依赖", [rel, line_no, clean(m.group(0).strip())[:90]])
                        break
        elif ext in (".ts", ".tsx"):
            for m in ts_imp_re.finditer(text):
                base = os.path.normpath((parent / m.group(1)).as_posix()).replace("\\", "/")
                for cand in (base, base + ".ts", base + ".tsx", base + "/index.ts", base + "/index.tsx"):
                    if cand in path_to_idx:
                        line_no = text[:m.start()].count("\n") + 1
                        add_link(idx, path_to_idx[cand], "模块引用", [rel, line_no, clean(m.group(0))[:90]])
                        break
        elif ext in (".yml", ".yaml") and rel.startswith(".github/workflows/"):
            for m in ci_ref_re.finditer(text):
                cand = m.group(1)
                if cand in path_to_idx:
                    line_no = text[:m.start()].count("\n") + 1
                    add_link(idx, path_to_idx[cand], "CI 引用", [rel, line_no, clean(m.group(0))[:90]])

    return files, links, path_to_idx


def parse_work_state(source_root: Path) -> tuple[dict[str, str], str]:
    ws_path = source_root / "WORK_STATE.md"
    if not ws_path.is_file():
        return {}, ""
    text = ws_path.read_text(encoding="utf-8", errors="ignore")
    state: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*-\s*\*\*([A-Z0-9_]+)\*\*\s*[:：·]\s*(.+)$", line)
        if m and (value := clean(m[2].replace("`", "").strip())):
            state.setdefault(m[1], value)
    return state, text


def version_number(text: str) -> str:
    match = re.search(r"(?<![\d.])v?(\d+\.\d+\.\d+)(?![\d.])", text, re.I)
    return "V" + match[1] if match else ""


def parse_version_phase(state: dict[str, str], tag: str = "", package: str = "") -> tuple[str, str, str]:
    # VERIFIED_BASELINE is historical. A tag identifies a commit, not a published release.
    phase = version_number(package) or version_number(state.get("PROJECT", "")) or version_number(tag) or "DEV"
    cp = state.get("CURRENT_PHASE", "")
    if "PENDING_FINAL_REVIEW" in cp.upper() or "CONTRACT_APPROVED_REVIEW" in cp.upper():
        return phase, "待终审", "REVIEW"
    if "REWORK" in cp.upper() or "IN_PROGRESS" in cp.upper():
        return phase, "研发中", "IN_PROGRESS"
    if "RELEASE_PREP" in cp.upper() or "HOTFIX_PREP" in cp.upper() or "RELEASE_READY" in state.get("CURRENT_STATUS", "").upper():
        return phase, "待发布", "RELEASE_READY"
    if "RELEASED" in cp.upper() or "PRODUCTION" in state.get("CURRENT_STATUS", "").upper():
        return phase, "已发布", "RELEASED"
    return phase, "推进中", "ACTIVE"


GUIDE_FILE = "WAVE_PROMPT_GUIDE.md"


def read_wave_handbook(root: Path) -> dict[str, Any]:
    """Read the local guide once. Do not mix the master prompt with the 14 steps."""
    empty = {"waveMaster": "", "wavePrompts": []}
    path = root / GUIDE_FILE
    if path.is_symlink() or not path.is_file():
        return empty
    try:
        source = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return empty
    sections = re.split(r"^## (\d\d) +([^\n]+)\n", source, flags=re.M)
    intro = re.search(r"^## 总控提示词[ \t]*\n(.*?)(?=^## |\Z)", sections[0], re.M | re.S)
    master = re.search(r"^```text\n(.*?)^```[ \t]*$", intro[1], re.M | re.S) if intro else None
    steps = []
    for number, title, body in zip(sections[1::3], sections[2::3], sections[3::3]):
        output = re.search(r"^\*\*产出\*\* +(.+)$", body, re.M)
        decision = re.search(r"^\*\*决策权\*\* +([^｜\n]+)｜(.+)$", body, re.M)
        prompts = []
        for match in re.finditer(r"(?:^### ([^\n]+)\n\s*)?^```text\n(.*?)^```[ \t]*$", body, re.M | re.S):
            prompts.append({"label": clean(match[1] or "通用提示词"), "text": clean(match[2].strip())})
        if int(number) != len(steps) + 1 or not output or not prompts:
            return empty
        steps.append({
            "title": clean(title.strip()), "output": clean(output[1]), "prompts": prompts,
            "decision": clean(decision[1].strip()) if decision else "",
            "rule": clean(decision[2].strip()) if decision else "",
        })
    if len(steps) != 14:
        return empty
    return {"waveMaster": clean(master[1].strip()) if master else "", "wavePrompts": steps}


def read_wave_prompts(root: Path) -> list[dict[str, Any]]:
    return read_wave_handbook(root)["wavePrompts"]


# This is a reading aid, never an authorization or a new task status. Prefer explicit
# phases over card counts: a Wave can already have all its issues before final review.
WAVE_PHASES = (
    (10, r"PENDING_FINAL_REVIEW|FINAL_REVIEW_PENDING|CONTRACT_APPROVED_REVIEW|待终审|开工前终审"),
    (13, r"AWAITING_START|PENDING_(?:START|EXECUTION|IMPLEMENTATION)(?:_AUTHORIZATION|$)|EXECUTION_READY|待开工授权|确认开工范围"),
    (12, r"WORKER_PROMPTS?|ROLE_PROMPTS?|岗位提示词|任务书生成"),
    (11, r"TASK_BREAKDOWN|ISSUE_(?:SPLIT|PLANNING|CREATION)|FINAL_REVIEW_(?:PASSED|APPROVED)|任务拆解|核查准入|拆解研发|建卡"),
    (10, r"FINAL_REVIEW|终审"),
    (9, r"BASELINE_SYNC|(?:TECH(?:NICAL)?|CONTRACT)_APPROVED|基线同步|文档同步|批准技术"),
    (8, r"TECH(?:NICAL)?_(?:REVIEW|APPROVAL)|CONTRACT_REVIEW|技术审批|技术审签|契约审签"),
    (7, r"PRODUCT_(?:APPROVED|DECIDED)|DECISION_(?:SYNC|REGISTRATION|APPROVED)|登记产品裁决|产品裁决已?登记"),
    (6, r"PRODUCT_(?:DECISION|REVIEW)|PENDING_DECISION|产品裁决|产品决策"),
    (5, r"REWORK|REVISION|RE_REVIEW|整改|复审|修订"),
    (4, r"INDEPENDENT_REVIEW|ADVERSARIAL_REVIEW|PLAN(?:NING)?_REVIEW|独立评审|对抗式评审"),
    (3, r"PLANNING|DRAFT|规划|草案|编制计划"),
    (2, r"SCOP(?:E|ING)|范围确认|确认功能范围"),
    (1, r"DISCOVERY|REQUIREMENTS?|INTAKE|需求分析|原始需求|需求收集"),
    (14, r"IMPLEMENTATION(?:_IN_PROGRESS|_STARTED|$)|EXECUTION_STARTED|PR_OPEN|MERGED|INTEGRATION_REVIEW|CLOSEOUT|开发中|实施中|交给执行"),
    (14, r"(?:^W2_)?WAVE_(?:\d+(?:[._]\d+)?_)?IN_PROGRESS$|(?:DEVELOPMENT|EXECUTION)_IN_PROGRESS"),
)


def wave_number(value: Any) -> int | float | None:
    """Keep integers as integers so JS String(wave) still matches the CSV key."""
    text = str(value).strip()
    if not re.fullmatch(r"\d+(?:[._]\d+)?", text):
        return None
    number = float(text.replace("_", "."))
    if not math.isfinite(number) or number <= 0:
        return None
    return int(number) if number.is_integer() else number


def phase_wave(state: dict[str, str]) -> tuple[str, int | float | None]:
    # W0..W4 are protocol states, not release batch numbers.
    phase = re.split(r"[（(，。；]", state.get("CURRENT_PHASE", "").upper(), maxsplit=1)[0].strip()
    match = re.search(r"(?<![A-Z])WAVE[ _-]*(\d+(?:[._]\d+)?)", phase)
    return phase, wave_number(match[1]) if match else None


def wave_progress(state: dict[str, str], tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Resolve each snapshot independently. Never take a future Wave from NEXT_PHASE."""
    phase, stated = phase_wave(state)
    batches: dict[int | float, list[dict[str, Any]]] = {}
    for task in tasks:
        number = wave_number(task.get("wave"))
        if number is not None and task["status"] not in ("SUPERSEDED", "CANDIDATE"):
            batches.setdefault(number, []).append(task)
    wave = max(batches, default=None)
    if stated is not None:
        if wave is not None and wave > stated:
            # A step or a review request for the older Wave cannot apply to this one.
            phase, state = "", {}
        else:
            wave = stated
    code = re.sub(r"[ -]+", "_", phase)
    active = batches.get(wave, [])
    work = [t for t in active if "-GOV-" not in t["id"]]

    def result(step=None, basis="unknown"):
        return {"wave": wave, "step": step, "basis": basis}

    numbered = re.search(r"STEP[ _-]*0?(1[0-4]|[1-9])(?!\d)|第\s*0?(1[0-4]|[1-9])\s*步", phase)
    if numbered:
        return result(int(numbered[1] or numbered[2]), "phase")
    if stated or re.match(r"W[1-4]_", code):
        for step, pattern in WAVE_PHASES:
            if re.search(pattern, code):
                if not stated and step == 3:
                    return {"wave": None, "step": step, "basis": "phase"}
                return result(step, "phase")
    if work and all(t["status"] == "DONE" for t in active):
        return result(14, "closed")
    if any(t["status"] == "IN_PROGRESS" for t in active) or any(
            t["status"] in ("REVIEW", "IN_REVIEW", "DONE") for t in work):
        return result(14, "ledger")
    # A READY card alone never implies authorization. Only the explicit batch
    # approval recorded by the reconciler can establish a handoff to execution.
    if any(t["status"] == "READY" and any(
            re.match(r"^按批次同步 · DEV-[A-Z0-9]+ 已批准(?:，|$)", detail) for detail in t.get("d", []))
            for t in active):
        return result(14, "approved")
    if any("-GOV-" in t["id"] and t["status"] in ("REVIEW", "IN_REVIEW") for t in active):
        if "终审" in state.get("NEXT_PHASE", ""):
            return result(10, "review")
    if any(t["status"] == "READY" for t in work):
        return result(13, "ready")
    return result()


def wave_attention(state: dict[str, str], progress: dict[str, Any]) -> str:
    """Summarize the immediate handoff, never grant a permission from a phase or READY."""
    step = progress["step"]
    if progress["basis"] == "closed":
        return "closed"
    if not step:
        return "unknown"
    _, stated = phase_wave(state)
    if stated and progress["wave"] and progress["wave"] > stated:
        state = {}
    phase = state.get("CURRENT_PHASE", "").upper()
    code = re.split(r"[（(，。；]", phase, maxsplit=1)[0]
    # Only the first pending action matters. Later clauses often describe locked work.
    upcoming = re.split(r"[；;。\n]|→|然后|之后再|后续", state.get("NEXT_PHASE", ""), maxsplit=1)[0].upper()
    refs = re.findall(r"(?:WAVE[ _-]*|\bM)(\d+(?:[._]\d+)?)(?!\d)", upcoming)
    if refs and progress["wave"] not in {wave_number(ref) for ref in refs}:
        upcoming = ""
    if step == 1:
        return "intake"
    request = r"(?<![无不未])(?:待|提交|提请|需要|须|请|交由)\s*(?:人工\s*CTO|CTO|人工|用户)\s*"
    if re.search(request + r"[^，。；]{0,15}(?:风险|豁免)", upcoming):
        return "human"
    if step == 10:
        # A review request mentioning the eventual CTO sign-off is not a submission.
        checking = r"待[^，。；]{0,15}复审|待独立评审|复审(?:中|未通过|不通过|通过后|通过再)|先[^，。；]{0,8}复审|若(?:复审)?通过"
        if re.search(checking, upcoming):
            return "review"
        if re.search(request + r"(?:进行)?终审", upcoming):
            return "final"
        if re.search(checking, phase):
            return "review"
        if re.search(r"(?:PENDING|AWAITING)_CTO_FINAL_REVIEW|待\s*(?:人工\s*)?CTO\s*终审", phase):
            return "final"
    signal = (upcoming + " " + code) if upcoming else phase
    waiting = re.search(
        request + r"(?:确认|决定|选择|裁决|审批|批准|拍板|授权|审签|终审|验收|豁免)"
        r"|待(?:产品裁决|范围确认|技术审批|技术审签|契约审批)|(?:PENDING|AWAITING)_CTO", signal)
    if step == 13 or re.search(r"待(?:独立)?开工授权|" + request + r"(?:授权|批准)开工", signal):
        if re.search(r"已(?:获准|批准|授权)开工|已批准启动|无需重复授权", signal):
            return "unknown"  # Recorded step and intended handoff disagree.
        return "start"
    if waiting:
        return {2: "scope", 6: "product", 7: "product", 8: "technical", 9: "technical"}.get(step, "human")
    if re.search(r"(?:PENDING|AWAITING)_(?:PRODUCT_)?DECISION", code):
        return "product"
    if re.search(r"(?:PENDING|AWAITING)_(?:TECHNICAL|CONTRACT)_APPROVAL", code):
        return "technical"
    if step in (7, 9, 10) and not re.search(r"APPROVED|DECIDED|REGISTRATION|SYNC|已批准|已裁决|已通过|已审签|已登记", code + " " + upcoming):
        return "unknown"
    return "auto"


@lru_cache(maxsize=1)
def wave_catalog():
    """Use only our sibling reconciler, even under python -I or with a remote tree."""
    spec = importlib.util.spec_from_file_location("wave_catalog", HERE / "wave_catalog.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ledger_rows(raw: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(raw.lstrip("\ufeff")), strict=True)
    if not {"issue_id", "title", "status"}.issubset(reader.fieldnames or []):
        raise ValueError("ledger schema mismatch")
    records = list(reader)
    seen = set()
    for n, row in enumerate(records, 2):
        key = (row.get("issue_id") or "").strip()
        if not key or key in seen or None in row or None in row.values():
            raise ValueError(f"invalid task row {n}")
        seen.add(key)
    return records


def task_locations(root: Path, paths: dict) -> dict[str, tuple[str, int]]:
    """A projected task has no line in the on-disk ledger until its PR lands."""
    locations = {}
    catalog = "planning/ISSUE_CATALOG.csv"
    contracts = sorted(p for p in paths if re.fullmatch(
        r"planning/progress/[\d-]+/wave\d+(?:[._-]\d+)?-contract/TASKS\.csv", p))
    for path in [catalog, *contracts]:
        if path not in paths:
            continue
        field = "issue_id" if path == catalog else "候选 ID"
        with (root / path).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            for row in reader:
                if tid := (row.get(field) or "").strip():
                    locations.setdefault(tid, (path, reader.line_num))
    return locations


def parse_ledger(source_root: Path, reader: list[dict] | None = None,
                 locations: dict[str, tuple[str, int]] | None = None) -> tuple[list[dict], list[dict], list]:
    if reader is None:
        path = source_root / "planning/ISSUE_CATALOG.csv"
        if not path.is_file():
            return [], [], []
        reader = ledger_rows(path.read_text(encoding="utf-8-sig"))
    tasks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    gate_refs: list[str] = []

    for line_no, row in enumerate(reader, 2):
        tid = (row.get("issue_id") or "").strip()
        seen_ids.add(tid)
        status = (row.get("status") or "BACKLOG").strip().upper()
        deps = (row.get("dependencies") or "").strip()
        reqs: list[str] = []
        if deps and deps not in ("无", "-", "None"):
            for token in re.split(r"[\s,;，、/]+", deps):
                tok = re.sub(r"[（(].*$", "", token).strip()
                if not tok or tok in ("无", "-", "按模块验收", "人工CTO安排"):
                    continue
                reqs.append(tok)
                if not re.match(r"^M\d+-(?:BE|FE|QA|UI|UX|OPS|INT)-\d+$", tok, re.I):
                    gate_refs.append(tok)
        src = clean((row.get("source") or "").strip())
        pr_ev = clean((row.get("pr_or_evidence") or "").strip())
        notes = clean((row.get("notes") or "").strip())
        location = locations.get(tid) if locations is not None else ("planning/ISSUE_CATALOG.csv", line_no)
        ev = [[*location, f"{tid} · {clean(row.get('title',''))} · {status}"]] if location else []
        for part in re.split(r"[;\s]+", src):
            if part and (not location or part != location[0]) and (source_root / part).is_file():
                ev.append([part, 1, part])
        tasks.append({
            "id": tid,
            "t": clean((row.get("title") or "").strip()),
            "owner": (row.get("owner_role") or "").strip(),
            "deps": clean(deps),
            "requires": list(dict.fromkeys(reqs)),
            "status": status,
            "label": TASK_STATUS_LABELS.get(status, status),
            "wave": str(wave_number(row.get("wave")) or (row.get("wave") or "").strip()),
            "priority": (row.get("priority") or "").strip(),
            "ev": ev[:4],
            "d": [x for x in (src, pr_ev, notes) if x],
        })

    # Build gates metadata (unique non-task prerequisites)
    open_decisions, open_gate_ids = parse_open_decisions(source_root)
    gates: list[dict[str, Any]] = []
    seen_gates: set[str] = set()
    for gid in gate_refs:
        if gid in seen_gates or gid in seen_ids:
            continue
        seen_gates.add(gid)
        is_open = gid in open_gate_ids
        gates.append({
            "id": gid,
            "t": "待人工裁决" if is_open else ("变更契约" if gid.startswith("CCR-") else "前置依据"),
            "desc": "OPEN · 待裁决" if is_open else "已登记前置",
            "open": is_open,
            "ev": [["planning/OPEN_DECISIONS.md", 1, gid]] if is_open else [["planning/ISSUE_CATALOG.csv", 1, gid]],
        })
    return tasks, gates, open_decisions


def parse_open_decisions(source_root: Path) -> tuple[list[list[Any]], set[str]]:
    blocks: list[list[Any]] = []
    open_ids: set[str] = set()
    od_path = source_root / "planning" / "OPEN_DECISIONS.md"
    if od_path.is_file():
        for line_no, line in enumerate(od_path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if not line.startswith("| OD-"):
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) >= 6 and "OPEN" in cols[5].upper():
                oid = cols[0]
                open_ids.add(oid)
                summary = f"{oid} · {clean(cols[2])[:90]} · {clean(cols[5].replace('*',''))}"
                if len(cols) >= 7 and cols[6]:
                    summary += f" · {clean(cols[6])[:80]}"
                blocks.append(["planning/OPEN_DECISIONS.md", line_no, summary])
    bq_path = source_root / "planning" / "BLOCKED_QUEUE.md"
    if bq_path.is_file():
        for line_no, line in enumerate(bq_path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if not line.startswith("|") or line.startswith("|---") or "任务 / 专题" in line or "暂无" in line:
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if any(cols):
                blocks.append(["planning/BLOCKED_QUEUE.md", line_no, " · ".join(clean(c) for c in cols if c)[:180]])
    return blocks, open_ids


def parse_ci(source_root: Path) -> tuple[list[dict[str, Any]], list[list[Any]]]:
    wf_dir = source_root / ".github" / "workflows"
    nodes: list[dict[str, Any]] = []
    edges: list[list[Any]] = []
    if not wf_dir.is_dir():
        return nodes, edges
    for wf_path in sorted(wf_dir.glob("*.y*ml")):
        rel = wf_path.relative_to(source_root).as_posix()
        raw = wf_path.read_text(encoding="utf-8", errors="ignore")
        lines = raw.splitlines()
        parsed = None
        if yaml is not None:
            try:
                parsed = yaml.safe_load(raw)
            except Exception:
                parsed = None
        if not isinstance(parsed, dict):
            continue
        def find_line(key: str) -> int:
            for idx, ln in enumerate(lines, 1):
                if re.search(rf"^\s*{re.escape(key)}\s*:", ln):
                    return idx
            return 1
        on_cfg = parsed.get("on") or parsed.get(True) or {}
        trig_indices: list[int] = []
        if isinstance(on_cfg, dict):
            for trig, tv in on_cfg.items():
                br = ""
                if isinstance(tv, dict) and tv.get("branches"):
                    br = ", ".join(str(x) for x in tv["branches"])
                trig_indices.append(len(nodes))
                nodes.append({"t": str(trig), "d": br or "默认触发", "on": True, "ev": [[rel, find_line(str(trig)), f"{trig}:"]]})
        jobs = parsed.get("jobs") or {}
        job_idx: dict[str, int] = {}
        for jid, jdata in jobs.items():
            if not isinstance(jdata, dict):
                continue
            ji = len(nodes)
            job_idx[jid] = ji
            runs = str(jdata.get("runs-on") or "")
            cond = str(jdata.get("if") or "").replace("\n", " ")
            desc = runs + (" · 非阻断" if jdata.get("continue-on-error") else "")
            if not desc:
                desc = cond[:48]
            nodes.append({"t": str(jid), "d": clean(desc)[:60], "on": True, "ev": [[rel, find_line(str(jid)), f"{jid}:"]]})
        for jid, jdata in jobs.items():
            if not isinstance(jdata, dict) or jid not in job_idx:
                continue
            needs = jdata.get("needs")
            need_list = [needs] if isinstance(needs, str) else (list(needs) if isinstance(needs, list) else [])
            if not need_list:
                for ti in trig_indices:
                    edges.append([ti, job_idx[jid], "触发"])
            else:
                for n in need_list:
                    if n in job_idx:
                        edges.append([job_idx[n], job_idx[jid], "依赖"])
    return nodes, edges


def build_git_history(git_repo: Path, ref: str) -> dict[str, list[list[Any]]]:
    days: dict[str, list[list[Any]]] = {}
    if not ref or ref == "—":
        return days
    try:
        log = run_git(git_repo, "log", "--reverse", "--format=%ct%x09%H%x09%h%x09%P%x09%s", ref, timeout=120)
    except (subprocess.SubprocessError, OSError):
        return days
    for line in log.splitlines():
        if not line:
            continue
        parts = line.split("\t", 4)
        if len(parts) < 5:
            continue
        ts_s, full_sha, short_sha, parents, subj = parts
        dt = datetime.fromtimestamp(int(ts_s), ZONE)
        day = dt.date().isoformat()
        hhmm = dt.strftime("%H:%M")
        is_merge = len(parents.split()) > 1
        pr_m = re.search(r"(?:Merge pull request #|PR\s*#|\(#)(\d+)", subj, re.I)
        pr_num = int(pr_m.group(1)) if pr_m else None
        days.setdefault(day, []).append([short_sha, clean(subj)[:160], full_sha, hhmm, is_merge, pr_num])
    return days


def daily_done(repo: Path, ref: str, days: list[str], ledgers: dict | None = None) -> list[int | None]:
    """Read the final first-parent ledger for each Beijing calendar day in one batch."""
    ledger = "planning/ISSUE_CATALOG.csv"
    log = run_git(repo, "log", "--first-parent", "--format=%ct %H", ref, "--", ledger)
    versions = {}
    for line in log.splitlines():
        ts, sha = line.split()
        day = datetime.fromtimestamp(int(ts), ZONE).date().isoformat()
        versions.setdefault(day, sha)
        if day < days[0]:
            break
    if not versions:
        return [None] * len(days)
    args = "".join(f"{sha}:{ledger}\n" for sha in versions.values())
    proc = subprocess.run(["git", "--no-optional-locks", "cat-file", "--batch"],
                          cwd=repo, input=args.encode(), capture_output=True,
                          timeout=30, check=True, creationflags=CREATION_FLAGS)
    stream = io.BytesIO(proc.stdout)
    counts = {}
    for day in versions:
        header = stream.readline().split()
        counts[day] = None
        if ledgers is not None:
            ledgers[day] = None
        if len(header) != 3 or header[1] != b"blob":
            continue
        raw = stream.read(int(header[2]))
        stream.read(1)
        try:
            rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True))
            ids = {r["issue_id"].strip() for r in rows}
            if rows and "" not in ids and len(ids) == len(rows):
                counts[day] = sum(r["status"].strip().upper() == "DONE" for r in rows)
                if ledgers is not None:
                    ledgers[day] = {r["issue_id"].strip(): r["status"].strip().upper() for r in rows}
        except (csv.Error, KeyError, AttributeError, UnicodeError):
            continue
    return [counts.get(max((d for d in counts if d <= day), default="")) for day in days]


def ledger_transitions(days: list[str], ledgers: dict) -> dict:
    """Diff day-end states. Missing or invalid history cannot establish a transition."""
    changes = {}
    previous = None
    for day in sorted(ledgers):
        current = ledgers[day]
        if day in days and previous is not None and current is not None:
            changes[day] = [
                [key, previous.get(key), current.get(key)]
                for key in sorted(previous.keys() | current.keys())
                if previous.get(key) != current.get(key)
            ]
        previous = current
    return changes


def dashboard_stats(repo: Path, ref: str, done: int, tasks: list[dict] | None = None) -> dict[str, Any]:
    today = datetime.now(ZONE).date()
    days = [(today - timedelta(days=n)).isoformat() for n in range(29, -1, -1)]
    stats = {"days": days, "done": [None] * 30, "changes": None}
    if ref:
        try:
            ledgers = {}
            stats["done"] = daily_done(repo, ref, days, ledgers)
            if tasks is not None:
                ledgers[days[-1]] = {t["id"]: t["status"] for t in tasks}
                stats["transitions"] = ledger_transitions(days, ledgers)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        try:
            midnight = int(datetime.combine(today, datetime.min.time(), ZONE).timestamp())
            log = run_git(repo, "log", "--no-merges", "--no-renames", "--numstat", "-z",
                          "--format=", f"--since-as-filter=@{midnight}", f"--until=@{midnight + 86399}", ref)
            files = set()
            added = removed = 0
            for line in log.split("\0"):
                if not line:
                    continue
                plus, minus, name = line.split("\t", 2)
                files.add(name)
                if Path(name).suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".cjs", ".mjs",
                                                  ".css", ".html", ".sql", ".ps1", ".bat", ".cmd"} and plus != "-":
                    added += int(plus)
                    removed += int(minus)
            stats["changes"] = {"files": len(files), "added": added, "removed": removed}
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    stats["done"][-1] = done
    return stats


def collect_archives(source_root: Path, local_only: bool = False) -> dict[str, list[list[Any]]]:
    out: dict[str, list[list[Any]]] = {}
    prog = source_root / "planning" / "progress"
    if not prog.is_dir():
        return out
    pat = re.compile(r"(ACCEPTANCE_REPORT|E2E-REPORT|READINESS_AND_ACCEPTANCE_REPORT|RELEASE_NOTES_v[^/]+|REAL_MACHINE_DIAGNOSTICS_CHECK|WAVE_\d+(?:[._]\d+)?_CLOSEOUT_REVIEW|SPIKE_REPORT|REPORT|WAVE_21_R1_REWORK_REPORT|R1_VERIFICATION|STARTUP_REPORT|D1-D6_SCREENING|verification)\.md$", re.I)
    for fp in sorted(prog.rglob("*.md")):
        rel = fp.relative_to(source_root).as_posix()
        m = re.match(r"^planning/progress/(\d{4}-\d{2}-\d{2})/([^/]+)/", rel)
        if not m or not pat.search(rel):
            continue
        day, topic = m.group(1), m.group(2)
        label = f"{topic} · {fp.stem}"
        out.setdefault(day, []).append([label, rel, local_only])
    return out


def build_evidence_meta(source_root: Path, cfg: dict[str, Any], baseline: dict[str, str]) -> dict[str, dict[str, Any]]:
    meta: dict[str, dict[str, Any]] = {}
    refs: set[str] = set()
    for feat in cfg.get("features", []):
        for cell in feat.get("cells", []):
            for entry in cell.get("docs", []):
                if len(entry) >= 2 and entry[1]:
                    refs.add(entry[1])
    for path in sorted(refs):
        fp = source_root / path
        if not fp.is_file():
            meta[path] = {"missing": True, "sha256": "", "fingerprintChanged": False}
            continue
        cur = sha256_file(fp)
        exp = baseline.get(path)
        meta[path] = {
            "missing": False,
            "sha256": cur,
            "fingerprintChanged": bool(exp and exp != cur),
        }
    return meta


def pin_evidence(root: Path, template_dir: Path) -> Path:
    cfg = load_config(template_dir)
    hashes: dict[str, str] = {}
    for feat in cfg.get("features", []):
        for cell in feat.get("cells", []):
            for entry in cell.get("docs", []):
                if len(entry) >= 2 and entry[1]:
                    fp = root / entry[1]
                    if fp.is_file():
                        hashes[entry[1]] = sha256_file(fp)
    out_path = template_dir / "evidence-baseline.json"
    payload = {
        "pinnedAt": now_bj(),
        "note": "功能完成度地图的证据文件 SHA-256 基线；文件缺失或内容变化将触发对应单元格自动复核。",
        "hashes": dict(sorted(hashes.items())),
    }
    atomic_write(out_path, json.dumps(payload, ensure_ascii=False, indent=2))
    return out_path


def get_dirty_set(root: Path) -> set[str]:
    try:
        out = run_git(root, "-c", "core.quotePath=false", "status", "--porcelain", "--untracked-files=all")
    except (subprocess.SubprocessError, OSError):
        return set()
    dirty = set()
    for ln in out.splitlines():
        if len(ln) >= 4:
            dirty.add(ln[3:].strip().strip('"').split(" -> ")[-1].replace("\\", "/"))
    return dirty


def data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def ledger_delta(root: Path, ref: str, rows: list[dict]) -> dict[str, list[str]] | None:
    """Compare complete CSV rows by ID. A dirty ledger alone proves nothing about one task."""
    path = "planning/ISSUE_CATALOG.csv"
    if not ref:
        return None
    try:
        before = {r["issue_id"].strip(): r for r in ledger_rows(run_git(root, "show", f"{ref}:{path}"))}
        after = {r["issue_id"].strip(): r for r in rows}
    except (OSError, ValueError, csv.Error, subprocess.SubprocessError):
        return None
    return {"added": sorted(after.keys() - before.keys()), "removed": sorted(before.keys() - after.keys()),
            "edited": sorted(k for k in before.keys() & after.keys() if before[k] != after[k])}


def audit_snapshot(root: Path, state: dict, tasks: list[dict], paths: dict, rows: list[dict], ref: str = "") -> dict:
    try:
        package = json.loads((root / "frontend/package.json").read_text("utf-8-sig"))
        version = version_number(str(package.get("version", ""))) if isinstance(package, dict) else ""
    except (OSError, ValueError):
        version = ""
    required = ("PROJECT", "CURRENT_PHASE", "CURRENT_STATUS", "NEXT_PHASE", "UPDATED_AT")
    by_id = {t["id"]: t for t in tasks}
    orphan, reports = [], {}
    for path in paths:
        match = re.fullmatch(r"planning/issues/(?:[^/]+/)*(M\d+-[A-Z0-9-]+-\d+)(?:[-_ ].*)?\.md", path)
        if match and match[1] not in by_id:
            orphan.append(path)
    # Only resolve paths already in the snapshot inventory. No arbitrary file reads from CSV.
    for row in rows:
        tid = row["issue_id"].strip()
        for path in sorted(set(re.findall(r"planning/progress/[^\s,;；，|`]+?\.(?:md|csv)\b", row.get("pr_or_evidence", "")))):
            if path not in paths:
                by_id[tid]["reportMissing"] = True
                continue
            if path.endswith(".md") or path.endswith("/ACCEPTANCE.csv"):
                reports.setdefault(path, set()).add(tid)
            by_id[tid]["ev"].append([path, 1, "验收资料"])
    for path, ids in reports.items():
        # In a shared report, never attribute an unexecuted test to every task.
        if path.endswith(".csv"):
            with (root / path).open(encoding="utf-8-sig", newline="") as fh:
                for case in csv.DictReader(fh):
                    tid = case.get("任务")
                    if tid in ids and case.get("状态") == "NOT_EXECUTED":
                        by_id[tid]["notExecuted"] = True
            continue
        for line in (root / path).read_text("utf-8-sig", errors="replace").splitlines():
            if not line.lstrip().startswith("|") or not re.search(r"\bNOT_EXECUTED\b", line):
                continue
            named = set(re.findall(r"\bM\d+-[A-Z0-9-]+-\d+\b", line))
            for tid in (ids & named if named else ids if len(ids) == 1 else set()):
                by_id[tid]["notExecuted"] = True
    return {"package": version, "projectVersion": version_number(state.get("PROJECT", "")),
            "missingFields": [k for k in required if not state.get(k)], "orphanCards": sorted(orphan),
            "ledgerDelta": ledger_delta(root, ref, rows) if ref else None}



def studio_enrich(root, templates, cfg, tasks, paths, git_repo, ref, state, records):
    """Derive reproducible, read-only views from the chosen tree, never from a different scope."""
    spec = json.loads((templates / "studio-config.json").read_text("utf-8-sig"))
    by_id = {t["id"]: t for t in tasks}
    explicit = {r["issue_id"].strip(): set(re.split(r"[,; /]+", r.get("feature_id", ""))) for r in records}
    features = cfg["features"]
    for f in spec["addFeatures"]:
        if any(k in by_id for c in f["cells"] for k in c["tasks"]):
            features.append(f)
    mapped = set()
    auto = {}
    for f in features:
        ids = dict.fromkeys(f["taskIds"] + spec["link"].get(f["id"], []) +
                            [tid for c in f["cells"] for tid in c.get("tasks", [])])
        for c in f["cells"]:
            if not f.get("ledgerDriven"):
                continue
            linked = [by_id[i] for i in c["tasks"] if i in by_id]
            if not linked:
                continue
            if any(t["status"] == "BLOCKED" for t in linked):
                c.update(tone="block", text="受阻")
            elif any(t.get("notExecuted") for t in linked):
                c.update(tone="review", text="含未执行")
            elif all(t["status"] == "DONE" for t in linked):
                c.update(tone="draft", text="任务完成")
            elif any(t["status"] in ("REVIEW", "IN_REVIEW") for t in linked):
                c.update(tone="review", text="评审中")
            else:
                c.update(tone="draft", text="待核对")
            c["todo"] = [t["id"]+" "+t["t"]+" · "+t["label"] for t in linked
                         if t["status"] not in ("DONE","SUPERSEDED")] or c.get("todo", [])
            c["done"] = [t["id"]+" 台账完成" for t in linked if t["status"] == "DONE"]
        if f.get("ledgerDriven"):
            active = [by_id[i] for i in ids if i in by_id and by_id[i]["status"] not in ("DONE", "SUPERSEDED")]
            active.sort(key=lambda t: t["status"] != "BLOCKED")
            if active:
                f["blocker"] = active[0]["id"]+" "+active[0]["t"]+" · "+active[0]["label"]
        for tid, names in explicit.items():
            if tid in by_id and f["id"] in names and tid not in ids:
                ids[tid] = None
                auto.setdefault(tid, []).append(f["id"])
        f["taskIds"] = list(ids)
        mapped.update(ids)
    # A weak title match is a suggestion, never a completed feature or an approval.
    patterns = {key: re.compile(pattern, re.I) for key,pattern in spec["rules"].items()
                if any(f["id"]==key for f in features)}
    suggestions = {tid:[k for k,r in patterns.items() if r.search(t["t"])]
                   for tid,t in by_id.items() if tid not in mapped}
    related = {key:[] for key in patterns}
    tests = []
    for path in sorted(paths):
        if re.search(r"(?:^|/)(?:tests?|e2e|integration_test)/|(?:\.test\.|_test\.|/test_)", path, re.I):
            if path.endswith((".py", ".dart", ".ts", ".tsx", ".js", ".kt", ".swift", ".mjs", ".cjs")):
                tests.append(path)
        if path.startswith(("backend/", "frontend/", "e2e/", "tools/", "scripts/")) and path.endswith(
                (".py",".ts",".tsx",".dart",".kt",".swift",".js",".cjs",".sql",".ps1")):
            for key,r in patterns.items():
                if r.search(path):
                    related[key].append(path)
    docs = {}
    for path in sorted(paths, reverse=True):
        m = re.match(r"planning/progress/(\d{4}-\d\d-\d\d)/([^/]+)/(.+\.md)$", path, re.I)
        if not m or m[2].startswith("canvas-"):
            continue
        if m[2] in by_id and not any(x[0] == path for x in by_id[m[2]]["ev"]):
            by_id[m[2]]["ev"].append([path,1,"验收资料"])
        if not re.search(r"acceptance|verification|e2e|review|real[-_]|smoke|diagnostic|test.sheet|readiness|真机|验收|测试|回归", m[3], re.I) and not (m[2] in by_id and m[3].lower()=="readme.md"):
            continue
        # Index labels only. No test log body, user data or credential values in this index.
        text = (root/path).read_text("utf-8-sig",errors="replace")[:120000]
        tags = [tag for tag,rx in (
            ("单测",r"单元测试|单测|unit test|vitest|pytest|flutter test"),
            ("集成",r"集成测试|集成验收|integration|契约测试"),
            ("E2E",r"\be2e\b|端到端"),
            ("模拟",r"\b(?:mock|fixture|replay)\b|模拟器|合成音|回放"),
            ("真机",r"真机|实机|物理设备|真实声卡|real.machine|real.device"),
            ("实云",r"实云|真实云|真云|真实 Key"),
            ("未执行",r"NOT_EXECUTED|未实测|未执行|未跑|待真机")) if re.search(rx, text, re.I)]
        docs[path] = tags
    decisions = []
    file = root/"planning/OPEN_DECISIONS.md"
    if file.is_file():
        for line_no,line in enumerate(file.read_text("utf-8-sig").splitlines(),1):
            cells = [s.strip() for s in re.split(r"(?<!\\)\|",line.strip().strip("|"))]
            if len(cells)<7 or not re.fullmatch(r"(OD-\d+|[QD]\d+)", cells[0]):
                continue
            match = re.search(r"\b(OPEN|PARTIAL|CLOSED|RESOLVED|DEFERRED)\b",cells[5])
            refs = []
            for p in re.findall(r"\]\(([^)#?]+)",line):
                path = os.path.normpath(os.path.join("planning",p)).replace("\\","/")
                if path in paths and path not in refs:
                    refs.append(path)
            decisions.append(dict(id=cells[0], date=cells[1], status=match[1] if match else "UNKNOWN",
                                  topic=clean(cells[2]), options=clean(cells[3]), scope=clean(cells[4]),
                                  result=clean(cells[6]), line=line_no, refs=refs))
    versions = []
    if ref:
        try:
            for line in run_git(git_repo, "for-each-ref", "--merged="+ref, "--sort=-version:refname",
                                "--format=%(refname:short)%09%(creatordate:unix)%09%(objectname)%09%(*objectname)", "refs/tags").splitlines():
                tag, stamp, sha, target = line.split("\t")
                if re.fullmatch(r"v?\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.-]+)?", tag) and stamp.isdigit():
                    versions.append([tag,datetime.fromtimestamp(int(stamp),ZONE).date().isoformat(),(target or sha)[:12]])
        except (OSError, ValueError, subprocess.SubprocessError):
            versions = None
    return dict(kind=spec["project"], suggestions=suggestions, auto=auto, related=related,
                tests=tests, reports=docs, decisions=decisions, versions=versions)

def build_data(
    root: Path,
    source_root: Path,
    template_dir: Path,
    remote: dict[str, Any] | None = None,
    mirror: Path | None = None,
    view: str = "develop",
    ledger: str | None = None,
) -> dict[str, Any]:
    cfg = load_config(template_dir)
    baseline = load_baseline(template_dir)

    dirty_paths = set() if remote else get_dirty_set(root)
    files, links, path_to_idx = scan_files(source_root, cfg, dirty_paths)
    state, _ = parse_work_state(source_root)
    tag = (remote[view].get("tag") or "") if remote else ""
    # The reviewed or aggregated CSV is the single input for all task-derived views.
    if ledger is None:
        path = source_root / "planning/ISSUE_CATALOG.csv"
        ledger = path.read_text("utf-8-sig") if path.is_file() else None
        if ledger is not None and not remote:
            ledger = wave_catalog().augment(source_root, ledger)
    records = ledger_rows(ledger) if ledger is not None else []
    tasks, gates, blocks = parse_ledger(source_root, records, task_locations(source_root, path_to_idx))
    by_id = {t["id"]: t for t in tasks}
    for feature in cfg.get("features", []):
        pending = {}
        for cell in feature.get("cells", []):
            for tid in cell.get("tasks", []):
                task = by_id.get(tid)
                if task and task["status"] not in ("DONE", "SUPERSEDED"):
                    pending[tid] = f"{tid} {task['t']}（{task['label']}）"
                    cell.setdefault("todo", []).append(pending[tid])
        if pending:
            feature["blocker"] = "、".join(pending.values()) + "。" + feature["blocker"]
    open_gates = [g["id"] for g in gates if g.get("open")]
    ci_nodes, ci_edges = parse_ci(source_root)

    # Build 12 workflow stages
    st_list: list[dict[str, Any]] = []
    for idx, sd in enumerate(cfg.get("workflowStages", [])):
        ids = [j for j, f in enumerate(files) if f["i"] == idx + 1][:3]
        st_list.append({
            "t": sd["t"],
            "d": sd["d"],
            "why": sd["why"],
            "g": sd["g"],
            "s": "进行中" if idx == 10 else ("已完成" if idx < 10 else "持续归档"),
            "phaseState": "done" if idx < 10 else ("review" if idx == 10 else "done"),
            "ids": ids,
            "ev": [files[j]["ev"] for j in ids[:2]],
        })

    counts = Counter(STATUS_ALIAS.get(t["status"], t["status"]) for t in tasks)
    summary_parts = [f"{TASK_STATUS_LABELS.get(k, k)} {counts[k]}" for k in STATUS_ORDER if counts.get(k)]
    summary = " · ".join(summary_parts) if summary_parts else "无已登记任务"

    if remote:
        branch = view
        head_short = remote[view]["sha"][:7]
        git_repo = mirror or root
        git_ref = remote[view]["sha"]
    else:
        try:
            branch = run_git(root, "rev-parse", "--abbrev-ref", "HEAD")
            head_short = run_git(root, "rev-parse", "--short=7", "HEAD")
        except (subprocess.SubprocessError, OSError):
            branch, head_short = "local", "—"
        git_repo = root
        git_ref = head_short if head_short != "—" else ""

    history = build_git_history(git_repo, git_ref)
    audit = audit_snapshot(source_root, state, tasks, path_to_idx, records, "" if remote else git_ref)
    phase, phase_name, phase_tail = parse_version_phase(state, tag=tag, package=audit["package"])
    studio = studio_enrich(source_root, template_dir, cfg, tasks, path_to_idx, git_repo, git_ref, state, records)
    archives_by_day = collect_archives(source_root, local_only=False)
    evidence_meta = build_evidence_meta(source_root, cfg, baseline)
    warnings: list[str] = []
    if not tasks:
        warnings.append("未找到 planning/ISSUE_CATALOG.csv 或台账为空，请核对数据来源。")
    drifted = [p for p, m in evidence_meta.items() if m.get("fingerprintChanged")]
    missing_ev = [p for p, m in evidence_meta.items() if m.get("missing")]
    if missing_ev:
        warnings.append(f"功能完成度地图有 {len(missing_ev)} 份证据文件缺失，受影响单元格已自动标为「待复核」。")
    if drifted:
        warnings.append(f"功能完成度地图有 {len(drifted)} 份证据文件内容指纹已变化，受影响单元格已自动标为「待复核」。")

    progress = wave_progress(state, tasks)
    _, stated = phase_wave(state)
    if stated and progress["wave"] and progress["wave"] > stated:
        # Only project a new display state. WORK_STATE.md and its audit remain untouched.
        wave = progress["wave"]
        active = [t for t in tasks if t["wave"] == str(wave) and t["status"] not in ("SUPERSEDED", "CANDIDATE")]
        completed = sum(t["status"] == "DONE" for t in active)
        phase_name, phase_tail = {
            "closed": ("本批已收尾", "COMPLETE"),
            "approved": ("首批已批准", "APPROVED"),
            "ledger": ("研发中", "IN_PROGRESS"),
            "ready": ("待开工授权", "READY"),
        }.get(progress["basis"], ("已登记", "ACTIVE"))
        status = f"Wave {wave} · {phase_name} · {completed}/{len(active)} 项完成"
        next_phase = "仅已批准的任务可按前置条件启动，后续批次仍需单独批准。" if progress["basis"] == "approved" else ""
        state = dict(state, CURRENT_PHASE=f"Wave {wave}", CURRENT_STATUS=status, NEXT_PHASE=next_phase)
    return {
        "view": view if remote else "local",
        "phase": phase,
        "studio": studio,
        "audit": audit,
        "phaseName": phase_name,
        "phaseTail": phase_tail,
        "state": state,
        "waveProgress": progress,
        "waveAttention": wave_attention(state, progress),
        "status": state.get("CURRENT_STATUS", state.get("CURRENT_PHASE", "状态未登记")),
        "blocks": blocks,
        "tasks": tasks,
        "candidates": [],
        "counts": dict(counts),
        "gates": gates,
        "summary": summary,
        "blocksLabel": "待裁决与阻断",
        "openGates": open_gates,
        "statusMeta": STATUS_META,
        "statusOrder": STATUS_ORDER,
        "statusAlias": STATUS_ALIAS,
        "files": files,
        "st": st_list,
        "links": links,
        "ci": ci_nodes,
        "ciEdges": ci_edges,
        "warnings": warnings,
        "current": 10 if phase_tail == "RELEASED" else 6,
        "head": head_short,
        "branch": branch,
        "time": now_bj(),
        "title": cfg["project"]["name"],
        "alias": cfg.get("aliases", {}),
        "config": cfg,
        "syncConfig": cfg.get("sync", {}),
        "history": history,
        "dashboard": dashboard_stats(git_repo, git_ref, counts.get("DONE", 0), tasks),
        "archivesByDay": archives_by_day,
        "evidenceMeta": evidence_meta,
        "remote": remote,
        "localOverlay": None,
    }


def render_html(data: dict[str, Any], source_root: Path, template_dir: Path, rev: str) -> str:
    template = (template_dir / "base-template.html").read_text(encoding="utf-8")
    css = (template_dir / "overview.css").read_text(encoding="utf-8")
    css += "\n" + (template_dir / "studio.css").read_text(encoding="utf-8")
    js = "\n".join(
        (template_dir / name).read_text(encoding="utf-8")
        for name in ("feature-map.js", "timeline.js", "wave-guide.js", "delivery.js", "wave-board.js", "studio.js", "overview.js")
    )
    assets = data["config"]["project"].get("assets", {})

    def resolve_asset(rel: str, mime: str) -> str:
        for base in (source_root, template_dir.parents[2], DEFAULT_ROOT):
            fp = base / rel
            if fp.is_file():
                return data_uri(fp, mime)
        return ""

    bg_path = template_dir / "hero-wave.svg"
    hero_bg = data_uri(bg_path, "image/svg+xml") if bg_path.is_file() else ""
    hero_art = resolve_asset(assets.get("heroArt", ""), "image/png")
    brand_emblem = resolve_asset(assets.get("brandEmblem", ""), "image/png")

    css = css.replace("__HERO_BG__", hero_bg)
    js = js.replace("__HERO_ART__", hero_art).replace("__BRAND_EMBLEM__", brand_emblem)
    brand_html = f'<span class="mc-logo"><img src="{brand_emblem}" alt=""></span><b>{data["title"]}</b>' if brand_emblem else f'<b>{data["title"]}</b>'

    data["rev"] = rev
    if "wavePrompts" not in data:
        data.update(read_wave_handbook(source_root))
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    html = template
    html = html.replace("__PAGE_TITLE__", f"{data['title']} · AI 研发全景中心")
    html = html.replace("/* __OVERVIEW_CSS__ */", css)
    html = html.replace("__BRAND_HTML__", brand_html)
    html = html.replace("__REV__", rev)
    html = html.replace("/* __OVERVIEW_JS__ */", js)
    return html.replace("__DATA_JSON__", data_json)


def render_markdown(data: dict[str, Any]) -> str:
    cfg = data["config"]
    remote = data.get("remote")
    prefix = data.get("snapshotPrefix") or (remote.get("prefix", "") if remote else "")
    html_name = quote(cfg["project"]["canvasOutputName"] + ".html")
    views = data.get("views", {})
    if data.get("view") in ("local", "latest") and "develop" in views and "main" in views:
        intro = "默认显示当前研发，可切换到已合并版本（`develop`）和正式版本（`main`）。"
    elif remote:
        intro = "下方索引取自远端快照。"
    else:
        intro = "纯本地运行 `python -I -B -X utf8 scripts/refresh_canvas.py` 更新。"
    lines = [
        f"# {data['title']} · AI 研发全景中心",
        "",
        f"自动生成于 {data['time']}（北京时间） · `{data['branch']}` · `{data['head']}` · {data['phase']} {data['phaseName']}",
        "",
        f"[打开交互画布](./{html_name}) · {intro}",
        "",
        f"**{data['phase']} {data['phaseName']}** · {data['summary']}",
        "",
    ]
    tasks = data.get("tasks", [])
    if data.get("view") in ("local", "latest"):
        lines += [f"**当前研发** · 台账完成 {sum(t['status'] == 'DONE' for t in tasks)} / {len(tasks)}", ""]
        activity = data.get("activity")
        if activity:
            prs = activity.get("prs")
            pr_count = f"{len(prs)} 个" if prs is not None else "待核对"
            lines += [f"工作目录 {len(activity.get('trees', []))} 个 · 进行中的 PR {pr_count}", ""]
    current = data.get("waveProgress", {}).get("wave")
    if current:
        waves = Counter(t["wave"] for t in tasks if t["status"] not in ("CANDIDATE", "SUPERSEDED"))
        done = Counter(t["wave"] for t in tasks if t["status"] == "DONE")
        recent = sorted((n for key in waves if (n := wave_number(key)) and n <= current), reverse=True)[:2]
        for wave in recent:
            key = str(wave)
            lines.append(f"- Wave {key} · 完成 {done[key]} / {waves[key]}")
        if recent:
            lines.append("")
    context = data.get("releaseContext", {})
    if context.get("version"):
        lines += [f"发布分支 `release/{context['version']}` · `{context['head']}` · {context['date']}（提交记录，不代表已发布）", ""]
    if remote and remote.get("develop") and remote.get("main"):
        lines += ["## 远端分支状态", ""]
        for name, label in (("develop", "已合并版本"), ("main", "正式版本")):
            meta = remote[name]
            items = views.get(name, {}).get("tasks")
            complete, total = ((sum(t["status"] == "DONE" for t in items), len(items)) if items is not None
                               else (len(meta["done"]), meta["total"]))
            tag = f" · 标签 `{meta.get('tag') or '—'}`" if name == "main" else ""
            lines.append(f"- **{label}** `{name}` · `{meta['sha'][:7]}` · CI `{meta['ci']}`{tag} · 台账完成 {complete} / {total}")
        lines += [f"- 分支差异 · develop 独有 `{remote['ahead']}` 提交，main 独有 `{remote['behind']}` 提交", ""]
    local_ov = data.get("localOverlay")
    if local_ov and local_ov.get("dirtyCount"):
        lines += [
            "## 本地未提交工作区（独立提示）",
            "",
            f"- **{local_ov.get('headline')}**：{local_ov['dirtyCount']} 个未提交/未跟踪文件，台账新增 {len(local_ov.get('deltaTasks', []))} 项任务（未计入远端分母）。",
            "",
        ]
    lines += ["## 功能完成度地图摘要", "", "| 业务功能 | " + " | ".join(cfg["stages"]) + " | 当前卡点 |", "|---" * (len(cfg["stages"]) + 2) + "|"]
    for feat in cfg.get("features", []):
        cells = [c["text"] for c in feat.get("cells", [])]
        lines.append("| " + " | ".join([feat["name"], *cells, feat.get("blocker", "")]) + " |")
    lines += ["", "## 待人工裁决与阻断", ""]
    for b in data.get("blocks", []):
        lines.append(f"- {b[2]}")
    if not data.get("blocks"):
        lines.append("- （暂无）")
    lines += ["", "## 任务台账（主快照）", ""]
    for t in data.get("tasks", []):
        lines.append(f"- `{t['id']}` · {t['t']} · `{t['status']}` · W{t.get('wave','')} · {t.get('owner','')}")
    lines += ["", "## 持续集成配置", ""]
    lines.append("仅反映 `.github/workflows/` 本地定义，真实执行结果见上方远端分支状态。")
    lines.append("")
    for c in data.get("ci", []):
        lines.append(f"- `{c['t']}` · {'已配置' if c.get('on') else '注释中'} · {c.get('d','')}")
    lines += ["", "## 文件索引", "", f"共收录 {len(data['files'])} 份文件（已排除敏感配置、密钥、录音、数据库与构建产物）。", ""]
    by_stage: dict[int, list[dict[str, Any]]] = {}
    for f in data["files"]:
        by_stage.setdefault(f["i"], []).append(f)
    for idx, sd in enumerate(cfg.get("workflowStages", []), 1):
        flist = by_stage.get(idx, [])
        if not flist:
            continue
        lines += [f"### {idx} {sd['t']}", "", sd["d"], "", "| 文件 | 用途 | 最近修改（北京时间） |", "|---|---|---|"]
        for f in flist:
            href = "../../" + prefix + "/".join(quote(part) for part in f["path"].split("/"))
            lines.append(f"| [{f['path']}]({href}) | {f['t']}（{f['k']}） | {f['modified']} |")
        lines.append("")
    return "\n".join(lines)


def publish_pair(base: Path, html: str, md: str) -> None:
    # HTML is the commit point. Restore the prior index if Windows keeps the page locked.
    index = base.with_suffix(".md")
    previous = index.read_bytes().decode("utf-8") if index.exists() else None
    atomic_write(index, md)
    try:
        atomic_write(base.with_suffix(".html"), html)
    except Exception:
        if previous is None:
            index.unlink(missing_ok=True)
        else:
            atomic_write(index, previous)
        raise


def write_snapshot(
    root: Path,
    source_root: Path,
    template_dir: Path,
    remote: dict[str, Any] | None = None,
    mirror: Path | None = None,
    revision: str | None = None,
) -> dict[str, Any]:
    data = build_data(root, source_root, template_dir, remote=remote, mirror=mirror)
    data.update(read_wave_handbook(source_root))
    rev_basis = revision or hashlib.sha256(
        json.dumps([data["head"], data["summary"], len(data["files"]), data["time"][:10],
                    bool(data.get("localOverlay")), data["state"], data["waveProgress"],
                    data["waveMaster"], data["wavePrompts"]], ensure_ascii=False).encode()
    ).hexdigest()[:20]
    out_name = data["config"]["project"]["canvasOutputName"]
    out_base = root / "docs" / "diagram" / out_name
    html = render_html(data, source_root, template_dir, rev_basis)
    md = render_markdown(data)
    # Write MD first only after HTML rendered cleanly, then HTML atomically so iframe probes see latest.
    publish_pair(out_base, html, md)
    return {
        "generated": data["time"],
        "files": len(data["files"]),
        "tasks": len(data["tasks"]),
        "commits": sum(len(v) for v in data["history"].values()),
        "rev": rev_basis,
        "html": str(out_base.with_suffix(".html")),
        "md": str(out_base.with_suffix(".md")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Meeting Copilot 自包含研发全景生成器")
    parser.add_argument("mode", nargs="?", default="build", choices=["build", "watch", "pin-evidence"])
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--template-dir", type=Path, default=None)
    opt = parser.parse_args()
    root = opt.root.resolve()
    template_dir = (opt.template_dir or (root / "docs" / "diagram" / "canvas")).resolve()

    if opt.mode == "pin-evidence":
        pinned = pin_evidence(root, template_dir)
        print(f"Pinned evidence baseline: {pinned}")
        return

    if os.name == "nt":
        import msvcrt
        key = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()[:16]
        home = Path(os.environ["LOCALAPPDATA"]) / "MeetingCopilotCanvas" / key
        home.mkdir(parents=True, exist_ok=True)
        lock = (home / "lock").open("a+b")
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            parser.error("三视角同步正在运行，请在控制台点击立即同步，或先停止守护。")

    if opt.mode == "build":
        info = write_snapshot(root, root, template_dir)
        print(json.dumps(info, ensure_ascii=False))
        return

    # Simple local watch mode (no external dependencies)
    last_sig = ""
    print(f"Watching {root} every 5s (Ctrl+C to stop)...")
    try:
        while True:
            plans = sorted((str(path), path.stat().st_mtime_ns) for path in
                           (root / "planning/progress").glob("*/wave*-contract/*")
                           if path.suffix.lower() in (".csv", ".md") and path.is_file())
            sig = hashlib.sha256(
                (str(get_dirty_set(root)) + str((root / "WORK_STATE.md").stat().st_mtime_ns if (root / "WORK_STATE.md").is_file() else 0)
                 + str(plans)
                 + str((root / GUIDE_FILE).stat().st_mtime_ns if (root / GUIDE_FILE).is_file() else 0)
                 + str((root / "planning/ISSUE_CATALOG.csv").stat().st_mtime_ns if (root / "planning/ISSUE_CATALOG.csv").is_file() else 0)).encode()
            ).hexdigest()
            if sig != last_sig:
                info = write_snapshot(root, root, template_dir)
                last_sig = sig
                print(json.dumps(info, ensure_ascii=False), flush=True)
            time.sleep(5)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
