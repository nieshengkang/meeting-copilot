# J4-03 · 可信来源

A08～10 · 离线验证通过 · [范围](../../../../../backend/app/domain/realtime/service.py)

合成受信 final 和正常停止路径签发资格。回放、迟到、收尾失败、采集线程未退出和恢复异常不得签发。未采集真实音频。

~~~powershell
python -m pytest backend/tests/test_j4_storage.py backend/tests/test_j4_integrity.py
~~~

[环境与门禁](../../j4-confirmed-memory/GATES.md) · [异常、复验与回退](../../j4-confirmed-memory/REVIEW.md) · [任务索引](../README.md)
