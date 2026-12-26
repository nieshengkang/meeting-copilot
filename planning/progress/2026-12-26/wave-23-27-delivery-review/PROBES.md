# 独立交付评审 · 合成反例复现

[评审结论及处理顺序](REVIEW.md) · [全量套件与构建记录](GATES.md)

使用交付树 ``f2ee67f`` 已有代码和测试辅助函数，在仓库根目录执行。下列脚本只供复核，既有测试集不含这些断言。脚本退出成功代表探针运行完毕，判定标准看逐项预期。复测修复时要检查结果是否发生预期变化。只用合成会议、临时库、内存 HTTP 替身和本地编译的前端逻辑，不需要凭据。不要接入个人数据库。PowerShell 先设置 UTF-8。

~~~powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8
~~~

## B01　未确认完成的响应与格式错误

依次是主端已受理、鉴权失败、有效空回复、带标记的数组和同内容对象。下面每行记录 HTTP 状态、主端次数、备用次数、两端收到的消息是否全等、段状态。只应在第三行转备用。第一行和第四行误转。主端是实际适配器配 MockTransport，备用是记录消息的脚本模型。

~~~powershell
@'
import sys,tempfile,json,pytest,httpx,os
from pathlib import Path
for k in list(os.environ):
    if k.startswith(('MC_', 'OPENAI_', 'DASHSCOPE_', 'VOLC_', 'TENCENT_')): del os.environ[k]
sys.path[:0]=['backend','backend/tests']
import conftest as f
import test_wave23_core as c
def sse(text):
    return 'data: '+json.dumps({'choices':[{'index':0,'delta':{'content':text},'finish_reason':'stop'}]})+'\n\ndata: [DONE]\n\n'
for status,body in [(202,''),(401,''),(200,'data: [DONE]\n\n'),(200,sse('[{"error":"合成错误","reason":"<<<TALK>>>内容"}]')),(200,sse('{"error":"合成错误","reason":"<<<TALK>>>内容"}'))]:
    with tempfile.TemporaryDirectory(prefix="app-review-") as d,pytest.MonkeyPatch.context() as patch:
        folder=Path(d).resolve()
        assert folder.parent==Path(tempfile.gettempdir()).resolve()
        config=f.runtime_config.__wrapped__(folder,f.auth_token.__wrapped__())
        env=c.env.__wrapped__(f.app_factory.__wrapped__(config))
        sent=[]
        def reply(request):
            sent.append(json.loads(request.content)['messages'])
            return httpx.Response(status,text=body,headers={'Location':'https://fixture.invalid/job/1'} if status==202 else {})
        row,backup=c._explain_with_backup(env,patch,c.OpenAICompatLLMProvider(**c._http_args(reply)))
        print(status,len(sent),len(backup.sent),sent==backup.sent,row.status,flush=True)
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
~~~

~~~text
202 1 1 True done
401 1 0 False failed
200 1 1 True done
200 1 1 True done
200 1 0 False failed
~~~

## B02　删会时仍有重生成任务

仅删除本段临时应用中自建的合成记录。暂停点分别是检索与主模型。布尔列依次表示调用时会议已不存在、消息含合成原话。期望删会后没有新模型调用、没有新正文增量。此处 WS 代表应用事件出口，未启动真实窗口。

~~~powershell
@'
import sys,tempfile,json,pytest,httpx,os
from pathlib import Path
for k in list(os.environ):
    if k.startswith(('MC_', 'OPENAI_', 'DASHSCOPE_', 'VOLC_', 'TENCENT_')): del os.environ[k]
sys.path[:0]=['backend','backend/tests']
import conftest as f
import test_wave23_core as c
import asyncio
async def check(env,patch,phase):
    env.meeting_repo.update_meeting_status('m',status='ended',ended_at='2026-12-26T12:00:00Z')
    c._persist(env,1,'合成限定内容')
    cfg=env.settings_repo.get_settings()
    cfg['llm'].update(primary_profile_id='main',fallback_profile_id='backup')
    patch.setattr(env.settings_repo,'get_settings',lambda:cfg)
    barrier=asyncio.Event()
    release=asyncio.Event()
    async def hold(p):
        if phase==p:
            barrier.set()
            await release.wait()
    async def search(*args):
        await hold("search")
        return c.ExplainKBSearchResult([c._HIT])
    env.explain_service.set_kb_search_fn(search)
    events=[]
    class P(c.Scripted):
        def __init__(self,name):
            super().__init__()
            self.name=name
        async def stream_chat(self,messages,**kwargs):
            events.append((self.name,env.meeting_repo.get_meeting('m') is None,'合成限定内容' in str(messages)))
            if self.name=="main":
                await hold("main")
                raise asyncio.TimeoutError()
            yield "<<<TALK>>>核对。<<<LOGIC>>>规则。<<<RELATION>>>普通会员退款期限为7天[#1]。<<<QUESTIONS>>>确认？"
    patch.setattr(env.provider_registry,'resolve_llm',lambda *a,profile_id:P(profile_id))
    await env.explain_service.regenerate_segment("s1")
    await asyncio.wait_for(barrier.wait(),4)
    env.v1enh_service.delete_meeting("m")
    assert env.meeting_repo.get_meeting("m") is None
    release.set()
    await env.explain_service.wait_all_tasks()
    print(phase,events,'WS',[e for e,_ in env.events],flush=True)
for phase in ("search","main"):
    with tempfile.TemporaryDirectory(prefix="app-review-") as d,pytest.MonkeyPatch.context() as patch:
        folder=Path(d).resolve()
        assert folder.parent==Path(tempfile.gettempdir()).resolve()
        config=f.runtime_config.__wrapped__(folder,f.auth_token.__wrapped__())
        env=c.env.__wrapped__(f.app_factory.__wrapped__(config))
        asyncio.run(check(env,patch,phase))
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
~~~

~~~text
search [('main', True, True), ('backup', True, True)] WS ['segment.created', 'explain.delta', 'explain.delta', 'explain.delta', 'explain.delta', 'explain.delta']
main [('main', False, True), ('backup', True, True)] WS ['segment.created', 'explain.delta', 'explain.delta', 'explain.delta', 'explain.delta', 'explain.delta']
~~~

## B03　问 200 元订单，写入 100 元订单的答案

替换知识库检索结果和模型输出，保留服务调度、证据窗口、答案核验、事件与临时库写入。期望拒绝错误值，不要求系统凭空生成正确值。观察到正文和核验标识同时保留。

~~~powershell
@'
import sys,tempfile,json,pytest,httpx,os
from pathlib import Path
for k in list(os.environ):
    if k.startswith(('MC_', 'OPENAI_', 'DASHSCOPE_', 'VOLC_', 'TENCENT_')): del os.environ[k]
sys.path[:0]=['backend','backend/tests']
import conftest as f
import test_wave23_core as c
from dataclasses import replace
import asyncio
table='|类型|订单金额|退款期限|\n|---|---|---|\n|普通会员|100元|7天|\n|普通会员|200元|30天|'
async def ask(env):
    llm=c.Scripted(*list('普通会员退款期限7天[#1]。'))
    async def search(*args):
        return c.ExplainKBSearchResult([replace(c._HIT,content=table)])
    svc=env.explain_service
    svc.set_kb_search_fn(search)
    env.provider_registry.resolve_llm=lambda *a,**kw:llm
    qa=await svc.ask_question("m", question="普通会员订单金额200元的退款期限是多少？")
    await svc.wait_all_tasks()
    saved=env.explain_repo.get_qa(qa.ask_id)
    print('DB',saved.status,saved.answer_md)
    print('WS',[(k,p.get('delta') or p.get('answer_md'),p.get('citation_policy')) for k,p in env.events])
with tempfile.TemporaryDirectory(prefix='audit-') as d:
    folder=Path(d).resolve()
    assert folder.parent==Path(tempfile.gettempdir()).resolve()
    config=f.runtime_config.__wrapped__(folder,f.auth_token.__wrapped__())
    env=c.env.__wrapped__(f.app_factory.__wrapped__(config))
    asyncio.run(ask(env))
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
~~~

~~~text
DB done 普通会员退款期限7天[#1]。
WS [('ask.delta', '普通会员退款期限7天[#1]。', 'checked_v1'), ('ask.done', '普通会员退款期限7天[#1]。', 'checked_v1')]
~~~

## B03、H01～H03、M01　相邻条件、流式分包、四模板和版本冲突

回答要保留例外，普通区块在任何切点不可提前泄露错误期限，显式无据出处要整条替换，异版同一指标不得只引旧值。最后三项比较纪要的数值方向，区分记录矛盾发言和给其背书。

~~~powershell
@'
import sys, asyncio
from dataclasses import replace
sys.path[:0] = ["backend", "backend/tests"]
import test_wave23_evidence as e
import test_wave23_summary_evidence as s
old = '普通会员退款期限7天。'
statement = '普通会员退款期限7天[#1]。'
table = '|类型|订单金额|退款期限|\n|---|---|---|\n|普通会员|100元|7天|\n|普通会员|200元|30天|'
for hits in [[e._hit(table)], [e._hit(old+'不含节假日。')], [e._hit(old+'仅限首单。')]] + [
        [e._hit(old), replace(e._hit('普通会员退款期限'+verb+'30天。',2),version='V3.0')]
        for verb in ['已调整为','改为']]:
    seen=[]
    async def record(d,m): seen.append(d)
    llm=e._Stream(list(statement))
    a=asyncio.run(e.stream_generate_ask_answer(
        question='普通会员订单金额200元的退款期限是多少？' if len(hits)==1 and '|' in hits[0].content else '普通会员退款期限？',
        selected_text=None,segment_text=None,meeting_title='合成评审',prior_segments=[],
        kb_result=e.ExplainKBSearchResult(hits=hits),llm_provider=llm,on_delta=record))
    print(hits[-1].content, a.verified_indices, a.answer_md, 'delta_matches', ''.join(seen)==a.answer_md)
    if '|' in hits[0].content:
        print(llm.requests[0][-1]['content'])
for section in ('TALK','LOGIC','QUESTIONS'):
    for intro in ('具体参见','见'):
        parts={'TALK':'话','LOGIC':'业务','RELATION':statement,'QUESTIONS':'问'}
        parts[section]=f'普通会员退款期限99天。{intro}[#1]。'
        raw=''.join(f'<<<{k}>>>{v}' for k,v in parts.items())
        emitted=[]
        for cut in range(len(raw)+1):
            split=e.IncrementalSectionSplitter(stream_relation=True,current_speech='普通会员退款期限')
            seen=[]
            try:
                for chunk in (raw[:cut],raw[cut:]):
                    seen.extend(p for _,p in split.feed(chunk))
                split.finish()
            except e.AppError:
                if '99天' in ''.join(seen): emitted.append(cut)
        print(section,intro,len(emitted),len(raw)+1,emitted)
for text in ['历史 PRD 明确规定普通会员免审批','普通会员免审批（依据原需求说明书第九条）','普通会员免审批（见《虚构制度》）']:
    retained=0
    for t in s.SUMMARY_TEMPLATES:
        for mode in [0,1]:
            doc=s._doc(template=t,other='- 保留普通讨论\n- '+text)
            script=s._Script('- 普通讨论','- 继续讨论',doc) if mode else s._Script(doc)
            result=s._generate(script,[s._seg(),s._seg(2,'乙')] if mode else [],template=t)
            retained+=int('免审批' in result)
    print(text,retained)
for change in ['缩短至30天','延长至3天','延长至30天']:
    claim='普通会员退款期限'+change
    result=s._same_segment(s._Script(s._doc('- '+claim+'【S1】')), '普通会员退款期限为7天 [#1]。',claim+'。')
    print(change, str(result)[:320])
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
~~~

~~~text
|类型|订单金额|退款期限|
|---|---|---|
|普通会员|100元|7天|
|普通会员|200元|30天| (1,) 普通会员退款期限7天[#1]。 delta_matches True
会议主题：合成评审
所在段原文：无
划词选中内容：无
会议滚动上下文：无
知识库检索结果：
[#1] 规则.md (V2.0) › 条款:
|类型|订单金额|退款期限|
|---|---|---|
|普通会员|100元|7天|
|普通会员|200元|30天|
用户追问：普通会员订单金额200元的退款期限是多少？
普通会员退款期限7天。不含节假日。 (1,) 普通会员退款期限7天[#1]。 delta_matches True
普通会员退款期限7天。仅限首单。 () 引用校验未通过，待核对 delta_matches True
普通会员退款期限已调整为30天。 (1,) 普通会员退款期限7天[#1]。 delta_matches True
普通会员退款期限改为30天。 () 文档口径存在冲突，需人工确认。引用校验未通过，待核对 delta_matches True
TALK 具体参见 5 90 [23, 24, 25, 26, 27]
TALK 见 0 87 []
LOGIC 具体参见 5 89 [35, 36, 37, 38, 39]
LOGIC 见 0 86 []
QUESTIONS 具体参见 5 90 [81, 82, 83, 84, 85]
QUESTIONS 见 0 87 []
历史 PRD 明确规定普通会员免审批 8
普通会员免审批（依据原需求说明书第九条） 8
普通会员免审批（见《虚构制度》） 0
- 普通会员退款期限缩短至30天（📎 退款.md（V2） › 期限）
- 普通会员退款期限延长至3天（📎 退款.md（V2） › 期限）
- 普通会员退款期限延长至30天（📎 退款.md（V2） › 期限）
~~~

## H04～H09、M02　原始需求、决策与草稿交叉核对

``A`` 是较早会议，``B`` 是主会，数字为句序。``before`` 来自基准文档，``cases`` 仅截取边界预期及引用。决策、会前提纲及验收预期应指向相同的有效规则。顺序互换不得改变冲突对象。

~~~powershell
@'
const {buildSync}=require('./frontend/node_modules/esbuild');
const code = buildSync({entryPoints:['frontend/src/review/report.ts'], bundle:true, format:'cjs', platform:'node',write:false}).outputFiles[0].text;
const m={exports:{}};
new Function("module","exports","require",code)(m,m.exports,require);
const {analyze}=m.exports;
function run(tag,now,then=[],topic='退款上限',heading='',text=''){
 const say=(mid,lines)=>lines.map((text,i)=>({
   id:mid+i,meetingId:mid,meetingTitle:mid,startedAt:'2026-01-0'+(mid==='A'?1:2)+'T00:00:00Z',
   startMs:i*1000,speaker:'甲',text
 }));
 const {decisions:d,review:r}=analyze({
   scope:{current:{id:'B'},topic}, speeches:[...say('A',then),...say('B',now)],
   baseline:text?[{id:'d',kbId:'k',docId:'doc',version:'V1',filename:'合成.md',heading,text}]:[]
 });
 console.log(tag,JSON.stringify({timeline:d.timeline.map(x=>x.state),brief:d.brief.map(x=>x.detail),
   open:d.open.length,closed:d.resolved.length,before:r.changes.map(x=>x.before),risks:r.risks.filter(x=>x.title.includes('冲突')).map(x=>x.sourceIds),
   cases:r.cases.filter(x=>x.kind==='boundary').map(x=>[x.then,x.sourceIds])}))
}
const old=['决定退款上限为100元。'];
for (const x of ['并未获批','待审批','已获批准','仅限新用户']) run(x,['退款上限改为200元，'+x+'。'],old);
run('销案',['确认退款期限包含节假日，仅限会员。'],['退款期限是否包含节假日？'],'退款期限');
run('撤回',[...old,'撤回退款上限为100元的决定。']);
run('基准',['会员退款上限改为200元。'],[],'退款上限','仅限非会员','退款上限为100元。');
const lines=['退款下限为50元。','退款上限为100元。','退款上限为200元。'];
run('顺序1',lines,[],'退款');
run('顺序2',lines.slice(1).concat(lines[0]),[],'退款');
for (const x of ['不含100元','不含']) run(x,['退款金额100元以下（'+x+'）自动通过。'],[],'退款金额');
for (const x of ['退款 上限','退款金额上限'])run(x,['退款金额上限改为200元。'],['决定退款金额上限为100元。'], x);
'@ | node -
~~~

~~~text
并未获批 {"timeline":["superseded","current"],"brief":["退款上限改为200元"],"open":0,"closed":0,"before":[null],"risks":[],"cases":[["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]]]}
待审批 {"timeline":["current"],"brief":["决定退款上限为100元"],"open":0,"closed":0,"before":[null],"risks":[],"cases":[["预期待确认。先核实规则是否生效及适用范围，再填写此次操作应产生的结果。",["B0"]]]}
已获批准 {"timeline":["superseded","current"],"brief":["退款上限改为200元"],"open":0,"closed":0,"before":[null],"risks":[],"cases":[["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]]]}
仅限新用户 {"timeline":["superseded","current"],"brief":["退款上限改为200元"],"open":0,"closed":0,"before":[null],"risks":[],"cases":[["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]]]}
销案 {"timeline":["closed","closed"],"brief":["确认退款期限包含节假日"],"open":0,"closed":1,"before":[null],"risks":[],"cases":[]}
撤回 {"timeline":["withdrawn","withdrawn"],"brief":["撤回退款上限为100元的决定"],"open":0,"closed":0,"before":[null,null],"risks":[],"cases":[["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]],["预期待确认。先核实规则是否生效及适用范围，再填写此次操作应产生的结果。",["B1"]]]}
基准 {"timeline":["uncertain"],"brief":["会员退款上限改为200元"],"open":0,"closed":0,"before":["退款上限为100元。"],"risks":[],"cases":[["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]]]}
顺序1 {"timeline":[],"brief":[],"open":0,"closed":0,"before":[null,null,null],"risks":[],"cases":[["低于时未达下限，等于和高于时符合该下限。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]],["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B1"]],["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B2"]]]}
顺序2 {"timeline":[],"brief":[],"open":0,"closed":0,"before":[null,null,null],"risks":[["B0","B1","B2"]],"cases":[["预期待确认。先核实规则是否生效及适用范围，再填写此次操作应产生的结果。",["B0"]],["预期待确认。先核实规则是否生效及适用范围，再填写此次操作应产生的结果。",["B1"]],["预期待确认。先核实规则是否生效及适用范围，再填写此次操作应产生的结果。",["B2"]]]}
不含100元 {"timeline":[],"brief":[],"open":0,"closed":0,"before":[null],"risks":[],"cases":[["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]],["是否包含临界值待确认，分别记录三次结果。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]]]}
不含 {"timeline":[],"brief":[],"open":0,"closed":0,"before":[null],"risks":[],"cases":[["仅低于时满足“小于”条件，等于也不满足。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]]]}
退款 上限 {"timeline":[],"brief":[],"open":0,"closed":0,"before":[null],"risks":[],"cases":[["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]]]}
退款金额上限 {"timeline":["superseded","current"],"brief":["退款金额上限改为200元"],"open":0,"closed":0,"before":[null],"risks":[],"cases":[["低于和等于时符合该上限，高于时越界。只核对此条件是否命中，其他分支的处理结果另行核对。",["B0"]]]}
~~~

## H10　对象混淆与结果体积

用不同产品编号构造同类业务条款。依次打印主会发言数、耗时毫秒、资料文本总字符、所有 before 的总字符和第一条结果的头尾。单个产品不应混入其他编号的规则。计时为本地单次测量，不能外推真实环境的延迟分位数。

~~~powershell
@'
const {buildSync}=require('./frontend/node_modules/esbuild');
const code = buildSync({entryPoints:['frontend/src/review/report.ts'], bundle:true, format:'cjs', platform:'node',write:false}).outputFiles[0].text;
const m={exports:{}};
new Function("module","exports","require",code)(m,m.exports,require);
const {analyze}=m.exports;
for(const n of [100,200,400]){
 const speeches=Array.from({length:n},(_,i)=>({id:'s'+i,meetingId:'B',meetingTitle:'B',startedAt:'2026-01-02T00:00:00Z',startMs:i*1000,speaker:'甲',text:'产品'+i+'单笔退款上限调整为'+(i+200)+'元。'}));
 const baseline=Array.from({length:n/10},(_,c)=>({id:'d'+c,kbId:'k',docId:'doc',version:'V1',filename:'合成.md',heading:'',text:Array.from({length:40},(_,j)=>'产品'+(c*40+j)+'单笔退款上限为'+(c*40+j+100)+'元。').join('')}));
 const start=performance.now();
 const changes=analyze({scope:{current:{id:'B'},topic:''}, speeches, baseline}).review.changes;
 const len=items=>items.reduce((s,item)=>s+item.length,0);
 console.log(n, Math.round(performance.now()-start),len([...speeches,...baseline].map(x=>x.text)),len(changes.map(x=>x.before||'')),changes[0].before?.slice(0,50),changes[0].before?.slice(-38));
}
'@ | node -
~~~

~~~text
100 185 8480 708900 产品0单笔退款上限为100元。
产品1单笔退款上限为101元。
产品2单笔退款上限为102元。
产品 元。
产品398单笔退款上限为498元。
产品399单笔退款上限为499元。
200 399 17180 2857800 产品0单笔退款上限为100元。
产品1单笔退款上限为101元。
产品2单笔退款上限为102元。
产品 元。
产品798单笔退款上限为898元。
产品799单笔退款上限为899元。
400 1460 35880 11995600 产品0单笔退款上限为100元。
产品1单笔退款上限为101元。
产品2单笔退款上限为102元。
产品 品1598单笔退款上限为1698元。
产品1599单笔退款上限为1699元。
~~~

## H12、M05　MCP 返回范围

仅替换只读连接和两项工具的数据返回，不替换筛选、行选择、序列化或协议处理。下列敏感标签与标识均属虚构。核对返回的首行、是否获知存在相反结论及第三列是否含敏感示例。客户端并未调用任何外部模型。

~~~powershell
@'
import sys,sqlite3,json
from pathlib import Path
sys.path.insert(0,str(Path('backend').resolve()))
from app import review_mcp as m
def memory(*args,**kwargs):
 c=sqlite3.connect(':memory:',isolation_level=None)
 c.row_factory=sqlite3.Row
 c.execute('PRAGMA query_only=ON')
 return c
m.open_readonly=memory
server=m.ReviewMcpServer(Path('void'),enable_review=True)
mid="mtg_123456789abc"
def meeting(self,**kwargs):
 return dict(meeting_id=mid,status="ended",source_mode="live",started_at="2026-01-01T00:00:00Z",ended_at="2026-01-01T01:00:00Z")
def summary(self,**kwargs):return dict(meeting_id=mid, is_mock=False,content_md=self._clip(sample))
m._SnapshotToolbox.get_meeting=meeting
m._SnapshotToolbox.get_summary=summary
for sample in [
 '- 退款上限改为200元。\n- 退款上限200元的决定撤回，维持100元。',
 '- 退款说明，微信：SYNTHETIC_ONLY',
 '- 退款说明，验证码：SYNTHETIC_ONLY',
 '- 退款说明，收款人张示例，联系手机：一三八零零零零零零零零',
 '- 退款说明，通行码：DEMO_ONLY',
 '- 退款说明，收件人张某，收货地：样例街道测试楼',
 'a'*4000+'\n- 退款取消',
 '- OpenAPI 按旧规范审核',
 '- 退款上限100元。\n- 退款上限200元，待评审。']:
 k='API' if 'OpenAPI' in sample else '退款'
 for name in ['prepare_meeting','trace_requirement']:
  r=server.handle({'jsonrpc':'2.0','id':1,'method':'prompts/get','params':{'name':name,'arguments':{'keyword':k,'meeting_ids':mid}}})
  data=json.loads(r['result']['messages'][0]['content']['text'].splitlines()[-1])
  print(name, sample[:14], [v['excerpt'] for v in data['hits']],data['truncated'])
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
~~~

两个提示对相同输入均返回第一条 200 元，未返回紧跟的撤回，``truncated=false``。对“验证码”行返回空数组，对“微信”“联系手机”中文数字和“通行码”的合成行原样返回。查询 API 时命中 OpenAPI。协议回包预算没有溢出，不能将此标识解读为证据完整性。

## H13　已报告的用量

主模型为受保护适配器，结果数组中 ollama 是此脚本配置的适配器名称，local-fixture 是备用脚本。含 error 的帧被拒绝没有问题，已报告的用量应保留。不能将只报总量的差额直接认定为特定费用类型。第二段只观测纪要单阶段的计量器。

~~~powershell
@'
import sys,tempfile,json,pytest,httpx,os
from pathlib import Path
for k in list(os.environ):
    if k.startswith(('MC_', 'OPENAI_', 'DASHSCOPE_', 'VOLC_', 'TENCENT_')): del os.environ[k]
sys.path[:0]=['backend','backend/tests']
import conftest as f
import test_wave23_core as c
def sse(text):
    return 'data: '+json.dumps({'choices':[{'index':0,'delta':{'content':text},'finish_reason':'stop'}]})+'\n\ndata: [DONE]\n\n'
for frame in [
 {'choices':[],'usage':{'prompt_tokens':120,'completion_tokens':9},'error':{'message':'合成异常'}},
 {'choices':[],'usage':{'prompt_tokens':120,'completion_tokens':9}},
 {'choices':[],'usage':{'prompt_tokens':120,'total_tokens':129}},
]:
    status=200
    body='data: '+json.dumps(frame)+'\n\ndata: [DONE]\n\n'
    with tempfile.TemporaryDirectory(prefix="app-review-") as d,pytest.MonkeyPatch.context() as patch:
        folder=Path(d).resolve()
        assert folder.parent==Path(tempfile.gettempdir()).resolve()
        config=f.runtime_config.__wrapped__(folder,f.auth_token.__wrapped__())
        env=c.env.__wrapped__(f.app_factory.__wrapped__(config))
        sent=[]
        def reply(request):
            sent.append(json.loads(request.content)['messages'])
            return httpx.Response(status,text=body,headers={'Location':'https://fixture.invalid/job/1'} if status==202 else {})
        row,backup=c._explain_with_backup(env,patch,c.OpenAICompatLLMProvider(**c._http_args(reply)))
        print(row.status,[(u['input_tokens'],u['output_tokens'],u.get('provider')) for u in env.usage],flush=True)
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
~~~

~~~text
failed []
done [(120, 9, 'ollama'), (275, 38, 'local-fixture')]
done [(120, 0, 'ollama'), (275, 38, 'local-fixture')]
~~~

~~~powershell
@'
import sys,asyncio,httpx
sys.path[:0]=["backend","backend/tests"]
import test_wave23_core as c
from app.domain.v1enh.summary import SummaryUsageTracker,_collect_llm_text
from app.providers.openai_compat import OpenAICompatLLMProvider
async def check():
 for final in ["data: [DONE]\n\n",""]:
  reply='data: {"choices":[],"usage":{"prompt_tokens":120,"completion_tokens":0,"total_tokens":120}}\n\n'+final
  provider=OpenAICompatLLMProvider(**c._http_args(lambda req:httpx.Response(200,text=reply))).for_checked_stream()
  tracker=SummaryUsageTracker()
  try:
   await _collect_llm_text(provider,[{"role":"user","content":"合成记录"}],usage_tracker=tracker)
  except Exception as exc: print(type(exc).__name__)
  print(bool(final),provider.checked_usage,tracker)
asyncio.run(check())
'@ | .\backend\.venv\Scripts\python.exe -B -X utf8 -
~~~

~~~text
True {'prompt_tokens': 120, 'completion_tokens': 0, 'total_tokens': 120} SummaryUsageTracker(input_tokens=3, output_tokens=0, consumed_any=True)
AppError
False {'prompt_tokens': 120, 'completion_tokens': 0, 'total_tokens': 120} SummaryUsageTracker(input_tokens=0, output_tokens=0, consumed_any=False)
~~~

## H11、M03、M04　集成复现步骤

以下是独立审查者以实际组件组合和内存返回完成的观察，便于将其补为自动化。未用真实桌面。当前仓库中的工作区单测不会创建完整历史页。

1. 使用 jsdom，挂载 ``HistoryPage`` 和真实 ``ReviewWorkspace``、``SourcePicker``，替换图标、Worker、客户端返回。提供已结束的合成 A 与 B，主会均有定稿。初始左栏 A。打开评审，在右侧下拉改选 B，再点左栏 A，直接生成。记录到读取 A、B、B，首次是历史页加载，后两次是评审初读和复读。期望最后两次都读 A，或明确禁止左侧选会。
2. 同样夹具，在 A 发起纪要生成，挂起响应。进入评审选 B 并生成草稿，再返回 A 的成功纪要。B 的草稿消失，主会回到 A。预期保持 B 的草稿，除非其输入发生变化。
3. 以真实 ``LocalCoreApiClient`` 和合成 fetch 观察信号及响应解析。单场元数据标 6,001 句，或单文档标 401 片段，检查正文是否先读后拒；挂起返回时取消，再接通响应。观察到超限仍读正文，取消不传递到 fetch，响应仍解析，末端抛 AbortError，没有观察到迟到结果发布。
