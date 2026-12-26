# Meeting Copilot 界面还原验收

2026-12-26 · `feat/xiaoqi-ui-v2` · 基线 `b35d638`

[打开 31 张界面实拍](index.html) · [实时会议](meeting.png) · [会前准备](readiness.png) · [历史纪要](history.png) · [深色](dark.png)

## 范围与交互

本分支落实已确认的小七第二版界面。实现以当前基线可用的功能、数据和授权为限。运行时使用原有 store 和服务。未改后端、数据库、API、WebSocket、IPC、依赖、保护基线或 Wave 23 功能开关。

| 工作区 | 本次变化 |
| --- | --- |
| 启动与导航 | 随真实阶段显示启动状态和错误恢复。首次使用显示紧凑侧栏，已保存的展开偏好继续生效。统一标题栏、主题、跨页录音和诊断入口。 |
| 欢迎与准备 | 模型、音频、知识库分别直达对应位置。会议主题可选，准备时能切换麦克风、选择资料和打开模拟回放。无库仍可开会，生产模式沿用就绪检查和隐私确认。 |
| 会中 | 三栏可调宽度，保留全文、语音归属、解释标记、重新生成、原文和追问。录音时从声纹状态查看重新聚类的不可用原因。暂停与结束仍走原有流程。 |
| 窄窗与浮窗 | 侧栏收起时不超过 1000 px、展开时不超过 1125 px，追问与原文移入抽屉，输入草稿随布局切换保留。悬浮窗独立提供显示偏好、保护提示与会控。 |
| 知识库 | 资料库、文档与预览分层，导入提示、同名冲突、导入记录、术语提取确认和检索测试使用现有接口。 |
| 历史与用量 | 分组会议列表、纪要目录、编辑和导出、行动项及跨会待办。费用统计支持按日查看与服务商拆分，保留失败重试和空态。 |
| 设置与帮助 | 按服务、网络、音频、解释、外观、诊断、MCP 分组。统一快捷操作、设置迁移、六步导览与数据范围说明。 |

## 验证

以下命令以独立工作树为当前目录。测试使用仓库既有测试数据、模拟服务和已有依赖。最后一次调整只涉及加载占位组件，已单独复跑对应测试、类型检查与构建。

| 命令 | 结果 |
| --- | --- |
| `python tools/check-architecture.py` | 5 条规则通过，0 项违规 |
| `../../backend/.venv/Scripts/python.exe -u -m pytest backend/tests -q --tb=short` | 782 项通过，FastAPI TestClient 有 1 条 httpx 弃用提示 |
| `npm --prefix frontend run typecheck` | 渲染进程和 Electron 均通过 |
| `npm --prefix frontend test -- --maxWorkers=5 --minWorkers=1 --testTimeout=20000 --reporter=dot` | 73 个文件，436 项通过。部分测试有 React act 提示 |
| `npm --prefix frontend test -- wave15LoadingAndFirstLaunch --maxWorkers=1 --testTimeout=20000` | 加载与首次使用专项 13 项通过 |
| `npm --prefix frontend run build` | Vite 与 Electron 构建通过。Vite 提示主 JS 包约 1.15 MB，gzip 约 333 KB |
| `git diff --check` | 通过 |

使用本机无头 Edge 访问仅监听回环地址的 Vite 开发页面，在 1440 × 900、960 × 640 以及 400 × 540 的浮窗尺寸观察实际组件。自动操作覆盖打开引用、关闭再打开追问抽屉并验证草稿、跨页返回会议、进入结束确认、打开导入和隐私弹窗。启动页按 560 × 380 验证，错误画面模拟主进程设置的状态。图册用于检查界面，数据为演示数据。未逐一验收原始设计稿的 192 种组合。未进行 Windows 真实采集、云端密钥、系统级防共享、全局热键或安装包验证。

## Wave 23 合并注意事项

在独立临时副本上以 `b35d638` 为共同基线，用 `git merge-file -p` 进行只读预检。原工作树的开发仍在继续，冲突数量可能变化。此次预检有 6 个共同改动文件，其中隐私确认能自动合并，另外 5 个需要逐段处理。没有更改原工作树、没有合并或推送。

| 文件 | 预检冲突段 | 合并时复核 |
| --- | --- | --- |
| `frontend/src/components/meeting/ExplainCardStream.tsx` | 1 | 保留 Wave 23 对引用的处理，适配新版解释卡片和出处按钮 |
| `frontend/src/components/meeting/FloatingOverlayView.tsx` | 7 | 保留回答、引用定位、草稿和来源逻辑，核对新版浮窗展开、退出和回主窗 |
| `frontend/src/components/meeting/RightContextPanel.tsx` | 1 | 复核回答呈现和出处入口，确认窄窗抽屉也使用同一数据 |
| `frontend/src/pages/HistoryPage.tsx` | 3 | 将历史记录的引用逻辑接入新版原文、问答与纪要视图 |
| `frontend/src/pages/MeetingPage.tsx` | 1 | 复核追问上下文、焦点、选句与抽屉状态 |
| `frontend/src/components/meeting/PrivacyConsentModal.tsx` | 0 | 合并后复核新增说明在窄窗口可滚动阅读，保留确认边界 |

合并前保留两个独立分支。最终接入应在双方工作稳定后用单独集成分支复测，保留 Wave 23 的业务校验、授权范围和默认开关。回滚时可撤销 UI 提交，无需数据库回滚。
