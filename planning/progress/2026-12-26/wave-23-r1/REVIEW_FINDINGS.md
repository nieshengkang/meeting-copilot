# Wave 23-R1 · 修复后代码复审

> 本文保留上次运行时的结论。交付复核发现并修复了 [H01 的尾注跨包遗漏](../wave-23/M23-BE-003/EVIDENCE.md)，当前结果以[修复后重新验收](../wave-23/M23-QA-002/EVIDENCE.md)为准。

**范围与结论**　2026-12-26，按 [首轮 12 项](../wave-23/REVIEW_FINDINGS.md) 及 [R1～R3 批复](../../../ccr/CCR-026-wave23-agent-trust-draft.md#L148) 复审。本次审查从调用侧、真实存储与界面状态反推边界，使用与开发验收分开的样例和判定。复审由同一位参与实现的 AI 在单独审查步骤中执行，未取得另一位审查者的签字。S14 未执行。本地未提交候选的范围、指纹与命令见[验证记录](ACCEPTANCE_REPORT.md)。

## Blocking

| 编号 | 代码路径与复核 | 判定 |
|---|---|---|
| B01 | [service.py L766](../../../../backend/app/domain/explain/service.py#L766) 只允许超时、空答、明确不完整。脚本主档案鉴权失败、串区拒绝只调用一次主档案。空流和超时各调用一次主、备，接收字段一致。部分输出再抛内部异常亦不转交。三处告知和成功卡已同步 | 通过 |
| B02 | [meetingStore.ts L2594](../../../../frontend/src/stores/meetingStore.ts#L2594) 在最近历史实际确定时处理换会。A→A 草稿保留，A→B 代次增加，发给 B 的问题无 A 选文。分段 GET 失败时旧 QA 数量 0，手动重试恢复 B，最近会议已删则清空 | 通过 |
| B03 | [evidence.py L1232](../../../../backend/app/domain/explain/evidence.py#L1232) 与 [evidence.py L1284](../../../../backend/app/domain/explain/evidence.py#L1284) 核对相邻限制、撤回、失效章节与多维表行。输入限制完整可保留，上海 7 天不能当北京结论。附加验证把限制移到上一句，手续费错误结论仍被替换 | 通过 |

## High

| 编号 | 代码路径与复核 | 判定 |
|---|---|---|
| H01 | [explainer.py L503](../../../../backend/app/domain/explain/explainer.py#L503) 在普通区块输出前处理可疑主张和尾随引用。逐字、整包、分割点回放均未泄露错误数值或签字要求，合法 talk 仍能在生成结束前显示 | 通过 |
| H02 | [summary_evidence.py L26](../../../../backend/app/domain/v1enh/summary_evidence.py#L26) 在四模板执行显式来源校验。原 3 种漏检写法及标准写法共 16 次均拦截。短会、长会 Map 和 Reduce、无文件后缀的补充用例通过 | 通过 |
| H03 | [受保护 LLM L568](../../../../backend/app/providers/openai_compat.py#L568) 与 [向量查询 L1068](../../../../backend/app/providers/openai_compat.py#L1068) 在通用 HTTP 错误映射前丢弃上游正文。传输替身分别注入 code 和 type，内存警告及错误详情无正文标记。未改通用网络策略 | 通过 |
| H04 | [evidence.py L1484](../../../../backend/app/domain/explain/evidence.py#L1484) 核对 30 日、30 个自然日、含“的／为”的写法。单答旧值进入冲突提示，分别引证允许同时显示。与 7 个工作日不混同，其他主体不触发同项冲突 | 通过 |
| H05 | [FloatingOverlayView.tsx L368](../../../../frontend/src/components/meeting/FloatingOverlayView.tsx#L368) 发送原文档、分块、版本、库、会与段或问答 ID。[meetingStore.ts L994](../../../../frontend/src/stores/meetingStore.ts#L994) 在获取前后校验。主窗仅剩 v2 时，原 v1 和只带双 ID 的旧消息均拒绝。检查发送报文没有正文。未启动真实双窗 | 通过 |

## Medium

| 编号 | 代码路径与复核 | 判定 |
|---|---|---|
| M01 | [meetingStoreHelpers.ts L251](../../../../frontend/src/stores/meetingStoreHelpers.ts#L251) 排除同会同一合并段完整覆盖的旧 pending。迟到 GET 不复活，重生原稿、部分覆盖、无定位 ID 仍保留 | 通过 |
| M02 | [service.py L207](../../../../backend/app/domain/explain/service.py#L207) 收到已报 120 输入、0 输出时追问空答仍失败，用量一条。带正文的用量帧也只结算一次，本地规则路径无 LLM 记录 | 通过 |
| M03 | [summary_evidence.py L133](../../../../backend/app/domain/v1enh/summary_evidence.py#L133) 在已核验证据及原始编号组内匹配完整发言。句末、独立尾注、“为”和正确版本标签四种格式均唯一绑定。相同发言重复、不同数字不绑定 | 通过 |
| M04 | [asker.py L142](../../../../backend/app/domain/explain/asker.py#L142) 传入空闲期限，50 ms、每 10 ms 仅 SSE 注释的样例在外部 250 ms 截止前自行报 PROVIDER_TIMEOUT。仅空白不续期，持续有效输入尚未形成可显示事实时可继续 | 通过 |

## Passed

- 原附录中的 Python 同步辅助器改用 `asyncio.run`，适配新增的追问空闲时钟。前端仍直接回放真实 store，HTTP 和调用目标均为替身。旧样例与补充样例均未调用云端。
- 复审第一遍额外发现三种变体。限制在前一句且没有冒号、无文件扩展名的书名号来源、普通区块末尾才出现编号的非数字断言。均先观察到漏拦，再修复，并加入长期回归。另对损坏 SSE、内容拒绝、空白心跳、工作日和迟到预览补测。
- 额外按每一个可能的两包分割点，检查两条转账周期回答及一条错区历史主张，共 **115 个位置**。合法条件保留，删除限定时增量与终稿均无错误数字，错误区块无签字要求。下方附独立复核脚本。该计数与冻结的 64 个样例分开。
- 判定边界仍在。自然语言核对依赖可定位的结构，无法证明所有改写正确。限制不清时可能保守拒答。生成内容存在潜在出处时，普通区块的部分文字也会延后到分句确认。未估计真实模型可答率、延迟、费用和真实双窗操作效果。

## 合并建议

本次离线复审范围内没有未处理的 Blocking、High 或 Medium。建议接受这 12 项修复进入人工交付评审。保持隔离，S14、合并、启用和发布均未授权。

## 复核复现

在仓库根目录运行[原审查附录](../wave-23/REVIEW_PROBES.md)的前端脚本。其后端脚本把 `def finish(coro)` 的函数体换成以下两行，保留其他夹具。额外检查在同一 Python 脚本末尾追加下面的代码。均使用项目虚拟环境，不向任何外部端点发送数据。

```python
    import asyncio
    return asyncio.run(coro)
```

```python
from app.domain.v1enh.summary_evidence import check_statements
from app.domain.explain.explainer import stream_generate_explanation
from app.core.errors import AppError
for p in ["该规则仅适用首单。","仅限首单。\n","本节只对企业客户有效。\n","本条未生效。\n","以下为错误示例：\n",""]:
    ask([hit(p + "银行转账手续费5元。")],"银行转账手续费5元[#1]。","银行转账手续费")
for line in ["依据《结算手册》第二节", "详见：结算手册", "出处见《旧章程》","（来源于《合同》）","出处为 公司规范","（见《交易规则》）","《操作流程》第四章规定", "资料来源为《规范》","[来源](abc.md)","详见《合约》第九条"]:
    print(line,check_statements("- 信用卡免手续费"+line, {})[0].strip())
async def test_other():
    for part in ["按历史 PRD，线下申请需人工核准。", "旧版PRD：银行转账手续费9元。", "根据旧规则，全部免审[#1]。", "普通客户由财务总监签字[#1]。","周三之前财务复核。[#1]","历史PRD写的是线下申请要人工签字。", "客服统一复核【#1】。"]:
        out=[]
        async def push(sec,d,m):
            if sec=='logic':out.append(d)
        raw="<<<TALK>>>说明。<<<LOGIC>>>"+part+"<<<RELATION>>>银行转账手续费9元[#1]。<<<QUESTIONS>>>是否确认？"
        try:
            await stream_generate_explanation(raw_text="银行手续费",speaker_name="甲",meeting_title="合成",prior_segments=[],kb_result=ExplainKBSearchResult([hit("银行转账手续费5元。")]),verbosity="standard",llm_provider=Provider(list(raw)),on_delta=push)
        except AppError: print('reject',part,'visible=',repr(''.join(out)))
        else: print("accepted",part)
finish(test_other())

async def packet_checks():
    n=0
    source=hit("转账周期5个工作日。仅限企业用户。")
    sample="转账周期5个工作日[#1]。"
    for output in [sample, "转账周期5个工作日，仅限企业用户[#1]。"]:
        for split in range(len(output)+1):
            stream=[]
            async def emit(delta,mock):stream.append(delta)
            answer=await stream_generate_ask_answer(question="转账周期",selected_text=None,segment_text=None,meeting_title="复审",prior_segments=[],kb_result=ExplainKBSearchResult(hits=[source]),llm_provider=Provider([output[:split],output[split:]]),on_delta=emit)
            assert "".join(stream)==answer.answer_md
            if output==sample:
                assert "5" not in answer.answer_md and not answer.verified_indices
            else:
                assert answer.answer_md==output and answer.verified_indices==(1,)
            n+=1
    phrase="<<<TALK>>>我们先讨论。<<<LOGIC>>>普通客户由财务总监签字[#1]。<<<RELATION>>>无。<<<QUESTIONS>>>确认？"
    for split in range(len(phrase)+1):
        parts=[]
        async def receive(sec,d,m):parts.append(d)
        try:
            await stream_generate_explanation(raw_text="今天讨论",speaker_name="甲",meeting_title="合成",prior_segments=[],kb_result=ExplainKBSearchResult([source]),verbosity="standard",llm_provider=Provider([phrase[:split],phrase[split:]]),on_delta=receive)
        except AppError as e:assert e.details["reason"]=="mixed_sections"
        else: raise AssertionError("accepted mixed section")
        assert '签字' not in "".join(parts)
        n+=1
    print("PARTITIONS",n)
asyncio.run(packet_checks())
```
