# J4-05 · 业务状态与边界

A15～19 · 离线验证通过 · [范围](../../../../../backend/app/domain/decision_memory/service.py)

最多 8 场。新增用例经接口连续提交 32 版，第 33 版返回 limit_reached。仍能撤销和整链删除，原始发言全部保留。51 条记录按 50+1 分页，写入使旧游标失效。

~~~powershell
python -m pytest e2e/test_j4_contract.py
~~~

[环境与门禁](../../j4-confirmed-memory/GATES.md) · [异常、复验与回退](../../j4-confirmed-memory/REVIEW.md) · [任务索引](../README.md)
