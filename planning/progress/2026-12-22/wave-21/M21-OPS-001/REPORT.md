# M21-OPS-001 恢复可复现的前端构建 — 基线报告（2026-12-22）

- 任务卡：[M21-OPS-001](../../../issues/wave-21/M21-OPS-001.md) · P1 · 工作组 G
- 基线：`develop@f337d8e`（v1.12.2）
- 结论：**红测复现 → 根因为本地 node_modules 环境漂移 + 锁文件 8 条内网 HTTP URL → 已做最小锁文件修正（待复核）**

## 1. 原工作区（复现）

```
npm --prefix frontend run typecheck
> tsc -p tsconfig.json --noEmit && tsc -p tsconfig.electron.json --noEmit
electron/main.ts(250,74): error TS2307: Cannot find module 'electron-updater' or its corresponding type declarations.
tests/wave18Updater.test.ts(3,50): error TS2307: Cannot find module 'electron-updater' or its corresponding type declarations.
EXIT=2

npm --prefix frontend run build
... renderer build 成功 ...
> tsc -p tsconfig.electron.json
electron/main.ts(250,74): error TS2307: Cannot find module 'electron-updater' or its corresponding type declarations.
EXIT=2

npm --prefix frontend ls electron-updater -> `-- (empty)
```

`frontend/package.json` 的 `dependencies.electron-updater` 为 `^6.8.11`（声明存在）；`frontend/package-lock.json` 含 `node_modules/electron-updater@6.8.11` 的完整记录。原工作区 `node_modules` 缺包 → **环境偏差**，非源码缺陷。

## 2. 干净隔离目录（未改锁文件，用户 npm config：内网 Nexus）

- 目录：`%TEMP%\mc-wave21-ops001-clean`（仅从 `frontend/` 复制 `package.json`、`package-lock.json`，随后复制源码目录）
- `npm ci` → EXIT 0，`added 594 packages in 2m`
- `npm ls electron-updater` → `electron-updater@6.8.11`
- `npm run typecheck` → EXIT 0（干净目录通过）

## 3. 锁文件 HTTP 记录核实（8 条）

8 条 `resolved` 均指向 `http://123.232.10.234:8212/nexus/content/groups/npm-public/...`，全部属于 electron-updater 依赖树：

| package | version | 原 resolved | 官方 dist 核对 |
|---|---:|---|---|
| electron-updater | 6.8.11 | http://.../electron-updater-6.8.11.tgz | integrity sha512 一致 · tarball 一致 |
| fs-extra | 10.1.0 | http://.../fs-extra-10.1.0.tgz | sha512 一致 |
| jsonfile | 6.2.1 | http://.../jsonfile-6.2.1.tgz | sha512 一致 |
| semver | 7.7.4 | http://.../semver-7.7.4.tgz | sha512 一致 |
| universalify | 2.0.1 | http://.../universalify-2.0.1.tgz | sha512 一致 |
| lodash.escaperegexp | 4.1.2 | http://.../lodash.escaperegexp-4.1.2.tgz | sha1 与官方 shasum 一致（旧式，官方同时给出 sha512） |
| lodash.isequal | 4.5.0 | http://.../lodash.isequal-4.5.0.tgz | sha1 与官方 shasum 一致 |
| tiny-typed-emitter | 2.1.0 | http://.../tiny-typed-emitter-2.1.0.tgz | sha512 一致 |

**最小修改**：仅将 8 条 `resolved` 的 host 前缀替换为 `https://registry.npmjs.org/`（逐条用官方 tarball 名核对）；**未改版本、未改 integrity、未改其他字段**。

## 4. 修锁后复验

- `%TEMP%\mc-wave21-ops001-clean2`：复制 package 与源码 → `NPM_CONFIG_REGISTRY=https://registry.npmjs.org/ npm ci` → EXIT 0；`npm ls electron-updater` → 6.8.11。
- 干净目录 `npm run typecheck` → EXIT 0；`npm run build` → EXIT 0（含 build:electron）；`npm test` → 57 files / 298 tests passed（105.58s），EXIT 0。
- `git diff --stat frontend/package-lock.json` → `1 file changed, 8 insertions(+), 8 deletions(-)`（只改 resolved 的 8 行）。
- 未改 `frontend/package.json`、未改 `.github/workflows/ci.yml`；未升级任何包、未关闭 TLS 校验。

## 5. 未验证 / 限制

- CI 与 Windows 打包流水线的结果本机只做了隔离目录复验，未触发远端 CI（NOT_EXECUTED）。
- 原工作区 `frontend/node_modules` 缺包属环境偏差：未为原工作区安装依赖（避免覆盖）；请在干净目录按锁安装（`npm ci`）后复验。
- 锁文件 2 条 sha1 为旧式 integrity（与官方 shasum 相符），保留原值未升级；若 CI 要求 sha512 可另核。
