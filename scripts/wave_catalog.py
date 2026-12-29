"""Project frozen Wave contracts into the ledger without editing planning snapshots."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from graphlib import TopologicalSorter
from pathlib import Path

CONTRACT = re.compile(r"planning/progress/\d{4}-\d{2}-\d{2}/wave([1-9]\d*)(?:[-._](\d+))?-contract/TASKS\.csv")
FIELDS = "issue_id title owner_role wave priority status dependencies source pr_or_evidence notes".split()
ROLES = {"BE": "backend", "FE": "frontend", "QA": "qa", "GOV": "orchestrator",
         "INT": "integration", "OPS": "integration"}
# One reviewed historical snapshot, develop@5f124b6. No future contract can
# become DONE here. The normal ledger reviewer decides after seeing REVIEW.
W29 = "planning/progress/2026-12-29/wave29-contract"
W29_SIGNED = "1b3c09c6742c1fefb4c3bf9ba0bbbf79575781baca61395432b78fa477b87ef9"


def _table(text, path, key, required=()):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    fields = reader.fieldnames or []
    if len(set(fields)) != len(fields) or not {key, *required}.issubset(fields):
        raise ValueError(f"{path}: invalid columns")
    rows = {}
    for row in reader:
        if None in row or None in row.values() or not row[key].strip() or row[key] in rows:
            raise ValueError(f"{path}:{reader.line_num}: malformed or duplicate {key} {row.get(key)}")
        rows[row[key]] = row
    return rows


def _authorized(approvals, gate, key):
    """Require a signed baseline and an explicit implementation grant for this ID."""
    dev = approvals.get(gate, {})
    if key not in dev.get("内容", "").split():
        return False
    required = {"BASE", gate}
    for row in (approvals.get("BASE", {}), dev):
        required.update(re.findall(r"\b(?:PLAN|U|C|APP|G\d+|T\d+-\d+)\b", row.get("前置门槛", "")))
    for name in required:
        row = approvals.get(name, {})
        if not all(row.get(k, "").strip() for k in ("签审人", "日期", "授权原文或依据", "范围指纹")):
            return False
        status = row.get("状态")
        if (status != "已批准" and not (name == "PLAN" and status == "已立项")
                and not (name.startswith("T") and re.fullmatch(r"已选 [A-Z]", status))):
            return False
    return True


def _verified(case, paths):
    path = case.get("证据目录", "")
    return (case["状态"] == "PASS" and case.get("复核人", "").strip()
            and re.fullmatch(r"planning/progress/\d{4}-\d{2}-\d{2}/[\w./-]+\.(md|txt|json|csv)", path)
            and ".." not in path and path in paths and not path.endswith("/ACCEPTANCE.csv"))


def _contract_rows(folder, wave, data, paths, ledger, seen):
    source = f"planning/WAVE_{wave.replace('.', '_')}_PLAN.md"
    if source not in paths:
        source = folder + "/TASKS.csv"
    tasks = _table(data["TASKS.csv"], folder, "候选 ID",
                   ("任务", "批次", "P", "硬依赖", "用例数"))
    duplicates = seen.intersection(tasks)
    if duplicates:
        raise ValueError(f"{folder}: duplicate candidates {sorted(duplicates)}")
    seen.update(tasks)
    approvals = _table(data["APPROVALS.csv"], folder, "项目", ("内容", "状态")) if "APPROVALS.csv" in data else {}
    cases = defaultdict(list)
    if "ACCEPTANCE.csv" in data:
        for case in _table(data["ACCEPTANCE.csv"], folder, "验收ID", ("任务", "批次", "状态")).values():
            key = case["任务"]
            if key not in tasks or tasks[key]["批次"] != case["批次"]:
                raise ValueError(f"{folder}: conflicting acceptance {key}")
            cases[key].append(case)
    reviewed = (folder == W29 and hashlib.sha256(
        "\n".join(data.values()).encode("utf8")).hexdigest() == W29_SIGNED)
    deps_by_id = {key: list(filter(None, re.split(r"[,，、;；/\s]+", task["硬依赖"])))
                  for key, task in tasks.items()}
    ordered = TopologicalSorter({key: [d for d in deps if d in tasks]
                                 for key, deps in deps_by_id.items()})
    for key in ordered.static_order():
        task = tasks[key]
        match = re.fullmatch(r"M(\d+)-([A-Z]+)-\d+", key)
        batch = task["批次"]
        if (not match or match[1] != wave.split(".")[0] or not re.fullmatch(r"[A-Z0-9]+", batch)
                or not re.fullmatch(r"P\d+", task["P"]) or not task["任务"].strip()
                or task["任务"].lstrip()[0] in "=+-@"):
            raise ValueError(f"{folder}: invalid candidate {key}")
        deps = deps_by_id[key]
        if any(not re.fullmatch(r"[\w][\w.-]*", d) for d in deps):
            raise ValueError(f"{key}: invalid dependencies")
        gate = "DEV-" + batch
        notes = {"BLOCKED": f"待 {gate} 批准或补齐签审",
                 "BACKLOG": f"{gate} 已批准，待前置任务或验收清单补齐",
                 "READY": f"{gate} 已批准，前置已满足",
                 "REVIEW": f"{gate} 已批准，逐项验收已有复核记录"}
        old = ledger.get(key)
        # If the plan was added later, retain the original task specification.
        spec = folder + "/TASKS.csv" if old and old["source"] == folder + "/TASKS.csv" else source
        row = dict(issue_id=key, title=task["任务"], owner_role=ROLES.get(match[2], match[2].lower()),
                   wave=wave, priority=task["P"], dependencies="/".join(deps), source=spec,
                   pr_or_evidence=folder + "/ACCEPTANCE.csv" if "ACCEPTANCE.csv" in data else "")

        def candidate(status, evidence=row["pr_or_evidence"]):
            note = "按批次同步 · " + notes[status] + ("" if evidence else " · 暂无验收表")
            return dict(row, status=status, notes=note, pr_or_evidence=evidence)

        if old:
            if old["wave"] != wave:
                raise ValueError(f"{key}: conflicting waves {old['wave']} / {wave}")
            # Only our exact, unchanged template is eligible. Preserve every
            # manual edit, in-progress task and closed task.
            if old["status"] not in notes or old["pr_or_evidence"] not in ("", folder + "/ACCEPTANCE.csv"):
                continue
            if old != candidate(old["status"], old["pr_or_evidence"]):
                continue
        if not _authorized(approvals, gate, key):
            yield candidate("BLOCKED")
            continue
        tests = cases[key]
        specified = (tests and str(len(tests)) == task["用例数"]
                     and all(task.get(k, "").strip() for k in ("角色", "文件范围", "禁止", "命令及门禁"))
                     and all(t.get("输入与操作", "").strip() and t.get("预期及否决条件", "").strip() for t in tests))
        upstream = {ledger.get(d, {}).get("status") for d in deps}
        passed = specified and all(_verified(t, paths) for t in tests)
        # A reviewer can check a whole dependency chain together. The ledger
        # requires each prerequisite to be DONE or in that same proof set.
        if passed and reviewed and upstream <= {"DONE"}:
            yield dict(row, status="DONE", notes=f"第 {batch} 批 · 逐卡 4/4 通过，独审见 BATCH4_REVIEW.md，仅隔离合成验收")
        elif passed and upstream <= {"DONE", "REVIEW"}:
            yield candidate("REVIEW")
        elif not specified or not upstream <= {"DONE"}:
            yield candidate("BACKLOG")
        else:
            yield candidate("READY")


def augment_files(raw: str, paths: Iterable[str], read: Callable[[str], str]) -> str:
    """Read only contract files named in the same snapshot as raw (repo-relative POSIX paths)."""
    paths = set(paths)
    contracts = []
    for path in paths:
        match = CONTRACT.fullmatch(path)
        if match:
            contracts.append((tuple(int(i) for i in match.groups() if i), path.rsplit("/", 1)[0]))
    if not contracts:
        return raw
    ledger = _table(raw, "ISSUE_CATALOG.csv", "issue_id", FIELDS)
    changes, seen = {}, set()
    for number, folder in sorted(contracts):
        names = ["TASKS.csv", "APPROVALS.csv", "ACCEPTANCE.csv"]
        if folder == W29:
            names += ["BATCH3_REVIEW.md", "BATCH4_REVIEW.md"]
        data = {name: read(folder + "/" + name).lstrip("\ufeff").replace("\r\n", "\n")
                for name in names if folder + "/" + name in paths}
        wave = ".".join(map(str, number))
        for row in _contract_rows(folder, wave, data, paths, ledger, seen):
            key = row["issue_id"]
            if ledger.get(key) != row:
                changes[key] = ledger[key] = row
    if not changes:
        return raw
    # Keep untouched rows byte-for-byte, including their original quoting.
    newline = "\r\n" if "\r\n" in raw else "\n"
    out = io.StringIO(newline="")
    reader = csv.reader(io.StringIO(raw.lstrip("\ufeff"), newline=""))
    fields = next(reader)
    writer = csv.DictWriter(out, fields, lineterminator=newline)
    lines = io.StringIO(raw, newline="").readlines()
    start = reader.line_num
    out.writelines(lines[:start])
    idx = fields.index("issue_id")
    for values in reader:
        if values and values[idx] in changes:
            writer.writerow(changes.pop(values[idx]))
        else:
            out.writelines(lines[start:reader.line_num])
        start = reader.line_num
    if changes and not out.getvalue().endswith(("\n", "\r")):
        out.write(newline)
    writer.writerows(changes.values())
    return out.getvalue()


def augment(root: Path, raw: str) -> str:
    """Project a local snapshot, returning the original ledger when no plans exist."""
    root = Path(root).resolve()
    planning = root / "planning"
    if not planning.is_dir():
        return raw

    def read(name):
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(planning):
            raise ValueError(f"outside planning snapshot: {name}")
        return path.read_text(encoding="utf8")

    return augment_files(raw, (p.relative_to(root).as_posix() for p in planning.rglob("*") if p.is_file()), read)
