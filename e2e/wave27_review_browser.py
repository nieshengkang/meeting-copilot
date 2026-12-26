"""Offline Wave 27 integration. Run explicitly with installed Node, Chromium and Playwright."""
import asyncio
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.core.config import RuntimeConfig
from app.main import create_app


async def check(directory: Path) -> None:
    token = secrets.token_hex(32)
    config = RuntimeConfig(host="127.0.0.1", port=0, auth_token=token, data_dir=directory, log_level="WARNING")
    app = create_app(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, host="127.0.0.1", port=port))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    raise RuntimeError("temporary app did not start")
                await asyncio.sleep(0.05)
            repo = app.state.meeting_repo
            for day, mid, text in [(1, "mtg_b", "决定提现限额为200元。"), (2, "mtg_a", "决定退款上限为100元。")]:
                repo.create_meeting(meeting_id=mid, title="合成" + mid, source_mode="live", status="ended")
                with app.state.database.connection() as conn:
                    conn.execute("UPDATE meetings SET started_at=?, ended_at=? WHERE id=?",
                                 (f"2026-01-0{day}T10:00:00Z", f"2026-01-0{day}T10:01:00Z", mid))
                repo.create_utterance(utterance_id="u_" + mid, meeting_id=mid, text=text, channel="loopback",
                                      start_ms=0, end_ms=1000, speaker_id=repo.get_speaker_for_channel("loopback").id)
            env = {k: v for k, v in os.environ.items() if not k.startswith("MC_")}
            env.update(QA_PORT=str(port), QA_LOCAL_TOKEN=token)
            await asyncio.to_thread(subprocess.run, [shutil.which("node"), "e2e/wave27_review_browser.cjs"],
                                    cwd=ROOT, env=env, timeout=90, check=True)
        finally:
            server.should_exit = True
            await task


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        asyncio.run(check(Path(temp)))
