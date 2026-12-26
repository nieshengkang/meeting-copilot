# J4-04 · 仓储事务

A11～14 · 离线验证通过 · [范围](../../../../../backend/app/storage/decision_memory_repo.py)

删除中间依赖清除后继，保留旧历史但不重新生效。插入、回执及 epoch 阶段故障回滚。已观测的过期回执在重启回拨后仍不可查。

~~~powershell
python -m pytest backend/tests/test_j4_storage.py e2e/test_j4_contract.py
~~~

[环境与门禁](../../j4-confirmed-memory/GATES.md) · [异常、复验与回退](../../j4-confirmed-memory/REVIEW.md) · [任务索引](../README.md)
