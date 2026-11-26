<#
.SYNOPSIS
    Builds the standalone Meeting Copilot Windows NSIS installer (.exe) with bundled Python backend.
.DESCRIPTION
    1. Packages `backend/` via PyInstaller (`--onedir`) into `backend/dist/meeting-copilot-backend/`.
    2. Runs a real frozen-executable smoke test (health, audio devices, .docx parse, jieba+LanceDB search).
    3. Builds the Vite renderer + Electron main/preload TypeScript bundles.
    4. Packages the Windows x64 NSIS installer via `electron-builder` into `frontend/release/`.
    Unsigned by default; set `CSC_LINK` and `CSC_KEY_PASSWORD` environment variables to enable Authenticode signing.
#>
[CmdletBinding()]
param(
    [string]$PythonBin = "",
    [switch]$SkipBackendBuild,
    [switch]$SkipBackendSmoke
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"

if (-not $PythonBin) {
    $VenvPy = Join-Path $BackendDir ".venv\Scripts\python.exe"
    if (Test-Path $VenvPy) {
        $PythonBin = $VenvPy
    } else {
        $PythonBin = "python"
    }
}

Write-Host "=== Meeting Copilot Windows NSIS Installer Build ===" -ForegroundColor Cyan
Write-Host "RepoRoot  : $RepoRoot"
Write-Host "PythonBin : $PythonBin"

$ModelDir = Join-Path $BackendDir "models\diarization"
$SegmentationModel = Join-Path $ModelDir "pyannote-segmentation-3.0.onnx"
$EmbeddingModel = Join-Path $ModelDir "3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx"
$DownloadScript = Join-Path $RepoRoot "scripts\download_diarization_models.py"

if (-not (Test-Path $SegmentationModel) -or -not (Test-Path $EmbeddingModel)) {
    Write-Host "`n[0/4] Downloading verified local diarization ONNX models..." -ForegroundColor Yellow
    & $PythonBin $DownloadScript
    if ($LASTEXITCODE -ne 0) {
        throw "Diarization model download failed with exit code $LASTEXITCODE"
    }
} else {
    Write-Host "`n[0/4] Verifying local diarization ONNX models..." -ForegroundColor Yellow
    & $PythonBin $DownloadScript --check
    if ($LASTEXITCODE -ne 0) {
        throw "Diarization model SHA-256 verification failed"
    }
}

if (-not $SkipBackendBuild) {
    Write-Host "`n[1/4] Building PyInstaller standalone backend sidecar (--onedir)..." -ForegroundColor Yellow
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
    Write-Host "`n[2/4] Running real smoke test against frozen backend executable..." -ForegroundColor Yellow
    & $PythonBin (Join-Path $RepoRoot "scripts\smoke_frozen_backend.py") $FrozenExe
    if ($LASTEXITCODE -ne 0) {
        throw "Frozen backend smoke test failed with exit code $LASTEXITCODE"
    }
}

Write-Host "`n[3/4] Building frontend renderer + Electron main/preload..." -ForegroundColor Yellow
$PrevAutoDiscovery = $env:CSC_IDENTITY_AUTO_DISCOVERY
$AutoDiscoveryModified = $false
Push-Location $FrontendDir
try {
    & npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend build failed with exit code $LASTEXITCODE"
    }

    Write-Host "`n[4/4] Packaging Windows x64 NSIS installer via electron-builder..." -ForegroundColor Yellow
    # Disable auto-discovery of unrelated Windows cert stores unless CSC_LINK/WIN_CSC_LINK is provided
    if ((-not $env:CSC_LINK) -and (-not $env:WIN_CSC_LINK)) {
        $env:CSC_IDENTITY_AUTO_DISCOVERY = "false"
        $AutoDiscoveryModified = $true
    }
    & npx electron-builder --win nsis --config electron-builder.yml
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
$SizeMB = [math]::Round($Artifact.Length / 1MB, 2)
$Hash = (Get-FileHash -Path $Artifact.FullName -Algorithm SHA256).Hash

Write-Host "`n=== Build Succeeded ===" -ForegroundColor Green
Write-Host "Installer : $($Artifact.FullName)"
Write-Host "Size      : $SizeMB MB"
Write-Host "SHA256    : $Hash"
