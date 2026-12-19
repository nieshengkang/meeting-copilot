# 09-deployment — 上线部署与回滚手册

- 现行手册：[01-上线部署Runbook-v1.0.md](01-上线部署Runbook-v1.0.md)
  - 交付物与打包形态（含 `latest.yml` / `.blockmap`）、前置依赖、数据目录与文件
  - 环境变量全集（后端注入 + Electron 侧 + 可选覆盖）
  - 安装与首次启动、发布前 12 项冒烟验证清单
  - 升级 / 回滚步骤与不可逆操作预警
  - 更新源发布（自动更新资产：步骤、校验、回滚）与代码签名（配置、校验、证书轮换）
  - 开关核对单与故障排查（按错误码）
- 本地只读 MCP Server 配置：[02-本地只读MCP-Server配置指南-v1.0.md](02-本地只读MCP-Server配置指南-v1.0.md)（Claude Desktop / Cursor 配置示例 · 8 个只读工具 · CCR-013）

> 本产品为纯本地 Windows 桌面端，无服务端部署与数据库迁移编排；「上线」= 构建安装包 → 真机冒烟 → 发布 GitHub Release → 同步 `main` / `develop` 与 `WORK_STATE.md`。发布流程见 [08-engineering §9](../08-engineering/README.md)。
