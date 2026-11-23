# Wave 4 研发计划（对应里程碑 M4：语义分段、RAG 人话解释、会中追问与置顶悬浮窗 —— MVP 可用！）

- **状态**：`PLANNING_REVIEW`（等待人工 CTO 批准本规划 PR 及启动开发）
- **目标**：把前三个波次打好的底座（M1 骨架 + M2 知识库混合检索 + M3 实时转写流）全部串联起来，交付 **Meeting Copilot 的核心 MVP 闭环**：「发言转写 → 语义分段 → 检索历史 PRD → 四块大白话流式解释 → 点击 `📎 出处` 直达 PRD 原文高亮片段 → 选中术语/卡片随时追问 → 贴在腾讯会议旁边的半透明置顶悬浮窗」。

---

## 1. 本波做什么 / 明确不做什么

### 本波承诺范围（In Scope）
1. **后端语义分段、RAG 四块流式解释与追问引擎（`M4-BE-001`）**：
   - 严格实现 [04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md](../docs/04-api/04-Semantic-Explain-Ask-Overlay-Contract-v0.1.md)；
   - 语义分段器（`backend/app/domain/explain/segmenter.py`）：停顿 ≥ 2s / 累计 ≥ 150 字 / 说话人切换且 ≥ 30 字 / 累计 ≥ 45s / 手动 `explain_now` 立即切分；过滤 < 15 字寒暄与默认不解释「我」通道（`explain_self` 可配）；模拟回放结束自动 flush 待处理缓冲；
   - RAG 人话解释器（`explainer.py`）：联动 M2 混合检索 Top-5 + 最近 3 段上下文与滚动摘要，按 `standard`/`detailed`（四块：`🗣 他在说什么`、`🧩 业务逻辑`、`📚 和以往需求的关系`、`❓ 你可以问`）或 `concise`（仅 `talk` + `questions`）流式推送 `segment.created` → `explain.delta` → `explain.done`；
   - **反幻觉铁律**：知识库无命中或为空时，`relation` 强制输出「知识库中未找到相关内容」，`citations` 为 `[]`，绝不编造；有命中时输出结构化 `citations[]`；
   - **并发背压与超时降级**：最多 2 路并发流式解释，积压 > 3 段自动合并为 `is_merged: true`（「合并解释」）；>15s 超时自动切 `fallback_profile_id` 重试；
   - 会中追问引擎（`asker.py`）：结合选中文本、所在段、滚动摘要与知识库检索，流式推送 `ask.delta` → `ask.done`（带 `citations[]`）；
   - SQLite Schema v4（`segments` / `explanations` / `meeting_qas`）与点赞点踩反馈、重新生成、追问 REST 接口；
   - 严格通过 `main.py` 回调/依赖注入连接 `realtime` ↔ `explain` ↔ `kb`，保证 `domain/explain` 零跨 domain 导入。
2. **前端人话解释卡片流、出处抽屉联动、会中追问与置顶悬浮窗（`M4-FE-001`）**：
   - 填满 `MeetingPage.tsx` 三栏布局的中栏与右栏（消除 M4 占位壳），并顺手收口 Wave 3 Reviewer 提出的 2 项优化（顶部控制条**关联知识库多选器** + `hydratedMeetingId` 历史恢复守卫）：
     - **中栏（人话解释卡片流）**：实时渲染 `segment.created`、`explain.delta` 流式增量与 `explain.done` 定稿卡片；展示四块结构（简洁档位自动只显示两块）、「合并解释」徽标、`MockModeBadge`、可点击的 `📎 文档名 › 章节` 出处胶囊，以及卡片操作栏（👍/👎 反馈、一键复制、重新生成、对该段追问、展开对应转写原文）与「立即解释当前段」按钮；
     - **右栏 & 原文高亮联动**：支持在「💬 追问对话」与「📎 PRD 原文预览」间切换；在解释卡片或追问回答中点击任一 `📎 出处`，自动拉取该文档并在右侧抽屉打开、滚动定位且高亮对应 `chunk_id`；
     - **会中追问体验**：支持在转写或解释中选中文本点「追问」、点卡片「追问」按钮、或使用底部常驻输入框（含 `Ctrl+Shift+Q` 快捷键与 3 个预置快捷问题胶囊：「举个例子」「和老逻辑有啥区别」「对开发 / 测试意味着什么」），流式展示回答与出处；
     - **置顶悬浮窗（Electron 主进程 + Preload + `?window=floating` 视图）**：无边框置顶迷你窗，支持透明度 `50%~100%` 调节、「仅看解释（默认）/ 转写+解释」模式切换、开始/暂停与详略档位快捷切换、一键回到主窗口，以及 `Ctrl+Shift+M` 快捷键切换。
3. **M3 冒烟护栏收紧与 M4 MVP 全链路跨进程冒烟套件（`M4-QA-001`）**：
   - 收紧 `e2e/test_m3_realtime_smoke.py`（移除 `/api/v1/audio/devices == 404` 的 `pytest.skip`，强制断言 M3 路由在线）；
   - 新增 `e2e/test_m4_mvp_explain_ask_smoke.py`：拉起真实 Python 后端子进程，端到端跑通**完整 MVP 核心场景**（先测试空知识库下反幻觉输出「知识库中未找到相关内容」且 `citations=[]` → 上传真实积分 PRD `.md` 到知识库 → 回放「滚动 12 个月 vs V2 自然年清零」会议剧本 → 实时收到 `segment.created` → `explain.delta` → `explain.done` 四块解释且 `citations` 非空可定位 `chunk_id` → 验证寒暄过滤与 `concise` 档位裁剪 → 验证积压 >3 段自动合并 `is_merged=true` → 验证 `PATCH feedback` 与 `POST regenerate` → 发起 `POST /api/v1/meetings/{id}/ask` 追问并收到带出处的 `ask.delta`/`ask.done`）。

### 本波明确不做（Out of Scope）
- 不做会后一键纪要生成与 `.md` 导出、历史会议列表与跨会议全文检索、术语表自动抽取与热词同步、远端多人声纹聚类、费用统计（归 Wave 5 / M5 v1.0 收官波次）；
- 不做 FunASR + Ollama 全离线包与 PDF/图片多模态（归 M6 v1.x）。

---

## 2. 并行协作与文件所有权防冲突

三个任务严格分目录，**零文件写冲突**：

| Issue | 角色 | 允许目录 | 禁止目录 | 依赖关系 |
|---|---|---|---|---|
| [M4-BE-001](issues/wave-4/M4-BE-001.md) | Backend | `backend/**` | `frontend/**`, `tools/**`, `e2e/**`, `.github/**` | 依赖 Contract 04（随本规划 PR 生效） |
| [M4-FE-001](issues/wave-4/M4-FE-001.md) | Frontend | `frontend/**` | `backend/**`, `tools/**`, `e2e/**`, `.github/**` | 依赖 Contract 04（可与 BE 并行） |
| [M4-QA-001](issues/wave-4/M4-QA-001.md) | QA | `tools/**`, `e2e/**`, `.github/workflows/ci.yml` | `backend/app/**`, `frontend/src/**` | M3 去 skip 可先行；M4 全链冒烟在 BE 合入后全量跑通 |

## 3. 验收与合并策略
- 3 个独立 Worktree 并发实现 → 独立只读 Reviewer 跨 PR 审查 → 按 **`M4-QA-001` → `M4-BE-001` → `M4-FE-001`** 顺序经全绿 CI 合入 `develop` → `W3` 本机 Windows 实测完整 MVP 主链路（导入真实 PRD → 模拟会议发言 → 实时生成带 PRD 出处的四块人话解释 → 发起追问）并归档至 `planning/progress/`。
