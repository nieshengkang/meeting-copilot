# Wave 7 研发计划（会议知识库作用域 / RAG 流式跟随 / 版本化产品导览）

- **状态**：`IN_PROGRESS`（2026-11-24 人工 CTO 已批准启动 Wave 7 与 CCR-001，正在专题分支 `feat/wave-7-kb-scope-scroll-onboarding` 执行）
- **基线版本**：`v1.1.5`（`develop` / `main` 已包含 PR #50 设置跨电脑导入导出与 PR #51 发布收尾）
- **上位裁决**：[11-Wave7-增量裁决-v1.0.md](../docs/01-prd/11-Wave7-增量裁决-v1.0.md)（2026-11-24 人工 CTO 批准）
- **目标**：解决「会中新增知识库不生效」的真实缺陷，补齐 RAG 流式输出的可持续阅读体验，并交付可版本化重看的产品导览/操作手册。

---

## 1. 本波做什么 / 明确不做什么

### In Scope

1. **会议知识库作用域**
   - 新会议优先恢复上次使用的知识库组合；首次安装默认选择 `default`（若启用），否则第一个启用库，否则空数组。
   - 会中勾选/取消知识库后，更新当前会议持久化作用域；后续解释与追问使用新作用域。
   - 允许空数组（全部启用库）；不新增开始会议拦截。
   - 默认知识库允许停用；全部停用时允许开始并提示。
2. **RAG 流式跟随滚动**
   - 解释卡片与会中追问回答支持「新卡片对齐标题、当前区块跟随底部、区块切换对齐标题」。
   - 用户上滑暂停跟随并显示「回到最新」；流式结束停止跟随；多路并发只跟随最新活跃一段。
3. **产品导览 / 操作手册**
   - 首次安装 + 每次应用版本更新后的首次启动自动展示一次。
   - 实际截图 + 编号标注的 6 页轮播，支持上一步/下一步/跳过/完成。
   - 帮助中心可随时重看；同一版本完成后不再自动弹出。

### Out of Scope

- 不实施「无知识库不能开始会议」；保留 v1.0 PRD §5.5 空知识库正常解释行为。
- 不强制回放会议选择知识库；回放保持现状。
- 不禁止停用默认知识库，不新增开始守卫或 `KB_SCOPE_REQUIRED`。
- 不做按登录角色区分导览；V1 无账号/角色体系。
- 不做实时 DOM 高亮热点；首版只做静态截图 + 编号标注。
- 不做 ASR 热词会中热更新；新知识库术语从下一场会议生效。
- 不做会议沉淀回知识库、离线声纹聚类、PDF 解析等 M6/M7 其他能力。

---

## 2. 任务拆分与文件所有权

| Issue | 角色 | 优先级 | 允许目录 | 依赖 | 交付物 |
|---|---|---|---|---|---|
| [M7-BE-001](issues/wave-7/M7-BE-001.md) | Backend | P0 | `backend/**` | `CCR-001` 批准 | 会中知识库作用域更新 API、仓储、校验与测试 |
| [M7-FE-001](issues/wave-7/M7-FE-001.md) | Frontend | P0 | `frontend/**` | `CCR-001` / `M7-BE-001` 契约 | 上次使用恢复、已有会议权威作用域、会中同步与回滚 |
| [M7-FE-002](issues/wave-7/M7-FE-002.md) | Frontend | P1 | `frontend/**` | 无（可并行） | 解释与追问的流式跟随滚动 hook 与交互 |
| [M7-FE-003](issues/wave-7/M7-FE-003.md) | Frontend | P1 | `frontend/**` | 无（可并行） | 版本化产品导览、帮助中心入口、截图资产与清单 |
| [M7-QA-001](issues/wave-7/M7-QA-001.md) | QA | P0 | `e2e/**`、`tools/**`、`.github/workflows/**`、`planning/progress/**` | BE/FE 全部完成 | 会中切库、流式跟随、版本化导览的 E2E/证据归档 |

### 共享文件冲突控制

- `WORK_STATE.md`、`planning/ISSUE_CATALOG.csv`、`planning/WAVE_7_PLAN.md` 由主控 AI 统一维护，执行 Worker 不直接改。
- `docs/04-api/**` 仅由 CCR-001 批准后按契约变更流程更新；Backend/Frontend Worker 不得私自加字段。
- `docs/01-prd/11-Wave7-增量裁决-v1.0.md` 与 `docs/02-architecture/02-企业级UI设计规范-v1.1.md` 已由主控在 CTO 授权下更新；实现阶段不再由 Worker 改写。

---

## 3. 契约与数据结构影响

- **新增 REST**：`PUT /api/v1/meetings/{meeting_id}/kb-scope`，允许空数组，详见 [CCR-001](ccr/CCR-001-meeting-kb-scope-api.md)。
- **SQLite Schema**：无迁移。复用 `meetings.kb_ids_json`（`backend/app/storage/database.py:146`）。
- **WebSocket**：V1 不新增事件；会中作用域更新通过 REST 完成，解释/追问仍走既有 `explain.delta` / `ask.delta`。
- **配置开关**：不新增高风险开关；功能默认启用，无服务端监听/密钥变化。
- **UI 规范**：`docs/02-architecture/02-企业级UI设计规范-v1.1.md` 已补充版本化导览与流式跟随规范。

---

## 4. 执行顺序与门禁

```text
CTO 批准启动 Wave 7
  → CTO/架构审核 CCR-001
    → M7-BE-001 + M7-FE-001（契约先行，可并行）
      → M7-FE-002 / M7-FE-003（独立并行）
        → M7-QA-001（跨进程 E2E + 真机视觉/交互证据）
          → 独立 Reviewer → CTO 批准合入 develop
```

### 质量门禁

- 架构门禁：`python tools/check-architecture.py` 5/5，0 违规。
- 后端：`backend\.venv\Scripts\python.exe -m pytest backend\tests -q` 全绿。
- 前端：`npm --prefix frontend run typecheck`、`npm --prefix frontend test`、`npm --prefix frontend run build` 全绿。
- 跨进程：`backend\.venv\Scripts\python.exe -m pytest e2e -q` 全绿，0 skip。
- 新增/变更 API 必须有契约测试；前端必须有竞态、失败回滚与用户上滑暂停的回归测试。
- Mock / Replay 与真实 Windows 声卡、真实云端 Key 的边界必须在 PR 中明确披露。

### 人工审批门禁

1. 批准启动 Wave 7（本规划）。
2. 批准 CCR-001 契约变更。
3. 批准各 PR 合入 `develop`。
4. 批准发布 `main` 与安装包（单独授权，不与合入等价）。

---

## 5. 验收证据归档

实现完成后归档至：

```text
planning/progress/<YYYY-MM-DD>/wave-7-kb-scope-scroll-onboarding/
├── E2E-REPORT.md
├── VIS-ONBOARDING.md
└── screenshots/
```

必须写清：真实运行环境、哪些是 Mock/Replay、哪些是真实 Windows 桌面验证、哪些场景未覆盖。
