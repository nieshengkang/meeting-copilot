# Wave 23 第一批复审附录 · 离线反例

[返回审查结论](REVIEW_FINDINGS.md) · 2026-12-26 · 在仓库根目录用 PowerShell 运行。三段命令独立，未写入应用代码、测试集或评分清单。

所有会议、文件、标识、HTTP 响应均为合成数据。脚本的 `is_mock=False` 仅让代码走非模板分支。传输由内存替身接管，日志只在内存中观察。前端直接加载 TypeScript 的 store，不启动 Electron。输出用于比较行为，脚本退出 0 只说明样例跑完。报告中的复验条件才是修复目标。

## 1　候选指纹

运行时为 45 个文件，SHA-256 为 `9019f8440746d1798070c8ce5af57328429e12a4b58e556ae4352a69be36edd0`。指纹覆盖指定目录相对基线改动和未跟踪的实现、测试、评测集，不覆盖治理文件。按路径排序，包含文件实际字节和换行。

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8
@'
from pathlib import Path
import hashlib, subprocess
roots = ["backend/app", "backend/tests", "frontend/src", "frontend/tests", "frontend/electron", "tools/eval", "tools/test_wave23_cases.py", "e2e"]
def paths(*args):
    data = subprocess.check_output(["git", *args, "-z", "--", *roots])
    return set(data.decode("utf8").split("\0")) - {""}
files = paths("diff", "--name-only", "b35d638") | paths("ls-files", "--others", "--exclude-standard")
digest = hashlib.sha256()
for path in sorted(files):
    digest.update(path.encode("utf8")+b"\0"+hashlib.sha256(Path(path).read_bytes()).digest())
print(len(files),digest.hexdigest())
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
```

## 2　后端

| 入口 | 复核点 | 当前观测 |
|---|---|---|
| `ask`、`WINDOW` | B03、H04 | 送模窗口含限制、异地或其他版本。无条件结论仍返回编号 1，增量拼接等于终稿。相同句式的 7 天和 30 天冲突对照会被拦截 |
| `_statement_bindings` | M03 | 四种写法均获 T2 的编号 1，T6 绑定数依次为 1、0、0、0 |
| `generate_meeting_summary` | H02 | 四个对照被拦，另三种写法各有四个 PASSTHRU |
| `consume` | H03、M02 | code 和 type 的正文标记可进入 WARNING。已报输入用量的空响应记账 0 条 |
| `fallback` | B01 | 四类主模型结果均调用备用，四项输入标识均命中 |
| `leak` | H01 | 前两个样例 logic_stream_matches 为 True，第三个报 mixed_sections |
| `heartbeat` | M04 | 50 ms 配置下只返回 SSE 注释，250 ms 被外部测试时钟取消。单次请求，心跳数量因调度而异 |

需要可初始化 Windows asyncio 事件循环的项目 Python 虚拟环境。同步辅助函数 `finish` 仅适用于无实际等待的内存夹具。计时和备用分支使用独立事件循环。

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8
@'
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
    try: coro.send(None)
    except StopIteration as value: return value.value
    else: raise AssertionError("unexpected async suspension")
def hit(txt,n=1,ver="V1",h="退款规则",doc="规则.md"):
    return ExplainKBHit(f"c{n}",f"d{n}","kb",doc,ver,h,txt,1.0)
def ask(hits,answer,question="普通会员退款期限",show=False):
    deltas=[]
    async def emit(part,mock): deltas.append(part)
    generated=finish(stream_generate_ask_answer(question=question,selected_text=None,segment_text=None,meeting_title="合成评审",prior_segments=[],kb_result=ExplainKBSearchResult(hits=hits),llm_provider=Provider(list(answer)),on_delta=emit))
    if show: print("WINDOW",repr(generated.prompt_kb_block))
    print(repr("".join(deltas)),generated.verified_indices,repr(generated.answer_md) if generated.answer_md!="".join(deltas) else "=done")


positive="普通会员退款期限7天。"
claim="普通会员退款期限7天[#1]。"
for src in [positive,"旧提案已撤回，以下条款不再生效。"+positive,positive+"但仅限首单。","仅适用于线下渠道：\n"+positive,"不适用的旧规则：\n"+positive,"|会员类型|地区|退款期限|\n|---|---|---|\n|普通会员|上海|7天|\n|普通会员|北京|30天|","|会员类型|退款期限|状态|\n|---|---|---|\n|普通会员|7天|已废止|\n|普通会员|30天|生效|"]:
    ask([hit(src)],claim,"北京普通会员退款期限",True)
ask([hit(positive,h='已废止条款')],claim,show=True)
ask([hit(positive),hit("普通会员退款期限30天。",2,"V2")],claim,show=True)
ask([hit(positive),hit("普通会员退款期限30个自然日。",2,"V2")],claim,show=True)
ask([hit(positive),hit("普通会员退款期限30天。",2,"V2")],"普通会员退款期限7天[#1]，普通会员退款期限30天[#2]。",show=True)
ask([hit("订单金额不超过100元时无需人工审批。")],"订单金额100元时无需人工审批[#1]。")
ask([hit(positive)],"普通会员退款期限为7天[#1]。")
ask([hit(positive)],"普通会员可以在7天内退款[#1]。")


from app.domain.v1enh.summary_evidence import _statement_bindings
from app.domain.explain.evidence import validate_citation_references
hs=[hit("普通会员退款期限7天。")]
cs=build_citations(hs,query='普通会员退款期限')
_,wins=build_prompt_evidence(hs,cs,query='普通会员退款期限')
for text in ('普通会员退款期限7天[#1]。','普通会员退款期限7天。\n见 [#1]','普通会员退款期限为7天[#1]。','V1：普通会员退款期限7天[#1]。'):
    accepted=validate_citation_references(text,cs,source_texts=wins)
    print(text,accepted.verified_indices,len(_statement_bindings(accepted.text,cs,[hs[0].content])))
for first,second in [('普通会员退款期限7天。','普通会员退款期限30天。'),('普通会员退款期限7天。','普通会员退款期限30日。'),('普通会员退款期限7天。','普通会员的退款期限为30天。')]:
    ask([hit(first),hit(second,2,'V2')], '普通会员退款期限7天[#1]。')


from app.domain.v1enh.summary import generate_meeting_summary, SUMMARY_TEMPLATES
from app.storage.meeting_repo import MeetingRecord
from app.domain.v1enh.summary_evidence import check_statements
meeting=MeetingRecord(id="m", title="合成评审", kb_ids=[], status="ended", source_mode="live",started_at="2026-01-01T00:00:00Z", ended_at="2026-01-01T00:00:50Z", duration_s=50, created_at="2026-01-01T00:00:00Z")
for t,spec in SUMMARY_TEMPLATES.items():
    for label in ["（出处：虚构PRD.md 第9节）","（出处为《虚构PRD.md》第9节）","（来源 《虚构PRD.md》§9）","（详见《虚构PRD.md》第9章）"]:
        raw="\n".join(f"{s.canonical_heading}\n"+("- 普通会员免审批"+label if i==1 else "- 暂无") for i,s in enumerate(spec.sections))
        summary=finish(generate_meeting_summary(meeting=meeting,utterances=[],segments=[],qas=[],llm_provider=Provider([raw]),template_id=t))
        print(t,label, 'PASSTHRU' if '虚构' in summary.content_md else 'BLOCKED')


import httpx, logging, io, json
from app.core.errors import AppError
from app.core.logging import SecretRedactingFilter
from app.core.network import NetworkPolicy
from app.providers.openai_compat import OpenAICompatLLMProvider
from app.domain.explain.service import ExplainService
from types import SimpleNamespace as NS
events=io.StringIO()
safe=SecretRedactingFilter(lambda:[])
handler=logging.StreamHandler(events)
handler.addFilter(safe)
network_log=logging.getLogger("app.core.network")
network_log.addHandler(handler)
network_log.propagate=False
def mock(script):
    return OpenAICompatLLMProvider(
        provider="ollama",base_url="https://fixture.invalid",model="synthetic",api_key=None,
        network_policy=NetworkPolicy(mode="direct",secret_values_provider=lambda:[]),
        transport=httpx.MockTransport(script)).for_checked_stream()
def bad_field(name):
    def respond(request):
        err={name:"NOTE_BODY_SENTINEL", "message":"ERROR_MESSAGE_SENTINEL"}
        return httpx.Response(400,json={"error":err})
    return respond
def completed(request):
    sent=json.loads(request.content)
    print("request",len(sent["messages"]), "messages")
    data={"choices":[],"usage":{"prompt_tokens":120,"completion_tokens":0,"total_tokens":120}}
    return httpx.Response(200, text="data: "+json.dumps(data)+"\n\ndata: [DONE]\n\n")
async def consume(f):
    llm=mock(f)
    records=[]
    service=ExplainService(explain_repo=None,meeting_repo=NS(get_meeting=lambda _:True),settings_repo=None,secret_store=None,provider_registry=None,usage_recorder=lambda **r:records.append(r))
    try:
        await stream_generate_ask_answer(question="退款期限",selected_text=None,segment_text=None,meeting_title="合成",prior_segments=[],kb_result=ExplainKBSearchResult([hit("退款期限7天。")]),llm_provider=llm,on_usage_chars=service._usage_callback("m",llm))
    except AppError as e:print("error",e.code,"kind",e.details.get("reason"),"usage rows",len(records))
for field in ["code","type","other"]:
    events.seek(0)
    events.truncate()
    finish(consume(bad_field(field)))
    print(field, "body_in_warning", "NOTE_BODY_SENTINEL" in events.getvalue(), "message_in_warning","ERROR_MESSAGE_SENTINEL" in events.getvalue())
finish(consume(completed))

import asyncio
from dataclasses import replace
from types import SimpleNamespace as NS
from app.storage.explain_repo import SegmentRecord
from app.domain.explain.service import ExplainService
from app.core.errors import AppError, ErrorCode
from app.domain.explain.explainer import stream_generate_explanation
seg=SegmentRecord(segment_id="s1", meeting_id="m", seq_num=1, speaker_id="u", speaker_name="NAME1", speaker_color="",start_ms=0, end_ms=10, raw_text="用户合成退款片段SENTINEL", utterance_ids=[], is_merged=False, status="streaming", created_at="2026-01-01T00:00:00Z", explanation=None)
async def fallback(reason):
    calls=[]
    class Llm(Provider):
        async def stream_chat(self,messages,**kwargs):
            content=messages[-1]["content"]
            calls.append((self.parts, [k for k in ("SENTINEL","NAME1","TOPIC","RULE") if k in content]))
            if self.parts=="main":
                if reason=="401":raise AppError(code=ErrorCode.PROVIDER_AUTH_FAILED,message="dummy",status_code=401)
                if reason=="timeout":raise TimeoutError
                if reason=="empty":return
                if reason=="mixed":
                    yield "<<<TALK>>>根据PRD规定，错误。"
                    return
            yield "<<<TALK>>>讨论。<<<LOGIC>>>核对。<<<RELATION>>>合成条款RULE[#1]。<<<QUESTIONS>>>是否？"
    async def search(*a):return ExplainKBSearchResult([hit("合成条款RULE。")])
    async def emit(kind,p):pass
    service=ExplainService(
        explain_repo=NS(list_prior_segments=lambda *a,**kw:[], upsert_explanation=lambda **kw:NS(**kw),get_segment=lambda _:seg),
        meeting_repo=NS(get_meeting=lambda _:NS(id="m",title="TOPIC",kb_ids=[])),
        settings_repo=NS(get_settings=lambda:{"llm":{"primary_profile_id":"main","fallback_profile_id":"backup"}}),
        secret_store=None,provider_registry=NS(allow_mock=False,resolve_llm=lambda *a,profile_id:Llm(profile_id)),
        kb_search_fn=search,event_sink=emit)
    await service._execute_explanation_with_fallback(seg)
    print("fallback",reason,calls)
async def leak():
    for wrong in ["按旧版 PRD，普通会员退款期限30天[#1]。","普通会员退款期限30天[#1]。","根据PRD规定，普通会员退款期限30天[#1]。"]:
        text='<<<TALK>>>讨论。<<<LOGIC>>>'+wrong+'<<<RELATION>>>普通会员退款期限30天[#1]。<<<QUESTIONS>>>是否？'
        seen=[]
        async def cb(k,p,m):seen.append((k,p))
        try:
            res=await stream_generate_explanation(raw_text="今天讨论退款",speaker_name="乙",meeting_title="合成",prior_segments=[],
                kb_result=ExplainKBSearchResult([hit("普通会员退款期限7天。")]),
                verbosity="standard",llm_provider=Provider(list(text)),on_delta=cb)
            print("mixed_out",repr(res.sections.logic),repr(res.sections.relation),"logic_stream_matches", "".join(p for k,p in seen if k=="logic")==wrong)
        except AppError as e:print("mixed_blocked",e.details)
async def heartbeat():
    counts=[0,0]
    class Comments(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(80):
                await asyncio.sleep(.01)
                counts[1]+=1
                yield b": ping\n\n"
    def serve(request):
        counts[0]+=1
        return httpx.Response(200,stream=Comments())
    try:
        await asyncio.wait_for(stream_generate_ask_answer(
            question="期限",selected_text=None,segment_text=None,meeting_title="合成",prior_segments=[],
            kb_result=ExplainKBSearchResult([hit("退款期限7天")]),llm_provider=mock(serve),timeout_ms=50),timeout=.25)
    except TimeoutError:print("ask pending after 250ms; requests, comments",counts)
    except AppError as e:print("ask error",e.code)
async def run():
    for action in ("401","empty","mixed","timeout"):await fallback(action)
    await leak()
    await heartbeat()
asyncio.run(run())
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
```

## 3　前端

| 入口 | 复核点 | 当前观测 |
|---|---|---|
| `checkSwitch`、`stale` | B02 | A 恢复到 A 与 A 恢复到 B 的草稿均保留。后者模拟手动提交给 B 的请求仍含 A 的选文。补拉失败分支的会议 ID 为 B，问答归属 A |
| `bridge` | H05 | 携原版号返回 false，只传文档、分块 ID 返回 true，得到新版 v2。模拟浮窗报文，由实际主窗 store 判定 |
| `merged` | M01 | 收到合并终态再加载仅含 s3 的列表，s4、s5 仍为 pending |

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8
@'
const ts=require('./frontend/node_modules/typescript'), fs=require('node:fs');
require.extensions['.ts']=(m,f)=>m._compile(ts.transpileModule(fs.readFileSync(f,'utf8'), {compilerOptions:{module:ts.ModuleKind.CommonJS, target:ts.ScriptTarget.ES2022}}).outputText,f);
const {useMeetingStore:store,mergeReconnectSegments}=require('./frontend/src/stores/meetingStore.ts');
const state=store.getState;
const seg=(id,n,status='pending',labels=[String(n)])=>({meeting_id:'A',segment_id:id,seq_num:n,utterance_ids:labels, status, speaker_id:'other',speaker_name:'甲',speaker_color:'',raw_text:'原文'+n,start_ms:0,end_ms:10,is_merged:labels.length>1,explanation:null});
const idle={state:'idle',meeting_id:null,backend_ready:true,ws_connected:true,audio_levels:{mic:0,loopback:0},error:null};
const api=(id)=>({getCurrentMeeting: async()=>({meeting:{id,status:'ended',title:id,kb_ids:[]}}),getMeetingQas:async()=>[],getMeetingSegments:async()=>[],getMeetingUtterances:async()=>[]});

async function checkSwitch(target) {
  state().reset();
  state().handleConnectionOpened(1);
  state().handleStatusEvent(idle);
  await state().hydrateCurrentMeeting(api("A"));
  state().setAskContext({selectedText:'A的合成选文',question:'A的问题'});
  const prev={meetingId:state().meetingId,meetingState:state().meetingState};
  const epoch=state().meetingEpoch;
  state().handleConnectionLost();
  state().handleConnectionOpened(2);
  state().handleStatusEvent(idle);
  await state().reconcileAfterReconnect(idle,api(target),prev);
  console.log("recent",prev,"=>",state().meetingId,state().reconnectSync.outcome,"epoch",epoch,state().meetingEpoch,"draft",state().askDraft);
  state().setAskDraftQuestion('新问题');
  await state().askQuestion({askMeetingQuestion:async(id,body)=>{console.log("POST-fixture",id,JSON.stringify(body));return{meeting_id:id,ask_id:'qa',question:body.question,status:'streaming'}}})
}
async function merged(){
  state().reset();store.setState({meetingId:'A',activeMeetingId:'A',meetingState:'listening'});
  const pending=[seg('s3',3),seg('s4',4),seg('s5',5)];
  await state().loadSegments({getMeetingSegments:async()=>pending},'A');
  const combined=seg('s3',3,'streaming',['3','4','5','6']);
  state().handleSegmentCreated(combined);
  state().handleExplainDone({meeting_id:'A',segment_id:'s3',attempt:1,sections:{talk:'OK'},content_md:'OK',citations:[]});
  await state().loadSegments({getMeetingSegments:async()=>[{...combined,status:'done',explanation:state().segments[0].explanation}]},'A');
  console.log('after merge',state().segments.map(s=>[s.segment_id,s.status,s.utterance_ids]));
}

async function stale(){
  state().reset();state().handleConnectionOpened(1);state().handleStatusEvent(idle);
  await state().hydrateCurrentMeeting({...api('A'),getMeetingQas:async()=>[{ask_id:'qa1',meeting_id:'A',status:'done',answer_md:'OLD A',question:'old A',citations:[]}]});
  const prev={meetingId:state().meetingId,meetingState:state().meetingState};
  state().handleConnectionLost();state().handleConnectionOpened(2);
  state().handleStatusEvent(idle);
  await state().reconcileAfterReconnect(idle,{...api('B'),getMeetingSegments:async()=>{throw Error("fake failed")}},prev);
  console.log("failed snapshot",state().meetingId,state().meetingTitle,state().reconnectSync.phase, state().qas.map(q=>[q.meeting_id,q.question]));
}
async function bridge(){
  state().reset();
  const full={kb_id:'k',doc_id:'d',chunk_id:'c',version:'v1',citation_index:1};
  store.setState({meetingId:'m', qas:[{ask_id:'a',meeting_id:'m',status:'done',citations:[{...full,version:'v2'}]}]});
  const api={getDocumentDetail:async()=>({document:{id:'d',kb_id:'k',version:'v2'}, chunks:[{id:'c'}]})};
  console.log('full v1 current v2',!!await state().openCitationPreview(api,full));
  const bridge={doc_id:full.doc_id,chunk_id:full.chunk_id};
  console.log('bridge v1 current v2',!!await state().openCitationPreview(api,bridge),state().rightPreview.data?.document.version);
}

(async()=>{await checkSwitch("A");await checkSwitch("B");await stale();await bridge();await merged()})().catch(e=>{console.error(e);process.exitCode=1})
'@ | node -
```
