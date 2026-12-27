# J4-11 · 候选构建与回退

A34～35 · 离线验证通过 · [范围](../../../../../tools/check-j4.py)

按原门禁记录准备产物。两份既有树检查 113 和 118 个文件，均无 J4 标记。独立后端开关及日志探针通过。未执行安装、真实恢复或物理断电。

~~~powershell
python tools/check-j4.py "$out"
python e2e/j4_packaged_probe.py "$out/candidate/backend/meeting-copilot-backend.exe"
~~~

[环境与门禁](../../j4-confirmed-memory/GATES.md) · [异常、复验与回退](../../j4-confirmed-memory/REVIEW.md) · [任务索引](../README.md)
