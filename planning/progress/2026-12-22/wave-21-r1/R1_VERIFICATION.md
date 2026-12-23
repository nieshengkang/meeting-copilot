# Wave 21-R1 全量复验原始输出索引（2026-12-22）

- 复验对象：Wave 21-R1 最后一次改动后的同一未提交工作树（基线 f337d8e，无候选 SHA）
- 复验者：主控（不是独立 Reviewer）
- 说明：本目录的原始输出为 2026-12-22 16:46–16:52 重跑（修复 R1-01/02/05/06 后）

| 文件 | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| `R1_FULL_BACKEND.txt` / `.meta.txt` | `python -m pytest backend/tests -q -rs` | 0 | **593 passed**, 1 warning（142.64s） |
| `R1_FULL_FRONTEND.txt` / `.meta.txt` | `npm --prefix frontend test` | 0 | **65 files / 386 passed**（76.59s） |
| `R1_FULL_E2E.txt` / `.meta.txt` | `python -m pytest e2e -q -rs` | 0 | **34 passed**（104.34s） |
| `R1_ARCH.txt` | `python tools/check-architecture.py` | 0 | 5 checked / 0 skipped / 0 violations |
| `R1_TOOLS.txt` | `python -m unittest discover -s tools -p "test_*.py"` | 0 | Ran 47 tests OK（PYTHONUTF8=1） |
| `R1_DIFF_CHECK.txt` | `git diff --check` | 0 | 无输出（通过） |
| `R1_TYPECHECK.txt` | `npm --prefix frontend run typecheck` | 2 | 仅既有 M21-OPS-001 TS2307（electron-updater，2 条），无新增错误 |

- 基准变化：R1 初报 590/383 是四卡原报告的旧数字；修复 R1-01/02/05/06 后为 **593/386**（+3 backend +3 frontend：R1-06 3 条 + FE-004 3 条）。
- 固定失败说明：typecheck 的 TS2307 为 M21-OPS-001 既有环境偏差（原工作区 node_modules 缺 electron-updater），非本轮新增；未计为通过。
- 对照文件：`REVIEW_FINDINGS.md`（复核初判「修改后复审」）。
