# Open Decisions（待人工裁决与风险跟踪台账）

> 任何需要产品拍板或重大架构取舍的问题都登记在此，不靠聊天记录口头约定。

| ID | 提出日期 | 问题场景（人话描述） | 备选方案与建议 | 影响范围 | 状态 | 裁决结果与文档链接 |
|---|---|---|---|---|---|---|
| OD-001 | 2026-11-20 | 本机 Python 版本为 `3.13.14`，PRD 原写 `3.11`。需核验 M2（`lancedb`/`mammoth`/`python-docx`/`rank-bm25`/`jieba`/`python-multipart`）与 M3（`pyaudiowpatch`/`soxr`）二进制包兼容性。 | M2 依赖已于 2026-11-20 实测 `pip install --dry-run` 全部解析通过（`lancedb-0.41.0`、`pyarrow-26.0.1`、`numpy-2.5.5`、`lxml-6.1.3` 均有 win_amd64 预编译包，`jieba-0.42.1` 为纯 Python），**Wave 2 零阻断**。M3 音频依赖留待规划 Wave 3 前再核验。 | M2 已清除；M3 继续观察 | **M2_CLEARED / M3_WATCHING** | 详见 [WAVE_2_PLAN.md](WAVE_2_PLAN.md) §1 |
