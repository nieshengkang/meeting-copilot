"""A33 offline HTTP boundary probe. Run explicitly with the backend test environment."""

import json
import statistics
import tempfile
import threading
import time
import tracemalloc
from contextlib import contextmanager
from pathlib import Path

import httpx
import uvicorn
from j4_server import (
    CASES,
    RuntimeConfig,
    _ReadySignalingServer,
    create_app,
    insert,
    seed,
)
from test_j4_contract import AUTH, CAP, ROOT, TOKEN, draft, ticket


def probe(root):
    db = seed(root)
    keys = "xabcdefg"
    base = sum(map(len, CASES.values())) + 4 * len(CASES["a"])
    with db.write_transaction() as c:
        for day, key in enumerate("defg", 5):
            insert(c, key, day, CASES["a"])
        # X must be the latest conference.
        c.execute(
            "UPDATE meetings SET started_at='2025-01-10T12:00:00Z',ended_at='2025-01-10T13:00:00Z' WHERE id='mtg_x'"
        )
        c.executemany(
            """INSERT INTO utterances
            (id,meeting_id,speaker_id,channel,text,start_ms,end_ms,created_at,dm_instance,dm_revision)
            VALUES(?,'mtg_a','spk_a','loopback',?,40,50,'2025-01-01T12:00:00Z',lower(hex(randomblob(16))),1)""",
            (("utt_more" + str(i), "文" * (40 if i else 240000 - base - 5991 * 40)) for i in range(5992)),
        )
    config = RuntimeConfig("127.0.0.1", 0, TOKEN, root / "j4-candidate")
    app = create_app(config, candidate=True, capability=CAP)
    waits = []
    connection = app.state.database.connection

    @contextmanager
    def measured():
        start = time.perf_counter()
        with connection() as c:
            waits.append(time.perf_counter() - start)
            yield c

    app.state.database.connection = measured
    ports = []
    ready = threading.Event()

    def signal(host, port):
        ports.append(port)
        ready.set()

    server = _ReadySignalingServer(
        uvicorn.Config(app, host=config.host, port=0, access_log=False, log_level="error"), on_ready=signal
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    assert ready.wait(30)
    timings = []
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{ports[0]}" + ROOT, headers=AUTH, trust_env=False, timeout=15
        ) as client:
            req = draft(db, keys)
            req["selection"]["topic"] = "退款"
            # X is a distinct topic. Use a matching primary assertion.
            with db.write_transaction() as c:
                c.execute("UPDATE utterances SET text=replace(text,'订单','退款') WHERE id='utt_x'")
            req = draft(db, keys)
            tracemalloc.start()
            for i in range(30):
                start = time.perf_counter()
                response = client.post("prepare", json=req)
                assert response.status_code == 200, response.status_code
                timings.append(time.perf_counter() - start)
                assert client.post("cancel", json=ticket(response.json())).status_code == 200
                if i == 0:
                    peak = tracemalloc.get_traced_memory()[1]
                    tracemalloc.stop()
            with db.write_transaction() as c:
                c.execute("UPDATE utterances SET text=text||'文' WHERE id='utt_a'")
            assert client.post("prepare", json=req).json()["error"]["details"]["reason"] == "limit_reached"
            with db.write_transaction() as c:
                c.execute("UPDATE utterances SET text=substr(text,1,length(text)-2) WHERE id='utt_a'")
                c.execute("""INSERT INTO utterances SELECT 'utt_limit',meeting_id,speaker_id,channel,'文',
                              start_ms,end_ms,speaker_confidence,created_at,lower(hex(randomblob(16))),1
                              FROM utterances WHERE id='utt_a'""")
            assert client.post("prepare", json=req).json()["error"]["details"]["reason"] == "limit_reached"
            result = client.post("list", json={"selection": req["selection"], "view": "current", "limit": 50})
            assert result.status_code == 200
            assert max(timings) < 15
            print(
                json.dumps(
                    {
                        "p50_s": statistics.median(timings),
                        "p95_s": sorted(timings)[28],
                        "max_s": max(timings),
                        "python_peak_bytes": peak,
                        "max_open_lock_s": max(waits),
                        "prepare": 32,
                        "cancel": 30,
                        "list": 1,
                    }
                )
            )
    finally:
        server.should_exit = True
        thread.join(10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        probe(Path(directory).resolve())
