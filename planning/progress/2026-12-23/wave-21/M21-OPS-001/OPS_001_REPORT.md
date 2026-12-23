# M21-OPS-001 — 恢复可复现的前端构建（验证报告）

- **日期**：2026-12-23
- **分支**：`feat/wave-21-ready-cards`
- **环境**：Windows（PowerShell 5.1）· Node `v22.23.2` · npm `10.9.8` · Python `3.13.14`
- **本机 npm global registry**：`http://123.232.10.234:8212/nexus/content/groups/npm-public/`

## 1. 根因定位

1. **原工作区现象**：
   - `npm --prefix frontend ls electron-updater` 返回 `(empty)`，`frontend/node_modules/electron-updater` 不存在；
   - `npm --prefix frontend run typecheck` 报 2 条 TS2307（`electron/main.ts(265,74)` 与 `tests/wave18Updater.test.ts(3,50)`）。
2. **锁文件核查**：
   - `frontend/package-lock.json` 中已无 `http://` 记录（`Select-String "http://"` 返回 0 条）；
   - `node_modules/electron-updater` 锁定为 `6.8.11`，`resolved` 为 `https://registry.npmjs.org/electron-updater/-/electron-updater-6.8.11.tgz`，含完整 `sha512-...` `integrity`。
3. **结论**：锁文件本身可复现；原工作区报错系旧 `node_modules` 未同步 `electron-updater`（叠加本机 npm registry 指向内网 HTTP 镜像）。未修改 `frontend/package.json` / `package-lock.json` / `.github/workflows/ci.yml`，也未覆盖原工作区 `node_modules`。

## 2. 干净隔离目录验证结果（`%TEMP%\mc-ops001-clean`）

| 命令 | 退出码 | 关键结果 |
|---|---|---|
| `npm ci --registry=https://registry.npmjs.org/` | **`0`** | `added 594 packages, and audited 595 packages in 45s` |
| `npm ls electron-updater` | **`0`** | `electron-updater@6.8.11` |
| `npm run typecheck` | **`0`** | `tsc -p tsconfig.json --noEmit && tsc -p tsconfig.electron.json --noEmit` 零错误（无 TS2307） |
| `npm run build` | **`0`** | `vite build`（15.41s）+ `tsc -p tsconfig.electron.json` 通过 |
| `npm test` | **`0`** | `Test Files 66 passed (66)` / `Tests 397 passed (397)` |

## 3. 遗留说明与工作区修复建议

- 原工作区 `frontend/node_modules` 按本卡 Required Tests 要求未覆盖；如开发者希望本机工作区直接通过 `typecheck`，可在 `frontend/` 执行：
  ```powershell
  npm ci --registry=https://registry.npmjs.org/
  ```
- CI 侧（Linux Node 22）已于 PR `#122` / `#124` 连续 `8/8` 通过（`frontend` job 执行 `npm ci && npm run typecheck && npm test && npm run build`）。
- 禁用更新源下桌面端启动不发起更新请求的真机复核归入 `M21-QA-002`（`OD-041` 未决）。
