"""Reconcile reviewed tasks against a merged snapshot, without changing a checkout."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CATALOG = "planning/ISSUE_CATALOG.csv"
KEY = hashlib.sha256(os.path.normcase(str(ROOT)).encode()).hexdigest()[:16]
HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MeetingCopilotCanvas" / KEY
MIRROR = HOME / "mirror.git"
REF = "refs/heads/docs/ledger-auto/"
REPO = "nieshengkang/meeting-copilot"
URL = "https://github.com/" + REPO


def git(*args, repo=ROOT, data=None, index=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.hooksPath=NUL", *args],
                          cwd=repo, input=data, stdout=subprocess.PIPE, check=True,
                          env=env, timeout=90).stdout.decode("utf8")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def parse(text):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    rows = {}
    for row in reader:
        key = row["issue_id"]
        check(key and key not in rows and None not in row and None not in row.values(), "invalid ledger")
        rows[key] = row
    check(rows, "empty ledger")
    return rows


def revised(text, proofs, read):
    """The reviewer supplies explicit decisions. Never classify natural language as PASS."""
    rows = parse(text)
    check(isinstance(proofs, dict), "expected decisions by task ID")
    evidence = {}
    for key, decision in proofs.items():
        row = rows[key]
        check(row["status"] == "REVIEW", key + " is not REVIEW")
        check(key not in {"M22-OPS-001", "M23-QA-003"} and
              not re.search(r"真机|实云|人工(验收|审批)|真实(声卡|环境|模型)|GUI/UAC|S14", row["title"] + row["notes"]),
              key + " requires manual acceptance")
        check(decision.get("scope") == "offline" and decision.get("criteria") == "PASS"
              and decision.get("tests") == "PASS" and decision.get("review") == "PASS",
              key + " incomplete acceptance")
        deps = set(re.split(r"[,，、;；/\s]+", row["dependencies"])) - {"", "无", "-", "None"}
        check(all(d in rows and (rows[d]["status"] == "DONE" or d in proofs) for d in deps),
              key + " unresolved dependencies")
        path = decision["evidence"]
        check(re.fullmatch(r"planning/progress/\d{4}-\d{2}-\d{2}/[\w./-]+\.(?:md|csv|json|txt)", path)
              and ".." not in path and path in row["pr_or_evidence"], key + " invalid evidence")
        if path not in evidence:
            evidence[path] = read(path)
        named = [line for line in evidence[path].splitlines()
                 if re.search(r"(?<![\w-])" + re.escape(key) + r"(?![\w-])", line)]
        check(named and not any(re.search(r"\b(?:NOT_EXECUTED|FAIL(?:ED)?|BLOCKED|SKIPPED)\b|未通过|未执行", s, re.I)
                                for s in named), key + " missing or conflicting evidence")
        check(read(row["source"]).strip(), key + " missing task specification")
    pending = set(proofs)
    while pending:
        ready = {key for key in pending if not pending.intersection(
            re.split(r"[,，、;；/\s]+", rows[key]["dependencies"]))}
        check(ready, "dependency cycle")
        pending -= ready
    for key in proofs:
        rows[key]["status"] = "DONE"
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, list(next(iter(rows.values()))), lineterminator="\r\n" if "\r\n" in text else "\n")
    writer.writeheader()
    writer.writerows(rows.values())
    result = ("\ufeff" if text.startswith("\ufeff") else "") + buf.getvalue()
    check(parse(result) == rows, "ledger round trip failed")
    return result


def current():
    return json.loads((HOME / "remote.json").read_text("utf8"))


def registration(branch, sha, repo):
    """Compute the permitted contract changes from this exact Git tree."""
    raw = git("show", sha + ":" + CATALOG, repo=repo)
    if branch != "develop":
        return raw, {}
    spec = importlib.util.spec_from_file_location("wave_catalog", ROOT / "scripts/wave_catalog.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    paths = git("ls-tree", "-r", "--name-only", "-z", sha, "--", "planning", repo=repo).split("\0")
    text = module.augment_files(raw, paths, lambda p: git("show", sha + ":" + p, repo=repo))
    before = parse(raw)
    return text, {k: r["status"] for k, r in parse(text).items() if r != before.get(k)}


def receipt_path(info):
    date = info["recent"][0][0]
    check(re.fullmatch(r"\d{4}-\d{2}-\d{2}", date), "bad date")
    return f"planning/progress/{date}/ledger-auto/{info['sha']}.json"


def previous_review(info, registered):
    """An older, report-only audit can be archived once for newly discovered Wave cards."""
    sha = info["sha"]
    old = git("for-each-ref", "--format=%(objectname)", REF + sha).strip()
    if not old:
        return "0" * 40
    if (registered and re.fullmatch("[a-f0-9]{40}", old)
            and git("show", "-s", "--format=%P", old).strip() == sha
            and git("diff", "--name-status", sha, old).splitlines() == ["A\t" + receipt_path(info)]):
        return old
    return None


def pending():
    remote = current()
    for name in ("develop", "main"):
        info = remote[name]
        sha = info["sha"]
        raw, registered = registration(name, sha, MIRROR)
        if previous_review(info, registered) is None:
            continue
        rows = parse(raw)
        print(json.dumps(dict(branch=name, sha=sha, ci=info["ci"], run=info["run"], pr=info["pr"],
                              registered=registered,
                              review=[k for k,r in rows.items() if r["status"]=="REVIEW"],
                              blocked=[k for k,r in rows.items() if r["status"]=="BLOCKED"])))


def apply(request):
    branch, sha = request["branch"], request["sha"]
    check(branch in ("develop", "main") and re.fullmatch("[a-f0-9]{40}", sha), "bad target")
    state = current()[branch]
    check(state["sha"] == sha and state["ci"] == "success" and state["run"]
          and state["pr"] and state["pr"] == request["pr"], "merge or successful CI missing")
    check(git("rev-parse", "refs/heads/" + branch, repo=MIRROR).strip() == sha, "stale snapshot")
    def read(path):
        check(path.startswith(("planning/", "docs/")) and ".." not in path, "bad evidence path")
        return git("show", sha + ":" + path, repo=MIRROR)
    raw, registered = registration(branch, sha, MIRROR)
    check(registered == request.get("registered", {}), "confirm pending Wave registrations")
    old = previous_review(state, registered)
    if old is None:
        print("already reviewed", sha)
        return
    decisions = request["done"]
    result = revised(raw, decisions, read) if decisions else raw
    held = request["held"]
    outstanding = {k for k,r in parse(raw).items() if r["status"] in ("REVIEW","BLOCKED")}
    check(set(held) == outstanding - set(decisions), "account for every remaining task")
    check(all(v in ("manual","blocked","missing","conflict","dependency","out-of-scope")
              for v in held.values()), "invalid reason")
    ref = REF + sha
    if old != "0" * 40:
        check(not git("ls-remote", "--heads", URL+".git", ref).strip(), "audit branch already published")
        head = ref.removeprefix("refs/heads/")
        check(not github(f"pulls?state=all&base=develop&head=nieshengkang:{head}"), "audit already published")
    git("fetch", "--no-tags", "--no-write-fetch-head", str(MIRROR), sha)
    report = receipt_path(state)
    record = dict(branch=branch, sha=sha, pr=state["pr"], ci=state["run"], held=held,
                  done={k: {f:v[f] for f in ("scope","criteria","tests","review","evidence")}
                        for k,v in decisions.items()})
    if registered:
        record["registered"] = registered
    with tempfile.TemporaryDirectory() as tmp:
        idx = Path(tmp) / "index"
        git("read-tree", sha, index=idx)
        files = {report: json.dumps(record, ensure_ascii=False, indent=2)+"\n"}
        if decisions or registered:
            files[CATALOG] = result
        for path, text in files.items():
            blob = git("hash-object", "-w", "--stdin", data=text.encode("utf8")).strip()
            git("update-index", "--add", "--cacheinfo", "100644", blob, path, index=idx)
        tree = git("write-tree", index=idx).strip()
    commit = git("commit-tree", tree, "-p", sha, "-m",
                 f"docs(ledger): audit #{state['pr']} on {branch}, sync {len(registered)} cards, accept {len(decisions)} reviews").strip()
    check(current()[branch]["sha"] == sha, "branch advanced during audit")
    if old != "0" * 40:
        git("update-ref", "refs/ledger-archive/" + sha + "/" + old, old)
    git("update-ref", ref, commit, old)
    print(ref, commit)


def github(endpoint, body=None):
    args = ["gh", "api", "--hostname", "github.com", "repos/" + REPO + "/" + endpoint]
    if body is not None:
        args.extend(["--method", "POST", "--input", "-"])
    result = subprocess.run(args, cwd=ROOT, check=True, timeout=45, stdout=subprocess.PIPE,
                            input=None if body is None else json.dumps(body).encode("utf8"),
                            env=dict(os.environ, GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1"))
    return json.loads(result.stdout)


def validate_commit(sha, commit, state):
    check(git("show", "-s", "--format=%P", commit).strip() == sha, "unexpected ledger parent")
    report = f"planning/progress/{state['recent'][0][0]}/ledger-auto/{sha}.json"
    changes = git("diff", "--no-renames", "--name-status", sha, commit).splitlines()
    if changes == ["A\t" + report]:
        return None
    check(sorted(changes) == sorted(["M\t" + CATALOG, "A\t" + report]), "unexpected PR paths")
    check(all(s.startswith("100644 blob ") for s in
              git("ls-tree", commit, "--", CATALOG, report).splitlines()), "unexpected file mode")
    git("diff", "--check", sha, commit)
    receipt = git("show", commit + ":" + report)
    record = json.loads(receipt)
    check(receipt == json.dumps(record, ensure_ascii=False, indent=2)+"\n","unexpected receipt content")
    check(set(record) - {"registered"} == {"branch","sha","pr","ci","done","held"} and
          record["branch"] == "develop" and record["sha"] == sha and
          record["pr"] == state["pr"] and record["ci"] == state["run"], "stale receipt")
    raw = git("show", sha + ":" + CATALOG)
    original = parse(raw)
    if "registered" in record:
        raw, actual = registration("develop", sha, ROOT)
        check(actual and actual == record["registered"], "unverified Wave registration")
    projected = parse(raw)
    done, held = record["done"], record["held"]
    check((done or record.get("registered")) and all(set(d) == {"scope","criteria","tests","review","evidence"} for d in done.values()),
          "unexpected acceptance fields")
    check(set(held) == {k for k,r in projected.items() if r["status"] in ("REVIEW","BLOCKED")} - set(done)
          and all(v in ("manual","blocked","missing","conflict","dependency","out-of-scope")
                  for v in held.values()), "invalid outstanding tasks")
    check(all(re.fullmatch(r"M\d+-[A-Z0-9-]+-\d+", k) for k in [*done,*held]), "invalid task ID")
    expected = revised(raw, done, lambda path: git("show", sha + ":" + path)) if done else raw
    check(expected == git("show", commit + ":" + CATALOG), "ledger does not match acceptance")
    return record, report, len(projected), sum(r["status"]=="DONE" for r in original.values())


def publish():
    state = current()["develop"]
    sha = state["sha"]
    check(re.fullmatch("[a-f0-9]{40}",sha), "invalid snapshot")
    ref = REF + sha
    commit = git("for-each-ref","--format=%(objectname)",ref).strip()
    if not commit:
        print("No reviewed develop snapshot yet")
        return
    check(re.fullmatch("[a-f0-9]{40}",commit) and state["ci"]=="success" and
          state["pr"] and state["run"], "awaiting merge and CI")
    head = ref.removeprefix("refs/heads/")
    previous = github(f"pulls?state=all&base=develop&head=nieshengkang:{head}")
    if previous:
        pr = previous[0]
        check(pr["head"]["sha"] == commit, "PR head changed, manual review required")
        print("Existing", pr["state"], pr["html_url"])
        return
    checked = validate_commit(sha, commit, state)
    if checked is None:
        print("No ledger changes")
        return
    audit, report, total, before = checked
    merged = github(f"pulls/{state['pr']}")
    run = github(f"actions/runs/{state['run']}")
    check(merged["merged"] and merged["merge_commit_sha"]==sha and merged["base"]["ref"]=="develop",
          "base PR not merged")
    check(run["head_sha"]==sha and run["head_branch"]=="develop" and run["event"]=="push" and
          run["name"]=="CI" and run["conclusion"]=="success", "unverified merge CI")
    check(github("branches/develop")["commit"]["sha"] == sha, "refresh develop before publishing")
    # A later integration can have the same set of still unmerged ledger changes.
    for pr in github("pulls?state=open&base=develop&per_page=100"):
        other = pr["head"]
        if (other["repo"] or {}).get("full_name") != REPO or not re.fullmatch(
                r"docs/ledger-auto/[0-9a-f]{40}", other["ref"]):
            continue
        if git("for-each-ref","--format=%(objectname)","refs/heads/"+other["ref"]).strip() != other["sha"]:
            continue
        if git("rev-parse", other["sha"]+":"+CATALOG) == git("rev-parse", commit+":"+CATALOG):
            print("Equivalent open PR", pr["html_url"])
            return
    registered = audit.get("registered", {})
    n = len(audit["done"]) + list(registered.values()).count("DONE")
    title = f"docs(ledger): 同步 #{state['pr']} 后的任务台账（登记或更新 {len(set(registered) | set(audit['done']))} 项）"
    remaining = "、".join(audit["held"]) or "无"
    body = f"""## 台账更新

基于 #{state['pr']} 合并提交 `{sha[:7]}`，按 Wave 任务表、批次签审及逐项验收记录补登或更新 {len(registered)} 项，另复核通过 {len(audit['done'])} 项。登记总数 {total}，完成数由 {before} 变为 {before+n}。

仍在评审中或受阻的任务为 {remaining}。本次仅更新 `{CATALOG}` 和逐卡核对记录，无业务代码、接口、数据库、依赖或开关变化。

## 核验与边界

- [合并后的 CI]({URL}/actions/runs/{state['run']}) 已通过。
- [逐卡验收路径及保留原因]({URL}/blob/{commit}/{report})。核对原始台账、任务号、前置依赖、验收资料及独立复审，校验 CSV 回读和 git diff --check。
- 本次核对使用已有测试记录，未重新执行产品测试。离线结论不覆盖真实声卡、实云、人工验收或发布批准。

## 回退

如发现验收记录有误，撤销本次文档变更，保留原验收证据。"""
    subprocess.run(["git", "-c", "push.followTags=false", "push", "--no-force",
                    URL+".git", commit+":"+ref], cwd=ROOT, timeout=90, check=True,
                   env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    check(github("branches/develop")["commit"]["sha"] == sha, "develop advanced during push")
    created = github("pulls", dict(title=title,body=body,head=head,base="develop"))
    check(created["head"]["sha"]==commit and created["base"]["ref"]=="develop", "verify PR head")
    print(created["html_url"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("pending", "apply", "publish"))
    action = parser.parse_args().action
    if action == "pending":
        pending()
    elif action == "publish":
        publish()
    else:
        apply(json.loads(sys.stdin.buffer.read().decode("utf-8-sig")))
