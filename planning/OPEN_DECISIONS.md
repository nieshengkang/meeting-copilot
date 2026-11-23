# Open Decisions（待人工裁决与风险跟踪台账）

> 任何需要产品拍板或重大架构取舍的问题都登记在此，不靠聊天记录口头约定。

| ID | 提出日期 | 问题场景（人话描述） | 备选方案与建议 | 影响范围 | 状态 | 裁决结果与文档链接 |
|---|---|---|---|---|---|---|
| OD-001 | 2026-11-20 | 本机 Python 版本为 `3.13.14`，PRD 原写 `3.11`。需核验 M2（`lancedb` 等）与 M3（`pyaudiowpatch`/`soxr`）二进制包兼容性。 | M2 与 M3 全部依赖已于 2026-11-20 实测 `pip install --dry-run` 全部通过（`lancedb-0.41.0`、`pyarrow-26.0.1`、`numpy-2.5.5`、`lxml-6.1.3`、`pyaudiowpatch-0.2.12.9-cp313`、`soxr-1.1.0-cp312-abi3` 均有 `win_amd64` 预编译包）。`pyaudiowpatch` 加 `sys_platform == "win32"` 标记兼容 Linux CI。 | M2 & M3 后端依赖 | **CLOSED** | 全部实测零阻断，见 [WAVE_2_PLAN.md](WAVE_2_PLAN.md) §1 & [WAVE_3_PLAN.md](WAVE_3_PLAN.md) §1 |
