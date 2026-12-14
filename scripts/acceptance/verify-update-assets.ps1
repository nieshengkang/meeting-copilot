<#
.SYNOPSIS
    只读核验自动更新发布资产三者一致：latest.yml / <installer>.blockmap / 安装包。
.DESCRIPTION
    对给定产物目录执行以下核验（不修改任何文件）：

      01 安装包存在且非空
      02 <installer>.blockmap 存在
      03 latest.yml 存在
      04 latest.yml 可解析且含必需字段（version / path / sha512 / files[]）
      05 latest.yml.version 与安装包文件名版本一致
      06 latest.yml.path 与 files[].url 指向当前安装包
      07 latest.yml 顶层 sha512 == 安装包实际 SHA-512（Base64）
      08 latest.yml files[].sha512 == 安装包实际 SHA-512（Base64）
      09 latest.yml size（顶层与 files[]）== 安装包实际字节数
      10 latest.yml blockMapSize（若存在）== blockmap 实际字节数
      11 blockmap 结构可解析（gzip + JSON v2 + checksums/sizes 等长）
      12 blockmap 覆盖长度（offset + sum(sizes)）== 安装包字节数
      13 逐块 blake2b-18 校验（仅 -VerifyBlockChecksums；需 node + frontend/node_modules/@noble/hashes）
      14 SHA256SUMS.txt（若含该安装包行）== 安装包实际 SHA-256

    退出码：0 = PASS；1 = FAIL（任一核验失败或必需资产缺失）；2 = 参数/环境错误（产物目录不存在）。
    本脚本为验收/门禁工具，不属于产品运行时代码。
.PARAMETER ReleaseDir
    产物目录（如 frontend/release 或任意发布目录）。
.PARAMETER InstallerPath
    可选；缺省取 ReleaseDir 下最新写入的 Meeting-Copilot-Setup-*.exe。
.PARAMETER LatestYmlPath
    可选；缺省 <ReleaseDir>/latest.yml。
.PARAMETER BlockMapPath
    可选；缺省 <InstallerPath>.blockmap。
.PARAMETER ExpectedVersion
    可选；显式期望版本（缺省从安装包文件名推断）。
.PARAMETER VerifyBlockChecksums
    可选；用 node + @noble/hashes 逐块重算 blake2b-18 并与 blockmap checksums 比对。
.PARAMETER NodeModulesDir
    可选；缺省 <repo>/frontend/node_modules。
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\acceptance\verify-update-assets.ps1 `
        -ReleaseDir frontend\release
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\acceptance\verify-update-assets.ps1 `
        -ReleaseDir F:\chongwu\wt-release-1.11.0\frontend\release -VerifyBlockChecksums
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$ReleaseDir,

    [string]$InstallerPath = "",
    [string]$LatestYmlPath = "",
    [string]$BlockMapPath = "",
    [string]$ExpectedVersion = "",
    [switch]$VerifyBlockChecksums,
    [string]$NodeModulesDir = ""
)

$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "update-assets-common.ps1")

$Script:Checks = @()

function Add-Check {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Status,
        [string]$Detail = ""
    )

    $Script:Checks += [pscustomobject]@{ Name = $Name; Status = $Status; Detail = $Detail }
    $color = "DarkGray"
    if ($Status -eq "PASS") { $color = "Green" }
    elseif ($Status -eq "FAIL") { $color = "Red" }
    elseif ($Status -eq "WARN") { $color = "Yellow" }
    Write-Host ("[{0}] {1}" -f $Status, $Name) -ForegroundColor $color
    if ($Detail) {
        Write-Host ("       {0}" -f $Detail)
    }
}

function Write-Summary {
    $pass = @($Script:Checks | Where-Object { $_.Status -eq "PASS" }).Count
    $fail = @($Script:Checks | Where-Object { $_.Status -eq "FAIL" }).Count
    $warn = @($Script:Checks | Where-Object { $_.Status -eq "WARN" }).Count
    $skip = @($Script:Checks | Where-Object { $_.Status -eq "SKIP" }).Count
    $verdict = "PASS"
    $color = "Green"
    if ($fail -gt 0) { $verdict = "FAIL"; $color = "Red" }

    Write-Host ""
    Write-Host ("RESULT: {0}（PASS {1} / FAIL {2} / WARN {3} / SKIP {4}，共 {5} 项）" -f `
        $verdict, $pass, $fail, $warn, $skip, $Script:Checks.Count) -ForegroundColor $color
    return $fail
}

Write-Host "== verify-update-assets ==" -ForegroundColor Cyan

if (-not (Test-Path -LiteralPath $ReleaseDir -PathType Container)) {
    Write-Host "产物目录不存在：$ReleaseDir" -ForegroundColor Red
    Write-Host ""
    Write-Host "RESULT: FAIL（参数/环境错误）" -ForegroundColor Red
    exit 2
}

try {
    $installer = Resolve-UpdateInstaller -ReleaseDir $ReleaseDir -InstallerPath $InstallerPath
} catch {
    Add-Check -Name "01 安装包存在" -Status "FAIL" -Detail $_.Exception.Message
    $null = Write-Summary
    exit 1
}

if (-not $LatestYmlPath) { $LatestYmlPath = Join-Path $ReleaseDir "latest.yml" }
if (-not $BlockMapPath) { $BlockMapPath = "$($installer.FullName).blockmap" }
if (-not $NodeModulesDir) {
    $NodeModulesDir = Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) "frontend\node_modules"
}

$actualSize = [int64]$installer.Length
$actualSha512 = Get-Sha512Base64 -Path $installer.FullName
$actualSha256 = Get-Sha256Hex -Path $installer.FullName

Write-Host "ReleaseDir  : $ReleaseDir"
Write-Host "Installer   : $($installer.FullName)"
Write-Host "Size        : $actualSize bytes"
Write-Host "SHA512(b64) : $actualSha512"
Write-Host "SHA256(hex) : $actualSha256"
Write-Host "BlockMap    : $BlockMapPath"
Write-Host "LatestYml   : $LatestYmlPath"
Write-Host ""

# ---- 01 安装包 ----
if ($actualSize -gt 0) {
    Add-Check -Name "01 安装包存在且非空" -Status "PASS" -Detail "$($installer.Name)（$actualSize bytes）"
} else {
    Add-Check -Name "01 安装包存在且非空" -Status "FAIL" -Detail "$($installer.FullName) 长度为 0"
}

# ---- 02 blockmap ----
$blockMapExists = Test-Path -LiteralPath $BlockMapPath -PathType Leaf
$blockMapSize = 0
if ($blockMapExists) {
    $blockMapSize = [int64](Get-Item -LiteralPath $BlockMapPath).Length
    Add-Check -Name "02 blockmap 存在" -Status "PASS" -Detail "$([System.IO.Path]::GetFileName($BlockMapPath))（$blockMapSize bytes）"
} else {
    Add-Check -Name "02 blockmap 存在" -Status "FAIL" -Detail "缺失：$BlockMapPath"
}

# ---- 03 / 04 latest.yml ----
$latestExists = Test-Path -LiteralPath $LatestYmlPath -PathType Leaf
$info = $null
if ($latestExists) {
    Add-Check -Name "03 latest.yml 存在" -Status "PASS" -Detail "$LatestYmlPath"
    try {
        $info = Read-UpdateInfoFile -Path $LatestYmlPath
        $missingFields = @()
        foreach ($field in @("version", "path", "sha512")) {
            if (-not $info.Scalars.Contains($field)) { $missingFields += $field }
        }
        if (-not $info.Sequences.Contains("files") -or $info.Sequences["files"].Count -eq 0) {
            $missingFields += "files[]"
        }
        if ($missingFields.Count -gt 0) {
            Add-Check -Name "04 latest.yml 可解析且含必需字段" -Status "FAIL" -Detail ("缺少字段：" + ($missingFields -join ", "))
            $info = $null
        } else {
            $fileCount = $info.Sequences["files"].Count
            Add-Check -Name "04 latest.yml 可解析且含必需字段" -Status "PASS" -Detail "version / path / sha512 / files[$fileCount]"
        }
    } catch {
        Add-Check -Name "04 latest.yml 可解析且含必需字段" -Status "FAIL" -Detail $_.Exception.Message
        $info = $null
    }
} else {
    Add-Check -Name "03 latest.yml 存在" -Status "FAIL" -Detail "缺失：$LatestYmlPath"
    Add-Check -Name "04 latest.yml 可解析且含必需字段" -Status "SKIP" -Detail "latest.yml 缺失"
}

# ---- 05 ~ 10 latest.yml 与安装包一致性 ----
if ($null -eq $info) {
    foreach ($name in @(
            "05 latest.yml.version 与安装包版本一致",
            "06 latest.yml.path / files[].url 指向当前安装包",
            "07 latest.yml 顶层 sha512 与安装包一致",
            "08 latest.yml files[].sha512 与安装包一致",
            "09 latest.yml size 与安装包字节数一致",
            "10 latest.yml blockMapSize 与 blockmap 字节数一致")) {
        Add-Check -Name $name -Status "SKIP" -Detail "latest.yml 缺失或不可解析"
    }
} else {
    $fileEntries = @($info.Sequences["files"])

    # 05 version
    $declaredVersion = [string]$info.Scalars["version"]
    $expected = $ExpectedVersion
    if (-not $expected) { $expected = Get-InstallerVersionFromName -FileName $installer.Name }
    if (-not $expected) {
        Add-Check -Name "05 latest.yml.version 与安装包版本一致" -Status "SKIP" -Detail `
            "安装包命名不符合 Meeting-Copilot-Setup-<version>-x64.exe，无法推断版本（可用 -ExpectedVersion 指定）"
    } elseif ($declaredVersion -eq $expected) {
        Add-Check -Name "05 latest.yml.version 与安装包版本一致" -Status "PASS" -Detail "version=$declaredVersion"
    } else {
        Add-Check -Name "05 latest.yml.version 与安装包版本一致" -Status "FAIL" -Detail `
            "latest.yml version=$declaredVersion；期望=$expected"
    }

    # 06 path / files[].url
    $declaredPath = [string]$info.Scalars["path"]
    $urlMismatch = @()
    for ($i = 0; $i -lt $fileEntries.Count; $i++) {
        $url = $fileEntries[$i]["url"]
        if ([string]$url -ne $installer.Name) {
            $urlMismatch += "files[$i].url=$url"
        }
    }
    if ($declaredPath -ne $installer.Name) { $urlMismatch = @("path=$declaredPath") + $urlMismatch }
    if ($urlMismatch.Count -eq 0) {
        Add-Check -Name "06 latest.yml.path / files[].url 指向当前安装包" -Status "PASS" -Detail $installer.Name
    } else {
        Add-Check -Name "06 latest.yml.path / files[].url 指向当前安装包" -Status "FAIL" -Detail `
            ("期望 $($installer.Name)；实际 " + ($urlMismatch -join "；"))
    }

    # 07 顶层 sha512
    $topSha = [string]$info.Scalars["sha512"]
    if ($topSha -ceq $actualSha512) {
        Add-Check -Name "07 latest.yml 顶层 sha512 与安装包一致" -Status "PASS" -Detail $topSha
    } else {
        Add-Check -Name "07 latest.yml 顶层 sha512 与安装包一致" -Status "FAIL" -Detail `
            "latest.yml=$topSha；实际=$actualSha512"
    }

    # 08 files[].sha512
    $fileShaMismatch = @()
    for ($i = 0; $i -lt $fileEntries.Count; $i++) {
        $entrySha = [string]$fileEntries[$i]["sha512"]
        if ($entrySha -cne $actualSha512) { $fileShaMismatch += "files[$i].sha512=$entrySha" }
    }
    if ($fileShaMismatch.Count -eq 0) {
        Add-Check -Name "08 latest.yml files[].sha512 与安装包一致" -Status "PASS" -Detail `
            "$($fileEntries.Count) 个条目均匹配"
    } else {
        Add-Check -Name "08 latest.yml files[].sha512 与安装包一致" -Status "FAIL" -Detail `
            ("实际=$actualSha512；" + ($fileShaMismatch -join "；"))
    }

    # 09 size
    $sizeFields = @()
    if ($info.Scalars.Contains("size")) { $sizeFields += , @("size", [string]$info.Scalars["size"]) }
    for ($i = 0; $i -lt $fileEntries.Count; $i++) {
        if ($fileEntries[$i].Contains("size")) {
            $sizeFields += , @("files[$i].size", [string]$fileEntries[$i]["size"])
        }
    }
    if ($sizeFields.Count -eq 0) {
        Add-Check -Name "09 latest.yml size 与安装包字节数一致" -Status "FAIL" -Detail `
            "latest.yml 未提供 size（顶层或 files[]），无法核对大小"
    } else {
        $sizeProblems = @()
        foreach ($pair in $sizeFields) {
            $parsed = [int64]0
            if (-not [int64]::TryParse($pair[1], [ref]$parsed)) {
                $sizeProblems += "$($pair[0])=$($pair[1])（非整数）"
            } elseif ($parsed -ne $actualSize) {
                $sizeProblems += "$($pair[0])=$parsed（实际 $actualSize）"
            }
        }
        if ($sizeProblems.Count -eq 0) {
            $labels = @($sizeFields | ForEach-Object { $_[0] }) -join ", "
            Add-Check -Name "09 latest.yml size 与安装包字节数一致" -Status "PASS" -Detail "$labels = $actualSize"
        } else {
            Add-Check -Name "09 latest.yml size 与安装包字节数一致" -Status "FAIL" -Detail ($sizeProblems -join "；")
        }
    }

    # 10 blockMapSize（sidecar 模式下 electron-builder 不写该字段，缺失属正常）
    $declaredBlockMapSize = $null
    if ($info.Scalars.Contains("blockMapSize")) {
        $declaredBlockMapSize = [string]$info.Scalars["blockMapSize"]
    } elseif ($fileEntries.Count -gt 0 -and $fileEntries[0].Contains("blockMapSize")) {
        $declaredBlockMapSize = [string]$fileEntries[0]["blockMapSize"]
    }
    if ($null -eq $declaredBlockMapSize) {
        Add-Check -Name "10 latest.yml blockMapSize 与 blockmap 字节数一致" -Status "SKIP" -Detail `
            "latest.yml 未写 blockMapSize（NSIS sidecar blockmap 的 electron-builder 默认行为）"
    } elseif (-not $blockMapExists) {
        Add-Check -Name "10 latest.yml blockMapSize 与 blockmap 字节数一致" -Status "SKIP" -Detail "blockmap 缺失，无法核对"
    } else {
        $parsedBlockMapSize = [int64]0
        if (-not [int64]::TryParse($declaredBlockMapSize, [ref]$parsedBlockMapSize)) {
            Add-Check -Name "10 latest.yml blockMapSize 与 blockmap 字节数一致" -Status "FAIL" -Detail `
                "blockMapSize=$declaredBlockMapSize（非整数）"
        } elseif ($parsedBlockMapSize -ne $blockMapSize) {
            Add-Check -Name "10 latest.yml blockMapSize 与 blockmap 字节数一致" -Status "FAIL" -Detail `
                "latest.yml=$parsedBlockMapSize；实际=$blockMapSize"
        } else {
            Add-Check -Name "10 latest.yml blockMapSize 与 blockmap 字节数一致" -Status "PASS" -Detail "$blockMapSize bytes"
        }
    }
}

# ---- 11 / 12 blockmap 结构与覆盖长度 ----
$blockMapEntry = $null
if (-not $blockMapExists) {
    Add-Check -Name "11 blockmap 结构可解析" -Status "SKIP" -Detail "blockmap 缺失"
    Add-Check -Name "12 blockmap 覆盖长度与安装包字节数一致" -Status "SKIP" -Detail "blockmap 缺失"
} else {
    try {
        $blockMap = Read-BlockMapJson -Path $BlockMapPath
        $bmVersion = [string]$blockMap.version
        $bmFiles = @($blockMap.files)
        if ($bmVersion -ne "2") {
            Add-Check -Name "11 blockmap 结构可解析" -Status "FAIL" -Detail "version=$bmVersion（期望 2）"
        } elseif ($bmFiles.Count -eq 0) {
            Add-Check -Name "11 blockmap 结构可解析" -Status "FAIL" -Detail "files[] 为空"
        } else {
            $blockMapEntry = $bmFiles[0]
            $sizes = @($blockMapEntry.sizes)
            $checksums = @($blockMapEntry.checksums)
            $problems = @()
            if ($sizes.Count -eq 0) { $problems += "sizes[] 为空" }
            if ($checksums.Count -ne $sizes.Count) {
                $problems += "checksums($($checksums.Count)) 与 sizes($($sizes.Count)) 数量不等"
            }
            foreach ($s in $sizes) {
                if ([int64]$s -le 0) { $problems += "存在非正块大小"; break }
            }
            if ($problems.Count -gt 0) {
                Add-Check -Name "11 blockmap 结构可解析" -Status "FAIL" -Detail ($problems -join "；")
                $blockMapEntry = $null
            } else {
                $detail = "version=2，files=$($bmFiles.Count)，blocks=$($sizes.Count)，name=$($blockMapEntry.name)"
                $status = "PASS"
                if ($bmFiles.Count -gt 1) {
                    $status = "WARN"
                    $detail += "（多文件 blockmap，仅按 files[0] 核验覆盖长度）"
                }
                Add-Check -Name "11 blockmap 结构可解析" -Status $status -Detail $detail
            }
        }
    } catch {
        Add-Check -Name "11 blockmap 结构可解析" -Status "FAIL" -Detail $_.Exception.Message
        $blockMapEntry = $null
    }

    if ($null -eq $blockMapEntry) {
        Add-Check -Name "12 blockmap 覆盖长度与安装包字节数一致" -Status "SKIP" -Detail "blockmap 不可解析"
    } else {
        $offset = [int64]0
        if ($null -ne $blockMapEntry.offset) { $offset = [int64]$blockMapEntry.offset }
        $sum = [int64]0
        foreach ($s in @($blockMapEntry.sizes)) { $sum += [int64]$s }
        $covered = $offset + $sum
        if ($covered -eq $actualSize) {
            Add-Check -Name "12 blockmap 覆盖长度与安装包字节数一致" -Status "PASS" -Detail `
                "offset=$offset + sum(sizes)=$sum = $covered bytes"
        } else {
            Add-Check -Name "12 blockmap 覆盖长度与安装包字节数一致" -Status "FAIL" -Detail `
                "blockmap 覆盖 $covered bytes；安装包 $actualSize bytes"
        }
    }
}

# ---- 13 逐块 blake2b-18 校验（可选） ----
if (-not $VerifyBlockChecksums) {
    Add-Check -Name "13 逐块 blake2b-18 校验" -Status "SKIP" -Detail "未指定 -VerifyBlockChecksums"
} elseif (-not $blockMapExists) {
    Add-Check -Name "13 逐块 blake2b-18 校验" -Status "SKIP" -Detail "blockmap 缺失"
} else {
    $nodeBin = Get-Command node -ErrorAction SilentlyContinue
    $blake2Module = Join-Path $NodeModulesDir "@noble\hashes\blake2.js"
    if (-not $nodeBin) {
        Add-Check -Name "13 逐块 blake2b-18 校验" -Status "FAIL" -Detail "node 不在 PATH，无法执行显式请求的深度校验"
    } elseif (-not (Test-Path -LiteralPath $blake2Module)) {
        Add-Check -Name "13 逐块 blake2b-18 校验" -Status "FAIL" -Detail "缺少 @noble/hashes：$blake2Module"
    } else {
        $js = @'
const fs = require("fs");
const zlib = require("zlib");
const path = require("path");
const { blake2b } = require(path.join(process.argv[2], "@noble", "hashes", "blake2.js"));
const blockMapPath = process.argv[3];
const installerPath = process.argv[4];
const bm = JSON.parse(zlib.gunzipSync(fs.readFileSync(blockMapPath)).toString("utf8"));
const file = bm.files && bm.files[0];
if (!file || !Array.isArray(file.sizes) || !Array.isArray(file.checksums)) {
  process.stderr.write("blockmap 结构异常\n");
  process.exit(2);
}
const fd = fs.openSync(installerPath, "r");
const mismatches = [];
let offset = file.offset || 0;
for (let i = 0; i < file.sizes.length; i++) {
  const size = file.sizes[i];
  const buf = Buffer.allocUnsafe(size);
  const read = fs.readSync(fd, buf, 0, size, offset);
  if (read !== size) { mismatches.push({ index: i, reason: "short-read" }); break; }
  const actual = Buffer.from(blake2b(buf, { dkLen: 18 })).toString("base64");
  if (actual !== file.checksums[i]) {
    mismatches.push(mismatches.length < 5 ? { index: i, expected: file.checksums[i], actual } : { index: i });
  }
  offset += size;
}
fs.closeSync(fd);
process.stdout.write(JSON.stringify({
  blocks: file.sizes.length,
  mismatches: mismatches.length,
  first: mismatches.slice(0, 5),
  coveredBytes: offset
}));
'@
        $tmpJs = Join-Path ([System.IO.Path]::GetTempPath()) ("mc-verify-blockmap-" + [Guid]::NewGuid().ToString("N") + ".cjs")
        Set-Content -LiteralPath $tmpJs -Value $js -Encoding UTF8
        try {
            $result = Invoke-NativeCapture -FilePath $nodeBin.Source -ArgumentList @($tmpJs, $NodeModulesDir, $BlockMapPath, $installer.FullName)
        } finally {
            Remove-Item -LiteralPath $tmpJs -Force -ErrorAction SilentlyContinue
        }

        $lastLine = $null
        if ($result.Output.Count -gt 0) { $lastLine = $result.Output[$result.Output.Count - 1] }
        $parsedResult = $null
        if ($lastLine) {
            try { $parsedResult = $lastLine | ConvertFrom-Json } catch { $parsedResult = $null }
        }

        if ($result.ExitCode -ne 0 -or $null -eq $parsedResult) {
            Add-Check -Name "13 逐块 blake2b-18 校验" -Status "FAIL" -Detail `
                ("node 退出码 $($result.ExitCode)；输出：" + ($result.Output -join " | "))
        } elseif ([int]$parsedResult.mismatches -eq 0) {
            Add-Check -Name "13 逐块 blake2b-18 校验" -Status "PASS" -Detail `
                "$($parsedResult.blocks) 块全部匹配（覆盖 $($parsedResult.coveredBytes) bytes）"
        } else {
            Add-Check -Name "13 逐块 blake2b-18 校验" -Status "FAIL" -Detail `
                ("$($parsedResult.mismatches)/$($parsedResult.blocks) 块不匹配；前几项：" + ($parsedResult.first | ConvertTo-Json -Compress))
        }
    }
}

# ---- 14 SHA256SUMS.txt（若存在且含该安装包行） ----
$sumsPath = Join-Path $ReleaseDir "SHA256SUMS.txt"
if (-not (Test-Path -LiteralPath $sumsPath -PathType Leaf)) {
    Add-Check -Name "14 SHA256SUMS.txt 与安装包一致" -Status "SKIP" -Detail "产物目录未提供 SHA256SUMS.txt"
} else {
    $sumsLine = $null
    foreach ($line in [System.IO.File]::ReadAllLines($sumsPath)) {
        if ($line -match '^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$') {
            if ($Matches[2] -eq $installer.Name) { $sumsLine = $Matches[1].ToUpperInvariant(); break }
        }
    }
    if ($null -eq $sumsLine) {
        Add-Check -Name "14 SHA256SUMS.txt 与安装包一致" -Status "SKIP" -Detail `
            "SHA256SUMS.txt 未包含 $($installer.Name) 的行"
    } elseif ($sumsLine -eq $actualSha256) {
        Add-Check -Name "14 SHA256SUMS.txt 与安装包一致" -Status "PASS" -Detail $sumsLine
    } else {
        Add-Check -Name "14 SHA256SUMS.txt 与安装包一致" -Status "FAIL" -Detail `
            "SHA256SUMS.txt=$sumsLine；实际=$actualSha256"
    }
}

$failCount = Write-Summary
if ($failCount -gt 0) { exit 1 }
exit 0
