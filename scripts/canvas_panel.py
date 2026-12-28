"""Localhost-only controls with an optional separate, read-only LAN viewer.

Serves `docs/diagram/MeetingCopilot_AI研发文件全景.html` strictly on `127.0.0.1`
and exposes CSRF-protected endpoints to start/stop/observe `Manage-CanvasSync.ps1`.
The optional viewer uses Node.js and a machine-local, explicitly selected private IP.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import ipaddress
import shutil
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HTML_REL = "docs/diagram/MeetingCopilot_AI研发文件全景.html"
MANAGE_PS1 = ROOT / "scripts" / "Manage-CanvasSync.ps1"
SYNC_PY = ROOT / "scripts" / "sync_canvas.py"
STORE_FOLDER = "MeetingCopilotCanvas"
CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CSRF_TOKEN = secrets.token_urlsafe(24)
MANAGE_LOCK = threading.Lock()
SYNC_ONCE_LOCK = threading.Lock()
SYNC_ONCE_STATE: dict[str, Any] = {"running": False, "lastResult": None}


def project_key(root: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(root.resolve())).encode()).hexdigest()[:16]


def store_dir(root: Path) -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / STORE_FOLDER / project_key(root)


def sanitize(text: str) -> str:
    s = str(text or "")
    s = re.sub(r"(?i)(gh[pousr]_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9_\-]{10,}|bearer\s+\S+)", "***", s)
    s = re.sub(r"https?://[^/\s:@]+:[^/\s@]+@", "https://***@", s)
    return s


def read_log_tail(home: Path, max_lines: int = 50) -> list[str]:
    log_file = home / "sync.log"
    if not log_file.is_file():
        return []
    try:
        lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        return [sanitize(line) for line in lines[-max_lines:]]
    except OSError:
        return []


def read_status(root: Path) -> dict[str, Any]:
    home = store_dir(root)
    info: dict[str, Any] = {
        "watching": False,
        "active": False,
        "loginEnabled": False,
        "storeDir": str(home),
        "projectRoot": str(root.resolve()),
        "syncOnce": dict(SYNC_ONCE_STATE),
        "logs": read_log_tail(home, 50),
    }
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(SYNC_PY), "status", "--root", str(root)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            check=False,
            creationflags=CREATION_FLAGS,
        )
        if proc.returncode == 0:
            raw = proc.stdout.decode("utf-8", errors="replace").strip()
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    info.update(parsed)
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError) as exc:
        info["probeError"] = type(exc).__name__
    info["logs"] = read_log_tail(home, 50)
    info["syncOnce"] = dict(SYNC_ONCE_STATE)
    info["projectRoot"] = str(root.resolve())
    return info


def run_manage(action: str, interval: int | None = None) -> tuple[bool, str]:
    with MANAGE_LOCK:
        return _manage(action, interval)


def _manage(action: str, interval: int | None = None) -> tuple[bool, str]:
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(MANAGE_PS1), "-Action", action]
    if interval is not None and action == "start":
        cmd.extend(["-Interval", str(max(15, int(interval)))])
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=45,
            check=False,
            creationflags=CREATION_FLAGS,
        )
        out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace").strip()
        return proc.returncode == 0, sanitize(out)[:600]
    except (subprocess.SubprocessError, OSError) as exc:
        return False, f"{type(exc).__name__}: {exc}"


def supervise(ended: threading.Event) -> None:
    # Only recover unexpected exits. A deliberate stop is shared across panel instances.
    home = store_dir(ROOT)
    while not ended.wait(10):
        if (home / "paused").exists() or SYNC_ONCE_LOCK.locked():
            continue
        state = read_status(ROOT)
        if not state.get("active") and not state.get("probeError"):
            with MANAGE_LOCK:
                if not (home / "paused").exists():
                    ok, msg = _manage("start")
                    print("同步守护恢复" if ok else f"恢复失败，稍后重试 {msg}", flush=True)


def start_sync_once(root: Path) -> tuple[bool, str]:
    if not SYNC_ONCE_LOCK.acquire(blocking=False):
        return False, "已有一次手动同步正在执行"

    def _worker() -> None:
        SYNC_ONCE_STATE.update(running=True, lastResult=None)
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", str(SYNC_PY), "once", "--root", str(root)],
                cwd=str(root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=180,
                check=False,
                creationflags=CREATION_FLAGS,
            )
            if proc.returncode == 0:
                SYNC_ONCE_STATE.update(running=False, lastResult="ok")
            else:
                err = proc.stderr.decode("utf-8", errors="replace").strip()
                SYNC_ONCE_STATE.update(running=False, lastResult=sanitize(err)[:240] or f"exit {proc.returncode}")
        except (subprocess.SubprocessError, OSError) as exc:
            SYNC_ONCE_STATE.update(running=False, lastResult=f"{type(exc).__name__}: {exc}")
        finally:
            SYNC_ONCE_LOCK.release()

    threading.Thread(target=_worker, daemon=True).start()
    return True, "已触发一次立即同步"


def lan_settings() -> Path:
    return store_dir(ROOT) / "lan-address.json"


def saved_lan() -> str | None:
    try:
        address = json.loads(lan_settings().read_text(encoding="utf-8"))["address"]
        return str(ipaddress.IPv4Address(address)) if isinstance(address, str) else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def share_view(address: str, port: int, remember: bool) -> subprocess.Popen | None:
    node = shutil.which("node.exe") or shutil.which("node")
    if not node:
        print("缺少 Node.js，局域网共享未启动。", flush=True)
        return None
    proc = None
    try:
        proc = subprocess.Popen(
            [node, str(HERE / "canvas_lan.cjs"), address, str(port)],
            cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=CREATION_FLAGS,
        )
        timeout = threading.Timer(8, proc.kill)
        timeout.start()
        try:
            message = proc.stdout.readline().decode("ascii", errors="replace").strip()
        finally:
            timeout.cancel()
        if not message.startswith("READY "):
            raise OSError(message or "请检查网卡地址、Node.js 和只读脚本")
        if remember:
            target = lan_settings()
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".new")
            tmp.write_text(json.dumps({"address": address}), encoding="utf-8")
            tmp.replace(target)
        print(f"局域网免密只读 http://{address}:{port}/  允许网段 {message[6:]}", flush=True)
        return proc
    except OSError as exc:
        if proc:
            proc.kill()
            proc.wait()
        print(f"局域网共享未启动，保留本机控制台。{exc}", flush=True)
        return None


def watch_share(address: str, proc: subprocess.Popen, ended: threading.Event) -> None:
    while not ended.wait(1):
        if proc.poll() is not None:
            print("局域网只读服务已退出。", flush=True)
            return
        if saved_lan() != address:
            proc.terminate()
            return


class PanelHandler(BaseHTTPRequestHandler):
    server_version = "MCCanvasPanel/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self) -> bool:
        return self.headers.get("X-MC-Canvas-Token", "") == CSRF_TOKEN

    def _serve_index(self) -> None:
        html_path = (ROOT / HTML_REL).resolve()
        if not html_path.is_file():
            body = '<html><head><meta charset="utf-8"><meta http-equiv="refresh" content="3"></head><body>正在生成研发全景，页面将自动刷新。若长时间未生成，请查看 <a href="/api/status">同步状态</a>。</body></html>'
        else:
            body = html_path.read_text(encoding="utf-8")
        meta = f'<meta name="mc-canvas-token" content="{CSRF_TOKEN}">\n<meta name="mc-canvas-panel" content="1">'
        viewer = getattr(self.server, "viewer", None)
        if viewer and viewer.poll() is None:
            meta += f'<meta name="mc-canvas-lan" content="{self.server.viewer_url}">'
        if "</head>" in body:
            body = body.replace("</head>", meta + "\n</head>", 1)
        data = body.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, rel_path: str) -> None:
        decoded = urllib.parse.unquote(rel_path).lstrip("/")
        candidate = (ROOT / decoded).resolve()
        if not candidate.is_relative_to(ROOT.resolve()) or not candidate.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        ctype, _ = mimetypes.guess_type(str(candidate))
        if candidate.suffix.lower() in {".md", ".py", ".ts", ".tsx", ".csv", ".ps1", ".cmd", ".bat", ".yaml", ".yml", ".toml"}:
            ctype = "text/plain; charset=utf-8"
        elif ctype and ctype.startswith("text/"):
            ctype = f"{ctype}; charset=utf-8"
        data = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path in {"/", f"/{HTML_REL}", "/index.html"}:
            self._serve_index()
            return
        if path == "/api/revision":
            try:
                st = json.loads((store_dir(ROOT) / "status.json").read_text(encoding="utf-8"))
                self._send_json(HTTPStatus.OK, {"rev": st.get("fingerprint")})
            except (OSError, ValueError):
                self._send_json(HTTPStatus.OK, {"rev": None})
            return
        if path == "/api/status":
            self._send_json(HTTPStatus.OK, read_status(ROOT))
            return
        self._serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if not self._authorized():
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "message": "Invalid CSRF token"})
            return
        length = min(4096, int(self.headers.get("Content-Length", "0") or "0"))
        body_raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(body_raw.decode("utf-8")) if body_raw else {}
        except json.JSONDecodeError:
            body = {}

        if parsed.path == "/api/start":
            interval = body.get("interval") if isinstance(body, dict) else None
            ok, msg = run_manage("start", interval=interval if isinstance(interval, int) else None)
            self._send_json(HTTPStatus.OK if ok else HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": ok, "message": msg, "status": read_status(ROOT)})
            return
        if parsed.path == "/api/stop":
            ok, msg = run_manage("stop")
            self._send_json(HTTPStatus.OK if ok else HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": ok, "message": msg, "status": read_status(ROOT)})
            return
        if parsed.path == "/api/sync-once":
            ok, msg = start_sync_once(ROOT)
            self._send_json(HTTPStatus.ACCEPTED if ok else HTTPStatus.CONFLICT, {"ok": ok, "message": msg, "status": read_status(ROOT)})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "message": "Unknown endpoint"})


def bind_server(preferred_port: int) -> ThreadingHTTPServer:
    for port in (preferred_port, 0):
        try:
            return ThreadingHTTPServer(("127.0.0.1", port), PanelHandler)
        except OSError:
            if port == 0:
                raise
    raise RuntimeError("Failed to bind localhost server")


def main() -> None:
    parser = argparse.ArgumentParser(description="Meeting Copilot 研发全景本地控制台（仅 127.0.0.1）")
    parser.add_argument("--port", type=int, default=18923)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--lan", metavar="IPv4|off", help="记住指定的局域网 IPv4，off 关闭并清除共享设置")
    opt = parser.parse_args()
    if opt.lan == "off":
        lan_settings().unlink(missing_ok=True)
        print("已关闭本项目的局域网共享，后续仅本机访问。")
        return
    try:
        address = str(ipaddress.IPv4Address(opt.lan)) if opt.lan else saved_lan()
    except ValueError:
        parser.error("--lan 需要网卡的私有 IPv4 地址，或 off")

    ok, msg = run_manage("start")
    if not ok:
        print(f"启动守护失败，控制台将重试 {msg}", flush=True)
    ended = threading.Event()
    threading.Thread(target=supervise, args=(ended,), daemon=True).start()
    server = bind_server(opt.port)
    host, port = server.server_address[:2]
    url = f"http://{host}:{port}/"
    print(f"Meeting Copilot 研发全景控制台已启动：{url}")
    viewer = share_view(address, port, bool(opt.lan)) if address else None
    if viewer:
        server.viewer = viewer
        server.viewer_url = f"http://{address}:{port}/"
        threading.Thread(target=watch_share, args=(address, viewer, ended), daemon=True).start()
    print("管理功能仅在本机可用。按 Ctrl+C 退出控制台并停止本次共享。", flush=True)
    if not opt.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭控制台...")
    finally:
        ended.set()
        if viewer:
            viewer.terminate()
            viewer.wait(timeout=5)
        server.server_close()


if __name__ == "__main__":
    main()
