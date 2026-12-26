# J4-07 · 桌面授权

A24～26 · 离线验证通过 · [范围](../../../../../frontend/electron/decisionMemoryHost.ts)

受管管道按次轮换，版本错配、取消、断开和过期拒绝提交。可信页与真实 IPC 由受控 Electron 驱动，原生系统确认点击及激活事件使用替身。

~~~powershell
npm --prefix frontend test -- tests/j4Desktop.test.ts tests/preloadSandbox.test.ts
~~~

[环境与门禁](../../j4-confirmed-memory/GATES.md) · [异常、复验与回退](../../j4-confirmed-memory/REVIEW.md) · [任务索引](../README.md)
