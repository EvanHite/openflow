<#
.SYNOPSIS
  Installs OpenFlow for the current Windows user.

.DESCRIPTION
  1. Creates a Python environment in .venv and installs the dependencies.
  2. Downloads the speech models (about 650 MB) to %LOCALAPPDATA%\OpenFlow\models.
  3. With -Cleanup: pulls the optional cleanup model into Ollama (gemma4:e4b, about 6.6 GB
     download) and turns cleanup on.
  4. Copies the example settings and word list to %APPDATA%\OpenFlow.
  5. Registers a Task Scheduler task that starts OpenFlow when you sign in (through a small
     supervisor that starts it again if it crashes), then starts it.

.PARAMETER Elevated
  Run OpenFlow with administrator rights so it can paste into windows that run as
  administrator. Run this script from an administrator PowerShell to use it.

.PARAMETER NoStart
  Register the task but don't start OpenFlow now.

.PARAMETER Cleanup
  Also set up the optional AI cleanup (needs Ollama): fixes misheard words, self-corrections,
  spoken emails and lists. Uses about 4.7 GB of GPU memory while loaded.
#>
param(
    [switch]$Elevated,
    [switch]$NoStart,
    [switch]$Cleanup
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root '.venv'
$TaskName = 'OpenFlow'
$CleanupModel = 'gemma4:e4b'

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

function Find-Python {
    $candidates = @(
        @('py', '-3.13'), @('py', '-3.12'), @('py', '-3.11'),
        @('python'), @('python3')
    )
    foreach ($c in $candidates) {
        $exe = $c[0]
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        $extra = @($c | Select-Object -Skip 1)
        try {
            $ver = & $exe @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        } catch { continue }
        if ($LASTEXITCODE -ne 0 -or -not $ver) { continue }
        $parts = $ver.Trim().Split('.')
        if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11 -and [int]$parts[1] -le 13) {
            return ,@($exe) + $extra
        }
    }
    return $null
}

Step 'Checking Python (3.11 to 3.13)'
$py = Find-Python
if (-not $py) {
    throw 'Python 3.11, 3.12 or 3.13 is required. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH") and run this again.'
}
$pyExe = $py[0]
$pyArgs = @($py | Select-Object -Skip 1)
Write-Host ("Using " + (& $pyExe @pyArgs -c "import sys; print(sys.executable)"))

Step 'Creating the Python environment'
if (-not (Test-Path (Join-Path $Venv 'Scripts\python.exe'))) {
    & $pyExe @pyArgs -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create .venv' }
}
$VenvPy = Join-Path $Venv 'Scripts\python.exe'
$VenvPyw = Join-Path $Venv 'Scripts\pythonw.exe'
& $VenvPy -m pip install --upgrade pip --quiet
& $VenvPy -m pip install -r (Join-Path $Root 'requirements.txt') --quiet
if ($LASTEXITCODE -ne 0) { throw 'Installing dependencies failed' }

# Native tools write progress to stderr; don't let PowerShell treat that as an error.
$ErrorActionPreference = 'Continue'

Step 'Downloading the speech models'
Push-Location $Root
try {
    & $VenvPy -m openflow --download
    if ($LASTEXITCODE -ne 0) { throw 'Model download failed' }
} finally { Pop-Location }

if ($Cleanup) {
    Step 'Setting up AI cleanup in Ollama'
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        ollama pull $CleanupModel
        if ($LASTEXITCODE -eq 0) {
            Push-Location $Root
            try { & $VenvPy -m openflow --set cleanup.enabled=true } finally { Pop-Location }
        } else {
            Write-Warning "Could not pull $CleanupModel. If Ollama says it needs a newer version, update it from https://ollama.com/download and run the installer again with -Cleanup."
        }
    } else {
        Write-Warning "Ollama isn't installed. Install it from https://ollama.com/download and run the installer again with -Cleanup."
    }
}

$ErrorActionPreference = 'Stop'

Step 'Registering the sign-in task'
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $VenvPyw -Argument '-m openflow --supervise' -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew -StartWhenAvailable
$runLevel = if ($Elevated) { 'Highest' } else { 'Limited' }
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel $runLevel
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description 'OpenFlow: hold a key to dictate. Starts at sign-in.' -Force | Out-Null
Write-Host "Task '$TaskName' registered (run level: $runLevel)."

if (-not $NoStart) {
    Step 'Starting OpenFlow'
    Start-ScheduledTask -TaskName $TaskName
    Start-Sleep -Seconds 3
    $running = Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
        Where-Object { $_.CommandLine -like '*-m openflow*' }
    if ($running) {
        Write-Host 'OpenFlow is running. Look for the bars icon in the system tray.' -ForegroundColor Green
    } else {
        Write-Warning "OpenFlow didn't start. Check the log in $env:LOCALAPPDATA\OpenFlow\logs\openflow.log"
    }
}

Write-Host "`nHold Right Ctrl, talk, let go. Settings: $env:APPDATA\OpenFlow\config.toml" -ForegroundColor Green
