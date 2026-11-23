# Meeting Copilot（会议需求评审助手）v1.0.0 发布说明

- **发布版本**：`v1.0.0`
- **发布日期**：2026-11-23
- **发布分支**：`main`（由 `develop` 经人工 CTO 审批合入）
- **立项与研发闭环**：W0 立项 + Wave 1~5（M1~M5，15/15 Issue DONE）+ 真机验收加固（PR `#25`、`#26`）

---

## 1. 核心功能一览（V1.0 全链路闭环）

1. **安全本地桌面架构（M1 + PR #25）**
   - Electron + React + TailwindCSS 桌面端，主进程托管本机 Python FastAPI Local Core（强制绑定 `127.0.0.1` + 随机 Token 鉴权）。
   - 全部 API Key / SecretKey 经 Electron `safeStorage`（Windows DPAPI）加密存储，Python 后端仅在内存持有，严禁明文落盘或泄露至日志。
   - 提供 `start-desktop.bat` Windows 一键启动脚本，并加固 Electron `sandbox: true` 预加载隔离。
2. **本地 PRD 知识库与混合检索（M2 + PR #26）**
   - 支持 Markdown / Word (`.docx`) 文档导入、版本冲突策略（覆盖/保留新版本）、Markdown 表格保护分块、LanceDB 向量检索 + BM25 混合检索与高亮原文抽屉。
   - 自动适配阿里云 `text-embedding-v4` 单批 10 条向量上限。
3. **双路实时音频采集与多服务商 ASR（M3 + PR #26）**
   - Windows WASAPI Loopback（会议对方声音）+ 麦克风双路采集、48kHz→16kHz 实时重采样、无原始音频落盘、离线音频/JSON 模拟回放。
   - 支持 **阿里云百炼实时语音识别（Paraformer `paraformer-realtime-v2` / `fun-asr-realtime`）**、**腾讯云实时语音识别** 与 **Mock ASR**，支持说话人内联改名与持久化。
4. **会中实时人话解释、追问与置顶悬浮窗（M4）**
   - 语义分段器自动归并口语碎片，结合知识库实时流式输出 4 块结构化人话解释（在说什么 / 业务逻辑 / 和我有什么关系 / 建议追问），支持反幻觉出处角标联动高亮、快捷追问（`Ctrl+Shift+Q`）与置顶无边框可拖拽悬浮窗（`Ctrl+Shift+M`）。
5. **会后纪要导出、历史全文搜索、术语表与用量统计（M5 + PR #26）**
   - 会后一键生成固定 7 段结构化会议纪要（支持长会议 Map-Reduce 分窗），在线编辑保存、一键复制与 `.md` 导出。
   - 历史会议 4 Tab 详情、跨会议全文检索、知识库术语表一键抽取与纯 React 会中术语高亮悬停释义、本地用量与估算费用看板。
   - 支持 Clash/SOCKS5 系统代理（`httpx[socks]`），设置页顶栏吸顶且测试连接/加密保存前自动保存草稿配置。

---

## 2. 发布前质量与真机验证签收

| 验证维度 | 结果 | 实证 |
| :--- | :--- | :--- |
| **GitHub Actions CI** | **PASS（全绿）** | `develop` CI Run [45122732245](https://github.com/nieshengkang/meeting-copilot/actions/runs/45122732245) 全套流水线通过 |
| **架构静态门禁** | **PASS（0 违规）** | 5 条架构红线 0 违规 + 10/10 门禁反例单测 |
| **后端单元测试与集成** | **175 / 175 PASS** | 覆盖 M1~M5 核心逻辑、Schema v5、DashScope ASR 与 SOCKS5 代理兜底 |
| **前端类型、单测与构建** | **86 / 86 PASS** | `typecheck` 0 errors、22 个测试文件全绿、Vite + Electron 构建通过、`dangerouslySetInnerHTML` 0 命中 |
| **跨进程 E2E 契约冒烟** | **21 / 21 PASS（0 skip）** | 真实拉起 Python 子进程全量覆盖 M1~M5 |
| **Windows 11 真机硬件与真实云端联调** | **人工 CTO 签收通过** | Realtek WASAPI 声卡真实枚举；Electron DPAPI `safeStorage` 加密；**阿里云百炼 Paraformer ASR + 通义千问 Plus LLM + `text-embedding-v4` Embedding** 三路真实密钥连通测试全部通过（`is_mock: false`） |

---

## 3. 已知边界与后续规划

- **腾讯云 ASR 实密钥**：已通过签名算法与 Stub 测试，未在真实腾讯云付费账号下联调。
- **M6 后续规划**：重型本地声纹聚类模型离线包（CAM++/3D-Speaker）、Windows 安装包打包签名（`electron-builder`）。
