"""Read-only GitHub develop/main mirror -> Meeting Copilot local dashboard.
Never runs git pull/checkout/reset/push on developer worktrees. Never touches other projects.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import threading
from queue import Queue
import subprocess
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = "nieshengkang/meeting-copilot"
ORIGIN = f"https://github.com/{REPO}.git"
BRANCHES = ("develop", "main")
ZONE = timezone(timedelta(hours=8))
DEFAULT_INTERVAL = 120
STORE_FOLDER = "MeetingCopilotCanvas"
SNAPSHOT_SUBDIR = "tmp/mc-canvas"
OUTPUT_NAME = "MeetingCopilot_AI研发文件全景"
CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ENV = {
    **os.environ,
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "Never",
    "GH_PROMPT_DISABLED": "1",
    "GH_NO_UPDATE_NOTIFIER": "1",
}


def clock() -> str:
    return datetime.now(ZONE).strftime("%Y-%m-%d %H:%M:%S")


def sanitize(text: str) -> str:
    s = str(text or "")
    s = re.sub(r"(?i)(gh[pousr]_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9_\-]{10,}|bearer\s+\S+)", "***", s)
    s = re.sub(r"https?://[^/\s:@]+:[^/\s@]+@", "https://***@", s)
    return s[:400]


def append_log(home: Path, message: str) -> None:
    log_path = home / "sync.log"
    try:
        if log_path.is_file() and log_path.stat().st_size > 512_000:
            tail = log_path.read_text(encoding="utf-8", errors="ignore")[-200_000:]
            log_path.write_text(tail, encoding="utf-8")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{clock()}] {sanitize(message)}\n")
    except OSError:
        pass


def run(*args: str, cwd: Path | None = None, timeout: int = 60) -> str:
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        env=ENV,
        check=True,
        timeout=timeout,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=CREATION_FLAGS,
    ).stdout.decode("utf-8", errors="replace").strip()


def git(repo: Path, *args: str, timeout: int = 150) -> str:
    return run("git", "--no-optional-locks", "-c", "core.hooksPath=NUL", *args, cwd=repo, timeout=timeout)


def api(path: str) -> Any:
    return json.loads(run("gh", "api", "--hostname", "github.com", f"repos/{REPO}/{path}", timeout=25))


def save_json(path: Path, info: dict[str, Any]) -> None:
    temp = path.with_suffix(".new")
    temp.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    for delay in (0.05, 0.1, 0.3, 0.6, None):
        try:
            temp.replace(path)
            return
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def login_shortcut_exists(key: str) -> bool:
    startup = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"
    return (startup / f"{STORE_FOLDER}-{key}.lnk").is_file()


def fetch(root: Path, mirror: Path) -> dict[str, str]:
    if not (mirror / "HEAD").exists():
        mirror.mkdir(parents=True, exist_ok=True)
        git(mirror, "init", "--bare", "-q")
        # Seed from local clone so history is not re-downloaded from scratch.
        try:
            git(mirror, "fetch", "--no-tags", str(root), *[f"refs/remotes/origin/{b}:refs/heads/{b}" for b in BRANCHES])
        except subprocess.CalledProcessError:
            pass
    git(
        mirror,
        "fetch",
        "--atomic",
        "--prune",
        "--tags",
        "--no-write-fetch-head",
        ORIGIN,
        "+refs/heads/release/*:refs/remotes/canvas/release/*",
        *[f"+refs/heads/{b}:refs/heads/{b}" for b in BRANCHES],
    )
    return {branch: git(mirror, "rev-parse", f"refs/heads/{branch}") for branch in BRANCHES}


def branch_data(mirror: Path, branch: str, sha: str) -> dict[str, Any]:
    text = git(mirror, "show", f"{sha}:WORK_STATE.md")
    phase = re.search(r"^\s*-\s*\*\*CURRENT_PHASE\*\*[ \t]*[:：·][ \t]*`?([A-Z0-9_]+(?: [A-Z0-9_]+)*)", text, re.M)
    updated = re.search(r"UPDATED_AT.*?(\d{4}-\d{2}-\d{2})", text)
    ledger = git(mirror, "show", f"{sha}:planning/ISSUE_CATALOG.csv")
    rows = csv.DictReader(io.StringIO(ledger.lstrip("\ufeff")), strict=True)
    if not {"issue_id", "status", "title"}.issubset(rows.fieldnames or []):
        raise ValueError("ledger schema mismatch")
    done: list[str] = []
    superseded = 0
    seen: set[str] = set()
    for row in rows:
        key = (row.get("issue_id") or "").strip()
        if not key or key in seen or None in row.values() or None in row:
            raise ValueError("ledger corrupt row")
        seen.add(key)
        st = (row.get("status") or "").strip().upper()
        if st == "DONE":
            done.append(key)
        elif st == "SUPERSEDED":
            superseded += 1

    tag = ""
    try:
        tags = git(mirror, "tag", "--points-at", sha).splitlines()
        ver_tags = sorted((t.strip() for t in tags if re.match(r"^v\d+\.\d+\.\d+$", t.strip())),
                          key=lambda t: tuple(map(int, t[1:].split("."))), reverse=True)
        tag = ver_tags[0] if ver_tags else ""
    except subprocess.SubprocessError:
        tag = ""

    result: dict[str, Any] = {
        "sha": sha,
        "phase": phase.group(1) if phase else "",
        "updated": updated.group(1) if updated else "",
        "tag": tag,
        "done": done,
        "superseded": superseded,
        "total": len(seen),
        "ci": "unknown",
        "pr": None,
        "run": None,
        "recent": [],
    }
    for line in git(mirror, "log", "-6", "--first-parent", "--format=%ct%x09%H%x09%s", sha).splitlines():
        if not line:
            continue
        ts, rev, title = line.split("\t", 2)
        result["recent"].append([datetime.fromtimestamp(int(ts), ZONE).strftime("%Y-%m-%d"), rev, sanitize(title)[:120]])

    try:
        runs = api(f"actions/runs?branch={branch}&event=push&head_sha={sha}&per_page=50").get("workflow_runs", [])
        matching = [r for r in runs if r.get("name") == "CI" and r.get("head_sha") == sha and r.get("head_branch") == branch]
        if matching:
            latest = max(matching, key=lambda r: int(r["id"]))
            result["ci"] = latest.get("conclusion") or latest.get("status") or "unknown"
            result["run"] = int(latest["id"])
        else:
            result["ci"] = "missing"
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or b"").decode("utf-8", errors="ignore").lower()
        result["ci"] = "forbidden" if ("403" in err or "401" in err or "forbidden" in err or "unauthorized" in err) else "unknown"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, json.JSONDecodeError):
        result["ci"] = "unknown"

    try:
        pulls = api(f"commits/{sha}/pulls")
        if isinstance(pulls, list):
            for pr in pulls:
                if pr.get("merged_at") and pr.get("base", {}).get("ref") == branch and pr.get("merge_commit_sha") == sha:
                    result["pr"] = int(pr["number"])
                    break
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, json.JSONDecodeError):
        result["prUnavailable"] = True
    if branch == "main" and tag:
        result["release"] = "unknown"
        try:
            release = api(f"releases/tags/{tag}")
            if release.get("tag_name") == tag and release.get("published_at") and release.get("draft") is False:
                result["release"] = "prerelease" if release.get("prerelease") else "published"
                assets = release.get("assets")
                if isinstance(assets, list):
                    result["packages"] = [
                        item["name"] for item in assets if isinstance(item, dict)
                        and item.get("state") == "uploaded" and isinstance(item.get("name"), str)
                        and re.fullmatch(r"[\w .()+-]{1,160}\.(?:msi|exe|apk|aab|ipa|msix|zip)", item["name"], re.I)
                    ]
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            pass  # A private/absent Release may be indistinguishable from missing permissions.
    return result


def export_tree(mirror: Path, sha: str, cache: Path) -> Path:
    folder = cache / sha
    if folder.exists():
        return folder
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(cache)) as work:
        archive = Path(work) / "export.zip"
        git(mirror, "archive", "--format=zip", "-0", "-o", str(archive), sha)
        tree = Path(work) / "tree"
        tree.mkdir()
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                if item.is_dir() or (item.external_attr >> 16) & 0o170000 == 0o120000:
                    continue
                parts = item.filename.split("/")
                if any(part in ("", ".", "..", ".git") or ":" in part or "\\" in part for part in parts):
                    raise ValueError("unsafe archive path")
                extracted = z.extract(item, tree)
                stamp = datetime(*item.date_time).timestamp()
                os.utime(extracted, (stamp, stamp))
        tree.rename(folder)
    return folder


def load_renderer() -> Any:
    spec = importlib.util.spec_from_file_location("mc_refresh_canvas", HERE / "refresh_canvas.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 refresh_canvas.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def local_signature(root: Path, renderer, cfg: dict) -> str:
    # Track repeated saves to the same dirty file as well as branch switches and deletions.
    h = hashlib.sha256(git(root, "rev-parse", "HEAD").encode())
    h.update(git(root, "rev-parse", "--abbrev-ref", "HEAD").encode())
    h.update(git(root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/tags").encode())
    exclude = [re.compile(p, re.I) for p in cfg.get("excludePatterns", [])]
    changes = renderer.run_git(root, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
    for entry in changes.split("\0"):
        if not entry or renderer.is_excluded(entry[3:], exclude):
            continue
        h.update(entry.encode())
        try:
            stat = (root / entry[3:]).lstat()
        except FileNotFoundError:
            continue
        h.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode())
    for rel in ("WORK_STATE.md", "planning/ISSUE_CATALOG.csv", "planning/OPEN_DECISIONS.md"):
        if (root / rel).is_file():
            h.update((root / rel).read_bytes())
    return h.hexdigest()


def heartbeat(root: Path, status: dict[str, Any], key: str) -> None:
    path = root / SNAPSHOT_SUBDIR
    if not path.resolve().is_relative_to(root.resolve()):
        return
    path.mkdir(parents=True, exist_ok=True)
    payload = {
        "kind": "mc-sync",
        "checked": status.get("checked"),
        "localChecked": status.get("localChecked"),
        "lastSuccess": status.get("lastSuccess"),
        "failed": bool(status.get("error")),
        "error": status.get("error") or "",
        "watching": bool(status.get("watching", False)),
        "loginEnabled": login_shortcut_exists(key),
    }
    tmp = path / "status.new"
    tmp.write_text(f'<script>parent.postMessage({json.dumps(payload, ensure_ascii=False)},"*")</script>', encoding="utf-8")
    tmp.replace(path / "status.html")


def resolve_template_dir(root: Path) -> Path:
    project = root / "docs/diagram/canvas"
    if (project / "base-template.html").is_file():
        return project
    installed = HERE.parent / "docs" / "diagram" / "canvas"
    if (installed / "project-config.json").is_file() and (installed / "base-template.html").is_file():
        return installed
    return root / "docs" / "diagram" / "canvas"


def read_remote(root: Path, home: Path) -> dict:
    mirror = home / "mirror.git"
    origin_url = git(root, "remote", "get-url", "origin").rstrip("/").removesuffix(".git")
    expected_url = ORIGIN.rstrip("/").removesuffix(".git")
    if origin_url != expected_url:
        raise ValueError("unexpected origin url")

    heads = fetch(root, mirror)
    remote: dict[str, Any] = {b: branch_data(mirror, b, heads[b]) for b in BRANCHES}
    sha = heads["develop"]
    remote["repo"] = REPO
    remote["ahead"] = int(git(mirror, "rev-list", "--count", f"{heads['main']}..{sha}"))
    remote["behind"] = int(git(mirror, "rev-list", "--count", f"{sha}..{heads['main']}"))

    return remote


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def cached_remote(root: Path, home: Path) -> dict:
    remote = read_json(home / "remote.json")
    if not remote:
        # Upgrade an existing develop-only installation without waiting for GitHub.
        path = root / "docs/diagram" / (OUTPUT_NAME + ".html")
        if path.exists():
            match = re.search(r'<script type="application/json" id="data">(.*?)</script>', path.read_text("utf-8"), re.S)
            if match:
                try:
                    remote = json.loads(match[1]).get("remote") or {}
                except ValueError:
                    return {}
    if not all(re.fullmatch("[a-f0-9]{40}", remote.get(b, {}).get("sha", "")) for b in BRANCHES):
        return {}
    if not (home / "mirror.git/HEAD").is_file():
        return {}
    return remote


def semver(value: str) -> tuple:
    match = re.fullmatch(r"[vV]?(\d+)\.(\d+)\.(\d+)", value or "")
    return tuple(map(int, match.groups())) if match else ()


def release_context(root: Path, mirror: Path) -> dict:
    """Only completed version numbers backed by a matching committed package."""
    result = {"designs": [slug for slug in ("ling-wave23", "ling-desktop", "xiaoqi-v2")
                          if (root / "design-system/meeting-copilot" / slug / "index.html").is_file()]}
    candidates = []
    for repo, prefix, origin in [(root, "refs/heads/release/", "local"),
                                 (mirror, "refs/remotes/canvas/release/", "mirror")]:
        if not repo.is_dir():
            continue
        refs = git(repo, "for-each-ref", "--format=%(refname) %(objectname) %(committerdate:unix) %(committerdate:short)", prefix)
        for row in refs.splitlines():
            ref, sha, stamp, date = row.split()
            version = ref.removeprefix(prefix)
            if version.startswith("v") and semver(version):
                candidates.append((semver(version), int(stamp), origin, version, sha, date, repo))
    for number, _, origin, version, sha, date, repo in sorted(candidates, reverse=True):
        try:
            pkg = json.loads(git(repo, "show", f"{sha}:frontend/package.json"))
            if semver(pkg.get("version")) != number:
                continue
            for path in ("WORK_STATE.md", "planning/ISSUE_CATALOG.csv"):
                git(repo, "cat-file", "-e", f"{sha}:{path}")
        except (subprocess.CalledProcessError, ValueError):
            continue
        result.update(version=version, head=sha[:7], sha=sha, date=date, origin=origin)
        break
    return result


def latest_source(views: dict, remote: dict) -> str:
    priorities = {"local": 0, "main": 1, "develop": 2, "latest": 3}
    tag = semver(remote.get("main", {}).get("tag"))
    if tag and tag == semver(views["main"]["phase"]):
        priorities["main"] = 4
    return max(views, key=lambda k: (semver(views[k]["phase"]), priorities[k]))


def ledger_refs(root: Path, remote: dict) -> dict:
    """Only use a local docs child of the exact successful PR merge."""
    refs = git(root, "for-each-ref", "--format=%(refname) %(objectname) %(parent)",
               "refs/heads/docs/ledger-auto/")
    found = {}
    for line in refs.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        ref, commit, base = parts
        if ref != "refs/heads/docs/ledger-auto/" + base:
            continue
        for name in BRANCHES:
            snap = remote.get(name, {})
            if snap.get("sha") == base and snap.get("pr") and snap.get("ci") == "success":
                found[name] = commit
    return found


def reviewed_tree(root, cache, base, commit):
    paths = git(root, "diff", "--name-only", base, commit).splitlines()
    reports = [p for p in paths if re.fullmatch(
        r"planning/progress/\d{4}-\d{2}-\d{2}/ledger-auto/" + base + r"\.json", p)]
    if len(reports) != 1 or set(paths) - {"planning/ISSUE_CATALOG.csv", *reports}:
        raise ValueError("Unexpected files in ledger commit")
    folder = export_tree(root, commit, cache)
    audit = json.loads((folder / reports[0]).read_text("utf8"))
    if audit.get("sha") != base:
        raise ValueError("Ledger does not match merge")
    return folder, audit


class Dashboard:
    """Only this writer publishes the page. Fetching never blocks local polling."""

    def __init__(self, root: Path, home: Path, status: dict):
        self.root, self.home, self.status = root, home, status
        self.template = resolve_template_dir(root)
        self.renderer = load_renderer()
        self.views = {}
        self.output = root / "docs/diagram" / OUTPUT_NAME
        self.cache = root / SNAPSHOT_SUBDIR
        for path in (self.output.parent, self.cache):
            if not path.resolve().is_relative_to(root):
                raise ValueError("invalid output path")

    def publish(self, remote: dict) -> None:
        cfg = self.renderer.load_config(self.template)
        assets = [Path(__file__), HERE / "refresh_canvas.py", *sorted(self.template.glob("*"))]
        stamp = [digest(p) for p in assets if p.is_file()]
        local_hash = local_signature(self.root, self.renderer, cfg)
        meta = {k: v for k, v in remote.items() if k not in ("generated", "prefix")}
        # Version history can change without moving either branch head.
        mirror = self.home / "mirror.git"
        tag_refs = git(mirror, "for-each-ref", "--format=%(refname) %(objectname)", "refs/tags") if remote and mirror.is_dir() else ""
        tag_key = hashlib.sha256(tag_refs.encode()).hexdigest()
        context = release_context(self.root, mirror)
        reviews = ledger_refs(self.root, remote)
        revision = hashlib.sha256(json.dumps([stamp, local_hash, meta, tag_key, context, reviews, clock()[:10]],
                                               sort_keys=True).encode()).hexdigest()[:24]
        paths = [self.output.with_suffix(ext) for ext in (".html", ".md")]
        heads = {b: remote[b]["sha"] for b in BRANCHES} if remote else {}
        if context.get("sha"):
            heads["latest"] = context["sha"]
        self.status.update(localChecked=clock(), changed=False)
        if (revision == self.status.get("fingerprint")
                and all(p.is_file() and digest(p) == self.status.get(p.suffix) for p in paths)
                and all((self.cache / sha).is_dir() for sha in [*heads.values(), *reviews.values()])):
            return
        all_views = {}
        for name in ["local", *heads]:
            sha = heads.get(name)
            candidate = name == "latest"
            repo = self.root if candidate and context["origin"] == "local" else mirror
            meta_view = {name: {"sha": sha}} if candidate else remote
            review = reviews.get(name)
            key = (sha or local_hash, review, tuple(stamp), tag_key if sha else "", meta_view[name].get("tag") if sha else "", clock()[:10])
            source = self.root if not sha else export_tree(repo, sha, self.cache)
            if self.views.get(name, (None,))[0] != key:
                if review:
                    source, audit = reviewed_tree(self.root, self.cache, sha, review)
                    if audit["branch"] != name or audit["pr"] != remote[name]["pr"]:
                        raise ValueError("Ledger PR mismatch")
                if not (source / "WORK_STATE.md").is_file():
                    raise ValueError(f"{name}: missing WORK_STATE.md")
                data = self.renderer.build_data(self.root, source, self.template,
                    remote=meta_view if sha else None, mirror=repo if sha else None, view=name)
                if candidate:
                    data.update(branch="release/" + context["version"], phaseName="发布分支", phaseTail="RELEASE_PREP")
                if review:
                    data["ledgerReview"] = dict(commit=review[:7], done=len(audit["done"]), held=audit["held"])
                if not data["tasks"] or not data["state"]:
                    raise ValueError(f"{name}: incomplete progress data")
                self.views[name] = (key, data)
            prefix = f"{SNAPSHOT_SUBDIR}/{review or sha}/" if sha else ""
            all_views[name] = dict(self.views[name][1], view=name, rev=revision,
                                   remote=dict(remote, prefix=prefix) if remote else None, snapshotPrefix=prefix)

        # Do not write adjusted counts back to the raw mirror metadata.
        if remote:
            remote = dict(remote)
            for name in reviews:
                remote[name] = dict(remote[name], done=[t["id"] for t in all_views[name]["tasks"] if t["status"] == "DONE"])
            for item in all_views.values():
                item["remote"] = dict(remote, prefix=item["snapshotPrefix"])
        # Keep the default snapshot independent of the original checkout. Prefer
        # a tagged main over a release candidate at the same package version.
        selected = latest_source(all_views, remote)
        local = all_views["local"]
        candidate = all_views.pop("latest", None)
        data = dict(candidate if selected == "latest" else all_views[selected])
        all_views["workspace"] = all_views.pop("local")
        data.update(view="latest", views=all_views, time=clock(), releaseContext=context)
        html = self.renderer.render_html(data, self.root, self.template, revision)
        md = self.renderer.render_markdown(data)
        self.renderer.publish_pair(self.output, html, md)
        self.status.update(fingerprint=revision, generated=data["time"], changed=True,
                           files=len(data["files"]), tasks=len(data["tasks"]), heads=heads,
                           localBranch=local["branch"], localHead=local["head"],
                           latestBranch=data["branch"], latestVersion=data["phase"], latestHead=data["head"], ledgerReviews=reviews,
                           ci={b: remote[b]["ci"] for b in BRANCHES if b in remote})
        for p in paths:
            self.status[p.suffix] = digest(p)
        append_log(self.home, f"updated local={local['head']} default={data['head']} " +
                   " ".join(f"{b}={sha[:7]}" for b, sha in heads.items()) + f" files={len(data['files'])}")
        self.prune({**heads, **{"ledger-" + k: v for k,v in reviews.items()}})

    def prune(self, heads: dict) -> None:
        # Keep active snapshots and the previous set for open tabs.
        recent = list(dict.fromkeys([*heads.values(), *self.status.get("trees", [])]))
        for old in recent[10:]:
            folder = self.cache / old
            if (re.fullmatch("[0-9a-f]{40}", old) and folder.is_dir()
                    and folder.resolve() == self.cache.resolve() / old):
                try:
                    shutil.rmtree(folder)
                except OSError:
                    append_log(self.home, f"cache busy: {old[:7]}")
        self.status["trees"] = recent[:10]


def fetch_worker(root: Path, home: Path, results: Queue) -> None:
    try:
        results.put(read_remote(root, home))
    except Exception as exc:
        results.put(exc)


def synchronize(root: Path, home: Path, status: dict, key: str, watch: bool, interval: int) -> None:
    dashboard = Dashboard(root, home, status)
    remote = cached_remote(root, home)
    results = Queue()
    next_remote = next_local = 0.0
    busy = False
    wake = home / "refresh"
    if watch:
        (home / "paused").unlink(missing_ok=True)
    status.update(watching=watch, pid=os.getpid(), interval=interval, localInterval=5, syncing=False)
    save_json(home / "status.json", status)
    while not (home / "stop").exists():
        now = time.monotonic()
        check = now >= next_local
        if not busy and (now >= next_remote or wake.exists()):
            wake.unlink(missing_ok=True)
            busy = True
            status.update(syncing=True)
            save_json(home / "status.json", status)
            threading.Thread(target=fetch_worker, args=(root, home, results), daemon=True).start()
            check = True
        finished = busy and not results.empty()
        if finished:
            busy = False
            next_remote = now + interval
            result = results.get()
            status.update(checked=clock(), syncing=False)
            if isinstance(result, Exception):
                status.update(remoteError=type(result).__name__, failed=clock())
                append_log(home, f"remote error: {type(result).__name__}: {result}")
            else:
                remote = dict(result, generated=clock())
                status.update(remoteError=None, fetched=clock())
            check = True
        if check:
            next_local = now + 5
            try:
                dashboard.publish(remote)
                if remote and status.get("fetched") and not status.get("remoteError"):
                    if status.get("lastSuccess") != status["fetched"]:
                        save_json(home / "remote.json", remote)
                        status["lastSuccess"] = status["fetched"]
                status.update(localError=None)
            except Exception as exc:
                status.update(localError=type(exc).__name__, failed=clock())
                append_log(home, f"render error: {type(exc).__name__}: {exc}")
            status["error"] = status.get("localError") or status.get("remoteError")
            save_json(home / "status.json", status)
            try:
                heartbeat(root, status, key)
            except OSError as exc:
                append_log(home, f"heartbeat: {exc}")
            if not watch and finished:
                return
        time.sleep(0.3)


def main() -> None:
    parser = argparse.ArgumentParser(description="Meeting Copilot 三视角同步器")
    parser.add_argument("mode", choices=["watch", "once", "status", "stop"])
    parser.add_argument("--root", type=Path, default=HERE.parent)
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL)
    opt = parser.parse_args()
    root = opt.root.resolve()
    key = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()[:16]
    home = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / STORE_FOLDER / key
    home.mkdir(parents=True, exist_ok=True)
    state_path, stop_path = home / "status.json", home / "stop"
    if opt.mode == "stop":
        (home / "paused").touch()
        stop_path.touch()
        return

    import msvcrt
    with (home / "lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            held = False
        except OSError:
            held = True
        status = read_json(state_path)
        if opt.mode == "status":
            status.update(active=held and bool(status.get("watching")),
                          loginEnabled=login_shortcut_exists(key), storeDir=str(home))
            print(json.dumps(status, ensure_ascii=False))
            return
        if held:
            if opt.mode == "once":
                (home / "refresh").touch()
                print("已通知运行中的守护进程立即同步")
            return
        stop_path.unlink(missing_ok=True)
        try:
            synchronize(root, home, status, key, opt.mode == "watch", max(15, opt.interval))
        finally:
            status.update(watching=False, syncing=False)
            save_json(state_path, status)
            heartbeat(root, status, key)
        if opt.mode == "once":
            print(json.dumps(status, ensure_ascii=False))
            if status.get("error"):
                raise SystemExit(1)


if __name__ == "__main__":
    main()
