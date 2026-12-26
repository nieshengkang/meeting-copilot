# J4 合并与分卡验收

2026-12-27 · [PR #153](https://github.com/nieshengkang/meeting-copilot/pull/153) 的 [8 项检查](https://github.com/nieshengkang/meeting-copilot/actions/runs/51972965002) 通过。合并提交 70c9843 与 ab87cf2 文件树相同。[develop CI](https://github.com/nieshengkang/meeting-copilot/actions/runs/51973749963) 通过，7 项成功，仅 PR 使用的路径过滤按配置跳过。

[原始门禁](../j4-confirmed-memory/GATES.md)和[独立复审](../j4-confirmed-memory/REVIEW.md)保留合并时口径。收尾补测第 9 场、第 33 版与真实 SQLite 写锁冲突，使用临时库，未修改运行代码。执行 python -m pytest e2e/test_j4_contract.py -q --tb=short --durations=3，22 项通过。范围限于本机离线候选。T5、S14、安装、真实库和发布均未执行。

| 任务卡 | 验收 | 范围 |
|---|---|---|
| [J4-01](J4-01/README.md) | A01～03 | 契约与准入 |
| [J4-02](J4-02/README.md) | A04～07 | 隔离迁移 |
| [J4-03](J4-03/README.md) | A08～10 | 可信来源 |
| [J4-04](J4-04/README.md) | A11～14 | 仓储事务 |
| [J4-05](J4-05/README.md) | A15～19 | 业务状态与边界 |
| [J4-06](J4-06/README.md) | A20～23 | 私有接口 |
| [J4-07](J4-07/README.md) | A24～26 | 桌面授权 |
| [J4-08](J4-08/README.md) | A27～29 | 历史评审 |
| [J4-09](J4-09/README.md) | A30～31 | 合同夹具与隔离 |
| [J4-10](J4-10/README.md) | A32～33 | 受控联调及容量 |
| [J4-11](J4-11/README.md) | A34～35 | 候选构建与回退 |
| [J4-12](J4-12/README.md) | A36 | 独立复审 |

独立复核确认三项边界用例覆盖目标，并指出仅凭 HTTP 结果无法统计内部尝试次数。后续在测试夹具中对服务端连接计数，用 SQLite trace 计数 BEGIN IMMEDIATE，不记录 SQL 内容。持锁失败和票据重放合计一次写事务尝试，第九场被拒时新建连接数为零。加入观测后专项重跑仍为 22 项通过，保留上游 Starlette 弃用提示。

本轮 python tools/check-architecture.py 通过 5 项规则，python -m pytest e2e --tb=short --durations=6 -v --disable-warnings 通过 66 项，含上述专项。新增计数断言后单独重跑专项，未与总数重复累加。
