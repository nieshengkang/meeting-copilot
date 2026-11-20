# Wave 2 研发计划（对应里程碑 M2：本地知识库与混合检索）

- **状态**：`PLANNING_REVIEW`（等待人工 CTO 批准本规划 PR 及启动开发）
- **目标**：交付一个**真正可导入历史 `.docx`/`.md` PRD、保留章节路径与完整表格分块、基于 LanceDB + BM25 混合检索、可预览原文高亮片段、且具备检索测试页**的本地知识库闭环，为 Wave 4（M4 RAG 人话解释与出处跳转）打好数据底座。

---

## 1. 前置风险 `OD-001` 核验结果（已通过，零阻断）

2026-11-20 在本机 Windows 11 + `Python 3.13.14` 实测 `pip install --dry-run lancedb mammoth python-docx rank-bm25 jieba python-multipart`：
- **退出码 `0`（全部解析成功，无需 C++ 编译）**：
  - `lancedb-0.41.0`（`cp310-abi3-win_amd64.whl`）
  - `pyarrow-26.0.1`（`cp313-cp313-win_amd64.whl`）
  - `numpy-2.5.5`（`cp313-cp313-win_amd64.whl`）
  - `lxml-6.1.3`（`cp313-cp313-win_amd64.whl`）
  - `mammoth-1.13.0`、`python-docx-1.2.0`、`rank-bm25-0.2.2`、`python-multipart-0.0.34`、`jieba-0.42.1`（纯 Python）。
- 结论：**M2 依赖在当前 Python 3.13.14 下完全无阻断**；`OD-001` 仅保留 M3 音频依赖（`pyaudiowpatch`/`soxr`）观察。

---

## 2. 本波做什么 / 明确不做什么

### 本波承诺范围（In Scope）
1. **后端知识库与混合检索（`M2-BE-001`）**：
   - 严格实现 [02-Knowledge-Base-Contract-v0.1.md](../docs/04-api/02-Knowledge-Base-Contract-v0.1.md)；
   - 多知识库 CRUD（默认自动创建 `default` 知识库）+ 启用开关 + 一键重建索引（`reindex`）；
   - `.docx` / `.md` 解析器（保留标题层级、列表与完整 Markdown 表格，提取版本号）、分块器（300~800 字、50 字重叠、不切断表格、携带 `heading_path`）；
   - 同名文件冲突检测（`409 DOC_CONFLICT`）与「覆盖 / 作为新版本保留」策略；
   - `EmbeddingProvider.embed_texts()`（Mock 确定性 64 维归一化向量 `is_mock=true` + OpenAI 兼容真实远程 Embedding）；
   - LanceDB 向量存储 + `rank_bm25`（`jieba` 分词）RRF 混合检索 + 文档预览/重解析/启停/删除。
2. **前端知识库工作区与检索测试页（`M2-FE-001`）**：
   - 将左侧「知识库」占位页替换为完整工作区（双 Tab：**文档管理** + **检索测试**）；
   - 左侧/顶部多知识库切换、新建/重命名/启停/删除知识库、`needs_reindex` 提醒横幅与一键重建索引；
   - 拖拽或选择 `.docx`/`.md` 批量上传（前端前置格式与 50MB 校验、上传进度、同名冲突弹窗选「覆盖 / 保留新版本」）；
   - 文档列表（文件名、版本、块数、状态、导入时间、启停开关、预览抽屉[支持按块高亮]、重新解析、删除）；
   - **检索测试页**：输入查询问题（可选填会议主题/关键词）、选知识库与 Top-K、展示混合命中列表（综合/向量/BM25 得分 + `📎 文档名 › 章节`）且支持点击直接打开右侧原文抽屉并高亮对应分块；Mock Embedding 时醒目展示 `MockModeBadge`。
3. **架构门禁加固与 M2 端到端冒烟（`M2-QA-001`）**：
   - 关闭 Wave 1 Reviewer 提出的 2 项架构门禁加固：`NO_CROSS_DOMAIN_IMPORT` 覆盖 `domain/` 顶层平级模块互调；`NO_RENDERER_NODE_IMPORT` 增加拦截 `frontend/src` 相对路径反向导入 `../electron/**`；
   - 新增 `e2e/test_m2_kb_smoke.py`：拉起真实 Python 子进程，动态构造真实中文 `.md` 与 `.docx`（含多级标题与完整 Markdown/Word 表格），端到端验证上传、表格不被切断、同名 409 冲突→覆盖/保留新版本、混合检索命中与排序、预览高亮块、重建索引与删除清理；
   - 将 `e2e/test_m2_kb_smoke.py` 纳入 CI `contract-smoke` 并开启 `frontend` npm cache 提速。

### 本波明确不做（Out of Scope）
- 不做 `.pdf` / `.txt` / 图片多模态解析（PRD 标为 P2）；
- 不做 LLM 自动抽取术语表与 ASR 热词同步（归 M5）；
- 不做 Rerank 模型调用（M2 仅保留混合检索接口，Rerank 归后续优化）；
- 不做双路音频采集、腾讯云 ASR 与 RAG 人话解释（归 Wave 3 / Wave 4）。

---

## 3. 并行协作与文件所有权防冲突

三个任务严格分目录，**零文件写冲突**：

| Issue | 角色 | 允许目录 | 禁止目录 | 依赖关系 |
|---|---|---|---|---|
| [M2-BE-001](issues/wave-2/M2-BE-001.md) | Backend | `backend/**` | `frontend/**`, `tools/**`, `e2e/**`, `.github/**` | 依赖 Contract 02（随本规划 PR 生效） |
| [M2-FE-001](issues/wave-2/M2-FE-001.md) | Frontend | `frontend/**` | `backend/**`, `tools/**`, `e2e/**`, `.github/**` | 依赖 Contract 02（可与 BE 并行） |
| [M2-QA-001](issues/wave-2/M2-QA-001.md) | QA | `tools/**`, `e2e/**`, `.github/workflows/ci.yml` | `backend/app/**`, `frontend/src/**` | 架构门禁加固可先行；M2 跨进程冒烟在 BE 合入后于 CI 与 W3 全量跑通 |

## 4. 验收与合并策略
- 沿用 Wave 1 已验证的成功节奏：3 个独立 Worktree 并发实现 → 独立只读 Reviewer 跨 PR 审查 → 按 **`M2-QA-001` → `M2-BE-001` → `M2-FE-001`** 顺序经新版全绿 CI 合入 `develop` → `W3` 本机 Windows 实测（含导入真实 `.docx`/`.md` 检索验收）并归档至 `planning/progress/`。
