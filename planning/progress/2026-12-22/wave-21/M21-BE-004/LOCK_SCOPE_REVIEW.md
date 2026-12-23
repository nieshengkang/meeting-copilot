# M21-BE-004 锁范围评审（D3 未裁决时可做 · 只评不改锁）

- 对象：`backend/app/domain/kb/service.py` 的 `KBService._kb_locks` / `_get_kb_lock(kb_id) -> asyncio.Lock`（第 202 行）
- 基线：`develop@f337d8e`；行号为本次改动后的工作树。
- 结论：现有 per-KB asyncio.Lock 只覆盖 4 个 `async with` 调用点，**不覆盖全部可见性变更与删除**；
  在不改 `routes_kb.py`（不在 Allowed Modules）的前提下无法把同步方法直接改成 `async`，本卡只出评审，不扩大改动。

## 1. 现有锁点清单

| 操作 | 入口 | 当前是否有锁 | 说明 |
|---|---|---:|---|
| `delete_kb` | service.py:555（`async def`，563 `async with`） | 有 | 整个删除持锁 |
| `reindex_kb` | service.py:571（572 `async with`） | 有 | 整个重建持锁（含 await embed） |
| `upload_document` | service.py:651（677 `async with`） | 有 | 从 `_require_kb` 到 `os.replace` 全程持锁，含 parse/chunk/embed 的 await 点 |
| `reparse_document` | service.py:873（875 `async with`） | 有 | 全程持锁 |
| `delete_document` | service.py:996（同步 `def`；routes_kb.py:259 直接调用） | **无** | 先 `delete_document_vectors` 后 `kb_repo.delete_document` 再 unlink，可被 `upload_document` 的 await 点穿插 |
| `update_document` | service.py:850（同步 `def`） | **无** | 改 `enabled` / `version`（改变可见性 / 版本权重） |
| `update_kb` | service.py:517（同步 `def`） | **无** | 改 `enabled`（整库可见性） |
| `create_kb` | service.py:496 | 无 | 新 id，无同库竞争 |
| `search` / `list_*` / `get_document_preview` | 1013 起 / 487 起 | 无读锁 | 读可处于两次写之间（见 §2） |

`_get_kb_lock` 只在 `self._kb_locks` dict 惰性建 `asyncio.Lock`，没有 weakref 清理、没有跨 event loop / 跨进程保证；
MCP 只读进程不写（`mode=ro`），无第二写者。

## 2. 锁范围缺陷（按风险）

1. **同步 `delete_document` 无锁**：`upload_document` 在 `await asyncio.to_thread(parse_document_bytes)`、
   `await provider.embed_texts(...)` 等 await 点会让出事件循环；此时来的 `DELETE /documents/{doc_id}` 可删除同一
   doc，upload 恢复后 `save_document_with_chunks` 可能把已删文档写回/留下新向量。`delete_document` 内部顺序
   （vector → SQLite → file）任一异常也没有补偿（本卡在 `delete_document` 内部补了快照补偿，但**未加锁**）。
2. **`update_document` / `update_kb` 无锁**：`enabled` 翻转=可见性；可在 upload 的 await 间切换，导致搜索结果
   看到一半旧代（old enabled）与新代（new chunk）的组合。`update_document` 的 `version` 还影响 OD-038 权重。
3. **读路径无读锁/无版本检查**：`search()` 先 `list_searchable_chunks`（SQLite 旧候选）→ `await embed_texts`
   （让出）→ `vector_store.search`（新向量）→ `rrf_fuse` 用旧 `candidates_by_id` 过滤新 chunk_id → 可能 0 命中
   或混合；不满足“切换期间查询只读完整版本”。这是 AC-2「并发读写不能半新半旧」的缺口。
4. **锁粒度偏大**：upload 持有锁跨整个 embed 网络等待；同一 KB 的其它写全部排队（correct but slow）。
   跨 KB 不共享锁（正确）。`_get_kb_lock` dict 无锁建（单事件循环下可接受）。
5. **锁与失败补偿的交互**：现有 `except` 恢复在锁内执行（upload/reparse 的 try 位于 async with 内）→ 好；
   `delete_document` 的补偿在无锁下执行 → 不能保证别的写没有穿插。
6. 其它：`delete_kb` 先 `drop_kb_table` → `rmtree` → `delete_kb`（SQLite），中途无补偿；`reindex_kb` 的
   `vector_snapshot = list_all_vectors` 是 O(全表) 快照（本卡新增，可接受）。

## 3. 建议的锁目标模型（待 D3/后续卡裁决，未改代码）

- per-KB 单一 writer 锁覆盖**全部**写操作（upload/overwrite/reparse/reindex/delete_document/delete_kb/update_document/update_kb）。
- `delete_document`、`update_document`、`update_kb` 需变成 `async def` 并在 routes 加 `await`（routes_kb.py 不在本卡 Allowed Modules → 留给后续卡；不可在本卡越界）。
- 读路径：`search` 在取 candidates 前捕获 `(doc_id, chunk_id set)` 版本令牌，向量查询后校验；或给读侧同锁的
  短临界区。写侧锁内完成「SQLite + LanceDB + 文件」三代切换，读侧只允许读已被提交的同一代。
- 建议顺序：先锁全 mutator（行为修正）→ 再读侧一致性；不要只锁 upload 一半。

## 4. 本卡实际改动（锁相关）

- **未修改任何锁语义/锁范围**（避免超 Allowed Modules）；新增的 `_restore_document_generation` 等补偿都在原
  `async with self._get_kb_lock` 的 `try` 内（upload/reparse），所以自动在锁内。
- 新增 `audit_consistency()` / `cleanup_staging_files()` / `recover_after_restart()` 都**不获取锁**（只读/启动
  单线程调用）；`main.py` lifespan 的 `recover_after_restart()` 接线在服务启动、无并发请求时调用。
