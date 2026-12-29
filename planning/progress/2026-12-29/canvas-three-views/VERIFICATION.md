# 全景三视角与 Wave 台账核对记录

2026-12-29，在独立副本基于 develop 的 5f124b6 验证。台账由 #173 独立提交，本变更只涉及全景模板、核账工具、测试和本文档。

## 验收结果

- 以合并点的 153 条台账为起点。核对 Wave 29 的 TASKS.csv、APPROVALS.csv、ACCEPTANCE.csv、BATCH3_REVIEW.md、BATCH4_REVIEW.md，9 张任务卡各有 4 条 PASS。仅记隔离合成验收，不代表真实环境或产品发行批准。
- Wave 29.5 共 8 张，32 个合并点验收项均为 NOT_EXECUTED。DEV-I 已签审，1 张 READY、1 张 BACKLOG，另 6 张 BLOCKED。当前研发观察到首批 2 张卡的本地独审和验证文件，显示进行中，不计为完成。
- 补登 17 张后共 170 张，159 张 DONE。原 153 行不变，重新执行未重复登记。已核对的 CSV 与独立重算文件的 Git blob 相同。原有人工、阻断任务保持原状态。
- Edge 无头浏览器检查本机控制台、直接打开的 HTML 及局域网只读页。默认当前研发，卡片切换到已合并版本和正式版本，Wave 看板显示 29.5，Wave 29 仍可选。正式版本维持 117/119。只读页不包含控制凭据、工作区及待合并 PR 明细。
- 合并后核对仍需 GitHub 的成功 CI、对应合并 PR 和逐项证据。核账 PR 不自动合并。模拟后续小数 Wave 的登记、审批撤回、完成证据和重复执行。

## 检查命令

- `python -B -X utf8 -m unittest scripts.test_wave_catalog scripts.test_ledger_review scripts.test_refresh_canvas scripts.test_canvas_sync`，33 项通过。使用未合入 #173 的工具分支再跑通过。
- `python -B -X utf8 tools/check-architecture.py`，5 项规则通过，0 违规。
- `node --check` 逐个检查 docs/diagram/canvas 下的 JS 及 scripts/canvas_lan.cjs，语法通过。
- `git diff --check` 通过。没有运行真实音频、云端服务或产品发布流程。

## 回退

撤销工具变更，恢复前一版全景脚本和模板，通过 Manage-CanvasSync.ps1 的 start 操作重新加载守护。台账变更可按 #173 单独回退，保留原验收资料。
