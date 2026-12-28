# 本次送审包复验方法

仅复核 v0.1 送审时点。审批后相应状态断言应另立基线。以下两段分别在项目根目录以 PowerShell UTF-8 here-string 传给 `python -X utf8 -`、`node -`。Node 使用原前端已装的 Ajv。仅离线读规划与 Git 对象，不连接任何业务服务。

## 规划一致性和 Python 投影

```python
from pathlib import Path
import csv,hashlib,subprocess,re,json,collections
def read(f):
 return Path(f).read_text(encoding="utf-8-sig")
def rows(f):
 data=list(csv.DictReader(f.open(encoding="utf-8-sig",newline="")))
 assert data and all(None not in x and None not in x.values() for x in data)
 return data
a=Path("planning/progress/2026-12-28/wave28-contract")
b=Path("planning/ccr/CCR-035")
base="e41b8a39093114097414400665efba83d17009d8"
t,s,f,ac,tr,ap=[rows(a/(file+".csv")) for file in ("TASKS","STEPS","FILES","ACCEPTANCE","TRACE","APPROVALS")]
print("tables",*[len(x) for x in (t,s,f,ac,tr,ap)])
assert [len(x) for x in (t,s,f,ac,tr,ap)]==[13,38,70,68,26,16]
old=rows(b.parent/"CCR-034"/"ACCEPTANCE.csv")
assert {r["用例组"] for r in old if r["波次"]=="28"}=={r["旧验收组"] for r in tr}=={r["原验收组"] for r in ac}
assert {r["状态"] for r in ac}=={"NOT_EXECUTED"}
assert {r["状态"] for r in s+t}=={"BLOCKED"}
assert len({r["验收ID"] for r in ac})==68 and len({r["工作项"] for r in s})==38
assert [r['项目'] for r in ap if r['状态']=='已确认']==['S']
ledger=read("planning/OPEN_DECISIONS.md")
for n in range(57,63):
 hits=[r for r in ledger.splitlines() if r.startswith("| OD-%03d |"%n)]
 assert len(hits)==1 and ("**CLOSED**" if n<62 else "**OPEN**") in hits[0]
assert read("planning/ccr/CCR-034-wave28-32-langgraph-draft.md").count("**A（已选）**")==12
cards=read(b/"CARDS.md")
catalog=read("planning/ISSUE_CATALOG.csv")
seen=set()
hours=collections.Counter()
for x in t:
 key=x["候选 ID"]
 assert key not in catalog and key not in seen and set(x["硬依赖"].split())<=seen
 seen.add(key)
 steps=[r for r in s if r["所属卡"]==key]
 tests=[r for r in ac if r['任务']==key]
 assert int(x['子项数'])==len(steps) and int(x['用例数'])==len(tests)
 assert sum(int(z["预计人时"]) for z in steps)==int(x["细化人时"])
 hours[x["批次"]]+=int(x["细化人时"])
 assert {row['文件'] for row in f if key in row['写入顺序']}==set(x['文件范围'].split())
 assert all(r['验收ID'] in cards and r['预期及否决条件'] in cards for r in tests)
 assert all(r['交付动作'] in cards for r in steps)
assert hours=={'I':44,'II':52,'III':66,'IV':32}
print('hours',dict(hours),sum(hours.values()))
for x in tr:
 assert x["本轮验收项"].split()==[r['验收ID'] for r in ac if r["原验收组"]==x["旧验收组"]]
files=[r['文件'] for r in f]
assert len(set(files))==70 and all('*' not in x and '..' not in x for x in files)
blobs={s.split('\t')[1]:s.split()[2] for s in subprocess.check_output(['git','ls-tree','-r',base,'--',*files],encoding='utf-8').splitlines()}
assert len(blobs)==20
for x in f:
 assert x['e41b8a3 blob']==blobs.get(x['文件'],'') and x['文件'] in cards
assert len([r for r in f if '→' in r["写入顺序"]])==2
for v in json.loads(read(b/'source-vectors.json')):
 assert hashlib.sha256(json.dumps(v["data"],ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()==v["sha256"]
 assert sum(len(row[7].encode('utf-16-le'))//2 for row in v["data"][2])==v["units"]
spec=json.loads(read(b/"openapi.json"))
assert spec['security']==[{'localToken':[]}]
m=[(path,method,op) for path,entry in spec['paths'].items() for method,op in entry.items()]
assert len({op['operationId'] for path,method,op in m})==len(m)==7
for path,method,op in m:
 names={p["name"] for p in op["parameters"]}
 assert ('X-MC-Agent-Session' in names)==('/tasks' in path)
 assert ('X-MC-Agent-Generation' in names)==(method in ['get','delete'] and '{task_id}' in path)
 assert ('requestBody' in op)==(method=='post')
for ref in re.findall(r'"[$]ref": "([^"]+)"',json.dumps(spec)):
 assert ref.split('/')[-1] in spec['components']['schemas']
count=0
for doc in [Path("planning/WAVE_28_PLAN.md"),Path("planning/WAVE_28_32_PLAN.md"),*b.parent.glob("CCR-03[45]-*.md"),*b.glob("*.md"),*a.glob("*.md"),*(b.parent/"CCR-034").glob('W*.md')]:
 for ref in re.findall(r'\]\(([^)\n]+)\)',read(doc)):
  if ref.startswith(("http://","https://")):continue
  file=doc.parent/ref.split('#')[0].split('?')[0]
  assert file.exists(), (doc,ref)
  if '#' in ref: assert 'id="'+ref.split('#')[1]+'"' in read(file)
  count+=1
print("local links",count,"API paths",len(spec['paths']),"operations",len(m))
print('PASS')
```

## 报文封闭性与 JavaScript 投影

```javascript
const fs=require("fs"),assert=require("assert")
const dir="planning/ccr/CCR-035/"
const read=name=>JSON.parse(fs.readFileSync(dir+name+".json","utf8"))
const spec=read("openapi")
assert.equal(Object.values(spec.paths).flatMap(x=>Object.values(x)).length,7)
const Ajv=require("./frontend/node_modules/ajv/dist/2020")
const ajv=new Ajv({strict:true,allErrors:true})
const defs=spec.components.schemas
const $defs=JSON.parse(JSON.stringify(defs).replaceAll("#/components/schemas/","#/$defs/"))
const val=Object.fromEntries(Object.keys($defs).map(k=>[k,ajv.compile({$defs,$ref:"#/$defs/"+k})]))
const tests=read("wire-examples")
for(const {schema,value,valid} of tests){
const check=val[schema];assert.equal(check(value),valid,JSON.stringify(check.errors))
}
const vectors=read("source-vectors")
const crypto=require("node:crypto")
for(const {data,units,sha256} of vectors){
assert.equal(crypto.createHash("sha256").update(JSON.stringify(data),"utf8").digest("hex"),sha256)
assert.equal(data[2].reduce((s,r)=>s+r[7].length,0),units)
}
assert.equal(new Set(vectors.map(x=>x.sha256)).size,8)
console.log("methods 7 schemas",Object.keys($defs).length,"positive",tests.filter(t=>t.valid).length,"negative",tests.filter(t=>!t.valid).length,"fingerprints",vectors.length)
```
