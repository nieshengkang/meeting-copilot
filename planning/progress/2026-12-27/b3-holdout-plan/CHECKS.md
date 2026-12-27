# B3 规划核验记录

2026-12-27 · [待裁决方案](../../../B3_HOLDOUT_PLAN.md) · 工作树 `feat/ccr030-review-quality` · 文档起点 `87cdc37` · 未使用真实材料或人员

## 静态复核

- 对照 [52 组结果](../ccr030/ACCEPTANCE.csv)，筛出 8 组 `NOT_EXECUTED`，按原顺序保留前八列要求、原状态和上轮缺口。新表的实际结果、证据及签审列全部留空。旧表未改。
- 资料与权限、工具可行性、评测方法由三名智能体分别只读核查。交叉复核后明确了独立链去重、标注执行授权、40/40 配对完整性、合并前计数与计时质量隔离。这些是方案审查，不能代替真人标注、真实执行或终审。
- 本次未检查用户资料目录、已安装程序或云端。真实材料范围、设备、实名名单和执行批准均缺。冻结总账与签审未形成。主审选择方案后仍需逐项完成 E1 与工程审批。

## 验算

| 项目 | 实得 |
| --- | --- |
| `python -B tools/check-architecture.py` | 5 条通过，无跳过、无违规 |
| `python -B -m unittest discover -s tools/eval/ccr030 -p 'test_*.py'` | 35 项合成测试通过 |
| 独立构造 40 对合成任务，10 组各 4 项 | 两人各做基线 20、候选 20，两版各先执行 20 次 |
| 独立构造 200 对合成任务，10 组各 20 项 | 两人各做基线 100、候选 100，两版各先执行 100 次 |
| 缺配对、同一人看同组两版、先后数失衡、超时 | 依次报告 unpaired、exposed_group_replace、unbalanced、quality_incomparable，均无达标结论 |
| 向 200 项清单提交截断的 40 项计时表 | 拒绝。独立 40 项合成清单可配平，不能证明 H5-A 的主从清单已实现 |

下列排班验算从仓库根目录用 Python 3.13.14 执行，只调用既有合成测试辅助函数，不创建评测库或使用用户材料。固定时长只用于控制算例，不能计作节时证据。

```python
import sys
from collections import Counter
from copy import deepcopy
sys.path.insert(0, 'tools/eval/ccr030')
from split import partition,header
from test_partition import task,plan
from timing import timing
def run(n):
    m=partition(plan(*(task('t'+str(i),group='g'+str(i//n)) for i in range(10*n))))
    def read(w,t):
        return dict(reviewer=w,status='correct',elapsed_ms=t,wrong_attempts=0)
    rows=[dict(id=t['id'],group=t['group'],cap_ms=300000,first=('baseline','candidate')[i%2],
          baseline=read('XY'[i//n%2],100000),candidate=read('YX'[i//n%2],70000)) for i,t in enumerate(m['tasks'])]
    log=dict(**header(m),tasks=rows,blind=True,same_conditions=True,gold_roles=['A','B','C'],manifest_seal=m['seal'])
    r=timing(m,log)
    assert not r['missing'] and r['paired']==10*n and r['met'] and not r['pilot_eligible']
    assert r['interval']['groups']==10
    print(10*n,'pairs',Counter(t['first'] for t in rows), Counter((w,t[w]['reviewer']) for w in ('baseline','candidate') for t in rows))
    return m,log
a,la=run(4)
b,lb=run(20)
for key,value,reason in [('candidate',None,'unpaired'),('reviewer','X','exposed_group_replace'),('first','candidate','unbalanced'),('status','timeout','quality_incomparable')]:
    l=deepcopy(la)
    t=l['tasks'][0]
    if key in ('candidate','first'): t[key]=value
    else: t['candidate'][key]=value
    z=timing(a,l)
    assert z['met'] is None and reason in z['missing']
    print('blocked',reason)
cut=deepcopy(lb)
cut['tasks']=cut['tasks'][:40]
cut['task_count']=40
try: timing(b,cut)
except ValueError: print('blocked partial timing list')
else: raise AssertionError('partial timing list accepted')
```
