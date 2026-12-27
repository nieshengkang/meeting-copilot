# CCR-031 离线评测工具 · 合成工程版

本目录实现 [CCR-031](../../../planning/ccr/CCR-031-b3-holdout-tools-draft.md) 的 R1～R4。唯一可运行范围为合成资料。旧版 [CCR-030](../ccr030/) 继续只接收原协议。工具与桌面产品、安装库和 MCP 无连接。[交付证据](../../../planning/progress/2026-12-27/ccr031/README.md) 另列真实待验项。

## 在仓库根目录复验

使用 Windows x64、Python 3.13.14、Node 22.23.2 及已备齐的离线 QA 环境。以下 `python` 指该项目的测试虚拟环境解释器。清空产品配置和云凭据环境，使用独立可写的临时目录。命令不安装任何依赖。

```powershell
$h = "tools/eval/ccr030-holdout"
$env:PYTHONUTF8 = "1"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:npm_config_offline = "true"
$env:NODE_PATH = "$(npm root -g)/@playwright/cli/node_modules"
$env:QA_CHROMIUM = "$env:LOCALAPPDATA/ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-win64/chrome-headless-shell.exe"
python -B "$h/cli.py" preflight
python -B "$h/cli.py" rehearse
python -B -m unittest discover -s $h -p 'test_*.py' -v
node --test "$h/test_host.cjs" "$h/test_observe.cjs" "$h/test_count.cjs" "$h/test_session.cjs"
```

- `preflight` 只声明合成范围和禁用项。它不授予权限，不探测用户数据，不代表渲染环境已通过。
- `rehearse` 仅生成内置夹具，按阶段提交 18 份回执，合成角色双签清理后输出摘要。退出 0 表示演练完成。应同时核对 `fixture_status`、`cleanup` 和 `real_verdict`。其他参数统一拒绝。不能传入资料、路径或账号。
- 440 个目标的算术正例使用已知答案构造的观察账、40 对脚本时长和四轨样例。不会从该样例发布准确率或真人节时结论。实际渲染取证、源码计数对照、错后纠正及未配输出进入计分在单独的跨进程测试中验证。断言证据包括失效、拒绝和故障路径。
- 浏览器用例依赖既有 Playwright `1.66.0-alpha-2026-11-18`、指定 Chromium、项目已有 TypeScript、7-Zip 和 ASAR 库。缺少 QA 环境或跳过任一用例即不能签工具工程全过。缺失的产物不得以同名版本、本地开发服务或重编旧版代替。

## 两版构建

基线仅从相邻工作树 `../wt-beta115/dist/beta115-local-20261227/Meeting-Copilot-Beta-Setup-1.15.0-beta.1-x64.exe` 只读提取。对安装文件、解包器、内层存档、ASAR 和渲染器文件逐层检查，绝不启动安装程序。候选由冻结产品提交 `27dfc95` 对应源码生成。首次准备可在目标目录不存在时运行以下命令。

```powershell
node frontend/decisionMemory.build.mjs tools/eval/out/ccr031/candidate
```

已有目录直接复验，避免覆盖。两臂均从内存提供已核对的原始资源，由新建 Chromium 上下文执行随构建产出的 Worker。静态提取与字节校验在开始计时前完成。受控宿主使用离线启动响应和只读业务适配，禁止连接桌面端、真服务和 J4。计数进程只操作内存源码副本。浏览器界面存在版本差异，意外识别须记为不可比。

## 交接与失败

| 阶段 | 入口与受控结果 | 关键限制 |
| --- | --- | --- |
| R1 | `authority.py`、`lifecycle.py`、`store.py` 管理阶段、父回执、撤回与临时副本 | 固定合成登记，角色和设备均为测试身份。持有摘要不能获得权限。异常只允许核对原登记保留的已确认日志及清理 |
| R2 | `partition.py` 与 `forms.py` 提供独立标注、对齐与仲裁。由 `manifest.py` 依据原始回执核认 S、G、M、P 和 F | 主清单含零产出选区。安全重放逐条核查且不重复计分。冻结后变版必须停用 |
| R3 | `observe.cjs` 接收一个匿名合成选区，记录实际栏目与可达位置。`session.cjs` 和 `judge.py` 通过私有管道验证受控答题 | 答题页不执行取证点击。时钟、会话顺序、时限、答案、盲核分别受控。仅支持合成脚本演练 |
| R4 | `score.py`、`tracks.py`、`timing.py` 首评。`reconcile.py` 从封存输入重新计算，`export.py` 按受众汇总 | 原账或顺序漂移拒收。已证失败优先，缺证并列。组内成对保留，种子 3005 排班、3006 重采样，每项 10,000 次 |

未接入 Windows 实名、受保护的组织登记、分账号 NTFS、机外签批或硬件隔离。无真实启动入口。真实材料、人员、设备、批次批准和独立签审须分开落实并验证，不能将合成登记改名复用。不得把受控原账、正文、人员映射、逐题信息、浏览器配置或临时库提交到仓库。停止时封禁关联结果，仅核销受控副本。S14、恢复建版、安装、合并和发布均不由这些命令触发。
