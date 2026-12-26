# M23-BE-003 · 流式输出与跨包尾注

2026-12-26 · [任务卡](../../../../issues/wave-23/M23-BE-003.md) · S01～S05 · REVIEW

| 核对项 | 本机离线记录 |
|---|---|
| 输入 | 历史编号分包、主备失败、心跳、超长事实，以及三个普通区块中夹带历史断言。 |
| 期望 | 在校验通过前隐藏错误断言，保留正常分句流式输出。追问不切备用，空闲时钟只接受有效内容。 |
| 实际 | W23D01～04、B01、H01、M04 回归通过。追加 H01 的 11 项测试从 8 失败、3 通过变为 11 通过。单独回放 1,608 次，三个区块均未显示错误签字要求或天数。 |
| 证据 | [发送前检查](../../../../../backend/app/domain/explain/explainer.py#L523) · [尾注判断](../../../../../backend/app/domain/explain/fact_stream.py#L31) · [回归](../../../../../backend/tests/test_wave23_evidence.py#L475) |

本卡对应[交付核查](../M23-QA-002/EVIDENCE.md)的后端和冻结集，另见下方复审。受测 Git 树 `d87fc8a01ee881a0e50863f69bc79fd66c92c19e`。各卡可共用同一次运行，计数不累加。S14 未执行。

## H01 补充复审

[上次复审](../../wave-23-r1/REVIEW_FINDINGS.md)覆盖句尾直接跟编号的输入。本次用“普通客户由财务总监签字。详见 [#1]”做反例。旧判断只排除完整的“详见”，包末为“详”时已经发出了前一句，即使下一包触发 `mixed_sections` 也无法撤回。四组补丁首次重建的候选树 `d6d6be6f7b515f2e389cfa04c3f70596444580e4` 因此废弃。该问题按原 H01 的 High 处理。

普通区块现在与事实校验共用尾注词表，先判断剩余部分能否组成引用。半个词、带空格的尾注、换行、全角起始括号继续等待。普通后句“参加讨论的人”排除尾注可能后，前一句可以在流结束前显示。未改网络、超时、回退或契约。

```powershell
.\backend\.venv\Scripts\python.exe -B -m pytest backend/tests/test_wave23_evidence.py -k "h01_split_attribution or h01_ordinary_next_sentence" -q --tb=short -p no:cacheprovider
```

在新增测试且未修生产代码时，退出码 1，8 失败、3 通过。修改后同命令退出码 0，11 通过。最后的全量运行再次覆盖这 11 项。原有 115 个分包位置亦复验通过。

### 另一路验证

从完整解释入口测试 TALK、LOGIC、QUESTIONS，不直接调用分句辅助函数。每个位置切成两包。无标签和 8 个引导词，搭配 3 种标点与空白、2 种错误断言。按每种尾注的实际长度枚举切点，合计 1,608 次。均在错误区块拒绝，所有已发增量中均无指定错误内容。第一版探针要求每次都出现增量，会误报整包直接拒绝的情况。修正为逐次确认拒绝并检查所有已发内容，另核对三个区块都有实际产生过增量的样本。

在仓库根目录用项目 Python 和 UTF-8 执行下列脚本。只使用内存替身。与修复分开取样和判定，由同一执行者复核，未取得外部审查签字。

```python
import sys
sys.path.insert(0,"backend")
from app.domain.explain.explainer import ExplainKBHit, ExplainKBSearchResult, build_citations
from app.domain.explain.asker import stream_generate_ask_answer
from app.domain.explain.evidence import CheckedFactStream, build_prompt_evidence
class Provider:
    is_mock=False
    provider_name="fixture"
    model_name="script"
    def __init__(self,parts): self.parts=parts
    async def stream_chat(self, messages, **kw):
        for item in self.parts:
            yield item
def finish(coro):
    import asyncio
    return asyncio.run(coro)
def hit(txt,n=1,ver="V1",h="退款规则",doc="规则.md"):
    return ExplainKBHit(f"c{n}",f"d{n}","kb",doc,ver,h,txt,1.0)
from app.domain.explain.explainer import stream_generate_explanation
from app.core.errors import AppError
async def review():
    n=0
    displayed=set()
    for section in ("TALK","LOGIC","QUESTIONS"):
        for note in ("", "见", "详见", "参见", "来源", "依据", "参考", "出自", "见上"):
            for label in (note+" [#1]", " ".join(note)+"\n【＃1】",note+" ［#1］"):
                for claim in ("普通客户由财务总监签字", "普通客户等待30天"):
                    data = dict(TALK="刚才讨论。", LOGIC="说明。", RELATION="无。", QUESTIONS="如何确认？")
                    data[section]=claim+"。\n"+label+"。"
                    response="".join("<<<"+k+">>>"+v for k,v in data.items())
                    pos=response.index(claim)+len(claim)
                    for i in range(pos,pos+len(label)+3):
                        seen=[]
                        async def receive(k,s,_):
                            if k.lower()==section.lower(): seen.append(s)
                        try:
                            await stream_generate_explanation(raw_text="今天讨论", speaker_name="甲", meeting_title="合成", prior_segments=[],kb_result=ExplainKBSearchResult([hit("普通客户自助办理。")]),verbosity="standard",llm_provider=Provider([response[:i],response[i:]]),on_delta=receive)
                        except AppError as exc:assert exc.details["reason"]=="mixed_sections"
                        else:raise AssertionError((section,label,i))
                        if seen: displayed.add(section)
                        assert not any(x in "".join(seen) for x in ("签字","财务总监","30天")),(section,label,seen,i)
                        n+=1
    assert displayed=={"TALK","LOGIC","QUESTIONS"}
    print("INDEPENDENT",n,sorted(displayed))
finish(review())
```
