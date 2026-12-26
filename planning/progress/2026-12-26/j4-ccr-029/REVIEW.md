# CCR-029 长期记忆方案复核记录

2026-12-26 ｜ [主文](../../../ccr/CCR-029-confirmed-memory-draft.md) · [计划](../../../J4_MEMORY_PLAN.md) · [验收](../../../ccr/CCR-029/ACCEPTANCE.md)

**设计结论**　推荐按 K1～K8 的 A 方案送审，沿用 J4-B 产品方向。OD-048 仍为 OPEN。设计评审发现的问题及处理见下表。未实施、未迁移、未启用，未把原有项目测试当作 J4 验收。无 S14、真实客户端授权、用户库读取、合并或发布。

## 并行工作记录

本轮主控 1 名和 29 名独立分工的智能体分批完成。环境并发总上限 4，最多 3 名子任务执行者同时工作。下表按主题汇总，名称省略 j4_ 前缀。前几组对照现有代码，后几组复核草案，主控承担方案选择、冲突处理、文字修订、合成样本和一致性检查。并行核查不构成技术批准。

| 参与者 | 复核发现和处理 |
|---|---|
| storage、service、interaction | 数据库实际为 v8，现有 GET 无来源真伪位，发言和决定并非一一对应。分离库版本、证据定位和决定身份 |
| mcp、finish、shell | 第九工具只接受 v8。崩溃补结束不能授信。仅隔离数据目录仍可能共享桌面偏好，追加 userData 和私有启动管道约束 |
| rollback、paths、logs | 备份恢复可能带回已删决定。跨会说话人必须反查发言。异常键名和关闭文件日志后的错误缓冲加入隐私哨兵检查 |
| package、cursor、delete、quote | 仅看 UI 入口不足以核验安装内容。同秒排序、链头删除和 Unicode 区间分别补入双树检查、游标、禁止复活与反例 |
| scope、ui_policy、consent | 产品目标和新权限分开，保留显式同意。长文本末尾的否定不能被遮挡，受控失焦以外的操作取消 |
| idempotency、provenance、version | 失联时查回执，禁止猜测失败。非模拟 ASR 的回放依然不可用。不能只看最大版本号 |
| db_review、state_review、restore_review | 新增回执归属索引。恢复换库身份不重签整链摘要。旧版证据失效时隐藏原文，复核当前头，禁止拿祖先旧值重新生效 |
| protocol_review、lifecycle_review、bridge_review | 固定 GET 字段与排序，明确 result 返回 unknown、取消与提交互斥、导航代次和焦点转移 |
| plan_review、doc_review | 先交桥接类型再接入前端纯函数，消除 07/08 的实施环。QA 仅写共享夹具。保护基线同步和开工授权分列 |
| matrix_review、release_review | 补齐 07b 对联调的前置。实测语句需要明确决定标记，修正正反例。忘记来源会影响清除，追加 K8 受限清理选择及 A29。此项为末轮建议，尚待用户裁决 |

## 下一阶段不能跳过的核验

- 先冻结各项选择、授权文件清单和隔离目录。新版库不能原地给旧程序继续写。恢复旧副本有已删除数据重现风险。
- 关键权限例外为本机跨会清理页。仅在本人授权后展示记忆标签，不提供原会议或通用搜索。若不接受这一例外，K8-B 仅保留显式选齐会议后清理。
- 方案尚未证明真实 ASR 收尾、可信确认框、迁移故障恢复或吞吐达标。以后对照 36 组条件逐一归档。当前各组均为 NOT_EXECUTED。
- 修改范围限 CCR-029、三份附件、任务计划、OD-048、WORK_STATE 及本记录。撤回本次资料时只回退这些段落，保留其他工作区内容。没有 Schema 或运行开关需要回退。

## 本次验证

1. 本地 Node 和已装 esbuild 以 write=false 加载现有 `frontend/src/review/decisions.ts`。使用合成文本，4 次时间线快照均符合预期，另验证无明确标记的普通表述、确认原文区间和 2 个 Unicode 区间。未启动桌面、后端或数据库。
2. 用 Python 标准库核对 8 项裁决、12 张卡、36 组编号与责任、依赖无环、6 个 POST、7 个显式索引、3 个 JSON 示例及相对链接。验证仅针对文档结构，不能替代语义或运行时测试。另跑 `git diff --check`，新文件单独检查行尾、冲突标记和链接。
3. 在仓库根目录用 UTF-8 标准输入分别交给 `node -` 和 `backend/.venv/Scripts/python.exe -B -X utf8 -` 即可复核。第二段的状态编号仅针对 104.0 快照。

~~~javascript
const assert = require("node:assert/strict")
const {buildSync}=require("./frontend/node_modules/esbuild")
const src=buildSync({entryPoints:["frontend/src/review/decisions.ts"],platform:"node",format:"cjs",bundle:true,write:false}).outputFiles[0].text;
const mod={exports:{}};
new Function("module","exports","require",src)(mod,mod.exports,require)
const events=["决定新用户首单退款上限为100元。","提议新用户首单退款上限改为200元，尚未获批。","新用户首单退款上限从100元改为200元。","撤回新用户首单退款上限为200元的决定。"].map((text,i)=>({text,id:"u"+i,meetingId:['A','B','B','C'][i],startMs:i*500,startedAt:"2026-01-0"+[5,6,6,7][i]+"T09:00:00Z",speaker:"甲"}))
for(let n=1;n<=4;n++){const {timeline}=mod.exports.traceDecisions(events.slice(0,n),"退款")
console.log(JSON.stringify(timeline.map(t=>[t.atId,t.kind,t.state,t.detail])))}

const trace=n=>mod.exports.traceDecisions(events.slice(0,n),"退款").timeline.map(e=>[e.atId,e.kind,e.state]);
assert.deepEqual(trace(1),[["u0","decided","current"]])
assert.deepEqual(trace(2),trace(1))
assert.deepEqual(trace(3),[["u0","decided","superseded"],["u2","changed","current"]])
assert.deepEqual(trace(4),[["u0","decided","superseded"],["u2","changed","withdrawn"],["u3","withdrawn","withdrawn"]])
assert.equal(mod.exports.traceDecisions([{...events[0],text:events[0].text.slice(2)}],"退款").timeline.length,0)
assert.equal(Array.from(events[0].text).slice(0,16).join(""),"决定新用户首单退款上限为100元")
const txt="🚀上线A，不上线B。"
for(const [a,b,c,d,r] of [[1,4,2,5,"上线A"],[5,9,6,10,"不上线B"]]){
 assert.equal(Array.from(txt).slice(a,b).join(""),r)
 assert.equal(txt.slice(c,d),r)
}
console.log("PASS existing rule snapshots=4 no-marker=1 quote=1 unicode=2")
~~~

~~~python
from pathlib import Path
import re,json
main=Path('planning/ccr/CCR-029-confirmed-memory-draft.md')
d=main.parent/'CCR-029'
plan=Path('planning/J4_MEMORY_PLAN.md')
report=Path('planning/progress/2026-12-26/j4-ccr-029/REVIEW.md')
def raw(f):return f.read_text(encoding='utf8')
nums=lambda n:[f'{i:02}' for i in range(1,n+1)]
links=0
for f in [main,*d.glob('*.md'),plan,report]:
    s=raw(f)
    assert not re.search(r'^(?:<<<<<<<|=======|>>>>>>>)',s,re.M)
    assert not any(line.rstrip()!=line for line in s.splitlines()),f
    assert len(re.findall(r'^~~~',s,re.M))%2==0
    prev=None
    for line in s.splitlines():
        if line.startswith('|'):
            cols=line.count('|')
            assert prev is None or cols==prev,(f,line,cols,prev)
            prev=cols
        else:prev=None
    for link in re.findall(r'\]\(([^)\n]+?)\)',s):
        target,_,at=link.partition('#')
        p=f.parent/target
        assert p.is_file(),(f,link)
        if at.startswith('L'):assert int(at[1:])<=len(raw(p).splitlines()),link
        links+=1
assert re.findall(r'^\| K(\d) ',raw(main),re.M)==list('12345678')
rows=re.findall(r'^\| J4-(\d+) \|[^|]+\| ([^|]+) \|[^|]+\| A(\d+)～?A?(\d*) \|',raw(plan),re.M)
assert [r[0] for r in rows]==nums(12),rows
coverage={}
deps={}
for i,req,a,b in rows:
    deps[i]=set(re.findall(r'J4-(\d+[ab]?)',req))
    for t in range(int(a),int(b or a)+1):
        assert f'{t:02}' not in coverage
        coverage[f'{t:02}']=i
deps['07a']={'01'}
deps['07b']={'07a','08'}
deps['07']={'07b'}
assert {'06','07b','08','09'}<=deps['10']
done=set()
while len(done)<len(deps):
    work={k for k,v in deps.items() if v<=done}-done
    assert work,deps
    done.update(work)
tests=re.findall(r'^\| A(\d+) \| J4-(\d+) \|',raw(d/'ACCEPTANCE.md'),re.M)
assert [a for a,i in tests]==nums(36) and dict(tests)==coverage
s=raw(d/'PROTOCOL.md')
assert re.findall(r'^\| ./(list|detail|prepare|commit|cancel|result). \|',s,re.M)==['list','detail','prepare','commit','cancel','result']
examples=[json.loads(x) for x in re.findall(r'~~~json\n(.*?)\n~~~',s,re.S)]
assert len(examples)==3 and examples[0]['source']['end_cp']==len('决定新用户首单退款上限为100元')
assert len(re.findall(r'^\| .(?:ix|ux)_dm_',raw(d/'STORAGE.md'),re.M))==7
assert len([x for x in raw(Path('planning/OPEN_DECISIONS.md')).splitlines() if x.startswith('| OD-048 |') and 'OPEN' in x])==1
assert '104.0' in raw(Path('WORK_STATE.md')).splitlines()[6]
print('PASS K=8 tasks=12 ac=36 graph=acyclic POST=6 indexes=7 json=3 links='+str(links))
~~~
