# Wave 2（M2 知识库与混合检索）收尾集成审查报告

- **审查日期**：2026-11-20
- **审查对象**：`develop` HEAD `edb96b5`（已按序合入 PR `#6` / `#8` / `#7`）
- **审查结论**：**Wave 2 全部 3 项任务达成 DoD，全量 Linux CI 与 Windows 本机跨进程复测（含真实 PRD 文档上传与混合检索 Top-1 命中）全部通过；允许收口，不自动启动 Wave 3、不发布 `main`**

---

## 1. 已合入 PR 与提交核对

| Issue | PR | Merge Commit | 角色与范围 | 审查与加固闭环 |
|---|---|---|---|---|
| `M2-QA-001` | `#6` | `9db2aa1` | QA（`tools/`, `e2e/`, `ci.yml`） | 0 Blocking / 0 High；架构门禁加固至 10 条正反例，开启前端 npm 缓存，新增 M2 跨进程冒烟套件 |
| `M2-BE-001` | `#8` | `1ba4da8` | Backend（`backend/**`） | 0 Blocking；按审查意见补齐原子写盘 `os.replace` 与 per-KB `asyncio.Lock`（commit `2a63a24`），全量通过新版 CI 含 M1+M2 冒烟 |
| `M2-FE-001` | `#7` | `edb96b5` | Frontend（`frontend/**`） | 0 Blocking；按审查意见补齐上传队列单飞行防重入锁、`.docx` 表格 `\|` 转义还原与非 JSON 404/409 通用兜底（commit `ddf4513`） |

---

## 2. 自动化验证证据（精确命令与结果）

### 2.1 GitHub Actions `develop` Push 全量验收 CI（Linux）
- **Run**：https://github.com/nieshengkang/meeting-copilot/actions/runs/44734372182（HEAD `edb96b5`）
- **结果**：**6/6 全部 SUCCESS**：
  - `inventory`: **success** (6s)
  - `architecture-gate`: **success** (7s)
  - `governance-check`: **success** (5s)
  - `backend`: **success** (37s)
  - `frontend`: **success** (41s)
  - `contract-smoke`: **success** (44s — 真实运行 M1+M2 全部跨进程冒烟)

### 2.2 本机 Windows 11 全量复测（`Python 3.13.14` / `Node v22.23.2`）
1. **架构门禁正反例测试**：`python -m unittest discover -s tools -p "test_*.py" -v`
   - **PASS**：`Ran 10 tests in 1.126s — OK`
2. **静态架构红线全仓扫描**：`python tools/check-architecture.py`
   - **PASS**：5 条规则全执行，**0 skipped，0 violations**（`NO_WILDCARD_BIND` 35 文件、`NO_CROSS_DOMAIN_IMPORT` 7 文件、`NO_API_DIRECT_SQLITE` 8 文件、`NO_PROVIDER_IMPORT_API` 6 文件、`NO_RENDERER_NODE_IMPORT` 23 文件）
3. **后端单测与集成测试**：`.\backend\.venv\Scripts\pytest.exe backend/tests -q`
   - **PASS**：**`109 passed, 1 warning in 13.38s`**（原 59 条 M1 + 50 条 M2）
4. **跨进程契约冒烟测试（M1 + M2 全量）**：`.\backend\.venv\Scripts\pytest.exe e2e/ -v`
   - **PASS**：**`10 passed in 15.91s`**（M1 5/5 + M2 5/5 全部真实子进程执行，0 skipped）
5. **前端类型检查、单测与构建**：`npm run typecheck` + `npm test` + `npm run build`
   - **PASS**：TS 零错误、Vitest **`45/45 passed`**（9 文件，原 27 + 新增 18）、Vite 渲染层 + Electron 主进程编译通过
6. **编译后 Electron `BackendManager` ↔ 真实 Python 后端 + 真实 PRD 文件端到端检索验证**：
   - 将仓库真实文档 `docs/01-prd/01-PRD-Meeting-Copilot-v1.0.md` 通过 `FormData`（`Origin: null` + `X-MC-Token`）上传至默认知识库：
     - 返回 `201`，`status=ready`，自动识别版本 `version=V1.0`，切片 `chunks=37`，`is_mock=true`；
   - 发起混合检索 `POST /api/v1/kb/search`（问题：`积分过期改成滚动12个月和自然年清零有什么区别`，`meeting_topic=会员积分V3评审`，`terms=["滚动12个月"]`）：
     - 返回 `200`，`hits=3`，`is_mock=true`；
     - **Top-1 精准命中**：`会议需求评审助手（Meeting Copilot）PRD › 3. 用户与场景 › 3.2 核心场景`（`vector_score=0.518358`，`bm25_score=48.169542`，RRF `score=0.032522`）；
   - 退出清理干净，零残留进程。

---

## 3. Anti-Fake 诚实边界与未验收项

| 类别 | 当前状态 | 说明 |
|---|---|---|
| SQLite / LanceDB `0.41.0` / `python-docx` / `jieba` / `rank_bm25` | **已真实运行通过** | Linux CI + Windows 本机双重验证 |
| 向量检索（默认） | **Mock Embedding（64 维确定性归一化）** | 强制返回 `is_mock=true` 并在 UI 显示「模拟模式」徽标 |
| 真实云端 OpenAI 兼容 Embedding / 本地真实 Ollama 服务 | **NOT_EXECUTED** | 需人工在设置页填入真实 Key 或启动本机 Ollama 后验证 |
| Electron 桌面窗口拖拽上传 / 冲突弹窗 / 原文抽屉目视体验 | **待人工本机点按体验** | 主目录 `develop` 已构建就绪，可随时执行 `npm run start` 体验 |
| 首次冷启动 `jieba` 词典加载延迟（约 0.8s） | **已观察记录** | 首查 `latency_ms=892ms`（含 `jieba` 首次载入词典），后续查询显著更快；M4 实时阶段可考虑启动预热 `jieba.initialize()` |

## 4. 遗留风险与后续建议

1. **Wave 3 前置观察项 `OD-001`（M3 部分）**：进入 Wave 3（M3 双路音频采集与腾讯云实时 ASR）规划前，需先干跑核验 `pyaudiowpatch` 与 `soxr` 在当前 Windows Python `3.13.14` 下的预编译包情况。
2. **Wave 2 后续轻度优化备忘（非阻断）**：`e2e/test_m2_kb_smoke.py` 的 404 自动 skip 分支可在 Wave 3 移除以防路由回退静默跳过；`KBService` 同步解析/分词可在 M3/M4 实时音频共进程前通过 `asyncio.to_thread` 下沉避免阻塞事件循环。
