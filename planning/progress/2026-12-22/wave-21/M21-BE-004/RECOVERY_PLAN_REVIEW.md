# M21-BE-004 D3 数据恢复方案评审（未裁决 · 只评审不实施持久格式）

- 依据：WAVE_21_PLAN §3 D3「评估同目录暂存、可恢复日志和新旧索引切换。证明断电恢复、旧版兼容和磁盘空间上限。新增表、字段或长期文件格式需审查」
- 现行：无恢复日志 / 无新旧索引切换契约；**不得改现存用户库**。
- 本卡处置：只做「未裁决时可做」——故障注入红测、集合对账（`KBService.audit_consistency`）、锁范围评审（`LOCK_SCOPE_REVIEW.md`）、本恢复方案评审。**未新增任何表/字段/长期文件格式**，未改 Schema（保持 v7）、未改契约/开关/版本号。

## 1. 问题定义

一次文档变更横跨三个存储：原文件（`MC_DATA_DIR/kb_files`）、SQLite（`kb_documents`+`kb_chunks`）、LanceDB（`kb_vectors_<kb>` 表）。
三者没有共同事务。基线在 `service.py:557` `save_document_with_chunks` 抛错时：原文件旧、SQLite 旧、LanceDB 已是新 chunk_id → 交集 0。
本次已在同进程异常路径加**内存快照补偿**（`_capture_document_generation` / `_restore_document_generation`）：
不落盘、仅覆盖抛异常能 catch 的场景。**进程被强杀/断电（kill -9、掉电）没有可依赖的耐久记录**：
重启后不知道中断前属旧代还是新代，不能幂等恢复。此即 AC-3 的 BLOCKED 部分。

## 2. 候选方案对比（D3 审查用，均未实施）

### O1 同目录暂存（沿用现有部分）

- 现状：`upload_document` 已把新原始字节写 `kb_files/<kb_id>/.<docid>.<ext>.<uuid8>.tmp`，成功后 `os.replace` 到正式路径（commit 2a63a24）。
  这只保证**文件**原子替换；向量与 SQLite 先后顺序仍可产生混合。
- 能证明：同目录同卷 `os.replace` 原子；崩溃遗留 `.tmp` 可清理（本卡 `cleanup_staging_files()` 启动清理，幂等）。
- 不足：不覆盖 SQLite/LanceDB 跨库错位；不能作为完整恢复记录；不能证明断电后幂等。
- 结论：保留现状 + 启动清理，不需要新审批。不满足 AC-3 全量。

### O2 可恢复日志（write-ahead recovery journal）— 需 D3 批准的新长期文件

- 形态（建议、待审）：`MC_DATA_DIR/kb_recovery/journal.jsonl`（append-only、一行一个 JSON）或 SQLite 新表 `kb_recovery_ops`。
  **这是新增「长期文件格式」/「表」→ 按 D3 必须事前审查，未获批准不实施。**
- 最小字段（建议）：`op_id`（uuid）、`op`（upload/reparse/reindex/delete）、`kb_id`、`doc_id`、`phase`（intent/prepared/committed）、
  `before`（旧代标识：doc row 的 version/chunk_count/file_size/sha256; 旧 chunk_ids 哈希）、`after`（新代）、`created_at`。
- 流程：mutate 前写 intent（flush+fsync）→ 原文件/probably 写临时 → SQLite 提交 → LanceDB 写 → 写 committed → 启动扫 journal。
  启动读 journal：未 committed 的 op 按 before 回退（恢复旧代）；已 committed 的清理旧代并删记录。`op_id` + 状态做幂等。
- 断电恢复证明（必须实验）：在写 intent / 改向量 / SQLite commit / 文件 replace 前后逐点 SIGKILL 子进程两次；
  重开 SQLite+LanceDB 验证同代；恢复动作可重复执行结果一致。要求 fsync 顺序和原子 rename。
- 旧版兼容：旧版（无 journal 代码）打开带 journal 的库必须至少不崩（忽略未知文件）；若旧版写则可能绕开日志 → 需灰度/只升不降约束。
- 磁盘空间上限：journal 每 op 一条、成功后删除/归档；上限（例如 1 MiB × 常量）与失败后的回收策略须写明。
  新旧索引双代时按整库数据 2× 上限估算。
- 结论：**推荐方向**，但需要 D3 裁决新文件/新表；本轮记 BLOCKED，不实现。

### O3 新旧索引切换（shadow index / generation switch）

- 形态（建议、待审）：新 LanceDB 表 `kb_vectors_<kb>__<gen>` 写全量新代 → SQLite 元数据记 active 指针（新字段或 app_settings 新 key）→ 一切成功后再切指针 → 旧表延迟清理。
- 能证明：读路径按指针只读完整的一代；切换前后的查询只读旧或新、不读一半。
- 成本：LanceDB 表名/指针新格式、需读路由改写（search/每处）、多代磁盘 ≤ 2× 当前表、回收与崩溃清理；与 D3「新增字段需审查」直接冲突。
- 结论：只记方案，**不实施**；若 D3 选 O2 也需它配合读侧一致性。

## 3. 证明项与已知硬约束（评审结论）

| D3 要求 | 现状能否证明 | 说明 |
|---|---:|---|
| 断电恢复 | 否 → BLOCKED | 无耐久记录，只在同进程 except 补偿；kill 后不能判断代次 |
| 旧版兼容 | 未验证 | 不改 Schema；任何新格式都要给出旧版读/忽略方案（未获 D3 前不做） |
| 磁盘空间上限 | 未评估 → BLOCKED | O3 双代表 ≈ +1×；O2 journal 需设上限；需实测 |
| 新增表/字段/长期文件格式 | 未发生 | 本卡零 Schema 变化：`database.SCHEMA_VERSION` 未改；无新表；未新增长期文件 |
| 现存用户库 | 未触碰 | 测试全部临时 SQLite/LanceDB；未在用户库执行 |

## 4. 本卡已做的「未裁决时可做」清单

1. **故障注入红测**：`FAILURE_MATRIX.md` + `backend/tests/test_kb_consistency_matrix.py`（10 条，改前 8 failed / 2 passed，改后 10 全过）。
   - 同进程补偿只覆盖可 catch 的异常（AC-1 的逐点注入范围），范围注明“同进程 + 临时库 + mock embedding”。
2. **集合对账** `KBService.audit_consistency()`（只读）：对每 KB 比对 SQLite chunk_id / LanceDB chunk_id / 内容 / dim / file_size / file_missing。
   发现 `missing_vectors` / `orphan_vectors` 等只返回 issue 并 `logger.warning("...reindex is required...")`，**不删原文、不自动修复**。
   测试 `test_consistency_audit_detects_orphan_vectors_without_deleting_files`。
3. **启动接线**：`main.py` lifespan 调 `kb_service.recover_after_restart()`（仅 `cleanup_staging_files` + `audit_consistency` 日志），不写用户数据；幂等（`test_startup_recovery_cleans_orphan_staging_files_idempotently`）。这是 `main.py` 在 Allowed Modules 的唯一触碰（仅恢复接线）。
4. **锁范围评审**：`LOCK_SCOPE_REVIEW.md`。
5. **恢复方案评审**：本文。

## 5. BLOCKED（待 D3 裁决；不可标 AC 通过）

- **AC-3 全项**：`在切换前后强制结束隔离子进程并重启两次，恢复幂等`。没有持久恢复记录无法实现；**BLOCKED**。
  已做的部分：`cleanup_staging_files` 清理 `.tmp`（无孤立暂存）；`audit_consistency` 能检测已有不一致并提示重建（不改原文）。
  未做：跨进程 kill 后的幂等自动恢复 → 需 D3 批准 O2/O3 的持久格式。
- **AC-1 的「每次恢复」**仅在同进程异常路径成立（`try/except` 补偿）；跨进程恢复未做 → 该部分未验证/BLOCKED。
- **AC-2 的并发读写**：写侧锁的扩大（delete_document/update_document/update_kb/read 一致性）需 `routes_kb.py` 改动
  （不在 Allowed Modules）且 read snapshot 属设计变更 → 只在 `LOCK_SCOPE_REVIEW.md` 评审，未实现、不标通过。
- 新增表/字段/长期文件格式：未实施（遵守 D3 前审）。

## 6. 若 D3 批准后的执行顺序（建议）

1) 先定日志文件/字段和 cap → 2) 在隔离副本做 kill 注入实验（2 次重启）→ 3) 实现 startup journal replay（幂等）
→ 4) 读侧 pointer 切换 → 5) 全量回滚演练（先停写、备份校验）→ 6) 才可把 AC-3 从 BLOCKED 改判。
