"""Synthetic upgrade rehearsal using the previous and current packaged sidecars.

Pass the old and new win-unpacked directories. No application profile is accepted.
Only loopback health, history, J4 and read-only MCP calls are made. No GUI, audio
device enumeration, provider requests, registry writes or installed user data.
"""

import hashlib
import json
import os
import queue
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
from contextlib import closing
from pathlib import Path

import httpx

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TOKEN = secrets.token_hex(32)
CAP = secrets.token_hex(32)
STAMP = "2026-01-01T11:00:00Z"


def command(bundle):
    return str(bundle / "resources/backend/meeting-copilot-backend.exe")


def launch(bundle, env, version, *, grant=False, history=True):
    args = [command(bundle)] + (["--j4-official"] if grant else [])
    p = subprocess.Popen(args, env=env, cwd=bundle, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=FLAGS)
    lines = queue.Queue()
    out = []

    def drain(stream):
        for line in stream:
            out.append(line)
            if stream is p.stdout:
                lines.put(line)
        if stream is p.stdout:
            lines.put(None)

    readers = [threading.Thread(target=drain, args=(s,), daemon=True) for s in (p.stdout, p.stderr)]
    for reader in readers:
        reader.start()
    try:
        if grant:
            p.stdin.write(f"J4/1 {CAP}\n".encode())
        p.stdin.close()
        line = lines.get(timeout=90)
        assert line, "sidecar exited without ready"
        msg = json.loads(line)
        assert msg["event"] == "server.ready" and msg["version"] == version
        assert msg["host"] == "127.0.0.1" and 0 < msg["port"] < 65536
        with httpx.Client(base_url=f"http://127.0.0.1:{msg['port']}/api/v1/",
                          trust_env=False, timeout=15) as client:
            assert client.get("health").json()["version"] == version
            assert client.get("meetings").status_code == 401
            client.headers["X-MC-Token"] = TOKEN
            if history:
                r = client.get("meetings/mtg_previous/utterances")
                assert r.status_code == 200 and r.json()["items"][0]["text"] == "合成旧版转写"
            if version == "1.15.3":
                url = "decision-memory/list"
                selection = {"mode": "cleanup", "cleanup_id": secrets.token_hex(16)}
                assert client.post(url, json={}).status_code == (403 if grant else 404)
                r = client.post(url, json={"selection": selection, "view": "cleanup"},
                                headers={"X-MC-J4-Capability": CAP})
                assert r.status_code == (200 if grant else 404)
                if grant:
                    assert r.json()["items"] == []
    finally:
        if p.poll() is None:
            p.terminate()
        p.wait(timeout=20)
        for reader in readers:
            reader.join(timeout=5)
        assert all(TOKEN.encode() not in line and CAP.encode() not in line for line in out)
    print("PASS loopback", version, "J4", grant, "history checked" if history else "new profile", flush=True)


def mcp(bundle, env, db):
    digest = hashlib.sha256(db.read_bytes()).digest()
    cmd = bundle / "resources/meeting-copilot-mcp.cmd"
    frames = "".join(json.dumps(dict(jsonrpc="2.0", id=i, method=m, params={})) + "\n"
                     for i, m in enumerate(["initialize", "tools/list", "prompts/list"], 1))
    for args in ([], ["--enable-review"]):
        p = subprocess.run([str(cmd), *args], input=frames, env=env, cwd=bundle, encoding="utf8",
                           timeout=60, capture_output=True, creationflags=FLAGS)
        assert p.returncode == 0
        _, tools, prompts = map(json.loads, p.stdout.splitlines())
        assert len(tools["result"]["tools"]) == 8
        if args:
            assert {v["name"] for v in prompts["result"]["prompts"]} == {"prepare_meeting", "trace_requirement"}
        else:
            assert "error" in prompts
    assert digest == hashlib.sha256(db.read_bytes()).digest()
    print("PASS MCP default 8, opt-in 2 prompts, unchanged file")


def seed(c):
    c.execute("""INSERT INTO meetings(id,title,status,source_mode,started_at,ended_at,created_at)
        VALUES('mtg_previous','合成历史','ended','live',?,?,?)""", (STAMP,) * 3)
    c.execute("""INSERT INTO utterances(id,meeting_id,speaker_id,channel,text,created_at)
        VALUES('utt_previous','mtg_previous','spk_self','mic','合成旧版转写',?)""", (STAMP,))
    c.execute("INSERT INTO utterance_voiceprints VALUES('utt_previous','mtg_previous','spk_self',?,200,1)",
              (bytes(32),))
    c.execute("""INSERT INTO summaries(meeting_id,content_md,created_at,updated_at)
        VALUES('mtg_previous','合成纪要',?,?)""", (STAMP, STAMP))
    c.execute("""INSERT INTO kb_terms(id,kb_id,term,definition,created_at,updated_at)
        VALUES('t_old','default','合成词','合成释义',?,?)""", (STAMP, STAMP))
    c.execute("INSERT INTO app_settings VALUES('smoke_previous','true',1)")
    c.commit()


def verify(db, version):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        assert c.execute("SELECT max(version) FROM schema_migrations").fetchone() == (version,)
        assert c.execute("SELECT definition FROM kb_terms WHERE id='t_old'").fetchone() == ("合成释义",)
        assert c.execute("SELECT value_json FROM app_settings WHERE key='smoke_previous'").fetchone() == ("true",)
        assert c.execute("SELECT embedding_blob FROM utterance_voiceprints").fetchone() == (bytes(32),)
        assert c.execute("SELECT content_md FROM summaries").fetchone() == ("合成纪要",)
        if version == 9:
            assert c.execute("SELECT dm_completed FROM meetings").fetchone() == (0,)
            assert c.execute("SELECT dm_instance,dm_revision FROM utterances").fetchone() == (None, 0)


def exercise(old, new, temp):
    appdata = temp / "Roaming"
    data = appdata / "Meeting Copilot/data"
    data.mkdir(parents=True)
    db = data / "meeting_copilot.db"
    sentinel = data.parent / "desktop-prefs.json"
    sentinel.write_bytes(b'{"synthetic":true}')
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("MC_", "PYTHON", "DASHSCOPE_", "OPENAI_", "TENCENT_", "VOLC_"))}
    env.update(APPDATA=str(appdata), LOCALAPPDATA=str(temp / "Local"), MC_DATA_DIR=str(data),
               MC_AUTH_TOKEN=TOKEN, MC_RUNTIME_PROFILE="production", MC_REAL_AUDIO_CAPTURE="0",
               MC_LOG_FILE_ENABLED="0", MC_PORT="0")
    launch(old, env, "1.14.1", history=False)
    with closing(sqlite3.connect(db.as_uri() + "?mode=rw", uri=True)) as c:
        seed(c)
    launch(new, env, "1.15.3")
    verify(db, 8)
    for enabled in (True, False, True):
        launch(new, env, "1.15.3", grant=enabled)
        verify(db, 9)
    mcp(new, env, db)
    for frame, result in [(b"", 2), (f"J4/1 {secrets.token_hex(32)}\n".encode(), 0)]:
        p = subprocess.run([command(new), "--j4-rollback"], cwd=new, env=env, input=frame,
                           capture_output=True, timeout=60, creationflags=FLAGS)
        assert p.returncode == result
        verify(db, 9 if result else 8)
    launch(old, env, "1.14.1")
    verify(db, 8)
    assert sentinel.read_bytes() == b'{"synthetic":true}'
    print("PASS generated v8 -> v9 -> v8, previous binary reopened original synthetic history")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    previous, current = map(lambda arg: Path(arg).resolve(strict=True), sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="mc115-") as work:
        exercise(previous, current, Path(work))
