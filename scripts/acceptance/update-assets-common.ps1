<#
.SYNOPSIS
    更新资产（latest.yml / .blockmap / 安装包）核验与补齐的共享函数。
.DESCRIPTION
    只定义函数、无副作用；由 scripts/acceptance/verify-update-assets.ps1、
    scripts/acceptance/ensure-update-assets.ps1 与 scripts/build-win-installer.ps1 点源加载。

    兼容 Windows PowerShell 5.1 与 PowerShell 7（未使用三元、??、&& 等 7.x 语法）。
    不依赖第三方模块：latest.yml 用内置的 YAML 子集解析器（electron-builder 产出的结构：
    顶层 `key: value` 标量 + 顶层 `key:` 下的 `- key: value` 列表项）。
#>

function Get-Sha512Base64 {
    <#
      electron-builder / electron-updater 约定：latest.yml 中的 sha512 为「SHA-512 原始字节的 Base64」。
    #>
    param([Parameter(Mandatory = $true)][string]$Path)

    $sha = [System.Security.Cryptography.SHA512]::Create()
    $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::Read)
    try {
        $hash = $sha.ComputeHash($stream)
    } finally {
        $stream.Dispose()
        $sha.Dispose()
    }
    return [Convert]::ToBase64String($hash)
}

function Get-Sha256Hex {
    param([Parameter(Mandatory = $true)][string]$Path)
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToUpperInvariant()
}

function ConvertFrom-YamlScalar {
    param([string]$Value)

    $v = $Value.Trim()
    if ($v.Length -ge 2) {
        if ($v.StartsWith('"') -and $v.EndsWith('"')) {
            return $v.Substring(1, $v.Length - 2)
        }
        if ($v.StartsWith("'") -and $v.EndsWith("'")) {
            return $v.Substring(1, $v.Length - 2).Replace("''", "'")
        }
    }
    return $v
}

function ConvertFrom-UpdateInfoYaml {
    <#
      解析 latest.yml 的 YAML 子集。
      支持：顶层标量 `key: value`、顶层容器 `key:` + 其下 `- key: value` 列表项（可多键）。
      其他结构（嵌套映射、锚点、多行标量、块标量）一律抛错，由调用方判 FAIL（fail-closed）。
      返回：Scalars（顶层标量，OrderedDictionary）、Sequences（顶层列表，key -> ArrayList[OrderedDictionary]）。
    #>
    param([Parameter(Mandatory = $true)][string[]]$Lines)

    $scalars = [ordered]@{}
    $sequences = [ordered]@{}
    $containerKey = $null
    $currentItem = $null

    for ($i = 0; $i -lt $Lines.Count; $i++) {
        $line = $Lines[$i].TrimEnd()
        if ($line.Trim().Length -eq 0) { continue }
        if ($line.TrimStart().StartsWith("#")) { continue }

        $indent = $line.Length - $line.TrimStart().Length
        $trimmed = $line.Trim()

        if ($indent -eq 0) {
            if ($trimmed -notmatch '^([A-Za-z0-9_.\-]+):\s*(.*)$') {
                throw "第 $($i + 1) 行不是合法的顶层键值：$trimmed"
            }
            $key = $Matches[1]
            $value = $Matches[2]
            if ($value.Trim().Length -eq 0) {
                $containerKey = $key
                $currentItem = $null
                if (-not $sequences.Contains($key)) {
                    # ArrayList（非泛型 List[object]）：Windows PowerShell 5.1 下 `@(List[object])` 会抛
                    # 「参数类型不匹配」，ArrayList / Object[] 均可安全参与数组子表达式。
                    $sequences[$key] = New-Object System.Collections.ArrayList
                }
            } else {
                $scalars[$key] = ConvertFrom-YamlScalar -Value $value
                $containerKey = $null
                $currentItem = $null
            }
            continue
        }

        if ($null -eq $containerKey) {
            throw "第 $($i + 1) 行出现缩进内容，但当前没有顶层容器键：$trimmed"
        }

        if ($trimmed.StartsWith("- ") -or $trimmed -eq "-") {
            $currentItem = [ordered]@{}
            [void]$sequences[$containerKey].Add($currentItem)
            $rest = $trimmed.Substring(1).Trim()
            if ($rest.Length -gt 0) {
                if ($rest -notmatch '^([A-Za-z0-9_.\-]+):\s*(.*)$') {
                    throw "第 $($i + 1) 行列表项不是键值形式：$trimmed"
                }
                $currentItem[$Matches[1]] = ConvertFrom-YamlScalar -Value $Matches[2]
            }
            continue
        }

        if ($null -eq $currentItem) {
            throw "第 $($i + 1) 行缩进键不属于任何列表项：$trimmed"
        }
        if ($trimmed -notmatch '^([A-Za-z0-9_.\-]+):\s*(.*)$') {
            throw "第 $($i + 1) 行不是合法的键值：$trimmed"
        }
        $currentItem[$Matches[1]] = ConvertFrom-YamlScalar -Value $Matches[2]
    }

    return [pscustomobject]@{
        Scalars   = $scalars
        Sequences = $sequences
    }
}

function Read-UpdateInfoFile {
    param([Parameter(Mandatory = $true)][string]$Path)
    $lines = [System.IO.File]::ReadAllLines($Path)
    return ConvertFrom-UpdateInfoYaml -Lines $lines
}

function Read-BlockMapJson {
    <#
      electron-builder 的 .blockmap 为 gzip 压缩的 JSON：
      {"version":"2","files":[{"name":"file","offset":0,"checksums":[base64 blake2b-18],"sizes":[int]}]}
    #>
    param([Parameter(Mandatory = $true)][string]$Path)

    $stream = [System.IO.File]::OpenRead($Path)
    try {
        $gzip = New-Object System.IO.Compression.GZipStream($stream, [System.IO.Compression.CompressionMode]::Decompress)
        try {
            $reader = New-Object System.IO.StreamReader($gzip, [System.Text.Encoding]::UTF8)
            try {
                $json = $reader.ReadToEnd()
            } finally {
                $reader.Dispose()
            }
        } finally {
            $gzip.Dispose()
        }
    } finally {
        $stream.Dispose()
    }
    return ($json | ConvertFrom-Json)
}

function Resolve-UpdateInstaller {
    <#
      未显式指定时取 ReleaseDir 下最新写入的 Meeting-Copilot-Setup-*.exe（.exe.blockmap 不会被匹配）。
    #>
    param(
        [Parameter(Mandatory = $true)][string]$ReleaseDir,
        [string]$InstallerPath = ""
    )

    if ($InstallerPath) {
        if (-not [System.IO.Path]::IsPathRooted($InstallerPath)) {
            $InstallerPath = Join-Path $ReleaseDir $InstallerPath
        }
        if (-not (Test-Path -LiteralPath $InstallerPath -PathType Leaf)) {
            throw "安装包不存在：$InstallerPath"
        }
        return (Get-Item -LiteralPath $InstallerPath)
    }

    $candidates = @(Get-ChildItem -LiteralPath $ReleaseDir -File -Filter 'Meeting-Copilot-Setup-*.exe' -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending)
    if ($candidates.Count -eq 0) {
        throw "在 $ReleaseDir 下未找到 Meeting-Copilot-Setup-*.exe"
    }
    return $candidates[0]
}

function Get-InstallerVersionFromName {
    param([Parameter(Mandatory = $true)][string]$FileName)

    if ($FileName -match '^Meeting-Copilot-Setup-(?<v>.+)-(?:x64|ia32|arm64)\.exe$') {
        return $Matches['v']
    }
    return $null
}

function Invoke-NativeCapture {
    <#
      调用原生程序并捕获 stdout/stderr，避免 $ErrorActionPreference = 'Stop' 下
      原生 stderr 被提升为终止错误。
    #>
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @()
    )

    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & $FilePath @ArgumentList 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    return [pscustomobject]@{
        ExitCode = $code
        Output   = @($output | ForEach-Object { [string]$_ })
    }
}
