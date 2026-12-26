# J4-02 · 隔离迁移

A04～07 · 离线验证通过 · [范围](../../../../../backend/app/storage/decision_memory_schema.py)

空库及完整 v8 合成库可显式初始化。损坏索引、缺版本、空间不足和事务中断均阻断。迁移校验使用内存副本，退出后无文件可恢复。

~~~powershell
python -m pytest backend/tests/test_j4_storage.py
~~~

[环境与门禁](../../j4-confirmed-memory/GATES.md) · [异常、复验与回退](../../j4-confirmed-memory/REVIEW.md) · [任务索引](../README.md)
