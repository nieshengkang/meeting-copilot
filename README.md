# AI Coding Starter — 多 AI 协作研发模板

一套沉淀自真实多端工程实践的 **AI 并发研发与治理模板**。核心目标是解决 AI 写代码最常见的四个失控问题：

1. **越写越偏** → 用 `SSOT > PRD > 技术基线 > 契约` 权威层级锁死产品与技术边界。
2. **上下文失忆** → 用仓库文件（`WORK_STATE.md`、`ISSUE_CATALOG.csv`、裁决补充）作为唯一长期记忆，不靠长对话硬撑。
3. **并发互踩** → 用 `Git Worktree` 物理隔离 + `.ai/OWNERSHIP.md` 独占编辑权 + 契约先行（CCR）支撑并行。
4. **虚假完成** → 用 CI 门禁 + 架构脚本 + `planning/progress/` 真实证据留痕，严禁拿 Mock 冒充真实联调。

## 两种使用档位

| 档位 | 适用场景 | 需要启用 |
|---|---|---|
| **轻量版（Lite）** | 个人项目 / MVP / 单端或简单前后端 | `AGENTS.md` + `WORK_STATE.md` + `docs/00-ssot/` + `CCR` + `ci.yml` |
| **完整版（Full）** | 多端复杂业务 / 长周期 / 多 Agent 并行 | 全部目录（含 `.ai/roles/`、`OWNERSHIP.md`、Wave 协议、Worktree 脚本、证据留痕） |

## 如何使用本模板

1. 在 GitHub 点击 **Use this template**（或复制本目录）创建你的新项目仓库。
2. 打开 [START-NEW-PROJECT.md](START-NEW-PROJECT.md)，按 **15 分钟填空清单**替换占位符。
3. 将 [FIRST-PROMPT.md](FIRST-PROMPT.md) 发给主控 AI，完成 `W0` 基线校验后即可开工。

## 核心文件导览

- [START-NEW-PROJECT.md](START-NEW-PROJECT.md)：新项目 15 分钟启动填空清单
- [AGENTS.md](AGENTS.md)：所有 AI 执行前必读的项目红线与技术基线
- [WORK_STATE.md](WORK_STATE.md)：一页纸项目当前真相源（唯一进度入口）
- [WORK_EXECUTION_PROTOCOL.md](WORK_EXECUTION_PROTOCOL.md)：宏观波次（Wave）与微观切片/任务协议
- [HUMAN-CTO-GUIDE.md](HUMAN-CTO-GUIDE.md)：人类决策者操作手册与 AI 沟通规范
- [planning/AI_TEAM_OPERATING_MODEL.md](planning/AI_TEAM_OPERATING_MODEL.md)：多角色协作与并行运行模型
