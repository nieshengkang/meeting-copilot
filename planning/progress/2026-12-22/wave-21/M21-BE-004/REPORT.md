# M21-BE-004 原文件、SQLite 和 LanceDB 一致性 — 执行报告

- **任务号**：M21-BE-004（P0 · 工作组 C · Backend / Storage）
- **日期**：2026-12-22
- **基线 / HEAD**：`develop@f337d8ef4e4995e7bf1d3b5c95e8f0ea6e925fb9`（v1.12.2，Schema v7）
- **候选**：未提交工作树（按用户指令**未 commit / 未 push**）；`candidate.patch` sha256 `5E7B91EED149B5E21E2422E56A2735EDA473732CBE6CAC460BEA85F4311B7FE3`
- **上游提交**：无（Dependencies：无；D3 涉界部分见下）
- **结论**：未裁决可做部分已交付（故障矩阵红测 → 同进程补偿修复 → 集合对账 → 启动接线 → 锁范围/恢复方案评审）。
  **AC-1 PASS（限同进程故障注入）· AC-2 PARTIAL · AC-3 BLOCKED（D3）→ 不能标整卡通过。**

## 1. 改动文件

| 文件 | 改动 | 行数 |
|---|---:|---:|
| `backend/app/domain/kb/service.py` | 新增 `_DocumentGenerationSnapshot`/`KBConsistencyIssue`/`KBConsistencyReport`；`_capture_document_generation` / `_restore_document_generation` / `_restore_kb_embedding_meta`；`audit_consistency()`（集合对账）、`cleanup_staging_files()`、`recover_after_restart()`；upload/reparse/reindex/delete_document 失败补偿包裹；reindex 的 kb 读取赋值 | +302 / −51 |
| `backend/app/storage/vector_store.py` | 新增只读快照 helper：`list_all_vectors` / `list_document_vectors` / `list_vector_chunk_ids` | +28 |
| `backend/app/main.py` | **仅恢复接线**：lifespan 里 `kb_service.recover_after_restart()` + 不一致 warning（9 行，无其它改动） | +9 |
| `backend/tests/test_kb_api.py` | 扩展 `test_overwrite_preserves_original_file_on_persistence_failure`（:590）：补 LanceDB chunk_id 集合断言（原测试只查文件+preview） | +19 |
| `backend/tests/test_kb_consistency_matrix.py` | **新增** 10 个故障矩阵/对账/启动恢复测试（真实临时 SQLite/LanceDB/文件，mock embedding） | 322 行（新文件） |

辅助证据（本目录）：`FAILURE_MATRIX.md`、`LOCK_SCOPE_REVIEW.md`、`RECOVERY_PLAN_REVIEW.md`、`candidate.patch`、
`logs/red_phase_pytest.txt`、`logs/after_targeted_pytest.txt`、`logs/after_kb_related_pytest.txt`、
`logs/candidate_full_backend.txt`、`logs/architecture_gate.txt`、`logs/full_backend_after_shared_tree.txt`。

**未改**：`backend/app/storage/kb_repo.py`（本卡的 allowed module 之一，未需要改动）；Contract / Schema（`SCHEMA_VERSION=7` 未动）/开关/版本号/台账（`WORK_STATE.md`、`ISSUE_CATALOG.csv` 等未由本卡修改）。无新依赖。
**关联裁决**：WAVE_21_PLAN §3 D3（数据恢复，未裁决）；21 号裁决仅作背景，不改其语义。
**契约 / Schema / 开关影响**：无。无新增表/字段/长期文件格式。

## 2. 原问题复现与旧版失败证据

基线的 `backend/app/domain/kb/service.py:557` 是 `saved_doc = self._kb_repo.save_document_with_chunks(...)` 调用点（基线行号）。
复现步骤（测试 `test_kb_api.py::test_overwrite_preserves_original_file_on_persistence_failure` 的扩展 + `test_kb_consistency_matrix.py`）：

1. 临时 data_dir 下 `create_app()` → `TestClient`（真实临时 SQLite + 真实 LanceDB + 真实文件）。
2. 上传 `atomic-test.md` 原版（1 个 chunk，记 `chk_old`）→ 上传同名 V2.0 `conflict_policy=overwrite`。
3. 在 `kb_repo.save_document_with_chunks` 第 1 次调用抛 `RuntimeError("simulated sqlite commit failure")`（即 service.py:557 处）。
4. 预期 500。改前观察：原文件 sha=旧、SQLite version=旧、SQLite `sqlite_chunk_ids={chk_old}`，
   但 LanceDB `vector_chunk_ids={chk_new}` → **交集从 1 变 0**，`|sqlite\vector|=1`、`|vector\sqlite|=1`；
   向量 content 是新、SQLite content 是旧、维度同为 64（同维）。
5. 红测命令（改实现前）`python -m pytest backend/tests/test_kb_consistency_matrix.py backend/tests/test_kb_api.py::test_overwrite_preserves_original_file_on_persistence_failure -q -rs`
   → **退出码 1，8 failed / 2 passed**（`logs/red_phase_pytest.txt`）。2 passed 是基线本就通过的对照点（暂存失败、首次上传）。

## 3. 修复机制（同进程补偿，不落持久格式）

- `_capture_document_generation(kb_id, doc_id)` 在变更前抓内存快照：`KBDocumentRecord` 全文、`list_chunks_by_doc` 的
  KBChunkRecord 列表、`vector_store.list_document_vectors` 的 VectorRecord（含旧 chunk_id、vector、heading、content）。
- `_restore_document_generation(...)`：先 `upsert_document_vectors(旧 records, 旧 dim)` 重建旧向量集（空则 delete），
  再 `save_document_with_chunks(旧字段, 旧 chunks)` 恢复 SQLite 旧代（行已删就走重新插入），最后 `_restore_kb_embedding_meta`。
  补偿自身异常只 `logger.exception`，最后重新 `raise` 原异常（不吞异常，HTTP 500）。
- 覆盖路径：`upload_document`（含 overwrite）、`reparse_document`、`reindex_kb`、`delete_document` 的变更段均包入 try/except 并回到快照。
- 集合对账（只读，不修）：`KBService.audit_consistency()` → `KBConsistencyReport(ok, checked_docs, issues)`，
  issue kind：`orphan_vectors` / `missing_vectors` / `chunk_count_mismatch` / `vector_content_mismatch` /
  `embedding_dim_mismatch` / `file_missing` / `file_size_mismatch`。`ok=False` 时只 `logger.warning("...reindex is required...")`，不删原文。
- 启动接线（main.py 仅此）：lifespan 调 `kb_service.recover_after_restart()` =
  `cleanup_staging_files()`（只清 `kb_files/**/.*.tmp` 残留，幂等）+ `audit_consistency()` 日志；不自动改写任何数据。
- **不做**：任何持久化恢复记录/新表/字段/长期文件格式（D3 未裁决，见 `RECOVERY_PLAN_REVIEW.md`）。

## 4. AC 逐条状态

| AC | 状态 | 实际观察 / 预期 / 证据 |
|---|---|---|
| **AC-1** | **PASS（限同进程故障注入）** | 5 个点名故障点逐点注入：暂存写失败（`Path.write_bytes(tmp)`）、向量删除后新增失败（`LanceTable.add` 首次抛，此前 `delete` 已做）、SQLite 提交失败（`save_document_with_chunks` 抛，service.py:557）、元数据写失败（`update_kb_embedding_meta` 抛，单文档 other_chunk_count==0 分支）、文件替换失败（`os.replace` 抛）。修复后每次 `after == before`：`file_sha256`、`version`、`sqlite_chunk_ids == vector_chunk_ids`、`vector_dims`、`content_sha256`、`vector_payload_sha256` 全部同代，且 `vector_store.search(...allowed_doc_ids={doc})` 返回的 chunk_id == sqlite chunk_id 集合。另加 首次上传/重解析/删除 3 条。10 条测试全过：`test_kb_consistency_matrix.py` 10/10、`test_kb_api.py` 23/23（合计 33 passed）。证据 `FAILURE_MATRIX.md` §2、`logs/after_targeted_pytest.txt`。**限定**：同进程 try/except 补偿；进程强杀见 AC-3 BLOCKED。 |
| **AC-2** | **PARTIAL（未整条通过）** | 已覆盖：两文档 KB 的 4 个 overwrite 注入点 `after == before`（旁文档状态不动，`_generation_fingerprint` 含两文档）；首次上传 SQLite 失败；同名覆盖；重解析 SQLite 失败；删除文档 SQLite 失败（共 4 份 `*_restore_previous_generation` 测试）。**未覆盖**：整库重建（reindex）故障注入未做；**并发读写「不出现半新半旧」未验证**——锁范围评审指出 `delete_document`/`update_document`/`update_kb` 无锁、`search` 无读快照（见 `LOCK_SCOPE_REVIEW.md` §2），修它要改 `routes_kb.py`（不在 Allowed Modules），本卡只评审不实施。 |
| **AC-3** | **BLOCKED（D3）** | 已验证部分：`audit_consistency()` 能检测 `missing_vectors`/`orphan_vectors` 并只提示重建（不删原文，`test_consistency_audit_detects_orphan_vectors_without_deleting_files`）；`cleanup_staging_files()`/`recover_after_restart()` 幂等清理 `.tmp`（`test_startup_recovery_cleans_orphan_staging_files_idempotently`，两次调同一结果）。**未达成（BLOCKED）**：`在切换前后强制结束隔离子进程并重启两次，恢复幂等`——无耐久恢复记录，同进程内存快照被 kill 即丢失，无法判断中断前代次；持久化恢复日志/新旧索引切换属 D3 新增持久格式，未获裁决不得实施。见 `RECOVERY_PLAN_REVIEW.md` §5。 |

**整卡结论：不能标通过**（AC-2 仅 PARTIAL，AC-3 BLOCKED）。`未验证项`见 §6。

## 5. 验证命令 + 退出码 + 结果

（工作目录 `F:\chongwu-projects\meeting-copilot\backend`，`$env:PYTHONUTF8='1'`，`.\.venv\Scripts\python.exe`；证据同目录 logs）

| # | 命令 | 退出码 | 结果（通过 / 失败 / 跳过 / 警告） |
|---|---|---:|---|
| V1 | 改前红测：`-m pytest tests/test_kb_consistency_matrix.py tests/test_kb_api.py::test_overwrite_preserves_original_file_on_persistence_failure -q -rs` | 1 | **8 failed / 2 passed**, 1 warning（预期红；`logs/red_phase_pytest.txt`） |
| V2 | 改后目标：`-m pytest tests/test_kb_consistency_matrix.py tests/test_kb_api.py -q -rs` | 0 | **33 passed**, 0 failed, 0 skipped, 1 warning（17.87s；`logs/after_targeted_pytest.txt`） |
| V3 | 改后 KB 相关全集：`tests/test_kb_*.py tests/test_meeting_kb_scope.py`（8 文件） | 0 | **117 passed**, 0 failed, 0 skipped, 1 warning（23.75s；`logs/after_kb_related_pytest.txt`） |
| V4 | 隔离候选副本（`%TEMP%\mc-be004-candidate` = f337d8e checkout + 本卡 5 文件）`-m pytest tests -q -rs` | 0 | **456 passed**, 0 failed, 0 skipped, 1 warning（133.20s；`logs/candidate_full_backend.txt`；= 基线 446 + 新增 10） |
| V5 | `python tools/check-architecture.py` | 0 | PASS：5 checked / 0 skipped / 0 violations（`logs/architecture_gate.txt`） |
| V6 | `python -m compileall -q backend/app/domain/kb/service.py backend/app/storage/vector_store.py backend/app/main.py backend/tests/test_kb_consistency_matrix.py` | 0 | PASS（无输出） |
| V7 | 共享主工作树全量 `-m pytest tests -q -rs`（含其他工作组**未完成**改动） | 1 | 476 passed / **43 failed** / 0 skipped / 1 warning；失败均在非本卡文件（explainer.py 的 `fallback_sections`、dashscope_asr.py `stop_drain_timeout_s`、realtime 等）——**并入中的并行修改所致，非 M21-BE-004 引入**，不作为本卡结果（`logs/full_backend_after_shared_tree.txt`） |

警告明细：每轮均为同一条 `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated`（1 warning），与改动无关。
V4 的隔离副本＝ `git worktree add --detach f337d8e` 后只拷贝本卡 5 个文件；这是本卡「候选」的干净复验（因共享工作树被并行卡占用，不以此判本卡）。

## 6. 未验证项 / 未执行项（按总计划 §6 标注）

- **AC-3 跨进程强杀两次重启、恢复幂等**：`BLOCKED`（D3 未裁决，无持久恢复记录）。`NOT_EXECUTED`：未做真实子进程 SIGKILL 实验。
- **AC-2 并发读写 / 整库重建故障注入**：`NOT_EXECUTED`；并发锁缺口仅评审未改（`LOCK_SCOPE_REVIEW.md`）。
- **真实 Embedding 提供商**：未执行；本卡全部用 `MockEmbeddingProvider`（64 维确定性）→ 只作回归，不代表真实检索质量。`真实临时 SQLite/LanceDB/文件` 为真实组件，非 Mock。
- **前端 / E2E / 打包 / 真机 / 性能**：未执行（不在本卡 Allowed Modules / 无相关改动）。
- 全量共享工作树 V7 的 43 failures 属并行卡的未完成改动，非本卡；本卡只在隔离候选副本复验（V4）。
- 未验证的假设：补偿成功依赖 `_restore_document_generation` 自身内部不再失败（失败只 logger.exception 留混合，由 `audit_consistency` 检出提示）；大表快照 O(全表) 未做性能测量。

## 7. 回滚步骤 / 数据兼容 / 遗留风险 / 待 Reviewer 核验

- **回滚**：无 commit。逐文件还原：`backend/app/domain/kb/service.py`、`backend/app/storage/vector_store.py`、`backend/app/main.py`、`backend/tests/test_kb_api.py` 恢复 `f337d8e` 版；删除 `backend/tests/test_kb_consistency_matrix.py`；删除本目录证据。无持久化副作用/无迁移，回滚零数据动作。
- **数据兼容**：未改 Schema（`SCHEMA_VERSION` 仍 7）/未改任何表结构/未改 API/开关；只读 `audit_consistency` 不写库。所有测试用临时 data_dir，未触用户库；无新增文件格式。
- **遗留风险**：①“同进程补偿”只覆盖 catch 的异常；进程 kill 在任意写点仍可留混合（AC-3 BLOCKED，靠 audit 检测提示，无自动修复）。②补偿期间再失败只 logger、不再 raise 二次，状态可能混合。③锁覆盖缺口（见 review）未修。④`list_all_vectors` 全表 to_arrow 在超大表上的内存/耗时未测（P2 另评）。⑤`reindex_kb` 只补了快照补偿，未写红测。⑥其他并行卡在共享工作树的改动不在本报告内。
- **待 Reviewer 核验**：重跑 V1→V2/V4；在“另一时刻/另一区间”做同条件独立反例（换 fault 点、增文档、换 mock 向量维度）；核对未增 Schema/契约/开关；确认未越界改共享文件；核对 `main.py` 仅恢复接线（9 行）；确认 D3 被写作 BLOCKED 不冒充 AC 通过。

---

**附：D3 边界（未裁决部分逐项）**：本轮未新增表/字段/长期文件格式；未改现存用户库；`RECOVERY_PLAN_REVIEW.md` 记录了三个候选（同目录暂存/可恢复日志/新旧索引切换）及其断电、旧版兼容、磁盘上限的证明要求。`BLOCKED`：AC-3 全项、AC-2 的并发读一致、AC-1 的跨进程“每次恢复”。等 D3 裁决再由后续卡实施。
