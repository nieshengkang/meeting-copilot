# Windows 内测版第二轮本机复验

2026-12-27，`build/beta-1.15.0`，基于 c54b317 和该工作树的本地修改。4 个智能体参与，复核范围包括决策和未决问句、文档对照、J4 原生确认、桌面安装与数据保护。首轮记录保留在 [README.md](README.md)。以下以本轮最终构建为准。

## 结果和可复看范围

Windows x64 本机已更新至同版本号 1.15.0-beta.1，安装退出码 0。主程序、app.asar、后端可执行文件、base_library.zip 和 MCP 启动脚本与本轮 win-unpacked 的 SHA-256 分别一致。最终以 `--enable-j4` 启动，恢复历史会议页。只在本次启动启用 J4，默认开关未变。

- 真实资料复看入口为本工作树的 `dist/local-review-20261227/Open-Review.cmd`。本机只读工具直接使用本次评审组件和分析逻辑，依赖本机工作树、Electron 与 Python 环境，不随安装包分发。可筛选主题、返回全场、核对原句与前后各两条发言、搜索完整转写。实际测试了这些操作。读取时核对源资料，关闭后丢弃评审草稿。
- 内测版安装包在 `dist/beta115-local-20261227/Meeting-Copilot-Beta-Setup-1.15.0-beta.1-x64.exe`，共 272136972 字节，SHA-256 为 `B8DCFA9098C4506D3149121FB9472406E45330EEC0F52905522BB4C0305EF950`。未签名、未发布、未推送或合并。未更改 API、数据库结构或开关契约。
- 正式库用 SQLite `mode=ro` 和 `query_only=ON` 读取。复核时仅有一场已结束 live 会议。读取后完整性检查通过，主文件哈希与前次相符。未启动录音、联网模型或 S14。未修改正式库、导入密钥、复制声纹或给旧转写补签。
- 正常退出空闲内测进程，暂存原内测资料。用安装版后端初始化独立临时库，带入该会转写、已有纪要与已关联文档分块。发言人用序号代替，使用临时 ID。原句本身仍可能包含个人信息。操作前后逐条比对 299 条转写、35 个文档分块和纪要，一致。退出后移除临时内测目录及缓存，恢复原资料。内测库恢复前后 SHA-256 相同，4 场模拟会议、0 条 J4 版本。未在本报告归档会议正文或截图。

## 和实际业务结果的区别

| 范围 | 本机实测及限制 |
| --- | --- |
| Wave 23 | 对历史问答存下的 3 组空引用集分别重放无命中路径，3 次均输出无依据提示。2 条带引用旧解释的 6 个引用均定位成功，按当前证据窗口核验两条都需复核。旧模型上下文无法完全复原，不据此判错。未重新请求检索或模型。 |
| Wave 24 | 安装版选择该会和关联文档生成，明确显示无可直接对照条款。27 条线索、16 项规则缺口、3 项风险均需人工判断。对照 0 和 35 个分块两种输入，可靠条款匹配均为 0。没有证据确认这场会发生了哪项正式需求变更。 |
| Wave 25 | 未配对问句 56 条、明确待解决 0 项、精确答复配对 0 项。首次统计的 53 条已更新。扩展对带限定和缺标点问法的识别后净增加 3 条。未配对仅表示本机规则未识别到明确答复。实际从问句打开出处，返回完整转写后核对到了“关联原句”标记。 |
| Wave 26 | 15 条技术检查建议、36 条用例草稿，含 26 条正向、9 条反向、1 条边界。未分析客户代码依赖或执行业务用例。 |
| Wave 27 | 6 条会前提纲。安装版 MCP 开启只读评审，两个提示各命中该会 1 次，返回正文摘录 0 条。缺少第二场真实会议，无法评估真实跨会追踪效果。 |
| J4 | 旧会不具备来源证明，查阅时安装版显示正常结束和来源可验证的限制。未生成确认候选或写入版本。持久化、重启、失效、重新确认、撤回和清理使用合成资料验证。 |

评审各列表合计 215 个展示条目，含同一问题在时间线、问句列表和提纲中的重复显示。逐个检查 215 个来源引用，全部能映射到原始资料，去重后为 75 个来源。此检查验证引用存在，不证明语义正确。

## 本轮修复

- 未配对问句单列，会前提纲优先呈现明确未决事项。保留重新提问的时间顺序，过滤简单试音。范围前置和后置均参与问答匹配，防止特定人群的答复关闭全局问题。
- 对照逻辑处理条款编号和语音停顿，保留数值与限定条件。缺少可靠依据时继续提示无法直接对照。
- 前后端对“确认下”、请求核实数量、确认订单后的操作等增加保护。J4 保护覆盖原生确认之前的焦点切换，原生取消和确认已用 Windows 独立合成窗口实际验证。同步原生对话框打开时主进程 JS 等待关闭，返回后还会复核取消、失焦与期限。
- 本机 API 客户端的常规请求和导出请求设置 `cache: no-store`。真实 Chromium 对照组复用 HTTP 缓存，转写、文档和导出三类请求均取回更新后的合成内容。

## 最终验证命令

在内测工作树执行，`$py` 指项目后端虚拟环境 Python，`$sw` 指 `tools/eval/out/beta115/real-qa/swarm` 的绝对路径。日志与临时验证工具仅保留在本机。前后端及桌面受控测试用合成数据。安装版实测见上表。

| 命令 | 结果 |
| --- | --- |
| `& $py tools/check-architecture.py`、`git diff --check` | 5 组架构规则通过，差异检查通过 |
| `& $py -m pytest backend/tests e2e/test_j4_contract.py -q "--junitxml=$sw/back-latest.xml"` | 1551 通过，1 条 Starlette 弃用提示 |
| `& $py -m pytest backend/tests/test_recluster.py backend/tests/test_j4_storage.py backend/tests/test_j4_integrity.py e2e/test_j4_contract.py -q --durations=5 "--junitxml=$sw/back-focus.xml"` | 120 通过。初次打包并发时 3000 句聚类 2.687 秒超出 2 秒门槛。专项复测用例耗时 0.418 秒，全量复跑也通过，未改门槛 |
| `npm --prefix frontend test -- --maxWorkers=2 --minWorkers=1 --reporter=default --reporter=junit "--outputFile.junit=$sw/front-latest.xml"` | 88 文件 881 通过，先前两个范围断言和一次加载超时均已复验。未延长超时 |
| `npm --prefix frontend run typecheck`、`npm --prefix frontend run build` | 均通过，存在包体积提示 |
| `& $py tools/eval/check_wave23.py "$sw/back-latest.xml" "$sw/front-latest.xml"` | 64/64 |
| `node e2e/j4_desktop.cjs "$py"`、`node e2e/review_http_cache.cjs` | 均通过。前一项的原生确认框用测试替身，另用 Windows 原生框单独验过取消及确认 |
| `$env:MC_BUILD_BETA115='1'` 后执行 `& $py -m PyInstaller --distpath "$sw/final/sidecar" --workpath "$sw/rc/pack" backend/meeting_copilot_backend.spec` | 重新构建内测后端，构建日志确认包含 evidence.py 更新 |
| 将上述 sidecar 复制至新的 drop 目录后执行 `./scripts/build-beta115.ps1 -PythonBin $py -OutputRoot "$sw/drop" -ReuseBetaSidecar` | 重新编译最终前端和桌面程序，安装包静默安装通过。就地验证使用本机 UI Automation 和 MSAA，四个页签、原句定位、J4 来源限制和恢复后的历史页通过 |

## 回退

先正常退出内测托盘。上轮同版本安装包位于 `tools/eval/out/beta115/real-qa/rebuild/release`，SHA-256 为 `E5C3DF439062A8CD5370E9472E9B27F88B02EF78F5D9312DCDD8C2E11495D9B1`。本轮未变更数据库版本。常规版不得打开内测 v9 数据目录。
