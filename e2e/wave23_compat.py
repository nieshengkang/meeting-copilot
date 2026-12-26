"""Wave 23 S10 local compatibility probe, run explicitly from the repository root.

Exercise old and current Python services against the opposite renderer stores.
Use only a synthetic meeting, SQLite in a temporary folder, and scripted output.
Requires local git history at the approved base and installed frontend dev tools.
"""

from __future__ import annotations

import asyncio
import io
import json
import secrets
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "b35d638"


async def capture(source: Path, data: Path) -> None:
    sys.path.insert(0, str(source / "backend"))
    from app.core.config import RuntimeConfig
    from app.main import create_app

    class Scripted:
        is_mock = False
        provider_name = "synthetic"
        model_name = "script"
        calls = 0

        async def stream_chat(self, messages, **kwargs):
            self.calls += 1
            yield "知识库中未找到相关内容"

    app = create_app(RuntimeConfig(
        host="127.0.0.1", port=0, auth_token=secrets.token_hex(32),
        data_dir=data, log_file_enabled=False,
    ))
    state = app.state
    state.meeting_repo.create_meeting(
        meeting_id="m", title="合成会议", kb_ids=["default"], source_mode="live"
    )
    llm = Scripted()
    state.provider_registry.resolve_llm = lambda *a, **kw: llm
    packets = []

    async def emit(kind, payload):
        packets.append((kind, payload))

    state.explain_service.set_event_sink(emit)
    await state.explain_service.ask_question("m", question="退款期限是多少？")
    await state.explain_service.wait_all_tasks()
    saved, = state.explain_repo.list_qas("m")
    assert saved.status == "done" and saved.answer_md
    assert packets[-1][0] == "ask.done" and packets[-1][1]["answer_md"] == saved.answer_md
    assert llm.calls == (0 if source == ROOT else 1)
    print(json.dumps(packets, ensure_ascii=True))


# Bundle the actual TS store for each client. Keep all outputs in the temp directory.
REPLAY = """
const path = require('node:path');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const [source, target, version] = process.argv.slice(1);
require('esbuild').buildSync({
  entryPoints: [path.join(source, 'frontend/src/stores/meetingStore.ts')],
  outfile: target, nodePaths: [path.resolve('node_modules')],
  bundle: true, platform: 'node', logLevel: 'error',
});
const { useMeetingStore: store } = require(target);
store.setState({ meetingId: 'm', activeMeetingId: 'm' });
let deltas = 0, terminal = 0;
for (const [kind, payload] of JSON.parse(fs.readFileSync(0, 'utf8'))) {
  if (kind === 'ask.delta') {
    deltas++;
    store.getState().handleAskDelta(payload);
    if (version === 'current') assert.equal(store.getState().qas.length, 0);
  } else {
    assert.equal(kind, 'ask.done');
    terminal++;
    store.getState().handleAskDone(payload);
    const [row] = store.getState().qas;
    assert.equal(row.status, 'done');
    assert.equal(row.answer_md, payload.answer_md);
    assert.equal(row.liveCitationPolicy, undefined);
    if (version === 'legacy') {
      assert.equal(payload.citation_policy, 'checked_v1');
      assert.equal(row.provider, 'local_rule');
      assert.equal(row.model, '');
    } else {
      assert.equal(payload.citation_policy, undefined);
    }
  }
}
assert.ok(deltas > 0);
assert.equal(terminal, 1);
assert.equal(store.getState().qas.length, 1);
console.log('client=%s deltas=%d terminal=%d OK', version, deltas, terminal);
"""


def probe() -> None:
    snapshot = subprocess.check_output(
        ["git", "archive", "--format=zip", BASE, "backend/app", "frontend/src"], cwd=ROOT,
    )
    with tempfile.TemporaryDirectory() as work:
        legacy = Path(work).resolve()
        with zipfile.ZipFile(io.BytesIO(snapshot)) as archive:
            for name in archive.namelist():
                if not name.endswith((".ts", ".tsx", ".py")):
                    continue
                assert (legacy / name).resolve().is_relative_to(legacy)
                archive.extract(name, legacy)
        for backend, frontend, version in ((ROOT, legacy, "legacy"), (legacy, ROOT, "current")):
            packets = subprocess.check_output([
                sys.executable, "-I", "-B", "-X", "utf8", __file__,
                str(backend), str(legacy / ("data-" + version)),
            ], cwd=ROOT)
            subprocess.run([
                "node", "-e", REPLAY, str(frontend), str(legacy / (version + ".cjs")), version,
            ], input=packets, cwd=ROOT / "frontend", check=True)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        probe()
    else:
        asyncio.run(capture(Path(sys.argv[1]), Path(sys.argv[2])))
