# Wave 4（M4 人话解释、会中追问与置顶悬浮窗 —— 核心 MVP）收尾集成审查报告

- **审查日期**：2026-11-21
- **审查对象**：`develop` HEAD `2ab582c`（已按序合入 PR `#18` / `#16` / `#17`）
- **审查结论**：**Wave 4 全部 3 项任务达成 DoD，全量 Linux CI（6/6）与 Windows 本机跨进程复测（159 BE + 72 FE + 18 E2E + PRD 场景 B 全链实测）全部通过；Meeting Copilot 核心 MVP 里程碑正式达成！允许收口，不自动启动 Wave 5、不发布 `main`**

---

## 1. 已合入 PR 与提交核对

| Issue | PR | Merge Commit | 角色与范围 | 审查与质量结论 |
|---|---|---|---|---|
| `M4-BE-001` | `#18` | `2dcf85e` | Backend（`backend/**`） | 0 Blocking / 0 High；语义分段器、RAG 四块流式解释、空库反幻觉、2 路并发/>3 段合并、超时切备用模型重试、会中追问与 SQLite v4 全部落地，零跨 domain 导入 |
| `M4-QA-001` | `#16` | `d0736d7` | QA（`e2e/`, `ci.yml`） | 0 Blocking / 0 High；收紧 M3 冒烟移除 404 skip，新增 M4 MVP 4 组跨进程冒烟，全套 18/18 一次全绿 |
| `M4-FE-001` | `#17` | `2ab582c` | Frontend（`frontend/**`） | 0 Blocking / 0 High；点亮三栏会议页（中栏四块解释卡片 + 右栏追问对话/PRD 高亮抽屉 + 顶部知识库多选器 + Electron 无边框置顶半透明悬浮窗 `Ctrl+Shift+M`） |

---

## 2. 自动化验证证据（精确命令与结果）

### 2.1 GitHub Actions `develop` Push 全量验收 CI（Linux）
- **Run**：https://github.com/nieshengkang/meeting-copilot/actions/runs/44888877363（HEAD `2ab582c`）
- **结果**：**6/6 全部 SUCCESS**：
  - `inventory`: **success** (5s)
  - `architecture-gate`: **success** (7s)
  - `governance-check`: **success** (5s)
  - `frontend`: **success** (36s)
  - `backend`: **success** (44s)
  - `contract-smoke`: **success** (50s — 真实运行 M1+M2+M3+M4 共 18 项跨进程冒烟，0 skipped)

### 2.2 本机 Windows 11 全量复测（`Python 3.13.14` / `Node v22.23.2`）
1. **架构门禁正反例测试**：`python -m unittest discover -s tools -p "test_*.py" -v`
   - **PASS**：`Ran 10 tests in 1.149s — OK`
2. **静态架构红线全仓扫描**：`python tools/check-architecture.py`
   - **PASS**：5 条规则全执行，**0 skipped，0 violations**（`NO_WILDCARD_BIND` 51 文件、`NO_CROSS_DOMAIN_IMPORT` 17 文件、`NO_API_DIRECT_SQLITE` 10 文件、`NO_PROVIDER_IMPORT_API` 8 文件、`NO_RENDERER_NODE_IMPORT` 31 文件）
3. **后端单测与集成测试**：`.\backend\.venv\Scripts\pytest.exe backend/tests -q`
   - **PASS**：**`159 passed, 1 warning in 20.92s`**（原 139 条 M1~M3 + 新增 20 条 M4）
4. **跨进程契约冒烟测试（M1 + M2 + M3 + M4 全量）**：`.\backend\.venv\Scripts\pytest.exe e2e/ -v`
   - **PASS**：**`18 passed in 25.70s`**（M1 5 + M2 5 + M3 4 + M4 4 全部真实子进程执行，0 skipped）
5. **前端类型检查、单测与构建**：`npm run typecheck` + `npm test` + `npm run build`
   - **PASS**：TS 零错误、Vitest **`72/72 passed`**（16 文件，原 61 + 新增 11）、Vite 渲染层 + Electron 主进程编译通过
6. **编译后 Electron `BackendManager` ↔ 真实 Python 后端 + PRD 场景 B 端到端 MVP 联调**：
   - 上传真实 `docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md` 至默认知识库 → `201`，切片 `chunks=37`；
   - 回放 PRD 场景 B 发言 *「这次积分过期改成滚动12个月，和V2的自然年清零不一样，商城那边抵扣口径不变。」* → `202`（`meeting_id=mtg_d600d767ae0b`）；
   - 自动分段并产出四块 RAG 人话解释 → `status=done`，`citations=5`，**Top-1 出处精准命中** `会议需求评审助手（Meeting Copilot）PRD › 3. 用户与场景 › 3.2 核心场景`，`is_mock=true`；
   - 发起会中追问 *「和老逻辑有啥区别？对开发意味着什么？」*（`selected_text="滚动12个月"`）→ `202`（`ask_id=ask_7e2dcf70f222`），持久化 `status=done`，附带 `citations=5`；
   - 退出优雅清理，零孤儿进程与临时文件残留。

---

## 3. Anti-Fake 诚实边界与未验收项

| 类别 | 当前状态 | 说明 |
|---|---|---|
| 空库反幻觉 / 寒暄过滤 / 4 块流式解释 / `concise` 裁剪 / 2 路并发与 >3 段合并 / 追问流 | **已全量实测通过** | Linux CI + Windows 本机双重验证（18/18 E2E + 159 BE + 72 FE） |
| 默认 LLM & Embedding | **Mock Provider（`is_mock=true`）** | 前端醒目展示 `MockModeBadge`，不冒充真实云端模型 |
| 真实付费云端 LLM / Embedding / 腾讯云 ASR 联调 | **NOT_EXECUTED** | 需人工在设置页填入真实 API Key 后实测 |
| Electron 桌面主窗口 & 置顶悬浮窗真机目视点按 | **待人工本机启动体验** | 主目录 `develop` 已构建就绪，可随时运行 `npm run start` 体验 |

## 4. Wave 5（M5 V1.0 收官）顺手收口备忘（来自 Wave 4 Reviewer Medium 项）

1. `FloatingOverlayView.tsx` 顶栏补充 CSS `-webkit-app-region: drag`（按钮 `no-drag`）支持无边框悬浮窗直接拖拽；
2. `meetingStore.ts` 的 `handleWsError` 在收到带 `segment_id`/`ask_id` 的错误帧时同步置为 `failed`；
3. `e2e/test_m4_mvp_explain_ask_smoke.py` 移除 404 skip 保护收紧为强制无 skip 护栏；
4. Wave 5（M5 V1.0 增强）：会后一键纪要与 `.md` 导出、历史会议列表/回看/跨会议全文搜索、术语表自动抽取与 ASR 热词同步、费用估算。
