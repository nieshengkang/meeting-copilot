param(
  [ValidateSet('install','status','start','stop','uninstall')]
  [string]$Action = 'status',
  [int]$Interval = 120
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = (Get-Command python.exe).Source
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
$key = & $python -I -B -c "import hashlib,os,sys; print(hashlib.sha256(os.path.normcase(sys.argv[1]).encode()).hexdigest()[:16])" $root
if ($key -notmatch '^[a-f0-9]{16}$') { throw 'Invalid project ID' }

$store = Join-Path $env:LOCALAPPDATA "MeetingCopilotCanvas\$key"
$app = Join-Path $store 'app'
$agent = Join-Path $app 'scripts\sync_canvas.py'
$link = Join-Path ([Environment]::GetFolderPath('Startup')) "MeetingCopilotCanvas-$key.lnk"
$arguments = "-I -B -X utf8 `"$agent`" watch --root `"$root`" --interval $Interval"

function Get-MCCanvasState {
  $file = Join-Path $store 'status.json'
  if (Test-Path -LiteralPath $file) {
    $state = Get-Content -Raw -Encoding UTF8 -LiteralPath $file | ConvertFrom-Json
    if ($state.watching -and $state.pid) {
      $worker = Get-CimInstance Win32_Process -Filter "ProcessId=$($state.pid)" -ErrorAction SilentlyContinue
      if ($worker -and $worker.CommandLine -and $worker.CommandLine.Contains($agent)) { return $state }
    }
  }
}

if ($Action -eq 'status') {
  Write-Output "ProjectKey: $key"
  Write-Output "LoginStartup: $(Test-Path -LiteralPath $link)"
  Write-Output "StartupLink: $link"
  Write-Output "InstalledAgent: $(Test-Path -LiteralPath $agent)"
  & $python -I -B -X utf8 (Join-Path $PSScriptRoot 'sync_canvas.py') status --root $root
  return
}

# Refresh the isolated worker without creating or changing a login shortcut on start.
$upgrade = $false
if ($Action -eq 'start') {
  foreach ($name in 'sync_canvas.py','refresh_canvas.py','wave_catalog.py') {
    $copy = Join-Path $app "scripts\$name"
    if (!(Test-Path -LiteralPath $copy) -or
        [Convert]::ToBase64String([IO.File]::ReadAllBytes($copy)) -cne [Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $PSScriptRoot $name)))) {
      $upgrade = $true
    }
  }
}
if ($Action -in 'stop','uninstall') {
  New-Item -ItemType Directory -Force -Path $store | Out-Null
  New-Item -ItemType File -Force -Path (Join-Path $store 'paused') | Out-Null
}
if ($Action -in 'install','stop','uninstall' -or $upgrade) {
  if (Get-MCCanvasState) {
    & $python -I -B -X utf8 $agent stop --root $root
    $deadline = (Get-Date).AddMinutes(2)
    while (Get-MCCanvasState) {
      if ((Get-Date) -gt $deadline) { throw 'Timed out waiting for MeetingCopilotCanvas sync to stop' }
      Start-Sleep -Seconds 1
    }
  }
  if ($Action -eq 'uninstall' -and (Test-Path -LiteralPath $link)) {
    Remove-Item -LiteralPath $link
  }
  if ($Action -in 'stop','uninstall') { return }
}

if ($Action -eq 'install' -or $upgrade) {
  Get-Command git.exe | Out-Null
  if (!(Test-Path -LiteralPath $pythonw)) { throw 'Missing pythonw.exe' }
  $files = @(
    'scripts/sync_canvas.py',
    'scripts/refresh_canvas.py',
    'scripts/wave_catalog.py',
    'docs/diagram/canvas/project-config.json',
    'docs/diagram/canvas/evidence-baseline.json',
    'docs/diagram/canvas/base-template.html',
    'docs/diagram/canvas/overview.css',
    'docs/diagram/canvas/feature-map.js',
    'docs/diagram/canvas/timeline.js',
    'docs/diagram/canvas/wave-guide.js',
    'docs/diagram/canvas/delivery.js',
    'docs/diagram/canvas/wave-board.js',
    'docs/diagram/canvas/studio-config.json',
    'docs/diagram/canvas/studio.js',
    'docs/diagram/canvas/studio.css',
    'docs/diagram/canvas/overview.js',
    'docs/diagram/canvas/hero-wave.svg'
  )
  foreach ($rel in $files) {
    $src = Join-Path $root $rel
    if (!(Test-Path -LiteralPath $src)) { throw "Missing required file: $src" }
    $dst = Join-Path $app $rel
    New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
    Copy-Item -LiteralPath $src -Destination $dst -Force
  }
}
if ($Action -eq 'install') {
  $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
  $shortcut.TargetPath = $pythonw
  $shortcut.Arguments = $arguments
  $shortcut.WorkingDirectory = $app
  $shortcut.Description = "Meeting Copilot develop / main dashboard sync ($key)"
  $shortcut.Save()
  Write-Output "Installed self-contained agent to $app and startup link to $link"
}

if (!(Test-Path -LiteralPath $agent)) { throw 'Install the local sync agent first (-Action install)' }
$pause = Join-Path $store 'paused'
if (Test-Path -LiteralPath $pause) { Remove-Item -LiteralPath $pause }
if (!(Get-MCCanvasState)) {
  $worker = Start-Process -FilePath $pythonw -ArgumentList $arguments -WorkingDirectory $app -WindowStyle Hidden -PassThru
  Write-Output "Started PID $($worker.Id)"
} else {
  New-Item -ItemType File -Force -Path (Join-Path $store 'refresh') | Out-Null
  Write-Output 'Requested immediate sync'
}
