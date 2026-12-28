# 规划数据复核脚本

在项目根目录按顺序运行以下三段独立检查。每段保存到临时目录后用 `python -X utf8 <文件名>.py` 执行，或用 PowerShell UTF-8 here-string 传给 `python -X utf8 -`。仅校验本次文档与本地演示，不创建产品图或业务数据。后两段需要已安装的 Python Playwright 和 Windows Edge，第三段需要本机 18923 现有静态服务。

## 任务、依赖、引用、文件指纹

```python
from pathlib import Path
import csv,re,hashlib,collections
def rd(p): return Path(p).read_text('utf-8-sig')
def table(p):
 t=list(csv.DictReader(p.open(encoding='utf-8-sig',newline='')))
 assert all(None not in row and None not in row.values() for row in t),p
 return t
a=Path('planning/progress/2026-12-28/wave28-32-planning')
d=Path('planning/ccr/CCR-034')
p=Path('planning/WAVE_28_32_PLAN.md')
cc=Path(str(d)+'-wave28-32-langgraph-draft.md')
ui=Path('design-system/meeting-copilot/ling-agent')
t,ac,tr,s,cf=[table(d/(k+'.csv')) for k in ['TASKS','ACCEPTANCE','TRACE','SCHEDULE','COUNTERFACTUALS']]
assert list(map(len,[t,ac,tr,s,cf]))==[44,88,17,44,126]
ids={r['候选ID'] for r in t}
assert len(ids)==44 and not any(i in rd('planning/ISSUE_CATALOG.csv') for i in ids)
assert {r['用例组'] for r in ac}=={i+'-'+j for i in ids for j in 'AB'}
assert set(r['执行状态'] for r in ac+cf)=={'NOT_EXECUTED'}
dec=set(re.findall(r'^### (D\d\d)',rd(cc),re.M))
assert dec=={'D%02d'%n for n in range(1,13)}
assert all(rd('planning/OPEN_DECISIONS.md').count('| OD-%03d |'%n)==1 for n in range(57,62))
html=rd(a/'DECISIONS.html')
assert html.count('<fieldset>')==12 and html.count('<details class="task">')==44
assert {r['scene'] for r in tr}=={p.stem for p in (ui/'screens').glob('*.png')}
assert {x for r in t for x in r['UI'].split()}=={r['scene'] for r in tr}
for scene in tr:
 assert scene['关联任务'].split()==[r['候选ID'] for r in t if scene['scene'] in r['UI'].split()]
 assert (d/scene['PNG']).exists() and (d/scene['演示'].split('?')[0]).exists()
end,lanes,allhours,bywave={},{},0,collections.Counter()
print('tasks, acceptance, scenes, schedule, cases',*[len(i) for i in (t,ac,tr,s,cf)])
for row,sch in zip(t,s,strict=True):
 i,n=row['候选ID'],row['波次']
 w=rd(d/f'W{n}.md')
 assert i==sch['候选ID'] and row['状态']=='BLOCKED'
 assert row['任务'] in w and i in w and row['任务'] in html and row['交付'] in w
 assert set(row['相关裁决'].split())<=dec
 b,e,h=int(sch['波内开始工时']),int(sch['波内结束工时']),int(row['预计人时'])
 assert e-b==h and h>0
 assert all(k in end and (int(end[k][0])<int(n) or end[k][1]<=b) for k in row['依赖'].split()),i
 lane=(n,sch['排程通道'])
 assert b>=lanes.get(lane,0)
 lanes[lane]=e
 allhours+=h
 bywave[n]+=h
 end[i]=(n,e)
 for x in [a for a in ac if a['任务']==i]:
  assert x['输入与操作'] and x['应有结果'] and (x['输入与操作']+'→'+x['应有结果']) in w and x['应有结果'] in html
elapsed=sum(max(e for nn,e in end.values() if nn==n) for n in bywave)
assert allhours==466 and elapsed==354
print(bywave,allhours,elapsed,elapsed/6)
for f,sha in (r.values() for r in table(a/'DESIGN_SHA256.csv')):assert hashlib.sha256((ui/f).read_bytes()).hexdigest()==sha
print('design hashes',len(table(a/'DESIGN_SHA256.csv')))
count=0
for f in [p,cc,*d.glob('*.md'),*a.glob('*.md')]:
 for ref in re.findall(r'\]\(([^)\n]+)\)',rd(f)):
  if ref.startswith('https:'):continue
  file=ref.split('#')[0].split('?')[0]
  assert (f.parent/file).exists(),(f,ref)
  if '#' in ref:assert 'id="'+ref.split('#')[1]+'"' in rd(f.parent/file)
  count+=1
print('relative links',count)
print('PASS')
```

## 逐格对照原型

```python
from pathlib import Path
from playwright.sync_api import sync_playwright
here=Path('design-system/meeting-copilot/ling-agent').resolve()
api=sync_playwright().start()
br=api.chromium.launch(executable_path=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",args=['--disable-background-networking'])
pg=br.new_page(viewport={'width':1440,'height':900},reduced_motion='reduce')
pg.on('pageerror',lambda err:print('ERROR',err))
pg.on('console',lambda e: print(e.type,e.text[:150]) if e.type=='error' else None)
import csv
from collections import Counter
rows=list(csv.reader(Path('planning/ccr/CCR-034/COUNTERFACTUALS.csv').open(encoding='utf-8-sig')))[1:]
pg.goto((here/'prototype/index.html').as_uri()+'?scene=counter')
pg.wait_for_selector('.ag-result',timeout=5000)
inputs=[[v=='v4',['普通','本次秒杀','存量'].index(o),['确认未付','已付款','结果未知'].index(p),int(m)] for _,v,o,p,m,*r in rows]
assert len(set(tuple(x) for x in inputs))==126
out=pg.evaluate("""items=>items.map(([v4,order,pay,min])=>{
 Object.assign(s,{v4,order,pay,min})
 const tmp=document.createElement('div')
 tmp.innerHTML=agCounter()
 return [...Array.from(tmp.querySelectorAll('.ag-result')).map(el=>el.textContent.trim()),tmp.querySelector('.ag-note b').textContent]
})""",inputs)
codes={'两种规则的处理一致':'一致','同一笔订单，结果不同':'冲突','缺少判定条件':'缺条件'}
for (a,b,c),r in zip(out,rows,strict=True): assert [a,b,codes[c]]==r[5:8],(a,b,c,r)
print('126 agCounter matches',Counter((r[1],r[7]) for r in rows))
print('strict vs assumption',Counter(r[10] for r in rows),Counter(r[12] for r in rows))
assert all(r[8:10]==['保留订单']*2 for r in rows if r[3]=='已付款')
assert all('关闭订单' not in (r[8],r[9],r[11]) for r in rows if r[3]=='结果未知')
assert [(r[1],r[2],r[3],int(r[4])) for r in rows if r[12]=='冲突']==[('v3','普通','确认未付',m) for m in [15,18,29]]
br.close()
api.stop()
```

## 核查离线与本机裁决单

```python
from pathlib import Path
from playwright.sync_api import sync_playwright
here=Path('design-system/meeting-copilot/ling-agent').resolve()
api=sync_playwright().start()
br=api.chromium.launch(executable_path=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",args=['--disable-background-networking'])
pg=br.new_page(viewport={'width':1440,'height':900},reduced_motion='reduce')
pg.on('pageerror',lambda err:print('ERROR',err))
pg.on('console',lambda e: print(e.type,e.text[:150]) if e.type=='error' else None)
from urllib.request import urlopen
p=Path('planning/progress/2026-12-28/wave28-32-planning/DECISIONS.html').resolve()
errors=[]
pg.on("pageerror",lambda e:errors.append(str(e)))
req=[]
pg.on('request',lambda r:req.append(r.url))
for base in [p.as_uri(),'http://127.0.0.1:18923/planning/progress/2026-12-28/wave28-32-planning/DECISIONS.html']:
 resp=pg.goto(base)
 if base.startswith('http'): assert resp.status==200
 assert pg.locator('fieldset').count()==12 and pg.locator('.task').count()==44
 assert pg.locator("input:checked").count()==0
 assert pg.locator('#out').input_value().count('待定')>=5
 pg.locator('input[name="D02"][value=B]').check()
 pg.locator('[data-fill="28"]').click()
 assert 'D01A D02B D03A D04A' in pg.locator('#out').input_value()
 for n in range(28,33):
  pg.locator(f'button[data-wave="{n}"]').click()
  pg.locator(f'button[data-fill="{n}"]').click()
  pg.locator(f'#wave{n} .tasks>summary').click()
  pg.locator(f'#wave{n} .task>summary').first.click()
  for w in [1440,1050,960,790,390,320]:
   pg.set_viewport_size({'width':w,'height':900})
   assert pg.evaluate('document.documentElement.scrollWidth <= window.innerWidth'),(n,w)
  pg.set_viewport_size({'width':1440,'height':900})
 assert pg.locator('input:checked').count()==12
 pg.locator('[data-next="out"]').click()
 assert pg.locator('#out').evaluate('(el)=>el.selectionStart===0&&el.selectionEnd===el.value.length')
 pg.locator('[data-reset="32"]').click()
 assert pg.locator('input:checked').count()==10
 pg.locator('#clear').click()
 assert pg.locator('input:checked').count()==0
 print("OK",base)
 if base.startswith('http'):
  urls=pg.locator('a').evaluate_all('(as)=>as.map(a=>a.href)')
  assert len(urls)==21
  for u in urls:
   with urlopen(u,timeout=4) as r: assert r.status==200, u
  print("links OK",len(urls))
print('errors',errors,'requests',len(req))
assert not errors and len(req)==2
pg.reload()
pg.evaluate("window.scrollTo(0,0)")
br.close()
api.stop()
```
