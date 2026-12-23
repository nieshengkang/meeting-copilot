# M21-FE-007 截图证据

- 采集时间：2026-12-22 · 采集方式：本机 Vite 预览页渲染**实际组件**（`PrivacyConsentModal` / `KnowledgeBasePage` / `SettingsPage`），合成设置（云：火山引擎豆包 + 通义千问 + text-embedding-v4；无真实密钥、无真实会议内容）。
- 视口：`1440x900` 为常规窗；`1024x640` 为小窗。`dark` 使用 `document.documentElement.classList.add('dark')` 的 `dark:` token。
- 备注：这是 UI 渲染截图（MOCK 数据），不是 Electron 打包/真机截图。临时 fixture 文件已删除（不进入交付）。
- 原始脚本：`shot-round-01.mjs` / `shot-round-02.mjs` / `shot-round-03.mjs`（仅记录采集步骤；使用 ego-browser）。

| 文件 | 内容 |
|---|---|
| `privacy-light-1440x900.png` | 首次监听隐私提示（浅色，常规窗） |
| `privacy-dark-1440x900.png` | 首次监听隐私提示（深色，常规窗） |
| `privacy-light-small-1024x640.png` | 首次监听隐私提示（浅色，小窗） |
| `privacy-dark-small-1024x640.png` | 首次监听隐私提示（深色，小窗） |
| `import-light-1440x900.png` | 首次导入前数据发送说明（浅色，常规窗） |
| `import-dark-1440x900.png` | 首次导入前数据发送说明（深色，常规窗） |
| `import-light-small-1024x640.png` | 首次导入前数据发送说明（浅色，小窗） |
| `import-dark-small-1024x640.png` | 首次导入前数据发送说明（深色，小窗） |
| `settings-scope-light-1440x900.png` | 系统设置 → 系统诊断与安全 → 数据发送范围（浅色） |
| `settings-scope-dark-1440x900.png` | 系统设置 → 系统诊断与安全 → 数据发送范围（深色） |
