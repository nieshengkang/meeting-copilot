# CCR-032 受理与真人评测适配 · 合成工程版

[批准范围](../../../planning/ccr/CCR-032-b3-managed-evaluation-draft.md) · [工程矩阵](../../../planning/progress/2026-12-27/ccr032/ACCEPTANCE.csv) · [审查与限制](../../../planning/progress/2026-12-27/ccr032/REVIEW.md)

仅供 E 层工程测试。运行 `controller.py` 总是拒绝并退出，参数和环境变量不能切换到受管演练或真实评测。此处不读取真实资料目录，不配置设备和账号，不发放管理票，不连接产品库。新工具未注册到桌面端、REST、WS、MCP、托盘或安装程序。J4 维持受管暂停。没有样本导出、渠道发送、恢复写入或发布入口。

## 在已备妥的开发副本复验

从仓库根运行。假定已使用项目的 Python 3.13.14、Node 22.23.2、离线 Playwright 1.66.0-alpha-2026-11-18、TypeScript 及 CCR-031 两版静态资源。两个解释器 `python` 与项目虚拟环境须为同版。工程测试浏览器由原 QA 工具链预置。缺件须先恢复批准的开发产物，测试不安装浏览器，不读个人应用数据，也不回退到别的构建。

```powershell
$d = 'tools/eval/ccr032-managed'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
python -B -m unittest discover -s $d -p 'test_*.py' -v
$env:QA_CHROMIUM = "$env:LOCALAPPDATA/ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-win64/chrome-headless-shell.exe"
$env:NODE_PATH = "$(npm root -g)/@playwright/cli/node_modules"
node --test --test-concurrency=1 "$d/test_desk.cjs" "$d/test_renderer.cjs" "$d/test_capture.cjs" "$d/test_timed.cjs" "$d/test_pipeline.cjs"
python -B tools/check-architecture.py
```

`test_pipeline.py` 使用临时目录和内存登记，以模拟时钟验证整个受控过程，包括 20 个阶段提交、80 次槽消费、分开审签及停止后核销。首次计分输入是一份按合成标注构造的完备观察账，便于逐项核算，不能用作产品命中率或实测耗时。`test_pipeline.cjs` 另以不含金标的输入在两个实际离线构建上取证，直接将候选的原始观察交给 Python，验证空报告、实见行以及漏跑和替换。浏览器自动化与定时窗口分别在新进程中测试，未组织人员试答。

## 程序边界

| 环节 | 受信输入与行为 |
| --- | --- |
| 预检 | `bundle` 校验 43 件程序文件闭包及原算法清单，拒绝额外文件与版本回退。`algorithms` 仅从已核字节链接准用的运算。11 份冻结源及依赖由独立库存核对，测试和原 CLI 不进入程序清单 |
| 受理 | `win_identity / registry / channel` 核进程与身份凭证、逐来源许可和一次性交接。测试在证据探针层注入模拟事实。`controller / stages` 校验时限、各阶段许可和父回执。受信端的 `EvidenceGate` 只核单份已由上游生成的字节，不能授权或代签 |
| 封存 | `custody / journal` 单写、核身份与前缀，停用后只恢复核销元数据。`watchdog / stop` 将时钟、活性和撤回与业务写锁分开。失联、权限变化或临时区不可信即停止，不能在原批接续 |
| 选区和金标 | `admission / discovery / gold` 核保真、分区、双锁和仲裁。`calibration / roster / freeze` 绑定所有合格题目的实际字节、样本支持、两臂排班、四轨预期和两个独立放行阶段 |
| 两个工作台 | `projections / desk` 只投递本岗字段。`assets / renderer / guard` 约束两版冷启动及五类读取。`capture / locate / count` 只做首次观察、实际可达与合并审计。测试可用旧无界面壳，正式可见策略拒绝该壳 |
| 计时 | `slots / timed / response` 在展示前消费，受控端给出题面及唯一臂，原始接收计数决定是否超限。`rubrics / adjudicator` 在子进程核完整组合。Q 只能通过 `Blind.desk` 逐份盲核，V 在全部答卷锁定后核对原账揭时 |
| 结论 | `mapping / quality / track_evidence` 计算完整分母，四轨分列。`review` 在 V 锁定前不给出初算结果。`rebuild` 独立复原并保留差异。`decision` 核同版证据、风险、V 与主审的独立批准。演练成功最多产生 `exercise_only` |
| 退出 | `audience` 只允许批准字段的受限视图。`disposal` 接收停止及库存元数据，清退不足、逾期或缺双签都不能签净。A22 可在任何提前停止后单独进行 |

所有测试注入器均留在 `test_*`。工程中的身份、设备策略读数、外部批准和清退见证由模拟端提供。操作系统管理登记、真实进程身份探针、真实可见浏览器及清场时限要在另批 W 环境取得独立证据。工程版不包含接通这些真实来源的操作入口，不能复制测试替身充当管理方。B 层资料、人员、设备和逐阶段审批仍单独办理。
