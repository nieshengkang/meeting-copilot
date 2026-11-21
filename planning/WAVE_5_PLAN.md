# Wave 5 研发计划（对应里程碑 M5：V1.0 增强收官 —— 会后纪要、历史全文搜索、术语表与费用统计）

- **状态**：`PLANNING_REVIEW`（等待人工 CTO 批准本规划 PR 及启动开发）
- **目标**：补齐 PRD V1.0 最后一块拼图——让 Meeting Copilot 从「MVP 可用」升级为 **完整 V1.0**：会后一键生成 7 块结构化纪要并导出 `.md`、历史会议回看与跨会议全文检索、知识库术语自动抽取与会中高亮释义/热词同步、本地用量与费用估算，同时收口 Wave 4 Reviewer 提出的 3 项小体验优化（悬浮窗顶栏拖拽、`handleWsError` 失败态同步、M4 冒烟去 skip）。

---

## 1. 本波做什么 / 明确不做什么

### 本波承诺范围（In Scope）
1. **后端 V1.0 增强引擎（`M5-BE-001`）**：
   - 严格实现 [05-Summary-History-Glossary-Usage-Contract-v0.1.md](../docs/04-api/05-Summary-History-Glossary-Usage-Contract-v0.1.md)；
   - SQLite Schema 升级至 v5（`summaries`、`kb_terms`、`usage_records`）；
   - 会后纪要引擎（`backend/app/domain/v1enh/summary.py`）：7 块标准结构 + 长会议 Map-Reduce 分段摘要再汇总 + 人工编辑保存 + `.md` 附件导出；
   - 历史会议列表、跨会议全文搜索（转写 + 解释，带时间点与上下文片段）与级联删除（保护进行中会议不可删）；
   - 术语表 CRUD + 自动抽取（Mock 规则抽取 `is_mock=True` / LLM 抽取）+ `GET /api/v1/terms/active` + `hotwords_enabled` 时自动注入 ASR 会话热词；
   - 本地用量与费用统计（记录 ASR 时长、LLM/Embedding 估算 token 与参考费用 CNY，Mock 模式 `estimated_cost_cny=0` 但展示估算用量）；
   - 严格解耦：`backend/app/domain/v1enh/**` 零导入 `app.domain.kb` / `app.domain.realtime` / `app.domain.explain` / `app.domain.session_state`。
2. **前端历史会议工作区、纪要导出、术语表与悬浮窗收口（`M5-FE-001`）**：
   - **会后纪要体验**：在 `MeetingPage` 点击「结束会议」后弹窗询问「是否立即生成纪要？」，支持直接跳转到历史会议纪要 Tab 或当场预览/编辑/一键复制/下载 `.md`；
   - **历史会议完整工作区**（替换「历史会议」占位页）：左侧历史会议列表 + 顶部**跨会议全文搜索框**（点击命中结果直达该会议详情对应 Tab 与条目）+ 右侧 4 Tab 详情（转写 / 解释 / 追问 / 纪要[可编辑、重新生成、复制、导出 `.md`]）+ 删除会议确认；
   - **术语表管理与会中高亮**：在「知识库」页新增第 3 个 Tab「术语表」（一键自动抽取 + 手动增删改）；在会议转写面板与解释卡片中自动**高亮命中术语**，悬停展示释义与出处；
   - **费用统计卡片**：在「设置」页新增本地用量与费用估算展示（本次会议 + 累计，Mock 模式清晰提示）；
   - **Wave 4 Reviewer 收口**：为 `FloatingOverlayView.tsx` 顶栏补上 `-webkit-app-region: drag`（按钮 `no-drag`）支持真机直接拖拽；完善 `meetingStore.handleWsError` 在收到 `segment_id`/`ask_id` 错误时同步置为 `failed`；`App.tsx` 使用 `URLSearchParams` 严格解析 `?window=floating`；`Sidebar.tsx` 更新为 `里程碑：M5 V1.0`。
3. **M4 冒烟护栏收紧与 M5 V1.0 全链路跨进程冒烟套件（`M5-QA-001`）**：
   - 收紧 `e2e/test_m4_mvp_explain_ask_smoke.py`（移除 404 skip，强制断言 M4 路由在线）；
   - 新增 `e2e/test_m5_v1_enhancements_smoke.py`：拉起真实 Python 后端子进程，端到端验证术语自动抽取与 CRUD + 生效热词 → 导入 PRD 并回放会议产出转写/解释/追问 → 生成 7 块会后纪要（含编辑与 `.md` 导出）→ 历史列表与跨会议全文搜索命中定位 → 本地用量统计非空 → 级联删除会议后所有子数据清理干净。

### 本波明确不做（Out of Scope — 透明披露）
- **远端多人本地声纹聚类重模型（CAM++ / 3D-Speaker）**：需要额外下载数百 MB~GB 级 PyTorch/ModelScope 权重，会大幅膨胀 V1.0 安装包且无 GPU 机器 CPU 占用超 15% 红线；保留说话人手改与持久化能力，本地重型声纹聚类模型与 FunASR/Ollama 全离线包统一归入 **M6（V1.x 离线增强）**；
- 不做 `.pdf` / `.txt` / 图片多模态解析与会议沉淀回知识库（归 M6 P2）；
- 不做 PyInstaller 最终 EXE 打包签名（留待 V1.0 Release Candidate 阶段）。

---

## 2. 并行协作与文件所有权防冲突

三个任务严格分目录，**零文件写冲突**：

| Issue | 角色 | 允许目录 | 禁止目录 | 依赖关系 |
|---|---|---|---|---|
| [M5-BE-001](issues/wave-5/M5-BE-001.md) | Backend | `backend/**` | `frontend/**`, `tools/**`, `e2e/**`, `.github/**` | 依赖 Contract 05（随本规划 PR 生效） |
| [M5-FE-001](issues/wave-5/M5-FE-001.md) | Frontend | `frontend/**` | `backend/**`, `tools/**`, `e2e/**`, `.github/**` | 依赖 Contract 05（可与 BE 并行） |
| [M5-QA-001](issues/wave-5/M5-QA-001.md) | QA | `tools/**`, `e2e/**`, `.github/workflows/ci.yml` | `backend/app/**`, `frontend/src/**` | M4 去 skip 可先行；M5 冒烟在 BE 合入后全量跑通 |

## 3. 验收与合并策略
- 3 个独立 Worktree 并发实现 → 独立只读 Reviewer 跨 PR 审查 → 按 **`M5-BE-001` → `M5-QA-001` → `M5-FE-001`** 顺序经全绿 CI 合入 `develop` → `W3` 本机 Windows 全量复测（含真实生成 7 块纪要 `.md`、术语抽取与跨会议全文搜索实测）并归档至 `planning/progress/`，完成后即可进入 V1.0 `RELEASE_CANDIDATE` 评估。
