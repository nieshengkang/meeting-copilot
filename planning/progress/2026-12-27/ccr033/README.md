# CCR-033 受管环境运行适配 · 合成工程交付

2026-12-27 · 本地 `feat/ccr030-review-quality` · 评审范围 `c3a7767..0bccbbf` · T33-1～T33-7 均 A

**结论**　16 项工程任务、I～IV 每批 12 组 E，共 48 组通过。交付内容是[受管演练独立工具](../../../../tools/eval/ccr033-rehearsal/README.md)和合成回归，默认关闭。原 14 项 W 和 B3 其余 8 组真实留出验收全部保持 `NOT_EXECUTED`。没有配置设备、开通权限、投放受管候选、加载真实留出资料、组织真人试验、执行 S14 或发布。只具备提交 A03 准备申请的工程条件，未发起申请。未产生 05.4、05.7、A05 或真实业务结论。

- [批准记录](../../../ccr/CCR-033-b3-rehearsal-runtime-draft.md)与[工程计划](../../../B3_REHEARSAL_RUNTIME_PLAN.md)限定分发、管理见证、清退和逐岗流程。批准状态登记在 `4e8f391`。历史规划和 14 项 W 对照表未改写为成绩。
- [ACCEPTANCE.csv](ACCEPTANCE.csv) 沿用[送审矩阵](../ccr033-planning/ACCEPTANCE.csv)前 11 列。每行后四列为 E 判定、实测说明、运行编号和独审定位。用例数、业务指标、环境验收数各自统计。
- [REVIEW.md](REVIEW.md) 记载四批独审、交付退回、跨批修复、交叉复核与边界。[RUNS.csv](RUNS.csv) 收录主交付进程实际执行的命令、命令结果、历次失败和日志摘要。分工自测的结果另在独审记录中说明，未叠加计数。

## 交付范围

| 批次 | 批提交 | 新增文件 | 独审后可复核的链路 |
|---|---|---:|---|
| I | `3bfa6cd` | 17 | 原件与引导、原生身份、一次性交接、管理登记、时间和独立见证 |
| II | `35f7d32` | 17 | 卷、封存、分片、认可、监护与停用、屏蔽与观测 |
| III | `f10ea7c` | 27 | 八岗投影、受理、双标、裁决、校准、冻结、分别放行、实物首见和质量首算 |
| IV | `4452978` | 23 | 80 槽、盲判、独算和限定汇总、终审、任意前缀清退与环境证据核对 |

II、III、IV 在总白名单内还分别联改前批 3、5、15 件。交付复核补丁 `e850db3`、`232b4f3`、`0bccbbf` 仍在同一范围。目录共 84 件，含 59 件候选代码与静态资源、17 个 Python 测试文件、7 个 Node 测试文件和说明。另有批准状态 3 件、本次归档 4 件，合计 91 件。未改旧工具、产品代码、接口、数据库、开关、依赖、CI 或发布配置，未合并或推送。

## 验证结论

| 范围 | 结果 | RUNS 中可查的编号 |
|---|---|---|
| 新增 Python | 187 项逐名覆盖，0 漏、0 重、0 跳过 | dpflow、dpdrill、dpcore、dpexact |
| 新增 Node | 7 个入口共 27 项，0 跳过 | dpnode |
| 最后一处重演校验 | 首评、分发、引导、二十节点多片链路均复验 | dplast、dplastpins、dpend |
| 架构 | 5 条规则，0 跳过、0 违规 | dplastarch |
| CCR-032 | Python 122 + 6 + 1，共 129 项。Node 40 项，0 跳过。原 42 组 E 的回归入口均覆盖 | dcore、dsign、dchain、dcounts、darch |
| 其余工具 | tools 48、B3 35、CCR-031 Python 84 与 Node 30 | tools、b3、py31、node31 |
| 产品基线 | 后端 1,625、前端 1,083、E2E 162、Wave 23 冻结 64。两配置类型检查、编译通过 | be、fe、e2e、w23、type、build |
| 资源与兼容 | 旧命令拒真实入口、合成运行、双版原件、重建比对、兼容、离线浏览器与容量检查通过 | pre、cli、assets、review、candidate、artifactMatch、compat、browser31、cache、cap |
| J4 | 隔离临时库，原生对话框模拟，含确认、取消、撤权、遗忘与重启 | j4 |

以 `232b4f3` 启动的三组 Python 入口覆盖同一发现清单。末次 `0bccbbf` 只收紧重演中已选对象冲突的即时拦截并扩充现有测试断言，另跑受影响模块和全程。dpexact 逐名核三组日志，补跑不重复计分。Node 使用本地离线 QA 无头壳、冻结的两版资源与 Worker。App 编译和候选重建是工程校验，没有安装或发布。后端及 E2E 均有既有 Starlette TestClient 弃用提示，构建仍有较大资源块提示，未在本范围调整依赖或拆包。

**证据强度**　全程例从新造 30 场、10 组合成输入开始，按已批准原始流程生成标注、440 个目标、校准和 40 对 80 槽。两个版本分别经离线渲染，保留实际空行和非空观察。普通全程对 S 和 observations 均断言多片，覆盖认可、首算、盲核、独算、分签和清退。另两组超过 32 MiB 的样本分别核到对应原件的完整回读，不宣称各自再跑 20 个节点。终审的 `real_verdict` 仍为 `NOT_EXECUTED`，`release=false`。缺证、低召回、已证错误均有独立回归。合成填答不计真人效率，环境核对全证样本最多生成待审意见。

## 运行记录使用方法

在隔离工作树根使用 PowerShell、Python 3.13.14、Node 22.23.2 和原冻结离线依赖。RUNS 中每行以公共环境为前置。变量指向该次使用的本机既有解释器和仓库相对位置，换机应使用另批核定的同版离线物料。日志仅在本地忽略目录 `tools/eval/out/ccr033/`，SHA256 为该日志原字节摘要，重新运行会因时间和临时值不同而变化。JSON 前缀表示多行命令经 JSON 字符串转义一次，解码后阅读。普通命令通过项为测试数或成功命令数，失败的 unittest 按实际显示 ok 的方法数 / 运行方法数记，子测试错误不重复扣减。内部额外自测和只读审计见 REVIEW。仅在合成隔离条件下复核。

```powershell
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$pr = 'planning/progress/2026-12-27'
$d = 'tools/eval/ccr033-rehearsal'
$h = 'tools/eval/ccr030-holdout'
$o = Join-Path $PWD 'tools/eval/out/ccr033'
$py = (Resolve-Path '../meeting-copilot/backend/.venv/Scripts/python.exe').Path
$env:PYTHONPATH = "$PWD/backend"
$env:npm_config_offline = 'true'
$env:npm_config_update_notifier = 'false'
Get-ChildItem Env: | Where-Object Name -Match '^(MC_|DASHSCOPE_|OPENAI_|VOLC_|TENCENT_)' | Remove-Item
```

上述命令在子进程内清理运行环境。单次运行通过 PowerShell 将输出重定向至各自日志，保留退出码。全量复现使用[工程入口](../../../../tools/eval/ccr033-rehearsal/README.md)或 RUNS 的三组命令，Node 所需 QA_CHROMIUM、NODE_PATH 见 dpnode。不要将本目录当作 W 现场凭证。

## 残余风险与回退

组织启动器、真实管理见证与独立存储、岗位账号、设备隔离和权限、Windows 句柄及卷、系统隔离兜底、完整可见浏览器、真人辨版和物理清退均待另外审批后实证。无组织证明时拒绝。自动换行可能改变受核字节，复核时须以批准原件为准。未进入组织域时，可撤下新工具目录并保留审批和证据，无产品迁移或开关回滚。将来如已有受管活动，须由获批管理方先停用、通知、回收、核销后再撤下，不能自行删现场目录或恢复旧批。
