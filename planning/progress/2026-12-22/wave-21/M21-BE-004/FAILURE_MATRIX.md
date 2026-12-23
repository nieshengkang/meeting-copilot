# M21-BE-004 故障矩阵（先写红测 · 2026-12-22）

- 基线：`develop@f337d8e`（v1.12.2 / Schema v7），执行时工作树 HEAD `f337d8e`
- 红测文件：`backend/tests/test_kb_consistency_matrix.py`（新增）、`backend/tests/test_kb_api.py::test_overwrite_preserves_original_file_on_persistence_failure`（扩展）
- 红测命令（改实现前）：
  `python -m pytest backend/tests/test_kb_consistency_matrix.py backend/tests/test_kb_api.py::test_overwrite_preserves_original_file_on_persistence_failure -q -rs`
  → 退出码 1，**8 failed / 2 passed**（原样输出 `logs/red_phase_pytest.txt`）
- 修复后：同上文件 `tests/test_kb_consistency_matrix.py tests/test_kb_api.py -q -rs` → 退出码 0，**33 passed**（`logs/after_targeted_pytest.txt`）

## 1. 判定口径（同代指纹）

对每个文档取一个完整代次指纹（`_generation_fingerprint`，测试内部 helper）：

- `file_sha256`：原文件字节 sha256
- `version`：SQLite `kb_documents.version`
- `content_sha256`：SQLite `kb_documents.content_md` sha256
- `sqlite_chunk_ids` / `sqlite_chunk_payload_sha256`：SQLite `kb_chunks` 的 id 集合与 (chunk_index, heading_path, content, char_count)
- `vector_chunk_ids` / `vector_dims` / `vector_payload_sha256`：真实 LanceDB `kb_vectors_<kb>` 表里该 doc 的 chunk_id 集合、向量维度、heading/content
- `vector_search_chunk_ids`：`LanceVectorStore.search(..., allowed_doc_ids={doc_id})` 实际返回的 chunk_id 列表

一次“同代”= 上述全部字段与 **同一个 before 快照** 完全相等。`交集 = |sqlite_chunk_ids ∩ vector_chunk_ids|`。
基线缺陷：SQLite 保存异常后 `sqlite_chunk_ids` 是旧代、`vector_chunk_ids` 是新代，**交集从 1 变 0**。

## 2. 逐点故障矩阵（overwrite 主路径，默认 KB，2 个文档）

| 编号 | 故障点 / 注入 | 基线 f337d8e 观察（改前） | 修复后（改后） | 测试 |
|---|---|---|---|---:|
| F0 | **SQLite 保存异常**：`kb_repo.save_document_with_chunks` 第 1 次调用抛 `RuntimeError`（service.py:557 对应调用） | 文件 sha=旧、version=旧、sqlite_chunk_ids=旧；vector_chunk_ids=新；**交集 0**，SQLite 内容旧 / 向量内容新 → FAIL | 全指纹 == before；vector 查询 == sqlite 集合 | `test_kb_api.py::test_overwrite_preserves_original_file_on_persistence_failure`；`matrix[sqlite_save]` |
| F1 | **暂存失败**：`Path.write_bytes` 对 `*.tmp` 抛 `OSError` | 无任何状态变化 → PASS（对照点） | PASS | `matrix[stage_write]` |
| F2 | **向量删除后新增失败**：`LanceTable.add` 第 1 次调用抛（此前 `table.delete(doc)` 已执行） | vector_chunk_ids=∅（旧向量被删空），sqlite_chunk_ids=旧 → **交集 0**、missing 1 → FAIL | 恢复旧向量集 → PASS | `matrix[vector_add_after_delete]` |
| F3 | **SQLite 提交失败**：同 F0（独立参数点） | 同 F0 → FAIL | PASS | `matrix[sqlite_save]` |
| F4 | **元数据写失败**：`kb_repo.update_kb_embedding_meta` 第 1 次抛（单文档 KB 的 other_chunk_count==0 分支） | 向量新 + SQLite 新（chunk id 新）+ 文件旧 → 混合 → FAIL | 恢复旧代 → PASS | `test_embedding_meta_write_failure_restores_previous_generation` |
| F5 | **文件替换失败**：`os.replace(tmp, disk_path)` 抛 `OSError` | SQLite 新 + 向量新，**文件仍旧** → FAIL | 恢复旧代（含旧文件）→ PASS | `matrix[file_replace]` |
| F6 | 首次上传 SQLite 失败（空 KB，other_chunk_count==0 的 replace 分支） | 基线清理分支已能删新向量 → PASS（对照） | PASS | `test_first_upload_sqlite_failure_leaves_kb_unchanged` |
| F7 | **重解析** SQLite 失败：`/documents/{id}/reparse` | 向量被换新、SQLite 未写 → 混合 FAIL | 恢复旧代 → PASS | `test_reparse_sqlite_failure_restores_previous_generation` |
| F8 | **删除文档** SQLite 失败：`kb_repo.delete_document` 第 1 次抛（此前 vector.delete 已执行） | 向量被删、SQLite/文件仍在 → missing 1 → FAIL | 恢复旧代 → PASS | `test_delete_document_sqlite_failure_restores_previous_generation` |

> 说明：F1 与 F6 是矩阵里的对照点（基线已 PASS）。其余 8 条为红测（改前 FAIL / 改后 PASS）。
> `matrix = tests/test_kb_consistency_matrix.py::test_upload_overwrite_fault_matrix_restores_previous_generation[...]`。
> 红测输出中 `test_consistency_audit...` 与 `test_startup_recovery...` 的 FAIL 是“新 API 尚未存在”的 AttributeError，属先测后实现的预期红。

## 3. 每个故障点的前后集合差异（模板，F0 实测）

F0（未修复基线）在 1-chunk 文档 overwrite 后：

```text
before: sqlite_chunk_ids={chk_old} ; vector_chunk_ids={chk_old} ; 交集=1 ; file_sha=old
after : sqlite_chunk_ids={chk_old} ; vector_chunk_ids={chk_new} ; 交集=0 ; file_sha=old
        |sqlite \ vector|=1 (chk_old) ; |vector \ sqlite|=1 (chk_new)
        version=旧(V1.0) ; sqlite content=旧 ; 向量 content=新 ; dim=64（同维，无法靠维度发现）
```

修复后同一注入：after == before：`sqlite_chunk_ids == vector_chunk_ids == {chk_old}`，
`vector_search_chunk_ids == sqlite_chunk_ids == [chk_old]`，`file_sha == old`，`version=旧`，`dim=64`，`content=旧`。

## 4. 恢复过程（同进程补偿，改后）

`upload_document` / `reparse_document` / `delete_document` / `reindex_kb` 在变更前调用
`_capture_document_generation(kb_id, doc_id)`（内存快照：KBDocumentRecord + kb_chunks 记录 + LanceDB VectorRecord），
异常进入 `except` 后依次：

1. `tmp_path.unlink(missing_ok=True)`（暂存文件清理）
2. `_restore_document_generation(...)` → `LanceVectorStore.upsert_document_vectors(old records, old dim)` 重建旧向量集
   → `kb_repo.save_document_with_chunks(old fields, old chunks)` 恢复 SQLite 旧代（若行已被删则 `overwrite=False` 重新插入）
3. `_restore_kb_embedding_meta(...)` 只在 embedding meta 被改过时恢复
4. 重新 `raise` 原异常（HTTP 500，不吞异常）

`audit_consistency()`（集合对账，只读）检查：`orphan_vectors`、`missing_vectors`、`chunk_count_mismatch`、
`vector_content_mismatch`、`embedding_dim_mismatch`、`file_missing`、`file_size_mismatch`。
`cleanup_staging_files()` 只清理 `kb_files/**` 下 `.*.tmp` 的残留暂存文件（启动 `recover_after_restart()` 接线）。
**不自动删原文**（测试 `test_consistency_audit_detects_orphan_vectors_without_deleting_files` 断言原文件仍在）。

## 5. 不在本矩阵（D3 未裁决，BLOCKED）

进程被强杀（`kill -9`）后无耐久恢复记录可依据：无法判断中断前是旧代还是新代，无法幂等恢复 →
见 `RECOVERY_PLAN_REVIEW.md`。AC-3 的“强制结束隔离子进程并重启两次、恢复幂等”未实现，不标通过。
