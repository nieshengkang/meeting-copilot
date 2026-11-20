# AGENTS.md — {{PROJECT_NAME}}

所有 AI Agent / Worker 开始任何任务前必须先读取本文件。

## 1. 资料权威优先级

```text
SSOT（docs/00-ssot/）
  > PRD 与已批准的人工裁决补充（docs/01-prd/）
    > 技术基线（docs/02-architecture/）
      > 数据库 Schema（docs/03-database/）
        > API / OpenAPI / Event 契约（docs/04-api/）
          > 测试矩阵与验收标准（docs/07-testing/）
            > 工程协作规范（docs/08-engineering/）
```

## 2. 通用红线（严禁违反）

- 不得自行修改已封板的产品规则或扩大 V1 范围；
- 发现规则缺失或冲突时，列为 `BLOCKER` 或提交 `CCR` 等待人工裁决，不得临场猜测；
- 不得擅自扩大当前任务/Issue Scope，不得顺手重构无关模块；
- 不得修改当前任务 `Forbidden Modules` 或未经授权的保护基线文件；
- 不得直接 `push` 到 `main` 或 `develop`；
- 不得在测试未通过时声称完成，不得把 Mock/Fixture 通过冒充真实联调或真机验收通过；
- 新增高风险或未完成全链验证的能力，默认开关应保持 `fail-closed`（默认关闭，需显式启用）。

## 3. 技术基线（启动新项目时替换）

- **后端技术栈**：`{{BACKEND_STACK，例如：Java 21 + Spring Boot / Go / Python FastAPI / Node.js}}`
- **前端/客户端技术栈**：`{{FRONTEND_STACK，例如：React + TypeScript + Vite / Next.js / 小程序}}`
- **数据存储**：`{{STORAGE_STACK，例如：PostgreSQL / MySQL / Redis}}`
- **模块边界约束**：
  - `{{BOUNDARY_RULE_1，例如：业务模块之间仅通过公开 API/Service 接口通信，禁止跨模块直访数据层}}`
  - `{{BOUNDARY_RULE_2，例如：统一使用参数化持久层/ORM，禁止拼接原生 SQL}}`
- **架构与质量检查命令**：
  - `{{CHECK_CMD_BACKEND，例如：pytest / mvn verify / go test ./...}}`
  - `{{CHECK_CMD_FRONTEND，例如：npm run typecheck && npm run build}}`
  - `{{CHECK_CMD_ARCH，例如：python scripts/check-architecture.py}}`

## 4. 产品硬规则（启动新项目时从 SSOT 提炼 5~10 条）

- `{{PRODUCT_HARD_RULE_1}}`
- `{{PRODUCT_HARD_RULE_2}}`
- `{{PRODUCT_HARD_RULE_3}}`
- **V1 明确不做**：`{{V1_NON_GOALS}}`

## 5. Definition of Done（完成定义）

任一开发任务仅在同时满足以下条件时才可声明完成：
- Acceptance Criteria 逐条满足；
- 对应单元测试、集成测试与架构检查全部通过（给出精确命令与结果，不模糊表述）；
- 无未披露的 Contract / Schema / Event / 配置开关变更；
- PR 描述完整（范围、影响面、测试证据、回滚方案、遗留风险）；
- 若涉及 UI 或跨端主链，真实运行证据已归档至 `planning/progress/<YYYY-MM-DD>/<topic>/`。

## 6. 已批准的增量裁决索引

> 后续如有人工产品裁决，按时间顺序在此追加一行摘要与文档链接，不覆盖历史原稿。

- （暂无）
