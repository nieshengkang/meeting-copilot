# Work State

> 唯一当前状态入口。严禁靠聊天历史推测项目进度；本文件保持“一页纸”精简，历史版本归档至 `planning/history/`。

- **PROJECT**: `{{PROJECT_NAME}}`
- **MODE**: `LITE` / `FULL`（二选一）
- **STATE_VERSION**: `1.0`
- **UPDATED_AT**: `{{YYYY-MM-DD}}`
- **CURRENT_PHASE**: `W0_BOOTSTRAP_VALIDATION`
- **CURRENT_STATUS**: `AWAITING_BOOTSTRAP_VALIDATION`
- **VERIFIED_BASELINE**: `{{尚未合并首批代码 / 已合入 develop <commit> + CI 链接}}`
- **NEXT_PHASE**: `完成 W0 基线校验，输出首批可执行任务，等待人工批准进入 W1`
- **CURRENT_AUTHORIZATION**: `仅授权只读校验与规划；未授权启动业务开发、修改 SSOT、合并 PR 或发布 main`

---

## 1. 当前结论与进行中事项

- 正在等待填写 `AGENTS.md`、最小 SSOT 与技术基线后执行首次校验。

## 2. 当前阻断（Blockers）与待人工裁决

- 详见 [planning/BLOCKED_QUEUE.md](planning/BLOCKED_QUEUE.md) 与 [planning/OPEN_DECISIONS.md](planning/OPEN_DECISIONS.md)（当前无）。

## 3. 已验证里程碑与证据索引

- （每次重要合并或专题验收后，仅记录 1 行结论 + `planning/progress/...` 证据链接，不堆叠长日志）

## 4. 遗留风险与红线提醒

- `develop` 用于研发集成，`main` 仅用于正式发布；
- 任何未实际执行的验收项（如真机、生产迁移、外部支付回调）必须如实标注为“未执行”，不得外推为已完成。
