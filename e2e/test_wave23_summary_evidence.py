"""Wave 23 S09: authenticated ASGI transport + real SQLite and LanceDB in a temp dir.

Synthetic transcript, scripted LLM and Mock embeddings. No real network, audio, or desktop.
"""

from __future__ import annotations

import asyncio
import secrets
import sys
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.config import RuntimeConfig
from app.main import create_app


class _Scripted:
    is_mock = False  # exercise normal stream parsers with entirely synthetic data
    provider_name = "local-fixture"
    model_name = "summary-test"

    def __init__(self):
        self.prompts = []

    async def stream_chat(self, messages, **kwargs):
        self.prompts.append(messages[-1]["content"])
        if len(self.prompts) == 1:
            yield "<<<TALK>>>讨论退款。<<<LOGIC>>>核对期限。<<<RELATION>>>普通会员退款期限为7天 [#"
            yield "1]。<<<QUESTIONS>>>1. 退款申请如何处理？"
        else:
            yield (
                "## 1. 会议信息\n- 评审\n## 2. 议题列表\n- 退款\n## 3. 核心结论\n- 评估\n"
                "## 4. 需求变更点\n- 普通会员退款期限延长【S1】\n- 伪造旧规则（📎 假文件 › 假章节）\n"
                "## 5. 待确认问题\n- 退款申请如何处理？\n## 6. Action Items\n- 暂无\n"
                "## 7. 风险与依赖\n- 暂无"
            )


def test_wave23_checked_explanation_to_summary_revalidation(tmp_path):
    config = RuntimeConfig(
        host="127.0.0.1", port=0, auth_token=secrets.token_hex(32),
        data_dir=tmp_path, log_file_enabled=False,
    )
    llm = _Scripted()
    base = "/api/v1/meetings/m"
    summary = f"{base}/summary"

    async def exercise(reopen: bool):
        app = create_app(config)
        state = app.state
        state.provider_registry.resolve_llm = lambda *a, **kw: llm
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1",
            headers={"X-MC-Token": config.auth_token}, trust_env=False,
        ) as client:
            if reopen:
                old = (await client.get(summary)).json()
                assert old["revision"] == 3 and "📎 退款.md" in old["content_md"]
                assert not state.explain_service.verified_sources.resolve(state.explain_repo.list_segments("m")[0])
                res = await client.post(summary, json={
                    "force_regenerate": True, "confirm_overwrite": True, "expected_revision": 3,
                })
                assert res.status_code == 200 and "无可核对的历史 PRD 出处" in res.json()["content_md"]
                assert "【S1】" not in llm.prompts[-1]
                return

            uploaded = await client.post(
                "/api/v1/kbs/default/documents/upload",
                files={"file": ("退款.md", "# 退款\n\n普通会员退款期限为7天。".encode(), "text/markdown")},
            )
            assert uploaded.status_code == 201
            state.meeting_repo.create_meeting(
                meeting_id="m", title="退款", kb_ids=["default"], source_mode="live"
            )
            state.meeting_repo.create_utterance(
                utterance_id="u", meeting_id="m", speaker_id="spk_other", channel="loopback",
                text="普通会员退款期限延长。", start_ms=0, end_ms=1200,
            )
            accepted = await client.post(f"{base}/explain-now", json={"utterance_id": "u"})
            assert accepted.status_code == 202
            await state.explain_service.wait_all_tasks()
            seg = state.explain_repo.get_segment(accepted.json()["segment_id"])
            assert seg.status == "done" and "[#1]" in seg.explanation.relation_md
            assert state.explain_service.verified_sources.resolve(seg) == tuple(seg.explanation.citations[:1])
            state.meeting_repo.update_meeting_status("m", status="ended")
            first = await client.post(summary, json={})
            assert first.status_code == 200
            body = first.json()["content_md"]
            assert "【S1】" in llm.prompts[-1] and "普通会员退款期限为7天" not in llm.prompts[-1]
            assert "📎 退款.md" in body and "此项出处待核对" in body
            assert "伪造旧规则" not in body and "【S1】" not in body
            assert (await client.get(summary)).json()["content_md"] == body

            # Removing access and restoring it does not alter the original explanation.
            for revision, scope in [(1, ["out-of-scope"]), (2, ["default"])]:
                state.meeting_repo.update_meeting_kb_ids("m", scope)
                regenerated = await client.post(summary, json={
                    "force_regenerate": True, "confirm_overwrite": True, "expected_revision": revision,
                })
                assert regenerated.status_code == 200
                saved = regenerated.json()["content_md"]
                assert ("【S1】" in llm.prompts[-1]) == (revision == 2)
                assert ("📎 退款.md" in saved) == (revision == 2)
                assert ("无可核对的历史 PRD 出处" in saved) == (revision == 1)
            assert state.explain_repo.get_segment(seg.segment_id) == seg

    asyncio.run(exercise(False))
    asyncio.run(exercise(True))
    assert len(llm.prompts) == 5  # one explanation plus four explicit summary requests
