# Acceptance Tools

These scripts are **local validation tools only**, not product runtime code.

## 更新资产与代码签名（M18-OPS-001）

- `verify-update-assets.ps1`
  - **只读**核验 `latest.yml` / `<installer>.blockmap` / 安装包三者一致（14 项检查）；
  - 覆盖 `sha512`（Base64）、`size`、版本与文件名、blockmap gzip+JSON v2 结构与覆盖长度、`SHA256SUMS.txt`；
  - `-VerifyBlockChecksums` 可选：node + `frontend/node_modules/@noble/hashes` 逐块重算 blake2b-18；
  - 输出 `RESULT: PASS / FAIL`，退出码 `0` PASS · `1` FAIL · `2` 参数错误。
- `ensure-update-assets.ps1`
  - NSIS 打包后确认 blockmap 存在；`latest.yml` 缺失或与当前安装包不一致时按真实产物生成（electron-builder 产物优先保留）；
  - `-Strict`：不生成，缺失/不一致即失败。
- `update-assets-common.ps1`
  - 上述脚本与 `scripts/build-win-installer.ps1` 共用的函数（无副作用，点源加载）。
- 三个脚本均为 **UTF-8 with BOM**（Windows PowerShell 5.1 读取无 BOM 文件按 ANSI 解析，中文会乱码并解析失败），兼容 5.1 与 7。

```powershell
# 发布前核验（只读）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\acceptance\verify-update-assets.ps1 `
    -ReleaseDir frontend\release

# 深度校验（逐块 blake2b-18）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\acceptance\verify-update-assets.ps1 `
    -ReleaseDir frontend\release -VerifyBlockChecksums
```

## Network Policy Acceptance Tools

- `electron_real_network_acceptance.cjs`
  - Runs under the installed Electron binary;
  - Uses the same `safeStorage` user profile as `%APPDATA%\Meeting Copilot`;
  - Resolves Windows proxy via `session.resolveProxy`;
  - Passes decrypted secrets to Python **only through stdin**;
  - Writes only status/latency/error-code evidence, never API keys or proxy passwords.
- `network_policy_real.py`
  - Uses the product `NetworkPolicy` and real providers;
  - Accepts secrets through stdin only.
- `network_error_evidence.py`
  - Uses dummy keys to validate DNS / proxy / timeout / 401 error mapping.
- `vad_gating_spike.py` + `test_vad_gating_spike.py`（M16-BE-003 Spike，实验脚本，非门禁）
  - Synthetic-data prototype for VAD gating: `SpeechGate` + `EngineTimelineMapper`,
    timestamp-error quantification, drift / cross-gap guards, ASR cost A/B, RMS VAD realism;
  - No network, no secrets, no real provider sessions, no audio written to disk;
  - Run from repository root: `python scripts/acceptance/vad_gating_spike.py` and
    `python scripts/acceptance/test_vad_gating_spike.py`;
  - Report: `planning/progress/2026-12-12/wave-16-vad-gating/SPIKE_REPORT.md`.

Run (PowerShell, from repository root):

```powershell
$out = Join-Path $env:TEMP 'mc-net-accept.out'
$err = Join-Path $env:TEMP 'mc-net-accept.err'
Start-Process -FilePath 'frontend\node_modules\electron\dist\electron.exe' `
  -ArgumentList 'scripts\acceptance\electron_real_network_acceptance.cjs' `
  -Wait -NoNewWindow -RedirectStandardOutput $out -RedirectStandardError $err

Push-Location backend
.\.venv\Scripts\python.exe ..\scripts\acceptance\network_error_evidence.py
Pop-Location
```

To force a repeatable HTTP proxy path through Electron's `resolveProxy` without changing
Windows settings, pass app arguments:

```powershell
--acceptance-proxy=http://127.0.0.1:7897 --acceptance-out=<absolute-evidence-path>
```

Never attach the generated evidence to a report without confirming it contains no secrets; the scripts intentionally emit only booleans/status codes, but review remains mandatory.
