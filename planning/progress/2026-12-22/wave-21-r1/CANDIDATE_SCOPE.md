# Wave 21-R1 候选范围与未归属文件排除清单

- 复核发现：R1-07 [Low]（REVIEW_FINDINGS.md §R1-07）
- 处置：以下三组未跟踪目录早于 2026-12-22 开工，**不属 Wave 21 任何任务 Allowed Modules**，不得计入候选快照、不得随任何提交带入：

| 目录 | 文件数 | 大小 | mtime |
|---|---:|---:|---|
| `design-system/meeting-copilot/**` | 16 | 8.12 MB | 12-05 ~ 12-12 |
| `docs/diagram/*` | 2 | 0.92 MB | 12-20 |
| `planning/progress/2026-12-12/ppm-ui-mockups/**` | 18 | 2.10 MB | 12-12 |

- 候选 = 基线与本轮相关的 tracked diff（28 个 tracked 文件 + Wave 21 的 tests/planning 新增文件），排除上表目录。整理见 `git diff --name-only`。
- 处置方式：不删除用户历史目录（非本轮可动范围）；在任何候选/提交前按白名单筛选、排除上表。已记录到本目录以正视听。
