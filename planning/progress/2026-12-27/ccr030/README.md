# CCR-030 · B1～B3 隔离交付记录

2026-12-27 · 本地分支 `feat/ccr030-review-quality`。开工基线 `origin/develop = develop = 2a174ac`，最终产品和回归代码 `27dfc955c45ce9d51b2fba5828b241dafcc3658a`。之后只更新规划状态和证据。未更新已安装的内测版。

[52 组逐项结果](ACCEPTANCE.csv) · [分批审查与交付复核](REVIEW.md) · [合成评测复现与真实缺口](EVALUATION.md) · [回归摘要](RUNS.csv) · [技术裁决](../../../ccr/CCR-030-agent-quality-draft.md)

## 结论和边界

| 门槛 | 本次结论 | 已验证的范围 |
| --- | --- | --- |
| G0 | 通过 | 按 T30-1～6A、G-DOC 和授权清单隔离实施，18 张卡的资料与人员部分保留 |
| G1 | 19/19 通过 | 引用保护、完整选区判定、双端证据资格、暂停与受限维护。合成临时库正反例分开 |
| G2 | 17/17 通过 | 重新覆盖 G1。问句分层、条款弱线索、草稿、MCP 修订预览及预算 |
| E1 | 未获授权 | 未接入真实留出资料、正式库、安装库或人员 |
| G3 | 8/16 合成通过，8/16 未执行 | 计分、盲标封存、计时和否决工具可回归。实际质量、耗时、跨会效果和人员签审未验，试点不放行 |
| 恢复与发布 | 未执行 | 不恢复 J4 建版，不合并、推送、安装、迁库或发布，未触发 S14、真实声卡、实际签发或云端调用 |

合计 44 组 PASS、8 组 NOT_EXECUTED。独立交付复审后新修的 2 个 P1 已回放关闭。未依据本次结果承诺真实 56 条未配对问句减少或匹配数提高。

## 实现范围

- B1　先看完整选区再筛主题，明确变更、撤回、相同时间发言和语气限定分别处理。后端在受管策略及事务内再核对。纪要四模板按陈述检查，无法安全隔离则保留旧稿。直接旧值要求对象、动作、适用条件和版本一致。
- B2　取消普通问句给会前提纲凑数的旧断言，依据 L2 保留单独可见的问句列表和提纲空态。疑似回应可点回双方，不能据此销案。“可能相关”每项最多 3 条，展开前复核，禁止进入旧值、记忆和复制。检查项合并保留全部依据。仅明确且可观察的结果标为可判定，其他列缺项。只读 MCP 的两类提示按原权限逐次预览，无法安全并列修订时降级或省略。
- B3　按连通组分区，独立初标与仲裁，按可达位置核对工具输出，一对一计分，分开记录各轨触发量和五类一票否决。仅合成输入。真实资料、角色及授权均未代填。
- 不新增依赖、SQLite 迁移、REST/WS 字段、IPC、MCP 工具或运行开关。普通版不启用评审或 J4。受管候选暂停 confirm、revise、reconfirm 和 withdraw，保留既有授权下查阅、查结果、取消、撤销本人确认和遗忘。K8 仍只逐链遗忘。历史已确认记录不代表当前可重新证明。隔离写入只在测试夹具替换策略，未给产品设置解锁入口。

## 回归与构建

在 Windows x64、PowerShell、Python 3.13.14、Node 22.23.2、npm 10.9.8 下执行。使用现有虚拟环境与依赖，离线 npm，移除服务及供应商凭据环境变量，脚本仅用本机合成夹具。以下从工作树根目录运行，`$py` 指向已有项目虚拟环境的 python.exe，`$o` 为新建、未跟踪的本机输出目录，本次用 `tools/eval/out/ccr030`。重跑使用另一空目录，J4 构建要求新路径。

```powershell
$env:PYTHONPATH="$PWD/backend"
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:npm_config_offline='true'
& $py -B tools/check-architecture.py
& $py -B -m pytest backend/tests -q "--junitxml=$o/soloBE.xml" --tb=short
& $py -B -m pytest e2e -q --tb=short "--junitxml=$o/fixedE2E.xml"
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=2 --minWorkers=1 --reporter=default --reporter=junit "--outputFile.junit=$o/fe.xml"
& $py tools/eval/check_wave23.py "$o/soloBE.xml" "$o/fe.xml"
& $py -B -m unittest discover -s tools -p 'test_*.py'
& $py -B -m unittest discover -s tools/eval/ccr030 -p 'test_*.py' -v
npm --prefix frontend run build
npm --prefix frontend run build:renderer -- --mode review "--outDir=$o/review2"
node frontend/decisionMemory.build.mjs "$o/candidate2"
& $py -B -X utf8 e2e/wave23_compat.py
node e2e/review_http_cache.cjs
& $py -B e2e/fixtures/ccr030/isolated.py capacity
$env:QA_CHROMIUM="$env:LOCALAPPDATA/ms-playwright/chromium_headless_shell-1228/chrome-headless-shell-win64/chrome-headless-shell.exe"; $env:NODE_PATH="$(npm root -g)/@playwright/cli/node_modules"; $env:QA_REVIEW_DIST="$o/review2"; & $py -B -X utf8 e2e/wave27_review_browser.py
node e2e/j4_desktop.cjs $py
```

| 检查 | 实得 |
| --- | --- |
| 架构、工具、评测 | 5 条规则全过，0 跳过，0 违规。tools 单测 48，CCR-030 独立 35，全部通过 |
| 后端、端到端 | 1,625 和 162 全过。端到端 pytest 后的代码变动只涉及前端两个判定模块及其测试，已重跑受影响的浏览器、桌面、前端和评测执行器 |
| 前端 | 类型检查通过，87 个文件、1,083 项全过。原 Wave 23 冻结清单从两份 JUnit 实得 64/64，另列新场景。旧新客户端各 1 条增量和 1 条结束事件 |
| 浏览器 | 本机 Chromium、临时 FastAPI、SQLite 与真实 Worker 验证历史页、切换、取消、复制、删除、重开，套用评审样式检查 960/1280/1440。缓存对照资源命中且两次受保护资源均重新获取 |
| 桌面 | 受管分支通过暂停、查阅、清理及取消，隔离测试分支通过合成确认、重启、修订、失效、重确认、撤回、级联和清理。窗口、IPC、服务重启均为测试宿主，原生二次确认弹窗使用模拟返回。合成建版路径仅测试临时库 |
| 容量 | 合成 32 次 prepare、30 次 cancel、1 次 list。并行负载下 p50 0.992 秒、p95 3.493 秒、最大 12.201 秒，最大开锁记录 1.35 ms。另一次 p95 0.885 秒。非用户任务耗时，不用于证明节时 |
| 构建 | 普通、评审、隔离 J4 三种通过。Vite 存在大于 500 kB 的分块提示。后端测试存在 Starlette TestClient 关于 httpx 的弃用提示 |

**重试记录**　早期前端联调有 4 项失败，修正后整套重跑。一次并行后端 1,624 过、1 失败，既有 `test_explain_idle_timeout_does_not_cut_continuous_token_stream` 触发 400 ms 空闲超时。错开该用例与其他高负载任务后全量通过，没有放宽超时。浏览器首次未加载到 playwright，改用已安装模块与本机 headless shell 后通过。J4 与其他重测并行时一次停在重新确认的弹窗等待，未满足 4.5 秒内弹窗获焦并就绪的条件，未确定根因。同一命令单独连续复跑两次均通过，未改超时和焦点策略。保留并行负载偶发超时的风险。

### 构建差异

各根目录按相对路径排序，逐行拼接斜杠路径、空格、文件 SHA-256 小写十六进制及 LF，再取整体 SHA-256。以下指纹只标识本次本地产物，不等同于安装包签名。

| 根目录 | 文件 | SHA-256 | 核对 |
| --- | ---: | --- | --- |
| frontend/dist | 9 | `1a0e530c0dd51bd29e4cf939c05f9e813509aa203610bcf8baac3ee303cfbc6d` | 无评审和暂停入口 |
| frontend/dist-electron | 40 | `1199b92fec3381e659a7e651c1ba78ad8a87db43e99f1278361abd5ce3dd863c` | 编译保留模块，main 和 preload 由未启用的 J4_BUILD_ENABLED 保护 |
| review2 | 13 | `18af85aa72a272c08b6227a2a3caf54869704a25398a4359be10c66202187c73` | 有评审、疑似答复和弱提示，无 J4 暂停入口 |
| candidate2 | 17 | `fadf1fc9fbcbf084fe12fb740da507c119c32e46980d311a2a08f3815d262317` | 评审和 J4 受管暂停提示均存在 |

## 复核及回退

RUNS.csv 保留最终报告或日志的指纹，原始临时日志不入版本库。green 为交付漏项定向 6 项，未选 175 项在全量中覆盖。各专项与全量有重叠，不累加。ACCEPTANCE.csv 中前端用例位于 `frontend/tests`，后端位于 `backend/tests`，桌面与联调位于 `e2e`，计分位于 `tools/eval/ccr030`。复核列标明分批及交付审查分工，未代表真实人员签字。代码改动通过本地分支保留。若后续发现错配，先停止使用受影响候选，保留 G1 保护或关闭该功能。不能以重新启用旧版写入回退。受污染或撤权组连同相关结论失效，需另行封存独立替补。原安装未被更改，不能据本次候选声称其已停写。
