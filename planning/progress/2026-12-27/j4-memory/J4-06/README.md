# J4-06 · 私有接口

A20～23 · 离线验证通过 · [范围](../../../../../backend/app/api/routes_decision_memory.py)

六个 POST 在解析前校验双凭据。第二个 SQLite 连接保持写锁，提交超时收到 503，旧票据再用得到 410，版本、回执和 epoch 不变，重新授权可成功。

~~~powershell
python -m pytest e2e/test_j4_contract.py
~~~

[环境与门禁](../../j4-confirmed-memory/GATES.md) · [异常、复验与回退](../../j4-confirmed-memory/REVIEW.md) · [任务索引](../README.md)
