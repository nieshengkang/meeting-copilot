# Wave 28 Batch I 独立交付复核报告（BATCH1_REVIEW）

- **复核角色**：独立 Delivery Reviewer（只读审查，非实施方）
- **被审工作树**：`F:/chongwu-projects/meeting-copilot-w28-b1`
- **分支 / 提交范围**：`feat/wave28-batch1`（`e41b8a39093114097414400665efba83d17009d8..ac216c1`，共 5 个按卡隔离提交）
- **主工作区基线校验**：`f:/chongwu-projects/meeting-copilot` 保持 `feat/wave23-agent-trust-core @ 719b2b6e9f728c968ac45d76db1c480bcdc38eaa`（只读未改动）
- **复核依据**：`ACCEPTANCE.csv`（`W28-01-01 ~ W28-04-04`）、`CCR-035/RUNTIME.md`、`CCR-035/G-DOC.md`、`FILES.csv`
- **最终结论**：**`APPROVE_WITH_NOTES`**（0 Blocking / 0 High / 5 Medium / 5 Low；准许 Batch I 归档并作为后续 `T35-3/4/5` 与 `G1/G2/G3` 另审的工程证据，**不自动授权 Batch II–IV、真实数据、合并或发布**）

---

## 1. 范围与红线合规审查

| 检查项 | 独立核验结果 | 判定 |
|---|---|---|
| 改动文件清单 | `git diff --name-only e41b8a3...` 共 **23** 个文件：**16** 个白名单代码/治理/锁/夹具文件（精确对应 `FILES.csv` 第 2–17 行）+ **7** 个证据文件（`planning/progress/2026-12-28/wave28/{M28-GOV-001,M28-QA-001,M28-BE-001,M28-OPS-001}/`） | PASS |
| 按卡唯一写手 | 5 个提交（`56bcf88` GOV、`2863fff` QA、`4bf248a`/`c795a20` BE、`ac216c1` OPS）无跨卡混写，工作树 `git status --short` 干净、无未跟踪文件 | PASS |
| 禁止触碰目录/文件 | `AGENTS.md`、`WORK_STATE.md`、`docs/**`、`planning/ISSUE_CATALOG.csv`、`backend/app/main.py`、`backend/entry_packaged.py`、`frontend/**` 零修改 | PASS |
| 基线 blob 与哈希 | 3 个既有修改文件（`pyproject.toml`、`meeting_copilot_backend.spec`、`build-win-installer.ps1`）在 `e41b8a3` 的 blob SHA 与 `FILES.csv`/`BASELINE.csv` 完全一致；`BASELINE.csv` 全部 9 项 SHA-256（5 契约 + 4 设计 PNG）与 `APPROVAL.md` 额外 2 项 SHA-256 均与主仓库磁盘文件一致；`jieba-0.42.1.tar.gz` sdist 哈希与双锁注释一致；8 个冻结 `.exe` 的 SHA-256 均与 `manifest_*.json` 和 `smoke_*.json` 一致 | PASS |
| Schema 与零外发边界 | `database.py` 维持 `SCHEMA_VERSION = 8`，零迁移、零 DB 写入、零签名/NSIS/上传/发布触达 | PASS |
| 独立复跑只读门禁 | `tools/check-architecture.py`：5 规则 0 跳过 0 违规 PASS；`check_fixtures.py --mutations`：PASS（4/4 变异检出）；4 个隔离 venv `pip check`：4/4 exit 0；`pytest -p no:cacheprovider -q backend/tests/test_m28_be_001.py`：`cp311-ordinary` 4 passed/2 skipped、`cp311-candidate` 6 passed、`cp313-ordinary` 4 passed/2 skipped、`cp313-candidate` 6 passed | PASS |

---

## 2. 安全与 Fail-Closed 保障核验

- **`is_w28_agent_build()` 默认关闭且不可伪造**（`backend/app/agent/__init__.py`）：非 `sys.frozen` 环境恒返回 `False`；冻结环境仅读取 PYZ 内 `_w28_build_flags`，显式拒绝 `SourceFileLoader`（松散外部 `.py` 无法伪造），且使用 `is True` 严格恒等判断。环境变量 `W28_AGENT_BUILD`、`MC_W28_AGENT_BUILD`、CLI 参数均无法开启。
- **不急加载与无 Mock 兜底**：子进程实测导入 `app.agent` 和 `app.main` 均不加载 `langgraph`/`langsmith`；缺依赖时抛出 `GraphUnavailableError` / `check_runtime_availability()` 返回 `(False, "langgraph_unavailable:...")`，零 Mock 替代。
- **追踪污染阻断**：`disable_tracing_env()` 在导入 `langgraph` 前及每次 `start()`/`resume()` 前清除全部 `LANGSMITH_*` / `LANGCHAIN_*` 环境变量（含 API Key、Endpoint）并显式置 `false`，`config` 中固定 `callbacks=[]`、`tags=[]`、`metadata={}`。`test_m28_be_001.py` 在双 ABI 候选 venv 下注入假 Key/Endpoint 并 hook `socket.getaddrinfo`/`socket.create_connection`，新增 DNS/连接尝试均为 0，退出后 API Key 为 `None`。
- **8 组冻结产物 PYZ 独立审计**（`CArchiveReader` 直读）：

| ABI | 产物 | PYZ 模块总数 | `langsmith.*` 模块数 | 关键模块核验 |
|---|---|---:|---:|---|
| `cp311` | `ordinary` | 2,398 | 0 | 仅 `fastapi`/`uvicorn`；**零泄漏** `app.agent`/`_w28_build_flags`/`langgraph`/`langchain_core`/`langsmith`/`meteorjson` |
| `cp311` | `candidate` | 3,411 | 516 | 含 `_w28_build_flags`（无松散 `.py`）、`app.agent`、`app.agent.runtime`、`langgraph`、`langgraph.checkpoint.memory`、`meteorjson`；**排除** `app.agent.probe` |
| `cp311` | `probe` | 2,553 | 516 | 含 `app.agent.probe`/`runtime`/`langgraph.checkpoint.memory`；**排除** `fastapi`/`uvicorn` |
| `cp311` | `missing_dep` | 3,410 | 516 | 相比 `candidate` 精确少 1 个模块 `langgraph.checkpoint.memory`（差 18,909 B） |
| `cp313` | `ordinary` | 2,374 | 0 | 同上，**零泄漏** |
| `cp313` | `candidate` | 3,387 | 516 | 同上，**排除** `app.agent.probe` |
| `cp313` | `probe` | 2,536 | 516 | 同上，**排除** `fastapi`/`uvicorn` |
| `cp313` | `missing_dep` | 3,386 | 516 | 相比 `candidate` 精确少 1 个模块 `langgraph.checkpoint.memory`（差 18,350 B） |

- **哨兵扫描**：`probe.py` `sentinel_audit` 在暂停、完成、关闭后三阶段检查 `storage`/`writes`/`blobs`，哨兵命中均为 `0`；`close()` 删除线程后复核三容器均为空（`cleanup_verified: true`）。

---

## 3. 依赖与许可证审计（重点：`meteorjson==3.13.0`）

- **全量 22 个 `W28_DELTA` 包逐一核对 wheel `METADATA`**：
  - 其余 21 包均为宽松许可：`MIT`（`langchain-core`、`langchain-protocol`、`langgraph`、`langgraph-checkpoint`、`langgraph-prebuilt`、`langgraph-sdk`、`langsmith`、`truststore`）、`Apache-2.0`（`distro`、`requests`、`requests-toolbelt`、`tenacity`）、`BSD-3-Clause`（`httpcore2`、`httpx2`、`jsonpatch`、`jsonpointer`、`uuid-utils`、`zstandard`）、`BSD-2-Clause`（`xxhash`）、双选 `Apache-2.0 OR MIT`（`ormsgpack`、`sniffio`）。均与 `delta_licenses.json` 一致。
  - **特殊关注 `meteorjson==3.13.0`**：
    - **引入链**：`langgraph==1.3.6` → `langchain-core==1.9.7` → `langsmith==0.18.3` → `meteorjson>=3.13.0; platform_python_implementation != 'PyPy'`（仅作 `orjson` 迁移替身）。
    - **许可证**：`MPL-2.0 AND (Apache-2.0 OR MIT)`（`MPL-2.0` 弱传染 / **文件级 Copyleft**）。
    - **PyInstaller `--onedir` 再分发义务评估**：`meteorjson/meteorjson.cp{311,313}-win_amd64.pyd` 以独立二进制文件存在于 `_internal/meteorjson/`，按 MPL-2.0 §1.7 构成 *Larger Work*，**不会传染**主应用专有/MIT 代码，只要我们不修改 `meteorjson` 自身文件。
    - **已满足项**：两份 `candidate` 产物中均已随包保留 `_internal/meteorjson-3.13.0.dist-info/licenses/{LICENSE-APACHE,LICENSE-MIT,LICENSE-MPL-2.0}` 及 `sboms/meteorjson.cyclonedx.json`。
    - **对外发布前须补义务**（非 Batch I 阻塞，若未来分发候选包则必做）：① 在安装包第三方声明/关于页显式披露 `meteorjson` 的 MPL-2.0 与 Apache-2.0/MIT 许可；② 按 MPL-2.0 §3.2 提供 `meteorjson==3.13.0` 对应源码获取地址或随附源分发（与 `sha256=d583d102...`/`da3c4f66...` 对应）。
    - **重要生命周期风险（独立复核新发现）**：wheel `METADATA` 声明 `Development Status :: 3 - Alpha`，且 README 明确标注：*「This is a temporary fork to help during the migration. Trail of Bits commits to a six-months maintance window, stopping May 31st 2027.」* Batch II/IV 及长期选型须跟踪 `langsmith` 回迁 `orjson` 或升级计划，避免 2027-05-31 后陷入无维护状态。
- **COMMON 段跨 ABI 差异核对**：`cp311` 含 67 包、`cp313` 含 66 包；差异仅两处：`overrides==7.7.0` 仅 `cp311`，`numpy` 为 `2.4.6`（`cp311`）vs `2.5.5`（`cp313`）。

---

## 4. 双 ABI 体积与冷启动指标分析

| 指标 | `cp311`（`run2`） | `cp313`（`run2`） | 门禁阈值 | 余量 / 观察 |
|---|---:|---:|---|---|
| `ordinary` onedir 体积 | 576.44 MiB (604,441,071 B) | 573.36 MiB (601,216,757 B) | — | — |
| `candidate` onedir 体积 | 587.21 MiB (615,738,669 B) | 584.10 MiB (612,475,393 B) | — | — |
| 体积增量（`candidate - ordinary`） | **+10.77 MiB** (11,297,598 B) | **+10.74 MiB** (11,258,636 B) | ≤ 50 MiB | 余量充足（~39.2 MiB） |
| `probe` onedir 体积 | 98.27 MiB (103,047,720 B) | 95.11 MiB (99,725,385 B) | — | 独立小探针 |
| 冷启动成功率 | 10/10 vs 10/10 | 10/10 vs 10/10 | 10/10 | 均无失败 |
| `ordinary` 冷启动中位数（均值 ± 标准差） | 3,094.93 ms (3,141.00 ± 158.32) | 2,874.57 ms (2,900.79 ± 151.86) | — | 区间 `[2961, 3386]` / `[2710, 3182]` |
| `candidate` 冷启动中位数（均值 ± 标准差） | 3,229.77 ms (3,156.80 ± 221.90) | 3,143.27 ms (3,144.81 ± 112.32) | — | 区间 `[2866, 3457]` / `[2975, 3406]` |
| 冷启动中位数增幅（均值增幅） | **+4.36%** (+0.50%) | **+9.35%** (+8.41%) | ≤ 10.00% | **`cp313` 仅剩 0.65 个百分点（~18.8 ms）余量！** |
| 配对差值 `candidate - ordinary` | 6/10 慢于 ordinary | **9/10 慢于 ordinary** | — | `cp313` 后 5 轮持续慢 +265 ~ +391 ms，呈系统性回归 |
| 峰值工作集（中位数） | 153.55 vs 153.83 MiB | 154.28 vs 154.64 MiB | — | 几乎无增幅（< 0.4 MiB） |

> **关键观察**：`cp313` 在 `app.agent` 未被启动导入的情况下仍出现 `+268.70 ms`（`+9.35%`）的系统性冷启动变慢（均值 `+8.41%`、9/10 配对变慢），极可能来自 PyInstaller PYZ TOC 膨胀（`+1,013` 模块，含 **516 个未使用的 `langsmith.*` 模块**）及 `_internal/` 新增 **367** 个松散文件引发的启动扫描开销。一旦 Batch II 接入 `routes_agent.py` 与 `prepare.py`，`cp313` 极易突破 `10%` 门禁。

---

## 5. 16 项逐条验收矩阵（`W28-01-01 ~ W28-04-04`）

| 验收ID | 任务 | 状态 | 独立复核说明与证据 |
|---|---|---|---|
| `W28-01-01` | M28-GOV-001 | **PASS** | `verification.json` 记录缺 `DEV-I`、仅 D01–D12、缺 `backend/pyproject.toml` 三负例均逐项报出并阻断 |
| `W28-01-02` | M28-GOV-001 | **PASS** | `BASELINE.csv`/`APPROVAL.md` 锁定 `develop@e41b8a39...`、对照 `HEAD@719b2b6e...`、默认 `v8` 与隔离 `v9`，blob 无交叉差异 |
| `W28-01-03` | M28-GOV-001 | **PASS** | 4 张设计 PNG SHA-256 与主仓库实文件完全一致，`verification.json` 覆盖缺失与替换检测 |
| `W28-01-04` | M28-GOV-001 | **PASS** | `verification.json` 覆盖并发写手与漏来源负例；本批 23 改动文件与 `FILES.csv` 唯一写手完全吻合 |
| `W28-02-01` | M28-QA-001 | **PASS** | `S15_self_on` 终态 `clear=2, review=1, unseen=1, incomplete=0`，`wrap_topic_ids=["T3","T4"]`，复跑 `check_fixtures.py` 通过 |
| `W28-02-02` | M28-QA-001 | **PASS** | 16 子集 × 2 开关 = 32 组 × 7 步全覆盖，未选项在 `states`/`wrap`/`refs` 计数恒为 0 |
| `W28-02-03` | M28-QA-001 | **PASS** | `S15_self_off` 终态 `clear=0, review=3, unseen=1, incomplete=0`，`mic` 句零泄漏，未凭 `24:20`/`25:14` 证成两项调整后时限 |
| `W28-02-04` | M28-QA-001 | **PASS_WITH_NOTE** | 独立复跑 4 项变异（改金标、删撤回、换题号、模拟产品读 `gold.json`）均检出；另注：对 `T3`/`T4` 在中间子集（`S04..S14`）各步的语义断言主要依赖哈希锁定（见 Low-I） |
| `W28-03-01` | M28-BE-001 | **PASS_WITH_NOTE** | 双 ABI 四组 venv 离线复装 `pip check` 全 exit 0、双锁哈希校验通过；注：`lock_metadata.json` 缺逐包许可/依赖树/解析器/包源字段，且 66–67 COMMON 包无独立许可清单（见 Medium-C），`meteorjson` 含 Alpha/EOL 风险（见 Medium-A） |
| `W28-03-02` | M28-BE-001 | **PASS** | 双 ABI 实装 LangGraph 复跑 `pytest` 全部 6/6 通过：接受 `DONE`（仅返回已选槽）、拒绝 `CANCELLED`、过期 `EXPIRED`、空集 `DONE`，二次恢复被拒（`not_waiting`），`cleanup_verified=true` |
| `W28-03-03` | M28-BE-001 | **PASS_WITH_NOTE** | 篡改哈希、漏传递包 `xxhash`、双方向交换 ABI 均 `rc=1` 拒绝；追踪污染下 DNS/TCP hook 记录 0 次外连。注：漏包负例仅测了 `cp313`，且进程内 monkeypatch 未监控后台线程数与 C/Rust 底层 socket（见 Low-I） |
| `W28-03-04` | M28-BE-001 | **PASS_WITH_NOTE** | 暂停/完成/关闭三阶段哨兵扫描 0 命中，普通启动不导入图。注：`probe.py` 未真正把哨兵注入异常对象/stdout 路径测试，待 Batch II `M28-BE-002` 补强（见 Low-F） |
| `W28-04-01` | M28-OPS-001 | **PASS_WITH_NOTE** | 8 组产物清单与 `exe_sha256` 全部一致，PYZ 审计确认隔离严格、体积增量 10.77/10.74 MiB、冷启动 10/10。注：`cp313` 冷启动余量仅 0.65 pp（见 Medium-B）；`manifest_*.json` 中 `probe` 指向 `freeze_probe_r2` 而其余三组指向 `freeze_run1`（见 Medium-D）；按 Batch I 范围未跑 Electron UI 点击旧页 |
| `W28-04-02` | M28-OPS-001 | **PASS_WITH_NOTE** | `probe.exe` 完成接受/拒绝/过期/空集/哨兵及非法参数拒绝（`rc=2`）；注：`pause_only` 与 `resume_unknown` 以顺序双子进程验证无持久化且拒收旧票，未实测对存活子进程强杀（`TerminateProcess`）后再启（见 Low-I） |
| `W28-04-03` | M28-OPS-001 | **PASS_WITH_NOTE** | `missing_dep` PYZ 精确缺失 `langgraph.checkpoint.memory` 且健康/鉴权正常，普通包零候选依赖；注：因 Batch I 尚未接通 HTTP `routes_agent.py`，`missing_dep` 运行期返回「图不可用」由单元测试验证，待 Batch IV 复冻实测（符合 `RUNTIME.md` §2 分批边界） |
| `W28-04-04` | M28-OPS-001 | **PASS_WITH_NOTE** | `smoke_cp313.json` 中 7 项预检负例（非法变体、跳过构建、跳过冒烟、拒绝 `Desktop` 阶段、输出指向常规 `dist`、缺 ONNX 模型零下载、复用非空目录）全部 `rc=1` 且错误信息精确匹配；注：`smoke_cp311.json` 中 `preflight_negatives` 为空数组 `[]`（见 Medium-D） |

汇总：**PASS 8 项 / PASS_WITH_NOTE 8 项 / FAIL 0 项 / NOT_EXECUTED 0 项**。

---

## 6. 分级问题清单（Findings）

### Blocking（0） / High（0）
无阻断性或高危缺陷。

### Medium（5）

1. **[Medium-A] `meteorjson==3.13.0` 的 MPL-2.0 再分发义务与 Alpha/2027-05-31 停维风险**
   - 位置：`backend/locks/w28-cp{311,313}-win_amd64.txt`、`planning/progress/2026-12-28/wave28/M28-BE-001/delta_licenses.json`
   - 事实：`langsmith==0.18.3` 传递引入 `meteorjson==3.13.0`（`MPL-2.0 AND (Apache-2.0 OR MIT)`，独立 `.pyd` 文件，不传染应用代码，且许可文件已打入 `_internal/meteorjson-3.13.0.dist-info/licenses/`）。但 wheel `METADATA` 标注 `Development Status :: 3 - Alpha`，README 声明维护窗口仅至 **2027-05-31**。
   - 建议：Batch II/IV 前登记 MPL-2.0 §3.2 源码获取义务与安装包第三方声明条目，并跟踪 `langsmith` 回迁 `orjson`。

2. **[Medium-B] `cp313` 冷启动中位数增幅 `+9.35%`，距 `10%` 红线仅剩 `0.65` 个百分点（~18.8 ms）**
   - 位置：`planning/progress/2026-12-28/wave28/M28-OPS-001/smoke_cp313.json`、`backend/meeting_copilot_backend.spec`
   - 事实：`cp313` 候选 9/10 配对慢于普通包（均值 `+8.41%`，中位数 `+9.35%`，后 5 轮差值 `+265 ~ +391 ms`），明显高于 `cp311`（中位数 `+4.36%`，均值 `+0.50%`）。
   - 建议：在 Batch II 接线前先对 spec 瘦身（排除未使用的 `langsmith.*` 516 个模块及 `langchain_core` 非必要资源/文档加载器），否则接入 `routes_agent.py` 后极易击穿 10% 阈值。

3. **[Medium-C] `lock_metadata.json` 元数据字段未完全对齐 `RUNTIME.md` §1**
   - 位置：`planning/progress/2026-12-28/wave28/M28-BE-001/lock_metadata.json`
   - 事实：仅记录 `{name, version, group, wheel, sha256, size_bytes}`，缺少每包 `license`、依赖树、解析器版本、包源 URL，以及对 `overrides`（仅 cp311）和 `numpy`（2.4.6 vs 2.5.5）跨 ABI 差异的说明。
   - 建议：补齐 COMMON 段许可清查与解析元数据字段（可随下次换锁/Batch II 同步更新）。

4. **[Medium-D] `smoke_cp311.json` 缺 `preflight_negatives` 且 `manifest_*.json` 混用两轮冻结目录**
   - 位置：`planning/progress/2026-12-28/wave28/M28-OPS-001/smoke_cp{311,313}.json`、`F:/chongwu-projects/.w28-b1-scratch/manifests/manifest_cp*.json`
   - 事实：`W28-04-04` 7 项负例仅在 `smoke_cp313.json` 执行并落盘，`smoke_cp311.json` 为 `[]`；同时 `probe` 指向 `freeze_probe_r2/`，而 `ordinary`/`candidate`/`missing_dep` 指向 `freeze_run1/`。
   - 建议：在说明文档注明 `probe` 复冻原因，并在 Batch IV 复冻时统一为同一次 `run_id` 目录且双 ABI 均落盘负例结果。

5. **[Medium-E] `meeting_copilot_backend.spec` 使用 `collect_all("langchain_core")` 且静默吞异常**
   - 位置：`backend/meeting_copilot_backend.spec:65-69`
   - 事实：对 7 个包循环执行 `collect_all(pkg)` 并以 `except Exception: continue` 吞掉错误，导致拖入 516 个未用 `langsmith.*` 模块和 367 个松散文件（与 `RUNTIME.md` §2「禁止全量递归收集外部集成包」精神偏离），且若必需包 `langgraph`/`langgraph_checkpoint` 异常可能被静默掩盖。
   - 建议：改为白名单子模块收集，仅对真正可选的 `orjson` 允许跳过；并把第 10 行 docstring 误写的 `_build_flags.py` 修正为 `_w28_build_flags.py`。

### Low（5）

6. **[Low-F] `probe.py` `sentinel_audit` 未覆盖异常对象与 stdout/stderr 路径**（`backend/app/agent/probe.py:158-184`）：仅扫描 saver 内容而不注入真实异常路径。Batch II `M28-BE-002` 需补异常对象携带哨兵的脱敏测试。
7. **[Low-G] `runtime.py` 使用同步 `invoke`/`delete_thread`**：满足 Batch I 探针需要，Batch II `runner.py` 须按 `RUNTIME.md` 切换为异步 `ainvoke`/`adelete_thread` 并补强 `disable_tracing_env()` 作用域评估。
8. **[Low-H] `scripts/build-win-installer.ps1` 保持 UTF-16LE BOM 编码**：`git diff` 默认显示为 `Bin`，审阅需 `git diff -a` 或 UTF-16 解码；代码逻辑本身正常且中文注释完好。
9. **[Low-I] 几处测试覆盖可进一步收紧**：
   - `w28_graph_smoke.py:412` 中 `cand_has_runtime` 用了 `or`（建议改为 `and`）；
   - `w28_graph_smoke.py:442-443` 顺序跑 `pause_only` 与 `resume_unknown`，未实测强杀暂停中的子进程再重启；
   - `negative_install_checks.json` 的 `missing_transitive_pkg` 仅覆盖 `cp313`；
   - `test_m28_be_001.py` 追踪污染测试未校验后台线程数和原生扩展底层 socket；
   - `check_fixtures.py` 未显式逐一校验 `S04..S14` 中 `T3`/`T4` 的中间步骤预期（依赖整文件哈希锁定）。
10. **[Low-J] `StarletteDeprecationWarning` 噪音**：`ordinary` venv 跑 `pytest` 时出现既有 `httpx` vs `httpx2` 弃用提示，非 Wave 28 回归，无需本批处理。

---

## 7. 总结与后续准入建议

- **Batch I 结论**：**`APPROVE_WITH_NOTES`**。工作树隔离严格、红线零越界、8 组产物 PYZ 与哈希核对全部准确、双 ABI 依赖与探针测试全部通过，可按 `APPROVE_WITH_NOTES` 归档本报告。
- **进入 Batch II 前建议优先处理**：
  1. 人工 CTO 另行签审 `T35-3/4/5`、`G1/G2/G3` 及 `DEV-II`；
  2. 先排期 **Medium-E + Medium-B**（精简 `langsmith.*` 静态收集，把 `cp313` 冷启动压回安全余量区间），避免接线后突破 `10%` 红线；
  3. 跟踪 **Medium-A**（`meteorjson` MPL-2.0 源码声明与 2027-05-31 迁移）和 **Medium-C**（补齐 `lock_metadata.json` 许可/依赖树字段）。
