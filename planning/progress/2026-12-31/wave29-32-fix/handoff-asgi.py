"""Companion for handoff-contract.cjs. No sockets, database, or desktop needed."""

import asyncio
import json
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as Record

import httpx

sys.path.insert(0, 'backend')
from app.agent.receipts import HandoffReceiptStore
from app.agent.runner import AgentTaskRunner
from app.agent.scope import ReadOnlyHandoffScopeAdapter
from app.agent.tasks.handoff import create_handoff_graph
from app.api.routes_agent import AgentRoutesMiddleware


def fixture_adapter(version):
    root = Path('e2e/fixtures/w29')
    fixture = json.loads((root / 'materials.json').read_text(encoding='utf8'))
    old, new = (fixture['documents'][name] for name in ('v1', 'v4'))
    new['version'] = version
    docs = [Record(**doc, id=doc['doc_id'], chunk_count=len(doc['chunks'])) for doc in (old, new)]
    kb = Record(id=old['kb_id'], enabled=True)
    meeting = Record(**fixture['meeting'], id=fixture['meeting']['meeting_id'])
    lines = (root / 'transcript.jsonl').read_text(encoding='utf8').splitlines()
    utterances = [Record(**json.loads(line)) for line in lines if line.strip()]

    def detail(doc_id):
        doc = next(d for d in docs if d.id == doc_id)
        return Record(document=doc, chunks=[Record(**chunk) for chunk in doc.chunks])

    return ReadOnlyHandoffScopeAdapter(
        list_meetings=lambda **kwargs: ([meeting], 1),
        list_meeting_utterances=lambda mid: utterances if mid == meeting.id else [],
        list_knowledge_bases=lambda: ([Record(kb=kb)], None),
        list_kb_documents=lambda kid: docs if kid == kb.id else [],
        get_document_detail=detail,
        utc_now=lambda: datetime(2027, 1, 1, tzinfo=timezone.utc),
    )


async def run_case(request):
    adapter = fixture_adapter(request['create']['scope']['new_doc']['version'])
    runner = AgentTaskRunner(
        scope_verifier=None, candidate_verifier=None, graph_factory=None,
        handoff_enabled=True,
        handoff_scope_verifier=adapter.verify_scope,
        handoff_reread_scope_verifier=adapter.verify_reread_scope,
        handoff_candidate_verifier=adapter.verify_candidates,
        handoff_graph_factory=create_handoff_graph,
        handoff_receipt_store=HandoffReceiptStore(),
    )
    token = secrets.token_hex(32)
    app = AgentRoutesMiddleware(
        None, runner=runner, token=token, audit_enabled=True, lineage_enabled=True,
        validation_enabled=True, handoff_enabled=True,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1',
            headers={'X-MC-Token': token, 'X-MC-Agent-Session': secrets.token_hex(16)},
        ) as client:
            path = '/api/v1/agent/tasks'
            create = await client.post(path, json=request['create'])
            assert create.status_code == 201
            task = path + '/' + create.json()['task_id']
            candidates = request['candidates']
            submit = await client.post(task + '/candidates', json=candidates)
            assert submit.status_code == 200
            status = await client.get(task, headers={'X-MC-Agent-Generation': '1'})
            assert status.status_code == 200
            resume = await client.post(task + '/resume', json={
                'generation': 1, 'action': 'issue_copy_permit', 'pause_id': status.json()['pause_id'],
                'snapshot': candidates['snapshot'], 'preview_digest': candidates['preview_digest'],
            })
            assert resume.status_code == 200
            return [r.json() for r in (create, submit, status, resume)]
    finally:
        await runner.shutdown()


async def main():
    replies = [await run_case(case) for case in json.load(sys.stdin)]
    print(json.dumps(replies))


if __name__ == '__main__':
    asyncio.run(main())
