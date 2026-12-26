# J4-10 · 受控联调及容量

A32～33 · 离线验证通过 · [范围](../../../../../e2e/j4_desktop.cjs)

受控主窗及本机 HTTP 验证重启、改版、撤回和清理。8 场共 6000 句、24 万 UTF-16 单元，30 次限内预览全部小于 15 秒，分别超限一项均拒绝。

~~~powershell
node e2e/j4_desktop.cjs (Get-Command python).Source
python e2e/j4_capacity.py
~~~

[环境与门禁](../../j4-confirmed-memory/GATES.md) · [异常、复验与回退](../../j4-confirmed-memory/REVIEW.md) · [任务索引](../README.md)
