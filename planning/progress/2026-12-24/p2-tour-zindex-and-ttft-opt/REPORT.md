# P2 导览弹窗层级遮挡修复 & 端到端解释 TTFT `P90` 余量优化报告

- **日期**：`2026-12-24`
- **分支**：`feat/p2-tour-zindex-and-ttft-opt`（基线 `develop@4541a6f`）
- **变更边界**：**零 SQLite Schema 变更、零 REST/WS 契约变更、零新增依赖、零默认开关变更**

---

## 1. 修复内容

### 1.1 P2 首次导览弹窗遮挡隐私授权弹窗（前端）
- [PrivacyConsentModal.tsx](../../../../frontend/src/components/meeting/PrivacyConsentModal.tsx)：改用 `ReactDOM.createPortal(..., document.body)` 脱离祖先层叠上下文（含全屏会议页 `z-50`），并将层级由 `z-[60]` 提升至 **`z-[65]`**（高于全部 `z-[60]` 弹窗/抽屉，低于 `Toaster` 的 `zIndex: 70`）。
- [App.tsx](../../../../frontend/src/App.tsx)：`showAutoProductTour` 增加 `meetingState === 'idle'` 条件；`productTourOpen` 改为 `!privacyModalOpen && (manualTourOpen || showAutoProductTour)`。隐私授权弹窗打开时立即释放 Radix `<Dialog>` 的焦点锁与遮罩（且**不**吞掉未确认的 `tourSeenVersion`，取消授权后自动恢复导览）。
- [MeetingPage.tsx](../../../../frontend/src/pages/MeetingPage.tsx)：同步注释。
- 回归单测：[wave22TourPrivacyLayering.test.tsx](../../../../frontend/tests/wave22TourPrivacyLayering.test.tsx)。

### 1.2 端到端实时解释 TTFT `P90` 余量优化（后端）
- [network.py](../../../../backend/app/core/network.py)：新增 `SharedHttpClientPool`（按 `(event_loop, kind, source, proxy_url, auth_digest)` 隔离、`OrderedDict` 有界 LRU `max_clients=8`、`keepalive_expiry=45.0s`、`trust_env=False`，仅用凭据 SHA-256 摘要做键不存明文）及 `NetworkPolicy.acquire_async_client` / `discard_pooled_client`（原 `async_client` 保持 100% 向后兼容）。
- [registry.py](../../../../backend/app/providers/registry.py) & [main.py](../../../../backend/app/main.py)：`ProviderRegistry` 持有池并在 `lifespan` `finally` 调用 `await provider_registry.aclose()`；`search_effective_hits_for_explain` 改用 `kb_repo.get_searchable_generation` 替代全量读取 `list_searchable_chunks`。
- [openai_compat.py](../../../../backend/app/providers/openai_compat.py)：`stream_chat` / `embed_texts` / `_probe_openai_compat` 复用连接池并显式传入单次 `timeout=httpx.Timeout(timeout_sec)`；连接池遇到陈旧连接 `httpx.RemoteProtocolError` 且尚未输出任何 token / 向量时，销毁旧客户端并允许**最多 1 次**新建连接重试。
- [service.py（KB）](../../../../backend/app/domain/kb/service.py)：`KBService.search` 将 BM25 缓存查找/打分放进后台线程任务，与 `await provider.embed_texts(...)` **真并发重叠**；保留 `post_gen_fingerprint` 写并发校验并在异常时安全取消回收后台任务；LanceDB 向量检索移入 `asyncio.to_thread`。
- [vector_store.py](../../../../backend/app/storage/vector_store.py)：`LanceVectorStore._connect` 懒缓存连接；移除 `search()` 内冗余的 `table.count_rows() == 0` 额外磁盘扫描。
- [service.py（Explain）](../../../../backend/app/domain/explain/service.py)：在 `kb_search_fn` 之前获取 `prior_segments`，新增**零正文/零密钥**的结构化 `logger.debug("Explain timing ...")` 分阶段耗时日志（使用 `DEBUG` 级别避免增加默认 `INFO` 日志量）。
- 附带修复测试缺陷：[test_m7_kb_scope_smoke.py](../../../../e2e/test_m7_kb_scope_smoke.py) 的 `live_backend` fixture 将未排空的 `stderr=subprocess.PIPE` 改为临时日志文件，消除 Windows `4,096 B` 管道缓冲满导致的 `e2e` 偶发死锁（实测原用例输出 `4,013 B`，仅差 `83 B` 即死锁）。
- 回归单测：[test_ttft_optimizations.py](../../../../backend/tests/test_ttft_optimizations.py)（7 项）。

---

## 2. 真云端 `n=8` TTFT 基准对比（`text-embedding-v4` + `qwen-plus`）

| 指标 | 优化前 `v1.13.0` 安装版（`n=8`） | 优化前 `v1.13.1` 安装版（`n=5`） | **优化后（本分支源码 `production` 态，`n=8`）** | 相对 `v1.13.0` |
| --- | ---: | ---: | ---: | ---: |
| **WS 端到端 TTFT `P50`** | `4,710.2 ms` | `4,037.8 ms` | **`765.2 ms`** | **`-83.8%`** |
| **WS 端到端 TTFT `P90`** | `5,541.2 ms` | `4,918.7 ms` | **`1,352.8 ms`** | **`-75.6%`** |
| **WS 端到端 TTFT `max`（首段冷连）** | `6,011.7 ms` | `5,056.0 ms` | **`2,512.7 ms`** | **`-58.2%`** |
| **热态 TTFT `P50` / `P90`（#2–#8）** | — | — | **`729.0 ms` / `819.0 ms`** | 亚秒级响应 |
| **分阶段 `kb_search_ms`（冷→热）** | ~`2,200 ms` | — | **`2,084 ms` → `267–522 ms`（`P50=343.0 ms`）** | 省去重复 TLS 握手 |
| **分阶段 `llm_ttft_ms`（全量）** | ~`2,500 ms` | — | **`313–468 ms`（`P50=383.0 ms`、`P90=430.8 ms`）** | 首段即复用同域名连接 |
| **PRD G1（`P90 ≤ 5,000 ms`）** | ❌ | ✅（余量仅 `81 ms`） | ✅（**余量 `3,647 ms`**） | — |
| **格式服从率 / 误标 / Mock** | `100%` / `3` / `0` | `100%` / `0` / `0` | **`100%` / `0` / `0`** | — |

> **Anti-Fake 边界说明**：本次 TTFT 基准为源码态 `production` 模式（`MC_RUNTIME_PROFILE=production`）+ 隔离构建前端 + 真实百炼云端 `text-embedding-v4` / `qwen-plus`；**不包含**完整重新打包安装 `.exe`（留待下一补丁版本发布时重建验证）。`per_segment_timings` 记录了前 `7` 段 DEBUG 日志，`ws_ttft_samples_ms` 覆盖全部 `8/8` 段；正式 `%APPDATA%\Meeting Copilot\` 数据库指纹前后未变（`prod_appdata_untouched: true`）。

---

## 3. UI 实测结果

- 在隔离 Electron + 新构建前端中预置旧版 `tourSeenVersion="1.0.0"` 触发自动导览弹窗，随后点击开始监听：
  - `tour_visible_before_consent: true`
  - `consent_present: true`、`consent_in_body: true`、`consent_z_index: "65"`
  - `tour_present_during_consent: false`
  - `confirm_btn_hit_test_ok: true`
- 截图目检通过：[01-privacy-consent-above-tour.png](01-privacy-consent-above-tour.png)（无遮挡、无错位、「我已知晓，开始监听」直接可点）。

---

## 4. 全量自动化门禁结果（7/7 GREEN）

- `python tools/check-architecture.py`：**`5/5 PASS`**（`0` 违规）
- `python -m unittest discover -s tools`：**`47 OK`**
- `pytest backend/tests -q`：**`687 passed`**（原 `680` + 修复后新增 `test_ttft_optimizations.py` `7 passed`）
- `pytest e2e -q`（清代理）：**`34 passed in 150.40s`**（`0` skip）
- 隔离干净前端目录（`npm ci`）：
  - `npm run typecheck`：exit `0`
  - `npm test`：**`69 files / 412 passed`**（含新增 `wave22TourPrivacyLayering.test.tsx`）
  - `npm run build`：exit `0`
- 脱敏扫描：`SECRET_SCAN_HITS=0`

## 5. 证据清单

- [ttft_benchmark_evidence.json](ttft_benchmark_evidence.json)
- [01-privacy-consent-above-tour.png](01-privacy-consent-above-tour.png)
