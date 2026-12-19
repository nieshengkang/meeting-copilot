<#
.SYNOPSIS
    Builds the standalone Meeting Copilot Windows NSIS installer (.exe) with bundled Python backend.
.DESCRIPTION
    1. Verifies (or downloads) the diarization ONNX models by SHA-256.
    2. Packages `backend/` via PyInstaller (`--onedir`) into `backend/dist/meeting-copilot-backend/`.
    3. Runs a real frozen-executable smoke test (health, audio devices, .docx parse, jieba+LanceDB search).
    4. Signs the frozen backend executable when a code-signing certificate is configured.
    5. Builds the Vite renderer + Electron main/preload bundles and packages the Windows x64 NSIS installer
       via `electron-builder` into `frontend/release/` (update feed injected from `MC_UPDATE_URL`; never uploaded).
    6. Verifies the installer Authenticode signature and prints `Get-AuthenticodeSignature` results.
    7. Ensures the update assets (`<installer>.blockmap` + `latest.yml`) and prints their paths / SHA-512.
    8. Runs `scripts/acceptance/verify-update-assets.ps1`; any inconsistency between `latest.yml`,
       the blockmap and the installer fails the build.

    Signing: set `CSC_LINK` (+ `CSC_KEY_PASSWORD`) to enable Authenticode signing. Without them the build stays
    unsigned and prints 「未签名（OD-042 待采购证书）」. `WIN_CSC_LINK` / `WIN_CSC_KEY_PASSWORD` are accepted as
    aliases; `CSC_TIMESTAMP_SERVER` overrides the timestamp server (default `http://timestamp.digicert.com`,
    `none` disables timestamping).
#>
[CmdletBinding()]
param(
    [string]$PythonBin = "",
    [switch]$SkipBackendBuild,
    [switch]$SkipBackendSmoke,
    [switch]$StrictUpdateAssets,
    [switch]$VerifyBlockChecksums
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"

. (Join-Path $PSScriptRoot "acceptance\update-assets-common.ps1")

if (-not $PythonBin) {
    $VenvPy = Join-Path $BackendDir ".venv\Scripts\python.exe"
    if (Test-Path $VenvPy) {
        $PythonBin = $VenvPy
    } else {
        $PythonBin = "python"
    }
}

# ---- 代码签名配置（OD-042：证书采购前保持未签名，签名步骤全程 fail-closed）----
$CscLink = ""
if ($env:CSC_LINK) {
    $CscLink = $env:CSC_LINK
} elseif ($env:WIN_CSC_LINK) {
    $CscLink = $env:WIN_CSC_LINK
}

$CscPassword = $env:CSC_KEY_PASSWORD
if ($null -eq $CscPassword) { $CscPassword = $env:WIN_CSC_KEY_PASSWORD }
if ($null -eq $CscPassword) { $CscPassword = "" }

$SigningConfigured = [bool]$CscLink
$TimestampServer = $env:CSC_TIMESTAMP_SERVER
if ($null -eq $TimestampServer) { $TimestampServer = "http://timestamp.digicert.com" }
if ($TimestampServer -eq "none" -or $TimestampServer -eq "-") { $TimestampServer = "" }

Write-Host "=== Meeting Copilot Windows NSIS Installer Build ===" -ForegroundColor Cyan
Write-Host "RepoRoot  : $RepoRoot"
Write-Host "PythonBin : $PythonBin"
Write-Host "Signing   : $(if ($SigningConfigured) { 'CSC_LINK 已配置（签名启用）' } else { '未签名（OD-042 待采购证书）' })"

function Resolve-SignTool {
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }

    $kitRoots = @()
    if (${env:ProgramFiles(x86)}) { $kitRoots += (Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin") }
    if ($env:ProgramFiles) { $kitRoots += (Join-Path $env:ProgramFiles "Windows Kits\10\bin") }
    foreach ($root in $kitRoots) {
        if (-not (Test-Path -LiteralPath $root)) { continue }
        $candidates = @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName "x64\signtool.exe" } |
            Where-Object { Test-Path -LiteralPath $_ })
        if ($candidates.Count -gt 0) { return $candidates[0] }
    }

    $cacheRoot = Join-Path $env:LOCALAPPDATA "electron-builder\Cache\winCodeSign"
    if (Test-Path -LiteralPath $cacheRoot) {
        $candidates = @(Get-ChildItem -LiteralPath $cacheRoot -Directory -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object { Join-Path $_.FullName "windows-10\x64\signtool.exe" } |
            Where-Object { Test-Path -LiteralPath $_ })
        if ($candidates.Count -gt 0) { return $candidates[0] }
    }

    return $null
}

function Resolve-CscCertificate {
    <#
      CSC_LINK 约定：本地 .pfx 路径 / file:// 路径 / Base64 PFX 内容。
      证书内容与口令绝不打印；Base64 临时文件在调用方 finally 中删除。
    #>
    param([Parameter(Mandatory = $true)][string]$Link)

    if ($Link -match '^file://') {
        $uri = [System.Uri]$Link
        if (Test-Path -LiteralPath $uri.LocalPath -PathType Leaf) {
            return [pscustomobject]@{ Path = $uri.LocalPath; Temp = $false }
        }
        throw "CSC_LINK 指向的本地文件不存在：$($uri.LocalPath)"
    }

    if (Test-Path -LiteralPath $Link -PathType Leaf) {
        return [pscustomobject]@{ Path = (Resolve-Path -LiteralPath $Link).Path; Temp = $false }
    }

    if ($Link -match '^[a-zA-Z][a-zA-Z0-9+.\-]*://') {
        throw "CSC_LINK 为远程 URL：本脚本只接受本地 .pfx 路径或 Base64 内容，请先把证书下载到本机。"
    }

    try {
        $bytes = [Convert]::FromBase64String($Link)
    } catch {
        throw "CSC_LINK 既不是本地文件路径也不是合法的 Base64 PFX 内容。"
    }

    $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("mc-csc-" + [Guid]::NewGuid().ToString("N") + ".pfx")
    [System.IO.File]::WriteAllBytes($tmp, $bytes)
    return [pscustomobject]@{ Path = $tmp; Temp = $true }
}

function Invoke-AuthenticodeSign {
    param(
        [Parameter(Mandatory = $true)][string]$SignTool,
        [Parameter(Mandatory = $true)][string]$Target,
        [Parameter(Mandatory = $true)][string]$PfxPath,
        [string]$Password = "",
        [string]$Timestamp = ""
    )

    $signArgs = @("sign", "/fd", "SHA256", "/f", $PfxPath, "/p", $Password)
    if ($Timestamp) { $signArgs += @("/tr", $Timestamp, "/td", "SHA256") }
    $signArgs += $Target

    $result = Invoke-NativeCapture -FilePath $SignTool -ArgumentList $signArgs
    foreach ($line in $result.Output) { Write-Host $line }
    if ($result.ExitCode -ne 0) {
        throw "signtool 签名失败（exit=$($result.ExitCode)）：$Target"
    }
}

function Write-SignatureReport {
    param(
        [Parameter(Mandatory = $true)][string]$Label,
        [Parameter(Mandatory = $true)][string]$Path
    )

    $sig = Get-AuthenticodeSignature -FilePath $Path
    $subject = "-"
    $timestampSubject = "-"
    if ($sig.SignerCertificate) { $subject = $sig.SignerCertificate.Subject }
    if ($sig.TimeStamperCertificate) { $timestampSubject = $sig.TimeStamperCertificate.Subject }

    Write-Host "签名校验 : $Label"
    Write-Host "  路径     : $Path"
    Write-Host "  状态     : $($sig.Status)"
    Write-Host "  主体     : $subject"
    Write-Host "  时间戳   : $timestampSubject"
    return $sig
}

function Invoke-ChildScript {
    param(
        [Parameter(Mandatory = $true)][string]$ScriptPath,
        [string[]]$Arguments = @()
    )

    $psExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    if (-not (Test-Path -LiteralPath $psExe)) { $psExe = "powershell" }
    & $psExe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $ScriptPath @Arguments | Out-Host
    return [int]$LASTEXITCODE
}

function Format-UpdateUrlForLog {
    <#
      只打印 scheme://host/path；userinfo 与查询串一律隐去，避免把凭据写进构建日志。
    #>
    param([string]$Url)

    if (-not $Url) { return "未配置" }
    try {
        $uri = [System.Uri]$Url
        if ($uri.IsAbsoluteUri) {
            $safe = "{0}://{1}{2}" -f $uri.Scheme, $uri.Host, $uri.AbsolutePath
            if ($uri.UserInfo -or $uri.Query) { $safe += "（已隐去凭据/查询串）" }
            return $safe
        }
    } catch {
    }
    return "（无法解析为绝对 URL，已隐去内容）"
}

function Get-BlockMapRebuildCapability {
    $nodeBin = Get-Command node -ErrorAction SilentlyContinue
    if (-not $nodeBin) { return $null }
    $module = Join-Path $FrontendDir "node_modules\app-builder-lib\out\targets\blockmap\blockmap.js"
    if (-not (Test-Path -LiteralPath $module)) { return $null }
    return [pscustomobject]@{ Node = $nodeBin.Source; Module = $module }
}

function Invoke-BlockMapRebuild {
    <#
      仅在「已配置证书但 electron-builder 未签安装包」的兜底路径使用：显式签名会改变安装包字节，
      必须用 electron-builder 同一实现重建 blockmap，否则差分更新会下载错误数据。
    #>
    param(
        [Parameter(Mandatory = $true)]$Capability,
        [Parameter(Mandatory = $true)][string]$InstallerPath,
        [Parameter(Mandatory = $true)][string]$BlockMapPath
    )

    $js = @'
const { buildBlockMap } = require(process.argv[2]);
buildBlockMap(process.argv[3], "gzip", process.argv[4], undefined)
  .then(info => process.stdout.write(JSON.stringify(info)))
  .catch(err => { process.stderr.write(String((err && err.stack) || err)); process.exit(1); });
'@
    $tmpJs = Join-Path ([System.IO.Path]::GetTempPath()) ("mc-rebuild-blockmap-" + [Guid]::NewGuid().ToString("N") + ".cjs")
    Set-Content -LiteralPath $tmpJs -Value $js -Encoding UTF8
    try {
        $result = Invoke-NativeCapture -FilePath $Capability.Node -ArgumentList @($tmpJs, $Capability.Module, $InstallerPath, $BlockMapPath)
    } finally {
        Remove-Item -LiteralPath $tmpJs -Force -ErrorAction SilentlyContinue
    }
    foreach ($line in $result.Output) { Write-Host $line }
    if ($result.ExitCode -ne 0) {
        throw "blockmap 重建失败（exit=$($result.ExitCode)）"
    }
}

$ModelDir = Join-Path $BackendDir "models\diarization"
$SegmentationModel = Join-Path $ModelDir "pyannote-segmentation-3.0.onnx"
$EmbeddingModel = Join-Path $ModelDir "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx"
$DownloadScript = Join-Path $RepoRoot "scripts\download_diarization_models.py"

if (-not (Test-Path $SegmentationModel) -or -not (Test-Path $EmbeddingModel)) {
    Write-Host "`n[1/8] Downloading verified local diarization ONNX models..." -ForegroundColor Yellow
    & $PythonBin $DownloadScript
    if ($LASTEXITCODE -ne 0) {
        throw "Diarization model download failed with exit code $LASTEXITCODE"
    }
} else {
    Write-Host "`n[1/8] Verifying local diarization ONNX models..." -ForegroundColor Yellow
    & $PythonBin $DownloadScript --check
    if ($LASTEXITCODE -ne 0) {
        throw "Diarization model SHA-256 verification failed"
    }
}

if (-not $SkipBackendBuild) {
    Write-Host "`n[2/8] Building PyInstaller standalone backend sidecar (--onedir)..." -ForegroundColor Yellow
    Push-Location $BackendDir
    try {
        & $PythonBin -m PyInstaller --clean --noconfirm meeting_copilot_backend.spec
        if ($LASTEXITCODE -ne 0) {
            throw "PyInstaller build failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
}

$FrozenExe = Join-Path $BackendDir "dist\meeting-copilot-backend\meeting-copilot-backend.exe"
if (-not (Test-Path $FrozenExe)) {
    throw "Frozen backend executable missing: $FrozenExe"
}

if (-not $SkipBackendSmoke) {
    Write-Host "`n[3/8] Running real smoke test against frozen backend executable..." -ForegroundColor Yellow
    & $PythonBin (Join-Path $RepoRoot "scripts\smoke_frozen_backend.py") $FrozenExe
    if ($LASTEXITCODE -ne 0) {
        throw "Frozen backend smoke test failed with exit code $LASTEXITCODE"
    }
}

# ---- 签名：冻结后端 exe（必须在打包前签名，extraResources 不会被 electron-builder 签名）----
Write-Host "`n[4/8] Signing frozen backend executable..." -ForegroundColor Yellow
if ($SigningConfigured) {
    $SignTool = Resolve-SignTool
    if (-not $SignTool) {
        throw "已配置 CSC_LINK 但未找到 signtool.exe（PATH / Windows Kits / electron-builder winCodeSign 缓存），按 fail-closed 中止构建。"
    }
    if (-not $CscPassword) {
        Write-Host "提示：CSC_KEY_PASSWORD 未设置，按空口令处理。" -ForegroundColor Yellow
    }
    Write-Host "signtool  : $SignTool"
    Write-Host "时间戳    : $(if ($TimestampServer) { $TimestampServer } else { '已禁用（CSC_TIMESTAMP_SERVER=none）' })"
    $Certificate = Resolve-CscCertificate -Link $CscLink
    try {
        Invoke-AuthenticodeSign -SignTool $SignTool -Target $FrozenExe -PfxPath $Certificate.Path -Password $CscPassword -Timestamp $TimestampServer
    } finally {
        if ($Certificate.Temp) {
            Remove-Item -LiteralPath $Certificate.Path -Force -ErrorAction SilentlyContinue
        }
    }
    $BackendExeSignature = Write-SignatureReport -Label "冻结后端 exe" -Path $FrozenExe
    if ($BackendExeSignature.Status -ne "Valid") {
        throw "冻结后端 exe 签名状态非 Valid：$($BackendExeSignature.Status)"
    }
} else {
    Write-Host "签名状态 : 未签名（OD-042 待采购证书）"
    $null = Write-SignatureReport -Label "冻结后端 exe" -Path $FrozenExe
}

Write-Host "`n[5/8] Building frontend renderer + Electron main/preload + NSIS installer..." -ForegroundColor Yellow
$PrevAutoDiscovery = $env:CSC_IDENTITY_AUTO_DISCOVERY
$AutoDiscoveryModified = $false
Push-Location $FrontendDir
try {
    & npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend build failed with exit code $LASTEXITCODE"
    }

    # Disable auto-discovery of unrelated Windows cert stores unless CSC_LINK/WIN_CSC_LINK is provided
    if ((-not $env:CSC_LINK) -and (-not $env:WIN_CSC_LINK)) {
        $env:CSC_IDENTITY_AUTO_DISCOVERY = "false"
        $AutoDiscoveryModified = $true
    }

    # `--publish never`：只产出 latest.yml / app-update.yml，绝不从构建机向更新源上传；
    # 更新源发布为独立步骤（原子上传），见 docs/09-deployment Runbook「更新源发布」。
    $BuilderArgs = @("--win", "nsis", "--config", "electron-builder.yml", "--publish", "never")
    if ($env:MC_UPDATE_URL) {
        $BuilderArgs += "--config.publish.provider=generic"
        $BuilderArgs += "--config.publish.url=$($env:MC_UPDATE_URL)"
        Write-Host "更新源    : 已注入 MC_UPDATE_URL = $(Format-UpdateUrlForLog -Url $env:MC_UPDATE_URL)"
    } else {
        Write-Host "更新源    : 未配置 MC_UPDATE_URL（客户端不发起任何更新请求）"
    }

    & npx electron-builder @BuilderArgs
    if ($LASTEXITCODE -ne 0) {
        throw "electron-builder NSIS packaging failed with exit code $LASTEXITCODE"
    }
} finally {
    if ($AutoDiscoveryModified) {
        if ($null -eq $PrevAutoDiscovery) {
            Remove-Item Env:CSC_IDENTITY_AUTO_DISCOVERY -ErrorAction SilentlyContinue
        } else {
            $env:CSC_IDENTITY_AUTO_DISCOVERY = $PrevAutoDiscovery
        }
    }
    Pop-Location
}

$ReleaseDir = Join-Path $FrontendDir "release"
$Installers = Get-ChildItem -Path $ReleaseDir -Filter "Meeting-Copilot-Setup-*.exe" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending

if (-not $Installers) {
    throw "No NSIS installer found in $ReleaseDir"
}

$Artifact = $Installers[0]
$BlockMapPath = "$($Artifact.FullName).blockmap"
$LatestYmlPath = Join-Path $ReleaseDir "latest.yml"

# ---- 签名：安装包校验（electron-builder 正常已签；未签且已配置证书时显式签名并重建 blockmap）----
Write-Host "`n[6/8] Verifying installer Authenticode signature..." -ForegroundColor Yellow
$InstallerSignature = Get-AuthenticodeSignature -FilePath $Artifact.FullName
if ($SigningConfigured) {
    if ($InstallerSignature.Status -ne "Valid") {
        $RebuildCapability = Get-BlockMapRebuildCapability
        if ($null -eq $RebuildCapability) {
            throw "electron-builder 未完成安装包签名（当前状态：$($InstallerSignature.Status)），且无法重建 blockmap（需要 node 与 $FrontendDir\node_modules\app-builder-lib\out\targets\blockmap\blockmap.js）。请修复 electron-builder 签名配置后重试。"
        }
        Write-Host "electron-builder 未完成安装包签名（$($InstallerSignature.Status)），执行显式签名并重建 blockmap..." -ForegroundColor Yellow
        if (-not $SignTool) { $SignTool = Resolve-SignTool }
        if (-not $SignTool) {
            throw "已配置 CSC_LINK 但未找到 signtool.exe，按 fail-closed 中止构建。"
        }
        $Certificate = Resolve-CscCertificate -Link $CscLink
        try {
            Invoke-AuthenticodeSign -SignTool $SignTool -Target $Artifact.FullName -PfxPath $Certificate.Path -Password $CscPassword -Timestamp $TimestampServer
        } finally {
            if ($Certificate.Temp) {
                Remove-Item -LiteralPath $Certificate.Path -Force -ErrorAction SilentlyContinue
            }
        }
        # 签名改变了安装包字节：旧 blockmap / latest.yml 全部作废后重建
        Remove-Item -LiteralPath $BlockMapPath, $LatestYmlPath -Force -ErrorAction SilentlyContinue
        Invoke-BlockMapRebuild -Capability $RebuildCapability -InstallerPath $Artifact.FullName -BlockMapPath $BlockMapPath
    }
    $InstallerSignature = Write-SignatureReport -Label "安装包" -Path $Artifact.FullName
    if ($InstallerSignature.Status -ne "Valid") {
        throw "安装包签名状态非 Valid：$($InstallerSignature.Status)"
    }
} else {
    Write-Host "签名状态 : 未签名（OD-042 待采购证书）"
    $InstallerSignature = Write-SignatureReport -Label "安装包" -Path $Artifact.FullName
}

$ShippedBackendExe = Join-Path $ReleaseDir "win-unpacked\resources\backend\meeting-copilot-backend.exe"
if (Test-Path -LiteralPath $ShippedBackendExe) {
    $ShippedSignature = Write-SignatureReport -Label "包内后端 exe（win-unpacked 副本）" -Path $ShippedBackendExe
    if ($SigningConfigured -and $ShippedSignature.Status -ne "Valid") {
        throw "包内后端 exe 签名状态非 Valid：$($ShippedSignature.Status)"
    }
} else {
    Write-Host "（未找到 win-unpacked 副本，跳过包内后端 exe 签名核验）"
}

# ---- Wave 20 / CCR-013：本地只读 MCP Server 启动器必须随安装包（extraResources）----
$ShippedMcpLauncher = Join-Path $ReleaseDir "win-unpacked\resources\meeting-copilot-mcp.cmd"
if (Test-Path -LiteralPath $ShippedMcpLauncher) {
    Write-Host "包内 MCP 启动器 : $ShippedMcpLauncher"
} else {
    throw "包内缺少 MCP 启动器（win-unpacked\resources\meeting-copilot-mcp.cmd）：CCR-013 / 22 号裁决要求随安装包提供。"
}
$ShippedMcpBackendExe = Join-Path $ReleaseDir "win-unpacked\resources\backend\meeting-copilot-backend.exe"
if (-not (Test-Path -LiteralPath $ShippedMcpBackendExe)) {
    Write-Host "（未找到包内后端 exe，MCP 启动器将回退到源码布局）"
}

# ---- 更新资产：确认 / 补齐 latest.yml 与 blockmap ----
Write-Host "`n[7/8] Ensuring update assets (latest.yml + blockmap)..." -ForegroundColor Yellow
$EnsureArgs = @("-ReleaseDir", $ReleaseDir, "-InstallerPath", $Artifact.FullName)
if ($StrictUpdateAssets) { $EnsureArgs += "-Strict" }
$EnsureExit = Invoke-ChildScript -ScriptPath (Join-Path $PSScriptRoot "acceptance\ensure-update-assets.ps1") -Arguments $EnsureArgs
if ($EnsureExit -ne 0) {
    throw "更新资产确认失败（exit=$EnsureExit）：latest.yml / blockmap 缺失或无法补齐，构建中止。"
}

# ---- 一致性核验：latest.yml / blockmap / 安装包 三者必须一致，否则构建失败 ----
Write-Host "`n[8/8] Verifying update assets consistency (latest.yml / blockmap / installer)..." -ForegroundColor Yellow
$VerifyArgs = @("-ReleaseDir", $ReleaseDir, "-InstallerPath", $Artifact.FullName)
if ($VerifyBlockChecksums) { $VerifyArgs += "-VerifyBlockChecksums" }
$VerifyExit = Invoke-ChildScript -ScriptPath (Join-Path $PSScriptRoot "acceptance\verify-update-assets.ps1") -Arguments $VerifyArgs
if ($VerifyExit -ne 0) {
    throw "更新资产一致性核验失败（exit=$VerifyExit）：latest.yml / blockmap / 安装包不一致，构建中止。"
}

$SizeMB = [math]::Round($Artifact.Length / 1MB, 2)
$Hash = (Get-FileHash -Path $Artifact.FullName -Algorithm SHA256).Hash
$HashSha512 = Get-Sha512Base64 -Path $Artifact.FullName

Write-Host "`n=== Build Succeeded ===" -ForegroundColor Green
Write-Host "Installer : $($Artifact.FullName)"
Write-Host "Size      : $SizeMB MB"
Write-Host "SHA256    : $Hash"
Write-Host "SHA512    : $HashSha512"
Write-Host "BlockMap  : $BlockMapPath"
Write-Host "LatestYml : $LatestYmlPath"
Write-Host "签名      : $(if ($SigningConfigured) { $InstallerSignature.Status } else { '未签名（OD-042 待采购证书）' })"
Write-Host "更新源    : $(Format-UpdateUrlForLog -Url $env:MC_UPDATE_URL)"
