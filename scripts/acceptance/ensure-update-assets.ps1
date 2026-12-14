<#
.SYNOPSIS
    确认并补齐 NSIS 产物的自动更新资产：<installer>.blockmap 与 latest.yml。
.DESCRIPTION
    在 electron-builder NSIS 打包之后调用：

      1. 确认 <installer>.blockmap 存在（electron-builder 对 NSIS 目标始终产出；缺失即构建异常）；
      2. latest.yml 存在、指向当前安装包且 sha512 / size 与实际产物一致 → 原样保留（electron-builder 产物优先）；
      3. latest.yml 缺失，或与当前安装包不一致（指向旧安装包 / 同一版本重构建的旧产物）→ 按真实产物生成：
            version / files[0]{url, sha512(Base64), size} / path / sha512 / releaseDate(UTC ISO-8601)
         与 electron-builder `updateInfoBuilder.createUpdateInfo` 的字段与顺序保持一致；
      4. 打印三项资产的路径与 SHA-512（Base64），安装包另附 SHA-256（十六进制）。

    -Strict：latest.yml 缺失或过期时不做生成，直接失败（要求 electron-builder 必须自行产出）。
    退出码：0 成功；1 资产缺失 / 无法补齐；2 参数或环境错误。
    本脚本为构建/运维工具，不属于产品运行时代码。
.PARAMETER ReleaseDir
    产物目录（如 frontend/release）。
.PARAMETER InstallerPath
    可选；缺省取 ReleaseDir 下最新写入的 Meeting-Copilot-Setup-*.exe。
.PARAMETER LatestYmlPath
    可选；缺省 <ReleaseDir>/latest.yml。
.PARAMETER Version
    可选；缺省从安装包文件名推断（Meeting-Copilot-Setup-<version>-x64.exe）。
.PARAMETER Strict
    不生成 latest.yml，缺失或指向其他安装包时直接失败。
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\acceptance\ensure-update-assets.ps1 `
        -ReleaseDir frontend\release
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$ReleaseDir,

    [string]$InstallerPath = "",
    [string]$LatestYmlPath = "",
    [string]$Version = "",
    [switch]$Strict
)

$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "update-assets-common.ps1")

Write-Host "== ensure-update-assets ==" -ForegroundColor Cyan

if (-not (Test-Path -LiteralPath $ReleaseDir -PathType Container)) {
    Write-Host "产物目录不存在：$ReleaseDir" -ForegroundColor Red
    exit 2
}

try {
    $installer = Resolve-UpdateInstaller -ReleaseDir $ReleaseDir -InstallerPath $InstallerPath
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}

if (-not $LatestYmlPath) { $LatestYmlPath = Join-Path $ReleaseDir "latest.yml" }
$blockMapPath = "$($installer.FullName).blockmap"

if (-not (Test-Path -LiteralPath $blockMapPath -PathType Leaf)) {
    Write-Host "blockmap 缺失：$blockMapPath（electron-builder 未产出，构建异常）" -ForegroundColor Red
    exit 1
}

if (-not $Version) {
    $Version = Get-InstallerVersionFromName -FileName $installer.Name
}
if (-not $Version) {
    Write-Host "无法从安装包文件名推断版本（$($installer.Name)），请显式传入 -Version" -ForegroundColor Red
    exit 1
}

$installerSha512 = Get-Sha512Base64 -Path $installer.FullName
$installerSha256 = Get-Sha256Hex -Path $installer.FullName
$installerSize = [int64]$installer.Length

$latestAction = ""
if (Test-Path -LiteralPath $LatestYmlPath -PathType Leaf) {
    $stale = $false
    $staleReason = ""
    try {
        $existing = Read-UpdateInfoFile -Path $LatestYmlPath
        $declaredPath = ""
        if ($existing.Scalars.Contains("path")) { $declaredPath = [string]$existing.Scalars["path"] }
        $entryUrl = ""
        $entrySha = ""
        $entrySize = ""
        if ($existing.Sequences.Contains("files") -and $existing.Sequences["files"].Count -gt 0) {
            $firstEntry = $existing.Sequences["files"][0]
            $entryUrl = [string]$firstEntry["url"]
            if ($firstEntry.Contains("sha512")) { $entrySha = [string]$firstEntry["sha512"] }
            if ($firstEntry.Contains("size")) { $entrySize = [string]$firstEntry["size"] }
        }
        $declaredSha = ""
        if ($existing.Scalars.Contains("sha512")) { $declaredSha = [string]$existing.Scalars["sha512"] }
        $declaredSize = ""
        if ($existing.Scalars.Contains("size")) { $declaredSize = [string]$existing.Scalars["size"] }

        if ($declaredPath -ne $installer.Name -or $entryUrl -ne $installer.Name) {
            $stale = $true
            $staleReason = "path=$declaredPath；files[0].url=$entryUrl"
        } elseif ($declaredSha -cne $installerSha512) {
            $stale = $true
            $staleReason = "sha512 与当前安装包不一致（同一版本重构建的旧产物）"
        } elseif ($entrySha -and ($entrySha -cne $installerSha512)) {
            $stale = $true
            $staleReason = "files[0].sha512 与当前安装包不一致"
        } else {
            $declaredSizeValue = $declaredSize
            if (-not $declaredSizeValue) { $declaredSizeValue = $entrySize }
            if ($declaredSizeValue) {
                $parsedSize = [int64]0
                if (-not [int64]::TryParse($declaredSizeValue, [ref]$parsedSize) -or $parsedSize -ne $installerSize) {
                    $stale = $true
                    $staleReason = "size=$declaredSizeValue 与当前安装包 $installerSize bytes 不一致"
                }
            }
        }
    } catch {
        $stale = $true
        $staleReason = "现有 latest.yml 无法解析：$($_.Exception.Message)"
    }

    if (-not $stale) {
        $latestAction = "保留（electron-builder 产出，指向当前安装包）"
    } elseif ($Strict) {
        Write-Host "latest.yml 与当前安装包不一致（$staleReason），且已指定 -Strict：不生成，构建失败" -ForegroundColor Red
        exit 1
    } else {
        $latestAction = "替换（原有文件与当前安装包不一致：$staleReason）"
    }
} else {
    if ($Strict) {
        Write-Host "latest.yml 缺失且已指定 -Strict：不生成，构建失败" -ForegroundColor Red
        exit 1
    }
    $latestAction = "生成（electron-builder 未产出 latest.yml）"
}

if ($latestAction -like "生成*" -or $latestAction -like "替换*") {
    $releaseDate = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ")
    $lines = @(
        "version: $Version",
        "files:",
        "  - url: $($installer.Name)",
        "    sha512: $installerSha512",
        "    size: $installerSize",
        "path: $($installer.Name)",
        "sha512: $installerSha512",
        "releaseDate: '$releaseDate'"
    )
    $content = ($lines -join "`n") + "`n"
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($LatestYmlPath, $content, $utf8NoBom)
}

$latestSha512 = Get-Sha512Base64 -Path $LatestYmlPath
$blockMapSha512 = Get-Sha512Base64 -Path $blockMapPath

Write-Host "Installer  : $($installer.FullName)"
Write-Host "  size     : $installerSize bytes"
Write-Host "  SHA512   : $installerSha512"
Write-Host "  SHA256   : $installerSha256"
Write-Host "BlockMap   : $blockMapPath"
Write-Host "  size     : $((Get-Item -LiteralPath $blockMapPath).Length) bytes"
Write-Host "  SHA512   : $blockMapSha512"
Write-Host "LatestYml  : $LatestYmlPath"
Write-Host "  action   : $latestAction"
Write-Host "  SHA512   : $latestSha512"
Write-Host ""
Write-Host "RESULT: OK（更新资产就绪）" -ForegroundColor Green
exit 0
