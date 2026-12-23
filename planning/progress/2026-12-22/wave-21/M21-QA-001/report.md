# M21-QA-001 检索误命中评测与阈值标定 — 基线复跑记录（2026-12-22）

- 任务卡：[M21-QA-001](../../../issues/wave-21/M21-QA-001.md) · P1 · 工作组 F
- 基线：`develop@f337d8e` · 复跑日期 2026-12-22
- 边界：**MOCK 基线（mock-embed）仅为回归；不代表真实检索质量，不用于改生产阈值**

## 复跑命令

```powershell
python tools/eval/retrieval_eval.py --validate-only
python tools/eval/retrieval_eval.py --embedding mock --out-dir <tmp>/mc-wave21-eval-baseline-20261222-133847
```

- `--validate-only`：EXIT 0，golden set OK：58 queries（single_hop 37 / multi_hop 9 / no_hit 12）
- `--embedding mock`：EXIT 0，14 docs / 100 chunks

## 基线数值（原 58 题，Mock）

| 视图 | 样本数 | recall@1 | recall@3 | recall@5 | MRR | 引用覆盖率 |
|---|---:|---:|---:|---:|---:|---:|
| raw | 46 | 0.761 | 0.935 | 0.967 | 0.899 | 1.000 |
| explain | 46 | 0.761 | 0.935 | 0.967 | 0.899 | 1.000 |

- 无命中 12 条：explain 视图误命中 10 条（leak_rate=0.8333）；词法 0 / 仅向量 10；short 6 条中 4 条（0.6667）、transcript 6 条中 6 条（1.0）。
- 版本首位率（OD-038）：raw 46 = 0.935，explain 46 = 0.935。
- 检索延迟均值 124.55 ms，P95 131 ms（Mock）。
- 完整报告：`report.md` / `report.json`（本目录）。

## 判定

- 与总计划 §4 的已知基线一致（可回答类 Recall@5 0.967、MRR 0.899、12 无答案 10 误命中、长转写 6/6）。
- 无答案误命中须单独列出，不得与可回答类合并。
- 真实模型阈值标定受条件限制：`NOT_EXECUTED`（待 QA-002 共享真实条件）。
