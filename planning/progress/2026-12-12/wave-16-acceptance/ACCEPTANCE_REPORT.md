# Wave 16 验收报告（2026-12-12）

- **范围**：`M16-BE-001` / `M16-BE-002` / `M16-FE-001` / `M16-BE-003` / `M16-QA-001` / `M16-QA-002`
- **分支 / worktree**：`feat/wave-16-streaming-export-eval` @ `F:\chongwu\wt-wave-16`（基于 `26c6307` = `origin/develop`）；**已按分层提交推送并开 PR #99**
- **裁决与契约**：`CCR-009` / `CCR-010` 已获批；[20 号增量裁决](../../docs/01-prd/20-Wave16-转写与纪要多格式导出增量裁决-v1.0.md) 已落盘；Contract 04（§1.2 / §4.2 / §6）与 Contract 05（§3.1 / §3.2 / §3.5 / §4）已修订；`CCR-011 ~ CCR-014` 仍为草案
- **Schema / 依赖**：`SCHEMA_VERSION = 6` 不变；零新增第三方依赖

---

## 1. 全量门禁（2026-12-12，本机实测，Python 3.13.14 / Node 22）

| 检查 | 命令 | 结果 |
|---|---|---|
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规** |
| 门禁与评测单测 | `python -m unittest discover -s tools -p "test_*.py"` | **38 tests OK**（门禁自测 10 + 检索评测 28） |
| 后端 | `pytest backend/tests -q` | **293 passed**（基线 274 + 本波 19） |
| 契约冒烟 | `pytest e2e -q -rs` | **30 passed，0 skip**（基线 27 + 导出 1 + 评测 2） |
| 前端类型 | `npm --prefix frontend run typecheck` | **PASS** |
| 前端单测 | `npm --prefix frontend test` | **48 files / 219 passed，0 failed** |
| 前端构建 | `npm --prefix frontend run build` | **PASS** |
| PyInstaller 冻结冒烟 | `scripts/smoke_frozen_backend.py` | `NOT_EXECUTED`（零新增依赖；留待发布前） |

## 2. 逐 Issue 结论

| Issue | 结论 | 证据 |
|---|---|---|
| `M16-BE-001` 真流式解释 + 空闲超时 | `DONE`，AC-1 ~ AC-6 满足 | [M16-BE-001_REPORT.md](../wave-16-streaming-explain/M16-BE-001_REPORT.md) |
| `M16-BE-002` 转写 / 纪要多格式导出 | `DONE` | [M16-BE-002_REPORT.md](../wave-16-export/M16-BE-002_REPORT.md) |
| `M16-FE-001` 导出菜单 + 本地 PDF | `DONE`（桌面真机 PDF 未验） | [M16-FE-001_REPORT.md](../wave-16-export/M16-FE-001_REPORT.md) |
| `M16-BE-003` 静音门控 Spike | `DONE`（结论：有条件推进） | [SPIKE_REPORT.md](../wave-16-vad-gating/SPIKE_REPORT.md) |
| `M16-QA-001` 检索评测基线 | `DONE`（AC-3 真实 Embedding 基线 `NOT_EXECUTED`） | [M16-QA-001_REPORT.md](../wave-16-retrieval-eval/M16-QA-001_REPORT.md) |
| `M16-QA-002` 全量门禁与归档 | `DONE`（本报告） | — |

## 3. Mock / Real 边界（Anti-Fake）

- **REAL**：真实 FastAPI 应用与跨进程 Python 子进程、真实 SQLite + LanceDB + jieba / BM25 + RRF、真实上传 / 分块 / 检索 / 导出渲染、真实 Electron 主进程代码路径（单测 mock `electron` / `fs`）。
- **MOCK**：LLM（解释 / 追问 / 纪要）、64 维 Embedding、ASR（回放 / Mock）；解释流式时序用测试内非 Mock LLM 替身（固定间隔吐 token）。
- **NOT_EXECUTED**：真实云端 LLM / Embedding / ASR Key；真实 Windows 声卡；Electron 桌面真机（导出 PDF、悬浮窗流式 UI）；PyInstaller 冻结与 NSIS 打包；docx / html / srt / vtt 人工目检。

## 4. 关键发现（未改代码，供后续裁决）

1. **无命中类泄漏**：解释链路过滤为 `bm25_score > 0 或 vector_score >= 0.28`，jieba 搜索模式分词下几乎任何中文问题都会命中常用词，「知识库中未找到相关内容」这条铁律在知识库非空时很少被触发。阈值口径调整需裁决 / CCR。
2. **版本混淆是检索首要失分项**：多版本同名章节互相抢占（评测中 4 条样本期望版本排第 2），可作为「版本感知检索」的回归指标。
3. **腾讯 ASR 重连缺陷**：重连后引擎时间归零而代码无锚点，时间戳会回退到 0（与门控无关的既有缺陷，建议单独 Issue）。
4. **静音门控不能直接实现**：Spike 证明不做时间映射时一小时后时间戳错 13~42 分钟；需先做独立「时间映射」Issue（建议 `M17-BE-001`），`CCR-011` 正式条款暂不提。

## 5. 遗留与风险

1. 真流式下主模型中途失败 → 备用模型重试时，卡片会短暂出现重复文本，`explain.done` 后纠正；当前无 reset 事件（可前端启发式或新增 `explain.reset`，需 CCR）。
2. 无命中时 `relation` 的临时增量可能与终稿不同（终稿强制为无命中文案），以 `done` 为准（CCR-009 已明确）。
3. 标记模式下 `explain.delta` 接近 token 粒度，WS 事件量上升；真实桌面 UI 未验证。
4. 导出：docx / html 仅覆盖 Markdown 常用子集；退化行（`end <= start`）以 `+1ms` 兜底；校验顺序 400 先于 404，缺 `format` 为 422。
5. 前端：转写 `channel` 过滤未在 UI 暴露；PDF 打印参数与 Windows 保留设备名未真机核验。
6. 评测：真实 Embedding 基线待在有 Key 的环境补跑（`MC_EVAL_EMBEDDING_*`）。
7. worktree 的 `frontend/node_modules` 是指向主工作区的目录联接（未跟踪，删除 worktree 前先 `cmd /c rmdir frontend\node_modules`）。

## 6. 回滚

- 全部提交可整体或按 Issue revert；无 Schema / 数据迁移。
- 放弃本波：revert PR #99 的合并提交即可。

## 7. 发布前待办

- 桌面真机：导出 PDF / docx / html / srt / vtt 人工核验并截图归档；
- 真实云端 LLM 首 token 延迟实测（验证 PRD G1）；
- 真实 Embedding 评测基线；
- PyInstaller 冻结冒烟 11 项 + NSIS 打包 + SHA256；
- 独立 Reviewer 审查 → 人工 CTO 批准合入 `develop`。
- 跟进 Issue `M16-FE-002`（流式失败态与重试复位）：AC-3 / AC-4 为纯前端改动、不依赖 CCR，可先行；AC-1 / AC-2 待 CCR。

## 8. 独立 Reviewer 审查（2026-12-12，PR #99）

- **首轮结论**：无 Blocking；「修改后复审」。复审范围为本节所列修复。
- **复审结论（2026-12-12）**：`建议合并`；H1 / H2 / M1 / M2 / M4 关闭，H3 由 `M16-FE-002` 承接。复审另指出 `done` 路径残留（模型在无命中文案后追加编造尾巴会被整段保留），已改为无命中时终稿无条件等于权威文案并补回归用例（后端 293 passed）。
- **已修复**：
  - H1：标记扣留改为大小写不敏感（`explainer.py`），新增 Title Case 跨 token 回归用例；
  - H2：无命中时不推送 `relation` 模型原文增量，改为进入 `relation` 时直接推送一次权威无命中文案；更新两条回归断言与 Contract 04 §4.2；
  - H3（文档）：更正 `M16-BE-001_REPORT.md` §6.6 措辞；前端失败态与重试复位登记为跟进 Issue `M16-FE-002`（需 CCR）；
  - M1：纪要 / 转写导出渲染移出事件循环（`asyncio.to_thread`）；
  - M2：Contract 04 §1.2 措辞与实现对齐；M3：计划 / 验收报告 / `WORK_STATE` / 07-testing 台账一致性修正；M4：`M16-QA-001` Allowed Modules 补记 `tools/test_retrieval_eval.py`。
- **记录后续（未改代码）**：
  - M5：PDF 打印窗口加专用 partition + `onBeforeRequest` 仅放行 `file:`（当前后端 HTML 全转义，实际不可达）；
  - M6：真实 provider 缺区块时用 Mock 模板补齐且 `is_mock=false`，建议在 `done` / 落库标记兜底区块；
  - M7：单段最坏耗时约 120 秒（主、备各 60 秒总兜底），建议设单段整体预算或补用例；
  - Low：缺 `format` 返回 422（已披露）；转写 `channel` 过滤未在 UI 暴露；Windows 保留设备名未特判；「自包含」断言会把正文中的合法网址误判为外链；导出菜单触发器无可见 Tooltip。
