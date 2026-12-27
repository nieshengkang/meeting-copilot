# B1～B3 规划核验与后续验收手册

2026-12-27 · [任务表](../../../B1_B3_QUALITY_PLAN.md) · [CCR-030](../../../ccr/CCR-030-agent-quality-draft.md) · [验收矩阵](../../../ccr/CCR-030/ACCEPTANCE.md) · [登记表](ACCEPTANCE.csv) · [本地差异指纹](BASELINE.csv)

## 本次核验

本轮只读核对项目文档、当前源码、既有测试与上轮报告。按规划职责共 4 个智能体参与，分批设计后交叉复审。用 PowerShell、Python 标准库及 Git 静态检查目录、文档相对链接和表格、编号、覆盖关系、CSV 行内容与 20 份原有本地文件的 SHA-256。差异检查使用 `git diff --check -- planning/OPEN_DECISIONS.md`，新文件另查行尾和表格。只更新规划和裁决记录。

| 项目 | 核验口径 |
| --- | --- |
| 关联 | P1-01～03 与 P2-04～10 均有任务，L1～5 与 T30-1～6 分别列明已定和待定 |
| 编号 | 18 张卡。B1 19 组、B2 17 组、B3 16 组。矩阵每个编号唯一，和 CSV 的任务、输入、条件及证据相同 |
| 初始状态 | 52 组全部 NOT_EXECUTED。试点指标是验收要求，没有本轮质量分数 |
| 文件 | 本机 develop 为 2a174ac，内测提交 c54b317。清单逐文件核对 7 个运行文件和 13 个回归文件。哈希用于识别文字变动，合入其他基线后须重做语义回归 |
| 范围 | 没有运行产品或读入会议资料，没有审批或实施技术暂停，没有执行 S14、实云、合并、打包和发布 |

交叉复审已将三个易漏条件写入验收。跨块范围要复核既有 chunk_index。MCP 预览超长不发票，已批准的回包则按整项裁剪。B3 计分要核对折叠项能否实际打开，同时防止同一复核人分两次看到同链材料和快速错答压低耗时。

## 获准开工后的执行模板

下列为**拟执行命令**，本轮没有运行产品回归。要求使用独立工作树与虚拟环境、仅合成数据库、无云端凭据和新建空输出目录。每条命令核验退出码，失败保留原始记录。按获批基线调整测试宿主，不能在用户资料目录运行旧版写入演示。

```powershell
$out = Join-Path $PWD ("tools/eval/out/ccr030-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $out
$env:PYTHONPATH = "$PWD/backend"
python tools/check-architecture.py
python -m unittest discover -s tools -p "test_*.py"
python -m pytest backend/tests "--junitxml=$out/be.xml"
npm --prefix frontend run typecheck
npm --prefix frontend test -- --maxWorkers=2 --minWorkers=1 --reporter=default --reporter=junit "--outputFile.junit=$out/fe.xml"
npm --prefix frontend run build
npm --prefix frontend run build:renderer -- --mode review "--outDir=$out/renderer"
node frontend/decisionMemory.build.mjs "$out/candidate"
python -m pytest e2e "--junitxml=$out/e2e.xml"
python -B -X utf8 e2e/wave23_compat.py
python -B -X utf8 e2e/wave27_review_browser.py
python tools/eval/check_wave23.py "$out/be.xml" "$out/fe.xml"
node e2e/j4_desktop.cjs (Get-Command python).Source
node e2e/review_http_cache.cjs
python e2e/j4_capacity.py
```

- 前述桌面及 J4 契约脚本在暂停策略落地后要分别适配受管拒绝和隔离夹具正例。缓存脚本来自本地差异清单，未纳入目标树时不能假装已执行。已有 64 个场景单独报告。合成 Provider、本机 HTTP 和原生确认替身不计入实云或真实签发。
- B3 评测器是拟建工具。其命令格式和固定参数随卡片实现后冻结，提交手算自测、脚本版本与无答案泄漏检查。真实留出材料禁止放在上述输出目录。权限和封存条件不足时只验合成路径，不生成真实达标结论。
- 执行者在获准的新日期目录另存登记表，不覆盖本次模板。对每个子场景提交输入类别、精确构建与配置、预期、实得、重跑差异、脱敏证据位置及责任人，禁止带入真实正文或用户标识。独立复审人验证复现，记录剩余风险、未验路径及回退版本。
