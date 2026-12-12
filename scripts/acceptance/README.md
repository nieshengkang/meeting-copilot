# Network Policy Acceptance Tools

These scripts are **local validation tools only**, not product runtime code.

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
