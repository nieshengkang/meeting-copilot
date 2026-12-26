"""Synthetic-only loopback host. No real audio, profiles, secrets or data."""

import json
import sys
import tempfile
import threading
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.config import RuntimeConfig
from app.main import _ReadySignalingServer, create_app
from app.storage import decision_memory_repo as repo
from app.storage.database import Database
from app.storage.decision_memory_schema import initialize_isolated

CASES = json.loads(Path(__file__).with_name("j4_cases.json").read_text("utf8"))


def insert(c, k, day, text):
    start = f"2025-01-{day:02d}T12:00:00Z"
    end = start.replace("12:", "13:")
    c.execute(
        """INSERT INTO meetings
        (id,title,status,source_mode,started_at,ended_at,created_at,dm_completed)
        VALUES(?,?,'ended','live',?,?,?,1)""",
        ("mtg_" + k, k, start, end, start),
    )
    c.execute(
        """INSERT INTO speakers(id,name,role,color,created_at,updated_at)
        VALUES(?,?,'other','#123456',?,?)""",
        ("spk_" + k, "Reviewer " + k, start, start),
    )
    c.execute(
        """INSERT INTO utterances
        (id,meeting_id,speaker_id,channel,text,start_ms,end_ms,created_at,dm_instance,dm_revision)
        VALUES(?,?,?,'loopback',?,20,200,?,lower(hex(randomblob(16))),1)""",
        ("utt_" + k, "mtg_" + k, "spk_" + k, text, start),
    )


def seed(root):
    path = root / "j4-candidate" / "meeting_copilot.db"
    initialize_isolated(path, forbidden_roots=[])
    db = Database(path, decision_memory=True)
    with db.write_transaction() as c:
        for day, (k, text) in enumerate(CASES.items(), 1):
            insert(c, k, day, text)
    return db


def stale(db):
    with db.write_transaction() as c:
        c.execute("UPDATE utterances SET speaker_id='spk_x' WHERE id='utt_a'")
        repo.invalidate(c, ["utt_a"])


def serve(root):
    db = seed(root)
    while True:
        creds = json.loads(sys.stdin.readline().lstrip("\ufeff"))
        config = RuntimeConfig("127.0.0.1", 0, creds["token"], root / "j4-candidate")
        app = create_app(config, candidate=True, capability=creds["capability"])
        port = []

        def ready(host, p, port=port):
            port.append(p)
            print(json.dumps({"port": p}), flush=True)

        server = _ReadySignalingServer(
            uvicorn.Config(app, host=config.host, port=0, access_log=False, log_level="error"), on_ready=ready
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for cmd in sys.stdin:
                if cmd.strip() == "restart":
                    break
                if cmd.strip() == "stale":
                    stale(db)
                    print(json.dumps({"port": port[0]}), flush=True)
            else:
                return
        finally:
            server.should_exit = True
            thread.join(10)
            assert not thread.is_alive()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        serve(Path(tmp).resolve())
