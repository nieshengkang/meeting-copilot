# 小聆桌面端 UI 重构 · 本地验收记录

[打开 22 张界面截图](index.html)　·　[查看八个主要界面](overview.jpg)　·　[检查摘要](CHECKS.txt)　·　[复用设计技能](../../../../design-system/meeting-copilot/skills/b2b-desktop-ui-flow/SKILL.md)

## 分支与审查范围

本地新分支 `feat/wave23-ling-desktop-ui`，独立工作树 `wt-ling-wave23`。原分支 `feat/wave23-agent-trust-core` 的本地指针为 `b35d638`，origin 未提供同名分支。该指针没有原工作区可见的全部代码。新分支从此指针创建，快进到已有的 `71a7c6f`（Wave 23）与 `d30e9fb`（含隔离的 Wave 24–27 评审候选）。用独立临时 Git 索引读取 `d30e9fb`，逐项比对原工作区的 frontend、backend、e2e、tools，已跟踪文件和未跟踪源码均无差异。原目录状态文档版本 104.0，本工作树保留候选提交中的 102.0。原目录的工作状态、开放决策及 CCR-029 草稿变更未带入。

审查 UI 请比较 `d30e9fb..17f1554`。对 `b35d638` 的全量比较还会包含此前的候选功能。应用和回归测试提交为 `17f1554`，技能包为 `a6c13f5`。没有推送、创建远程 PR 或变更发布版本。

## 变更与复核路径

| 工作环节 | 新界面及保留的行为 | 主要验证 |
| --- | --- | --- |
| 启动、首次使用 | 零脚本启动窗，欢迎页按模型、文档和设备状态展示。保留启动阶段、跳过、重看、生产门槛 | 启动窗测试、Windows 临时配置启动、首屏截图 |
| 窗口与命令 | 可折叠导航、标题栏、底栏、快捷命令、深浅主题、帮助与导览。录音中跨页保活 | Ctrl+K、F1、Esc、收起侧栏、诊断、跨页返回 |
| 会前与会中 | 会前清单可收起，齐备后隐藏。最近会议使用已有接口只读取前四条，切换连接时取消旧请求。三栏保留转写、核对出处、随行追问及原快捷键 | 5 项新增工作台回归、隐私确认、模拟暂停、继续、取消与确认停止 |
| 悬浮窗 | 独立窗口、双态切换、防共享控件、切段和返回。沿用主进程保护逻辑 | Electron 窗口展开与收起，原 HUD 样式断言，未验证共享软件捕获结果 |
| 会后 | 历史记录、跨会待办、模板、纪要、追问与导出。四套模板按章节渲染，未知或异常结构回退至原 Markdown，保留来源编号 | 7 项新增纪要回归，Wave 23 引用集成 |
| 知识库 | 当前库统计和全部库合计分别展示。保留文档管理、预览、术语及检索 | 原有 API 和组件测试、窄屏及常用尺寸 |
| 用量与设置 | 保留费用与趋势的独立时间范围，折线按实际返回天数标注。七组设置沿用原保存、导入、导出与确认逻辑 | 既有用量及配置回归，明暗模式，未向云端发送密钥 |
| 独立评审 | 仅在原 review 模式下展示。常规包没有评审入口或评审 worker 产物 | 单独构建及本机临时 SQLite、FastAPI、浏览器 Worker 集成 |

品牌角色只承担欢迎、引导、状态提示和助手身份。真实能力、模型连接、证据状态、风险和危险动作继续由文字与已有控制呈现。原型中未获准的 T5、J4-B 和独立 MCP 扩展不因设计稿出现而启用。未修改后端、Store、Electron 主进程、preload、服务端契约、数据库、依赖或功能开关。既有桌面程序图标、安装包与托盘资源保持原样。

本轮使用主智能体和 9 个子智能体分批协作，同时最多 4 个。工作包括会议、悬浮窗、历史与评审、知识库与行动项、设置、用量、操作复核、回归用例及技能迁移试验。主智能体统一外壳、品牌、首次使用、跨页交互、集成与验收。

## 本地执行与结果

下列命令在新工作树根目录运行。此机通过目录联接复用原工作区的 frontend/node_modules 与 backend/.venv，Python 模块解析指向新工作树 backend。既有 `start-desktop.bat` 默认生产配置，`start-desktop.bat --dev` 可进入开发配置。运行桌面测试时另建临时用户目录和空数据库。

| 命令 | 最终结果 |
| --- | --- |
| `python -X utf8 tools/check-architecture.py` | 5 条规则通过，0 跳过、0 违规 |
| `npm --prefix frontend run typecheck` | Renderer 与 Electron TS 通过 |
| `npm --prefix frontend test` | 84 个文件，799 项通过，含新增 12 项 |
| `npm --prefix frontend run build` | 默认 Vite 和 Electron 构建通过 |
| `npm --prefix frontend run build:renderer -- --mode review --outDir ../tmp/review-build` | 隔离构建通过，包含 ReviewWorkspace 与 engine.worker |
| `& $py -m pytest backend/tests -q --tb=short` | 1,463 项通过，1 条弃用提示 |
| `& $py -m pytest e2e/test_wave23_summary_evidence.py -q --tb=short` | 1 项通过 |
| `& $py e2e/wave27_review_browser.py` | 通过，覆盖切会、取消、复制、删除和重开 |
| `node $qa/desktop-smoke.cjs --production-readiness` | 生产配置、关闭音频、未配置直接启动被阻止，可进设置 |
| `node $qa/desktop-smoke.cjs` | Windows 客户端和本地后端通过，模拟会议及独立悬浮窗通过 |
| `python -B -X utf8 "$env:USERPROFILE/.codex/skills/.system/skill-creator/scripts/quick_validate.py" <解压后的技能目录>` | 通过，ZIP CRC 通过，四个文件与本机已安装版本逐字节一致 |

### 复现环境

```powershell
$qa = 'planning/progress/2026-12-27/ling-desktop-ui'
$env:PYTHONPATH = (Resolve-Path backend).Path
$env:PYTHONUTF8 = '1'
$py = (Resolve-Path backend/.venv/Scripts/python.exe).Path
$env:LING_PY = $py
$env:NODE_PATH = "$env:USERPROFILE/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules"
$env:QA_CHROMIUM = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
```

Node 使用本机已有的 Playwright，截图脚本由装有 Python Playwright 的系统 Python 执行。截图时另开终端运行 `npm --prefix frontend run dev -- --host 127.0.0.1 --port 5179 --strictPort`，随后运行以下命令。生成的截图在 `tmp/ling-shots`，不会改动归档。

```powershell
python -B -X utf8 $qa/screens.py 1440 welcome readiness meeting meeting-dark-fold knowledge minutes usage settings readiness-cmd readiness-privacy splash float
python -B -X utf8 $qa/screens.py 960 meeting settings-dark knowledge readiness-privacy float-dark splash-dark
```

图册的 electron 前缀截图来自编译后的 Windows 客户端，其余由实际渲染组件或启动窗 HTML 生成。开发预览使用合成数据，minutes 注入七节需求评审模板样例。合成数据中的生产、已连接、真实采集等标签仅用于检查显示。未将设计原型的图直接当作落地截图。22 张截图的链接与图像解码已检查。原型场景数不代表逐场运行的用例数。

## 风险、验收边界与回退

- 初轮测试暴露了 HUD 标记缺失，已恢复。复核修正了首次启动命令入口、会前清单显示、全库统计和趋势窗口标注。完成类型修正后重跑了全部前端测试，没有修改旧断言。
- Vite 提示主 JS 压缩前约 1,219 kB，gzip 后约 349 kB。Starlette 提示 TestClient 的 httpx 依赖未来弃用。未更改项目依赖或告警阈值。
- 桌面烟测显式设置 `MC_REAL_AUDIO_CAPTURE=0`，真实麦克风与回采、云端 Key、第三方屏幕共享防捕获效果、签名安装和升级未验收。测试未开启生产兜底，未发布安装包。
- 回退产品 UI 可在此分支执行 `git revert 17f1554`，重新执行前端构建。技能与归档独立于运行代码。没有数据迁移、契约或开关回退操作。
