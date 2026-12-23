# M17-QA-003 真实云端模型验证摘要（2026-12-23）

- **端点**：`dashscope.aliyuncs.com`（OpenAI 兼容模式 `/compatible-mode/v1`；密钥仅在单次子进程内存环境变量中使用，未写入任何文件、日志或报告，已执行前缀零命中扫描确认）
- **模型**：LLM = `qwen-plus` · Embedding = `text-embedding-v4`
- **范围**：**AC-2（真实 LLM TTFT + 标记服从度）** 与 **AC-3（真实 Embedding 58 问检索基线）** + **AC-4 中 `θ_v` 标定分析**；**未**执行 AC-1 人工目检/桌面 PDF 与 AC-4 腾讯 ASR 真机时间语义；**未**修改业务代码或阈值常量（`VECTOR_THRESHOLD = 0.28` 仍保持现状，调整须另提 CCR）。

## 1. AC-2：真实 LLM 流式延迟与标记服从度（`qwen-plus`）

- 证据：[llm_latency_report.json](llm_latency_report.json)（`scripts/acceptance/llm_explain_latency_eval.py --samples 5`）
- 成功率：`5/5` · 标记服从率：`100%`（全部进入 `marked` 模式并输出 `talk / logic / relation / questions` 四区块）
- 首包 / 首区块 TTFT（对照 PRD G1 目标 `≤ 5,000 ms`）：
  - `ttft_raw`：`P50 = 2,427.4 ms` · `P90 = 5,361.8 ms`
  - `ttft_section`：`P50 = 2,514.3 ms` · `P90 = 5,447.8 ms`
  - 逐样本：`normal_1`（首次冷连接）`5,447.8 ms`，`normal_2 ~ normal_5` 为 `2,503.9 ~ 2,616.1 ms`
  - **结论**：热态稳定在 `~2.5s`（远低于 `5s`），但因首条冷连接拉高 `P90 = 5.45s`，按严格口径 `g1_p90_within_5s = false`
- 故意不按标记输出（`off_format_guard`）：`splitter_mode = "detect"`、`section_delta_count = 0`、`off_format_fallback_safe = true`（安全留待 legacy 兜底解析，无异常）。

## 2. AC-3：真实 Embedding 检索基线（`text-embedding-v4`，58 问）

- 证据：[report.md](retrieval-openai/report.md) · [report.json](retrieval-openai/report.json)（`tools/eval/retrieval_eval.py --embedding openai`，14 篇文档 / 100 分块）
- 可回答类（46 问，raw 与 explain 视图一致）：

| 指标 | Mock 基线 | 真实 `text-embedding-v4` |
| --- | ---: | ---: |
| `recall@1` | `0.761` | **`0.783`** |
| `recall@3` | `0.935` | **`0.978`** |
| `recall@5` | `0.967` | **`0.989`** |
| `MRR` | `0.899` | **`0.935`** |
| `引用覆盖率 (hit@5)` | `1.000` | **`1.000`** |
| `version_hit@1` (OD-038) | — | **`0.891`**（41/46，不一致 5 条均期望版本排第 2） |

- 检索延迟（含远端 Embedding 请求）：均值 `2,230.9 ms`、P95 `2,474 ms`。
- **无命中类（12 问，`θ_v = 0.28` 现值）**：泄漏 `12/12`（`short` 6/6、`transcript` 6/6），**全部为向量分支泄漏**（`report.md` 统计词法分支泄漏 `0/12`）。

## 3. AC-4（部分）：基于真实分数分布的 `θ_v` 标定扫描

- 46 条可回答样本的最低相关 `vector_score` 为 **`0.681`**（`S10`），最高为 **`0.921`**（`A03`）。
- 6 条 `short` 无命中样本的最高 `vector_score` 区间为 **`0.393 ~ 0.555`**（与可回答类存在明显分离带）。
- 6 条 `transcript` 无命中样本的最高 `vector_score` 区间为 **`0.549 ~ 0.719`**（其中 `N07/N08/N10` 实质提及结算/积分/风控/会员，属语料部分重合）。

| `θ_v` | `no_hit` 总泄漏 | `short` 泄漏 | `transcript` 泄漏 | 可回答 `hit@5` | `recall@5` | 若提高 `θ_v` 后词法单独泄漏 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `0.28`（现值） | `12/12 (100%)` | `6/6` | `6/6` | `46/46 (1.000)` | `0.989` | `1/12`（`N07`） |
| `0.55` | `6/12 (50%)` | `1/6` | `5/6` | `46/46 (1.000)` | `0.989` | `1/12` |
| **`0.58 ~ 0.65`** | **`3/12 (25%)`** | **`0/6`** | **`3/6`** | **`46/46 (1.000)`** | **`0.989`** | **`1/12`** |
| `0.72` | `1/12 (8%)` | `0/6` | `1/6` | `46/46 (1.000)` | `0.989` | `1/12` |

- **标定建议（供后续 CCR 决策）**：对于 `text-embedding-v4`，将 `θ_v` 由 `0.28` 调整至 **`0.58 ~ 0.62`**（折中点 `0.60`）可将短问句无命中泄漏归零（`6/6 → 0/6`）、总无命中泄漏降至 `3/12 (25%)`，同时保持 `hit@5 = 46/46 (1.000)` 与 `recall@5 = 0.989` 无损。但需注意 `N07` 在提高 `θ_v` 后仍会经词法分支放行（`1/12`），且换用其他 Embedding 模型时必须重跑标定。

## 4. 仍未执行（`NOT_EXECUTED`）

- AC-1：Word/浏览器/播放器人工目检 `export-samples/`（结构校验已过 6/6）与桌面端导出 PDF 截图；
- AC-4：腾讯 ASR 真机时间语义标定；
- 生产代码变更：`VECTOR_THRESHOLD` 暂未修改（须先走 CCR 批准）。
