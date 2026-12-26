"""Score the 64 Wave 23 synthetic cases from pytest and Vitest JUnit XML files.

Multiple template/packet variants for one ID must all pass. Never infer a
passing result from source files or count unexecuted/skipped cases as green.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path(__file__).with_name("wave23_cases.jsonl")
CASE_ID = re.compile(r"W23[A-Z][0-9]{2}(?![0-9])")
TEMPLATES = frozenset({"prd_review", "weekly_sync", "tech_design", "brief_followup"})
REQUIRED_VARIANTS = {"W23S04": TEMPLATES, "W23S06": TEMPLATES}


def load_manifest() -> dict[str, dict[str, str]]:
    rows = [json.loads(s) for s in MANIFEST.read_text("utf-8").splitlines()]
    manifest = {row["id"]: row for row in rows}
    expected = {f"W23{group}{i:02d}" for group in "AFDCPS"
                for i in range(1, 25 if group == "F" else 9)}
    if len(rows) != 64 or manifest.keys() != expected:
        raise ValueError("Missing, extra or repeated Wave 23 case ID")
    for row in rows:
        if not row["expect"].strip() or not (ROOT / row["test"]).is_file():
            raise ValueError(row["id"])
    return manifest


def score(reports: list[Path]) -> dict[str, str]:
    manifest = load_manifest()
    outcomes: dict[str, list[bool]] = defaultdict(list)
    variants: dict[str, set[str]] = defaultdict(set)
    for report in reports:
        for case in ET.parse(report).iter("testcase"):
            ids = CASE_ID.findall(case.get("name", ""))
            if not ids:
                continue
            if len(ids) != 1 or ids[0] not in manifest:
                raise ValueError(f"Unexpected case ID(s) {ids}")
            key = ids[0]
            suite = case.get("classname", "").replace("\\", "/")
            stem = Path(manifest[key]["test"]).stem
            if not (suite.rsplit("/", 1)[-1] == Path(manifest[key]["test"]).name
                    or suite.rsplit(".", 1)[-1] == stem):
                raise ValueError(f"{key} belongs to another suite")
            if key in REQUIRED_VARIANTS:
                match = re.search(r"\[([a-z_]+)\]$", case.get("name", ""))
                if match:
                    variants[key].add(match[1])
            outcomes[key].append(not any(case.find(tag) is not None
                                         for tag in ("error", "failure", "skipped")))
    result = {}
    for key in manifest:
        if not all(outcomes[key]):
            result[key] = "FAIL"
        elif not outcomes[key] or REQUIRED_VARIANTS.get(key, frozenset()) - variants[key]:
            result[key] = "MISSING"
        else:
            result[key] = "PASS"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    result = score(parser.parse_args().reports)
    for name, status in result.items():
        print(name, status)
    passed = sum(status == "PASS" for status in result.values())
    print(f"{passed}/64")
    raise SystemExit(int(passed != 64))
