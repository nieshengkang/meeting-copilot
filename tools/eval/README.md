# tools/eval — 检索评测基线（Wave 16 / M16-QA-001）

离线评测知识库检索质量的工具：把 `fixtures/` 下的**合成 PRD 语料**上传到隔离的临时数据目录，
逐条执行 `golden_set.jsonl` 里的问题，输出 recall@1/3/5、hit@1/3/5、MRR 与引用覆盖率。

> **Anti-Fake 边界**
> - `--embedding mock`（默认）使用 64 维 Mock Embedding（n-gram 哈希投影，**只有字面重合信号、没有语义**）。
>   它的用途是验证 LanceDB + BM25 + RRF 的接线与 BM25 贡献，**不能代表真实检索质量**。
> - `--embedding openai` 需要操作者显式提供 OpenAI 兼容端点；缺少环境变量时直接报错退出（退出码 2），
>   **绝不静默回退到 Mock**。
> - 本工具是离线评测脚本，**不是产品内指标看板**（PRD §10 的五项指标仍按 19 号裁决不做）。

## 目录

```text
tools/eval/
├── retrieval_eval.py     # 评测主脚本（指标与校验为纯标准库，可被 unittest 直接导入）
├── golden_set.jsonl      # 52 条问答：single_hop 32 / multi_hop 8 / no_hit 12（短问句 6 / 转写风格 6）
├── fixtures/             # 14 份合成 PRD（多版本、表格、H1/H2/H3 层级），全部虚构
├── README.md
└── out/                  # 生成的 report.json / report.md（已被 .gitignore 忽略）
```

单元测试在 `tools/test_retrieval_eval.py`（并入 `python -m unittest discover -s tools -p "test_*.py"`），
跨进程冒烟在 `e2e/test_wave16_retrieval_eval_smoke.py`。

## 快速开始

```powershell
# 1) 只校验 golden set 与 fixtures 是否一致（不启动后端、不联网，秒级）
python tools/eval/retrieval_eval.py --validate-only

# 2) Mock 基线（CI 使用）：真实 FastAPI 应用 + 临时数据目录，输出 JSON + Markdown
python tools/eval/retrieval_eval.py --embedding mock --out-dir tools/eval/out

# 3) 真实 Embedding 基线（需要操作者提供端点与 Key；Key 不会写入报告或日志）
$env:MC_EVAL_EMBEDDING_BASE_URL = "https://<your-endpoint>/v1"
$env:MC_EVAL_EMBEDDING_MODEL = "<embedding-model>"
$env:MC_EVAL_EMBEDDING_API_KEY = "<key>"
python tools/eval/retrieval_eval.py --embedding openai --out-dir tools/eval/out
```

常用参数：`--top-k`（1~20，默认 5）、`--data-dir`（复用指定数据目录，不会被删除）、`--keep-data`（保留临时目录）、
`--min-explain-hit-rate5 <阈值>`（可选门禁：explain 视图 hit@5 低于阈值时退出码 3）。

退出码：`0` 成功；`1` 运行时错误；`2` 配置 / golden set 校验错误；`3` 未达到 `--min-explain-hit-rate5`。

## 指标定义

命中判定：命中片段的 `doc_name` 与期望文档一致，且 `heading_path` 等于期望章节或位于其子章节
（`A › B` 匹配 `A › B › C`，不匹配 `A › B2`）。

| 指标 | 含义 | 统计范围 |
|---|---|---|
| `recall@k` | 期望目标中出现在前 k 名的比例（多跳按目标逐个计） | 仅可回答类 |
| `hit_rate@k` | 前 k 名中至少命中 1 个期望目标的问题比例 | 仅可回答类 |
| `MRR` | 首个命中排名的倒数的平均值 | 仅可回答类 |
| `引用覆盖率` | 等于 explain 视图的 `hit_rate@5`：解释卡片能拿到至少 1 条正确出处的比例 | 仅可回答类 |
| `no_hit.explain_leak_rate` | 无命中类里 explain 视图仍有「有效命中」的比例（诊断项） | 仅无命中类 |
| `no_hit.lexical_leak_count` / `vector_only_leak_count` | 泄漏样本中经词法分支 / 仅经向量分支通过的条数 | 仅无命中类 |
| `no_hit.by_style` | 同一组诊断按 `short`（短问句）与 `transcript`（转写风格长句）拆分 | 仅无命中类 |
| `version_hit@1` | top1 命中的（文档族, 版本）与期望一致的问题比例（OD-038） | 仅可回答类 |

两个视图：

- **raw**：`POST /api/v1/kb/search` 返回的 top-k 原样；
- **explain**：按解释链路的「有效命中」规则（CCR-016 / Contract 04 §1.2，单一事实来源为
  `backend/app/domain/kb/relevance.py`：向量得分 ≥ 0.28，**或** 查询实词命中 ≥ max(2, ceil(0.25 × 实词数)) 且 BM25 ≥ 候选最高分的 0.35 倍）
  过滤后的结果——**这才是解释卡片实际喂给大模型的片段集合**，是产品有效口径。

`no_hit` 类**不计入** recall / MRR / 引用覆盖率的分母，只在「无命中类」小节单独报告，并按 `style` 拆分。

## 如何新增样本

1. **加语料**：在 `fixtures/` 新建 `<主题>-PRD-V<版本>.md`，首行 `# <标题>`，正文用 `##` / `###` 分层；
   首段保留「合成语料」标记行。**禁止放入任何真实公司文档。**
2. **加问题**：在 `golden_set.jsonl` 追加一行：
   ```json
   {"id": "S33", "type": "single_hop", "query": "……？", "expected": [{"doc": "主题-PRD-V1.0.md", "heading_path": "标题 › 2. 规则 › 2.1 细则"}], "note": "可选"}
   ```
   - `type`：`single_hop`（恰好 1 个期望）、`multi_hop`（≥ 2 个期望）、`no_hit`（`expected` 必须为空）；
   - `style`（可选，默认 `short`）：`short` 短问句 / `transcript` 转写风格长句（多句、口语、80~150 字）。
     解释链路的真实输入是整段转写，因此 `no_hit` 类同时覆盖两种风格，并在报告里分列泄漏率；
   - `heading_path` 必须是**完整路径**（含 H1 标题），可用 `python tools/eval/retrieval_eval.py --validate-only` 校验。
3. **校验**：`python tools/eval/retrieval_eval.py --validate-only`（或直接跑单元测试），确认无 `heading_path not found`。
4. **重跑基线**并把 `report.md` 归档到 `planning/progress/<date>/wave-16-retrieval-eval/`。

## 如何解读

- Mock 基线只说明「接线没坏 + BM25 能命中多少」。向量侧在 Mock 下是 n-gram 哈希投影，
  指标波动不代表语义召回变化。
- 真实基线要在同一份语料、同一 `top_k` 下对比；换 Embedding 模型必须重跑并标注 provider / 模型 / 日期 / 样本数。
- 单跳看 `recall@1`（首条出处是否正确），多跳看 `recall@5`（两个目标能否同时进入 top-5）。
- `no_hit.explain_leak_rate` 偏高说明「无命中」问题被误判为有出处。词法门槛（实词命中 ≥ max(2, ceil(0.25 × 实词数)) 且得分比 ≥ 0.35）
  对**短问句**与**转写风格长句**（`style=transcript`）的词法泄漏均已归零（CCR-017）；剩余泄漏全部来自向量分支（`vector_score ≥ 0.28`），
  是否消失取决于真实 Embedding 下的 `θ_v` 标定（`M17-QA-003`）。可回答类同时覆盖短问句与转写风格长句（`A01`~`A06`），用于守住长查询下词法门槛的召回。
- 报告中的检索延迟（均值 / P95）仅作参考，Mock Embedding 不含网络耗时。

## CI

`.github/workflows/ci.yml` 中的 `retrieval-eval-mock` 是**非阻断 job**（`continue-on-error: true`）：
失败只会在 Job Summary 里告警，不阻塞合并与发布；报告作为 artifact 上传（`retrieval-eval-mock-report`）。
