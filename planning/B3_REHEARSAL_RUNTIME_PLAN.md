# B3 · CCR-033 受管环境运行适配实施计划

2026-12-27 · [技术送审主文](ccr/CCR-033-b3-rehearsal-runtime-draft.md) · [OD-056 CLOSED](OPEN_DECISIONS.md) · [逐项任务](progress/2026-12-27/ccr033-planning/TASKS.csv) · [48 组工程验收](progress/2026-12-27/ccr033-planning/ACCEPTANCE.csv) · [W 追溯](progress/2026-12-27/ccr033-planning/TRACE.csv)

**2026-12-27 人工确认 T33-1～T33-7 全 A，批准 CCR-033、附件和下列范围，授权四批合成开发、回归及独立审查。** 受管操作仍未获批，原规划矩阵仅留作对照。任何真实 Windows 身份调用、受管测试账户、专机配置与移交、可见浏览器实物获取或实际演练均须另批。研发使用仓内获准代码、已有隔离静态资源和合成输入。

## 1　分批交付

| 批次 | 核心交付 | 任务 / 文件 / E 项 | 独立审查必须挡住 |
| --- | --- | --- | --- |
| I | 分发、身份、登记和可信时间 | 4 / 17 / 12 | 交付夹带旧入口、身份自报、跨人交接、回退、超权和缺失原生绑定 |
| II | 单写、多片、停用与观测 | 4 / 17 / 12 | 旧句柄、缺片、错误认可、挂起迟停、时限误算与观察端失信 |
| III | 工作台、可见宿主、冻结与质量 | 4 / 27 / 12 | 隐藏字段、通用确认替代真实表单、错版、自动污染、缺证判通过 |
| IV | 计时、盲核、独算、核销和联验 | 4 / 23 / 12 | 恢复槽、版本可辨、比较前泄分、代签、跨批误用、清退漏项和自动签 A05 |

每批须先保存初验与失败，再由非该批实现者审查、修正、复验。每批用本批 12 项独立可验的条件放行，未满足不进入下一批。跨批完整实物及端到端判据只计入 IV 的 33-16，早期局部通过不得提前计入。四批完毕后由非实现方独立复核 48 项、全部回归及最终文件范围。审查中发现需要扩权、改旧文件或改变已批契约时停相应工作，提出差异审批。不得先做后补。

**工程前置是编写顺序。** 早期任务用受控接口回放测局部责任。33-01 先用合成 59 件清单核分发与拒绝逻辑，完整程序落齐后重核实际闭包。33-06 先核阶段和分片协议，33-10、15、16 才能验完整上游与独算回读。33-09、10 用隔离测试页验证投影和结构，33-11 接宿主，33-12 再联验。33-14 在 33-13 后完成技术联调，未来独立资格预演仍先于任何需要冻结的故障批。33-16 的退出能力实际运行时在创建第一个对象前就须可用。遵循[批准方案](B3_MANAGED_ENVIRONMENT_PLAN.md)的两次放行和[逐批时序](progress/2026-12-27/a03-a05-planning/RUNBOOK.md)，不可按开发顺序给 W 发票。

## 2　拟实施文件白名单

唯一新工程目录 `tools/eval/ccr033-rehearsal/`，下表共 84 件。含 59 件程序资源、17 个 Python 测试、7 个 Node 测试和 1 份说明。每个文件只归一项。责任、技术选择和 W 对应关系见[任务表](progress/2026-12-27/ccr033-planning/TASKS.csv)。

| 批次与编号 | 任务 | 前置 | 输入与交付 | 目录内全部文件 |
| --- | --- | --- | --- | --- |
| I · 33-01 | 受控分发与启动 | 无 | 冻结清单、独立启动许可 → 只读 W 候选与无权限预检 | `inventory.py`、`bundle.py`、`launcher.py`、`test_inventory.py` |
| I · 33-02 | 原生身份与一次交接 | 33-01 | 受管启动记录、管道与双方句柄 → 单主体单交接许可 | `win_api.py`、`win_peer.py`、`pipe.py`、`handoff.py`、`test_peer.py` |
| I · 33-03 | 管理登记与逐项许可 | 33-01 33-02 | 审批、角色、逐来源上限 → 当前动作及外部分签核查 | `authority.py`、`permits.py`、`approvals.py`、`test_authority.py` |
| I · 33-04 | 可信时窗与防回退见证 | 33-03 | 受保护时点、代次与头 → 单调预算、拒绝旧状态 | `witness.py`、`clock.py`、`budget.py`、`test_witness.py` |
| II · 33-05 | 卷身份与封存 | 33-02 33-04 | 预登记对象 → 同卷新件、待认清单和元数据恢复 | `volume.py`、`custody.py`、`journal.py`、`test_custody.py` |
| II · 33-06 | 分片与阶段认可 | 33-03 33-05 | 原字节、索引、父件、单次票 → 20 节点提交与原件回读 | `parts.py`、`records.py`、`commit.py`、`controller.py`、`test_commit.py` |
| II · 33-07 | 进程监护与强制停用 | 33-04 33-05 | 进程回收域、租约与撤回信号 → 独立禁用和受影响清单 | `jobs.py`、`guardian.py`、`stop.py`、`test_guardian.py` |
| II · 33-08 | 桌面屏蔽与独立观测 | 33-02 33-07 | 最终可见面、输入路由及计时界 → 独立截止证据 | `shield.py`、`observation.py`、`cutover.py`、`test_shield.py` |
| III · 33-09 | 逐岗工作台与匿名受理 | 33-06 33-08 | 无业务副本、角色权限 → 独立最小视图、S 和逐人锁 | `admission.py`、`views.py`、`forms.py`、`desk.cjs`、`desk.html`、`desk.css`、`desk.js`、`test_views.py`、`test_desk.cjs` |
| III · 33-10 | 仲裁、校准与双放行 | 33-09 | 双锁、裁决、完整校准表 → G/M/P/F 和两次放行检查 | `alignment_ui.py`、`calibrate.js`、`freeze.py`、`release.py`、`test_freeze.py`、`test_forms.cjs` |
| III · 33-11 | 完整浏览器与双版实物 | 33-01 33-08 | 只读浏览器与双版树 → 新进程、可见核验和清场证明 | `browser.py`、`launch.cjs`、`surface.cjs`、`renderer.cjs`、`test_browser.py`、`test_surface.cjs` |
| III · 33-12 | 首次观察和质量锁账 | 33-10 33-11 | 同版首次观察、合并与逐行判断 → 两版独立原账及首评锁 | `observe.cjs`、`marks.js`、`findings.py`、`first_score.py`、`test_quality.py`、`test_observe.cjs` |
| IV · 33-13 | 单槽消费与独立判题 | 33-07 33-10 33-11 33-12 | A19 许可及原 P → 单槽双窗、尝试和时序原账 | `slots.py`、`judge.py`、`answer.cjs`、`timed.cjs`、`test_slots.py`、`test_timed.cjs` |
| IV · 33-14 | 独立盲态预演与全卷核查 | 33-09 33-10 33-13 | 独立对照或已锁槽 → 独立换号、盲判锁与受权揭时 | `blind_check.py`、`papers.py`、`blind.js`、`test_blind.py`、`test_blind.cjs` |
| IV · 33-15 | 独算、签审和限定汇总 | 33-06 33-12 33-14 | 封存原件和角色确认 → 复算、差异、演练意见及受众记录 | `reconcile.py`、`signoff.py`、`audience.py`、`evidence.py`、`test_reconcile.py` |
| IV · 33-16 | 任意前缀退出及全程联验 | 33-05 33-06 33-07 33-08 33-15 | 停止或终审、独立清单 → 清退、逐批回执与受限环境核对 | `cleanup.py`、`ledger.py`、`rehearsal.py`、`test_cleanup.py`、`test_flow.py`、`test_flow.cjs`、`README.md` |

**另外拟申请**　主控在实际交付日仅新增 `planning/progress/<YYYY-MM-DD>/ccr033/` 下 README.md、RUNS.csv、ACCEPTANCE.csv、REVIEW.md 四份合成证据。只存脱敏命令、版本、数量、退出状态、失败、整改、复验和风险。状态更新仅限 `planning/OPEN_DECISIONS.md`、本计划和 `planning/ccr/CCR-033-b3-rehearsal-runtime-draft.md` 的批准及开工记录，按真实批复分别填写。规划 CSV、附件与历史证据不作为执行结果回填。

**明确排除**　所有未列文件。尤其包括旧工具 ccr030、ccr030-holdout、ccr032-managed，backend、frontend、e2e、安装与更新、产品接口和开关、J4、MCP、数据库、依赖与锁文件、CI、AGENTS.md、docs 和旧审批单。[只读分发清单](ccr/CCR-033/HOST.md)列的是受控来源，复制进未来的临时验证包不授予修改原件权，不把构建产物及第三方程序交进仓库。系统策略、身份配置、管理基础设施、实物移交、现场脚本和实际证据目录均不在工程白名单内。

## 3　工程验收与回归口径

- 每任务三项 E，按 [ACCEPTANCE.csv](progress/2026-12-27/ccr033-planning/ACCEPTANCE.csv) 分别交正反例、失败触发点和可复核证据。各行列出的测试文件为责任入口。33-16-E2 对多片从首次交接到独算和清退独立判定，33-16-E3 以最终实际 59 件和全进程导入图复核，不沿用前批替身。48 项是验收组数，不能用测试函数数目代替。证据不足不算通过。所有 W 继续保持原 14 项，不能因适配增加而另记一套 W 成绩。
- 真正的原生适配和见证调用方须有完整实现与静态调用审计。替身只允许在 test_ 文件中从最底层系统函数、管理提供方或测试浏览器边界注入，不得用假 Controller、已签布尔量、预制最终账或绕过真实业务步骤。演练候选自身没有从参数或环境开启测试的入口。工程浏览器使用既有隔离 QA 壳和实际两版静态资源，能验证表单与 Worker，不能认定实机可见。缺离线物料时对应项留未验。
- 工程回归需在隔离副本、无真实凭据、临时库和离线依赖环境中，以[CCR-032 命令档](progress/2026-12-27/ccr032/RUNS.csv)为对照。复核 dcore、dsign、dchain、dcounts、darch，核 Python 用例全集及 Node 无跳过，旧 129 + 40 项和 42 组 E 不退化。上游再核 tools、b3、py31、node31、pre、cli、assets、artifactMatch、be、e2e、type、fe、w23、build、review、candidate、compat、browser31、cache、j4、cap 的适用命令。保留原测试边界，尤其 J4 临时库、模拟原生对话框和非真实浏览器。历史开发首败不作最终门槛命令，无需重复制造失败。
- 全程正例用新制合成输入，在回放边界外走真实程序。基准规模覆盖 30 场、10 组、至少 440 个目标和 80 槽。分别证明未达指标如实封账及各受控操作可正常完成。不得强迫指定命中数、让两版必须非空或将脚本作答计为真人表现。安全类硬错优先失败，不得继续凑齐后续节点。

**未来合成工程命令，当前未执行。** 从获批的隔离工作副本根使用与上游一致的解释器和测试依赖，按批运行当批测试及累计回归。下列为最终新增测试入口。

```powershell
$dir = 'tools/eval/ccr033-rehearsal'
python -B -m unittest discover -s $dir -p 'test_*.py' -v
node --test --test-concurrency=1 "$dir/test_desk.cjs" "$dir/test_forms.cjs" "$dir/test_surface.cjs" "$dir/test_observe.cjs" "$dir/test_timed.cjs" "$dir/test_blind.cjs" "$dir/test_flow.cjs"
python -B tools/check-architecture.py
```

每次归档保留实际命令、运行方式、退出码、通过/失败/跳过、已知缺口、独审及修复证据。若原生接口不具备调用条件，按分层说明哪些只能合成验证。正式受管检查不加入 CI，不在个人电脑尝试。即使工程全部通过，也只可提交 A03 准备申请。

## 4　回退

工程未进入实际管理域前只撤下新目录和候选，保留授权事实与审查记录。若未来已有受管活动，由另批管理方先封禁、失效通知、回收和核销，保留独立清理通道至验清，再撤下对应分发。不得恢复旧批、降级到 E 或清空未登记目录。无产品迁移、开关恢复及发布动作。
