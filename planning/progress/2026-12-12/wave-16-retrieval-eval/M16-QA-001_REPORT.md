# M16-QA-001 任务报告：检索评测基线（合成语料 + golden set + recall@k）

- **执行者**：QA Worker（`qa001`），2026-12-12
- **Worktree**：`F:\chongwu\wt-wave-16`（分支 `feat/wave-16-streaming-export-eval`，基于 `26c6307 = origin/develop`）
- **Issue**：[M16-QA-001](../../issues/wave-16/M16-QA-001.md)
- **状态**：`DONE`（AC-1 / AC-2 / AC-4 / AC-5 满足；**AC-3「真实 Embedding 基线」`NOT_EXECUTED`**——本机无云端 Embedding Key，按纪律未读取任何用户密钥）

---

## 1. 改动文件（仅 Issue 的 Allowed Modules）

| 文件 | 类型 | 说明 |
|---|---|---|
| `tools/eval/retrieval_eval.py` | 新增 | 评测主脚本：上传语料 → 逐条检索 → recall@1/3/5、hit@1/3/5、MRR、引用覆盖率、逐条明细（JSON + Markdown）；`--embedding mock\|openai`；指标与校验为纯标准库 |
| `tools/eval/golden_set.jsonl` | 新增 | 46 条问答：`single_hop` 32 / `multi_hop` 8 / `no_hit` 6 |
| `tools/eval/fixtures/*.md` | 新增 14 份 | 合成 PRD 语料（积分体系 V1/V2/V3、会员等级 V1/V2、结算对账 V1/V2、优惠券、退款售后、风控规则、消息通知、数据埋点、搜索推荐、账户安全），含表格与 H1/H2/H3 层级，全部虚构并带「合成语料」标记 |
| `tools/eval/__init__.py` | 新增 | 使 `tools/test_retrieval_eval.py` 可 `from eval import retrieval_eval` |
| `tools/eval/README.md` | 新增 | 快速开始、指标定义、新增样本步骤、指标解读、CI 说明、Anti-Fake 边界 |
| `tools/test_retrieval_eval.py` | 新增 | 28 项单元测试（命中判定、explain 过滤、recall/MRR/引用覆盖率、no_hit 排除、golden set 校验、fixtures 约束、与 `backend/app/main.py` 阈值一致性、CLI 退出码） |
| `e2e/test_wave16_retrieval_eval_smoke.py` | 新增 | 跨进程冒烟：子进程跑 `--embedding mock` 端到端并校验报告结构；`--embedding openai` 缺环境变量时必须退出码 2 且不产出报告 |
| `.github/workflows/ci.yml` | 修改 | 新增非阻断 job `retrieval-eval-mock`（`continue-on-error: true`，失败仅告警 + 上传 artifact） |
| `planning/progress/2026-12-12/wave-16-retrieval-eval/BASELINE_MOCK.md` / `BASELINE_MOCK.json` | 新增 | 本次 Mock 基线报告归档 |

未触碰 `backend/app/**`、`frontend/src/**`、`planning/` 台账；未 commit / push / 建分支 / 建 worktree；未新增第三方依赖。

## 2. 命令与真实结果（worktree，Python 3.13.14，主工作区 venv）

| 检查 | 命令 | 结果 |
|---|---|---|
| 单元测试 | `python -m unittest discover -s tools -p "test_*.py"` | **38 tests OK**（新增 28 + 既有门禁自测 10） |
| 架构门禁 | `python tools/check-architecture.py` | **5/5 PASS，0 违规**（67 / 25 / 12 / 12 / 68 文件） |
| golden set 校验 | `python tools/eval/retrieval_eval.py --validate-only` | `golden set OK: 46 queries (single_hop=32, multi_hop=8, no_hit=6)`，exit 0 |
| Mock 端到端 | `python tools/eval/retrieval_eval.py --embedding mock --out-dir tools/eval/out` | exit 0；`14 docs / 100 chunks`；报告已写入 `report.json` / `report.md` |
| 新增 e2e 冒烟（单文件） | `python -m pytest e2e/test_wave16_retrieval_eval_smoke.py -q -rs` | **2 passed in 13.10s** |
| CI YAML 语法 | `yaml.safe_load('.github/workflows/ci.yml')` | 8 个 job；`retrieval-eval-mock.continue-on-error = True` |

按主控要求**未跑**前端测试与全量 `pytest e2e`。

## 3. Mock 基线摘要（`BASELINE_MOCK.md`，top_k=5，可回答类 40 条）

| 视图 | recall@1 | recall@3 | recall@5 | hit@1 | hit@3 | hit@5 | MRR | 引用覆盖率 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| raw | 0.688 | 0.925 | 0.963 | 0.750 | 0.975 | 1.000 | 0.851 | 1.000 |
| explain | 0.688 | 0.925 | 0.963 | 0.750 | 0.975 | 1.000 | 0.851 | 1.000 |
| 单跳（32） | 0.781 | 1.000 | 1.000 | 0.781 | 1.000 | 1.000 | 0.880 | 1.000 |
| 多跳（8） | 0.312 | 0.625 | 0.812 | 0.625 | 0.875 | 1.000 | 0.733 | 1.000 |

- 无命中类（6 条，**不计入** recall / MRR）：explain 视图仍有可用命中的 6 条，`leak_rate = 1.0`。
- 检索延迟（进程内、不含网络）：均值 133.57 ms、P95 148 ms。
- 未达首位的用例：`S01 / S02 / S04 / S05`（期望版本排第 2，被其他版本抢占）、`S14 / S26`（第 3）、`S21`（第 2）、`M01`（一个目标未进 top-5）、`M04`（第 3 / 第 4）、`M06`（一个目标未进 top-5）。

## 4. Mock / Real 边界（Anti-Fake）

- **REAL**：真实 FastAPI 应用（进程内 `TestClient`，非子进程）、真实 SQLite + LanceDB + `jieba` / `rank_bm25` + RRF 混合检索、真实上传 / 解析 / 分块 / 检索链路、临时隔离数据目录（运行后自动删除）。
- **MOCK**：Embedding = 64 维 Mock（`is_mock=true`，n-gram 哈希投影，只有字面重合信号、无语义）——**指标只验证接线与 BM25 贡献，不代表真实检索质量**。
- **NOT_EXECUTED**：真实云端 Embedding Key（AC-3）、真实 Windows 桌面端、PyInstaller 冻结链路、真实音频 / ASR / LLM。
- 语料与 golden set 全部为合成内容，仓库内无任何真实业务文档。

## 5. 发现（供后续波次参考，本任务不改后端）

1. **无命中类全部泄漏（`leak_rate = 1.0`）**：解释链路的相关性过滤是 `bm25_score > 0 或 vector_score >= 0.28`；`jieba` 搜索模式分词下，几乎任何中文问题都会与语料共享「支持 / 多久 / 承担」这类常用词，使 `bm25_score > 0`。这意味着知识库非空时「知识库中未找到相关内容」这条反幻觉铁律**很少被触发**。阈值口径是否调整需产品裁决 / CCR。
2. **版本混淆是首要失分项**：`S01 / S02 / S04 / S05` 的期望版本都排在第 2，被其他版本的同名章节抢占——与盘点结论「检索不感知文档版本」一致，可作为后续版本感知检索的回归指标。
3. **多跳 recall@5 = 0.812**：`M01`、`M06` 各有一个目标未进 top-5，单次 top-5 检索对跨文档多跳不足。
4. **检索延迟**：100 分块的小语料下均值已 134 ms（BM25 每次查询对全量候选重新分词建索引），语料放大后需关注 PRD §9「检索 ≤ 500ms」目标。

## 6. 遗留与风险

- **AC-3 未完成**：需在有云端 Embedding Key 的环境执行
  `MC_EVAL_EMBEDDING_BASE_URL / MC_EVAL_EMBEDDING_MODEL / MC_EVAL_EMBEDDING_API_KEY` + `python tools/eval/retrieval_eval.py --embedding openai --out-dir <dir>`，
  并把报告归档到本目录（标注 provider、模型、日期、样本数）。脚本在缺环境变量时退出码 2，**绝不静默回退 Mock**；Key 不写入报告与日志。
- `tools/test_check_architecture.py`（既有、不在本任务 Allowed Modules）在本机若设置了 `PYTHONIOENCODING=utf-8` 会因子进程输出按 GBK 解码失败而报错；不设该变量时全绿。属环境问题，与本次改动无关。
- golden set 中 `S01 / S02 / S04 / S05` 是刻意保留的版本混淆难例；新增样本请遵循 `tools/eval/README.md` 的「如何新增样本」。
- CI job 为非阻断：失败只告警，不阻塞合并 / 发布；报告以 artifact `retrieval-eval-mock-report` 上传。
- 回滚：删除 `tools/eval/`、`tools/test_retrieval_eval.py`、`e2e/test_wave16_retrieval_eval_smoke.py` 与 `ci.yml` 中的 `retrieval-eval-mock` job 即可，不影响产品功能。
