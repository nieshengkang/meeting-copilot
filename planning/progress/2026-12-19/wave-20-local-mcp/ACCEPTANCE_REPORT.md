# Wave 20 本地只读 MCP Server — 验收报告（CCR-013 / 22 号裁决）

- **日期**：2026-12-19
- **分支**：`feat/wave-20-local-mcp-server`（base `develop` @ `e0b2998`）
- **Issue**：`M20-BE-001` · `M20-BE-002` · `M20-QA-001`
- **裁决**：[22 号裁决](../../../docs/01-prd/22-Wave20-本地只读MCP-Server增量裁决-v1.0.md)（2026-12-19 批准） · [CCR-013](../../../planning/ccr/CCR-013-local-mcp-server-draft.md)
- **状态**：实现完成并完成一轮独立 Reviewer 审查与修复，待复审与人工 CTO 批准后合入 `develop`

## 1. 交付内容

| 模块 | 变更 |
|---|---|
| `backend/app/mcp/__init__.py` | 包入口（导出 `TOOL_NAMES` / `TOOL_DEFINITIONS` / `McpServer` / 上限常量） |
| `backend/app/mcp/server.py` | **stdio JSON-RPC 2.0** 帧：`initialize` / `tools/list` / `tools/call`（+ `ping` / `notifications/initialized`）；`TOOL_DEFINITIONS` 8 个工具 schema；`McpServer.handle` / `serve`；`main(argv)`；UTF-8 stdio 重配置；`--db` 或 `$MC_DATA_DIR/meeting_copilot.db` |
| `backend/app/mcp/tools.py` | 8 个只读工具（`list_meetings` / `get_meeting` / `get_transcript` / `get_summary` / `search_meetings` / `search_kb` / `list_terms` / `get_usage`）；`open_readonly`（`mode=ro` URI + `PRAGMA query_only=ON`）；`MCP_MAX_CONTENT_CHARS=4000`、`MCP_TRANSCRIPT_PAGE_SIZE=200`；`MCP_FORBIDDEN_TABLES` |
| `backend/app/mcp_server.py` | `python -m app.mcp_server` 薄入口（module 形式，非包 `__main__`） |
| `backend/entry_packaged.py` | frozen 后端支持 `--mcp`：走 `app.mcp.server.main` 而不是 HTTP 后端 |
| `scripts/acceptance/meeting-copilot-mcp.cmd` | 启动器（冻结 exe `--mcp` 优先，源码布局 `python -m app.mcp_server`），`MC_DATA_DIR` 默认 `%APPDATA%\Meeting Copilot\data` |
| `docs/09-deployment/02-本地只读MCP-Server配置指南-v1.0.md` | Claude Desktop / Cursor / **DeepSeek Harness**（`@deepseek-ai/dsh-mcp-client`）配置示例 + 8 工具表 + 边界 |
| `docs/07-testing/README.md` | §3.1 新增 Wave 20 行（30 → 32 文件） |
| `backend/tests/test_mcp_server.py` | 23 用例（协议帧 / 8 工具 / 只读断言 / 不暴露 + 禁表哨兵 / BM25 / 上限 clamp / 协议边界帧 / range 过滤 / LIKE 转义 / entry_packaged --mcp） |
| `backend/tests/test_mcp_wal_concurrency.py` | 4 用例（WAL 并发 / 子进程 stdio 冒烟 / 启动器存在） |

## 2. 门禁实测（本机，Windows）

| 命令 | 结果 |
|---|---|
| `python tools/check-architecture.py` | **PASSED** 5 规则 / 0 违规（79 文件） |
| `pytest backend/tests -q` | **446 passed**（develop 基线 419 + 本 PR 27） |
| `pytest e2e -q -rs` | **34 passed，0 skip** |
| `python -m unittest discover -s tools -p "test_*.py"` | **47 OK** |
| 前端 typecheck / test / build | 未改动前端，本地未执行（CI 全量执行）；PyInstaller 冻结冒烟 **NOT_EXECUTED** |
| `python -m app.mcp_server --help` | 正常（argparse） |

## 3. 边界 / 安全（对照 22 号裁决）

- **只读**：`open_readonly()` 用 `file:...?mode=ro` URI + `PRAGMA query_only=ON`；`test_readonly_connection_rejects_writes` 断言 DELETE / UPDATE / CREATE 都会 `sqlite3.OperationalError`；DB 未被改动。
- **不监听端口、不需要 `MC_AUTH_TOKEN`、无网络**：`test_no_network_calls_made_by_tools` monkeypatch `socket.socket` 为爆炸；`search_kb` 只 `bm25_rank`。
- **不暴露**：`TOOL_DEFINITIONS` 与 8 个工具返回 json dump 都断言不含 `explanations` / `meeting_qas` / `utterance_voiceprints` / `app_settings` / `sk-secret`。
- **上限**：`get_transcript` 分页 200 句/页（clamp）；`content` 截断至 4,000 字符。
- **零新依赖**：未引入 `mcp` SDK；JSON-RPC 帧自实现。
- **WAL 并发**：只读连接 + 50 条写入 / 并发读线程通过；`total == 100` 一致。

## 4. Mock / Real 边界

- **REAL**：本机 SQLite（临时库）、`python -m app.mcp_server` 子进程 stdio 冒烟、架构门禁。
- **MOCK / SYNTHETIC**：示例数据为测试构造。
- **NOT_EXECUTED**：真实 Claude Desktop / Cursor / DeepSeek Harness 客户端联调、真实安装包内 `meeting-copilot-backend.exe --mcp` 冻结路径验证、PyInstaller 冻结冒烟。

## 5. 遗留

- 真实 MCP 客户端握手 `NOT_EXECUTED`（未装 Claude Desktop / Cursor；DeepSeek Harness 已装在 `E:\softWare\DeepSeekHarness` 并自带 `dsh-mcp-client`，但未实际接入验证）。
- `entry_packaged.py --mcp` 的冻结路径未在本机冻结冒烟（下次 `build-win-installer.ps1` 时覆盖）。
- 22 号裁决 §6 遗留：不暴露解释卡片/追问记录（已按默认）。

## 6. 独立 Reviewer 审查修复记录（reviewer-119）

| 级别 | 问题 | 修复 |
|---|---|---|
| Blocking | 启动器 .cmd 是 LF 行尾（cmd.exe 无法解析） | 转 CRLF + 新增 .gitattributes（*.cmd text eol=crlf）；fresh clone 验证 CR 83 个（含 ../../backend 源码候选修复后） |
| Blocking | 安装包未打启动器（extraResources 缺） | electron-builder.yml extraResources 加 ../scripts/acceptance/meeting-copilot-mcp.cmd → meeting-copilot-mcp.cmd；uild-win-installer.ps1 加包内存在性断言；启动器补 %~dp0backend\... 路径 |
| High | get_usage(range) 未过滤（三查询全表聚合） | 复用 compute_usage_window 加 WHERE created_at >= ? AND created_at < ?（all 无下限）；返回 window；补 7d/30d/all 过滤测试 |
| High | search_meetings LIKE 转义漏反斜杠 | 补齐 \\ → \\\\（同 _escape_like）；补反斜杠/通配符测试 |
| Medium | 不暴露断言没 seed 禁表数据 | 给 4 张禁表各插哨兵行（LEAK_ANCHOR_*）并 8 工具断言不出现 |
| Medium | 上限 clamp 未被真测 | 插 250 句断真分页 ≤200；limit=100000 / -1 / top_k=999 / 0 的 clamp 断言 |
| Medium | 协议边界帧缺 | 补 -32600（非 dict）、-32700（parse error）、batch、缺参 -32602 |
| Low | get_summary 字段名与 CCR §3 表不一致 | CCR §3 表改为实现字段（content_md / is_mock / created_at / updated_at） |
| Low | 验收报告 78 文件 → 实为 79 | 已改 79 |
| Low | 09-deployment README 未列新指南 | 已加链接 |
| Low | entry_packaged --mcp 无单测 | 补 	est_entry_packaged_mcp_strips_flag_and_forwards_db |

## 7. 第二轮复审修复（结论：建议合并）

| 级别 | 问题 | 修复 |
|---|---|---|
| Medium | `build-win-installer.ps1` 被改为 UTF-8 丢了原编码 | 恢复原编码（UTF-16 LE 含 BOM，与 e0b2998/e54f999 一致），仅保留 Wave 20 block 的 12 行新增 |
| Medium | 启动器源码路径 `%~dp0backend\...` 与 `%~dp0..\backend\...` 从 `scripts\acceptance\` 都够不着 | 加 `%~dp0..\..\backend\app\mcp\__main__.py` 候选（repo 根） |
| Medium | `test_get_usage_range_actually_filters` 是时间炸弹（seed 固定 2026-12-19） | 改 `_recent_iso()`（now-1h）为 seed；`by_day` 断言从 DB 读实际 day |
| Low | `test_mcp_server.py` 有 UTF-8 BOM | 已移除 |
| Low | 验收报告（CR 71 → 83、`build`/`test` 拼写） | 已改 |
| Low | CCR-013 `get_usage` 行未提 `window` | 已补 |
| Low | `list_terms(kb_id=...)` 不过滤 `b.enabled=1` | 已加（与无 kb_id 分支一致） |

## 8. 第三轮确认性复审（结论：建议合并）

- 复核：3 条 Medium 全部闭环；`pytest` 27 passed、`check-architecture` 5/5 PASS。
- 备注：reviewer 曾判断 `build-win-installer.ps1` 应为 UTF-8 BOM（引 `M18-OPS-001_ps-syntax-check.txt`）；经核对 `e0b2998` / `e54f999` 的 blob 首个字节均为 `FF FE 3C 00`（UTF-16 LE），历史一致，**保持 UTF-16 LE** 即与 base 相同。
- 清掉验收报告里的 5 个 `\x08` 控制字符与 12 行文案。