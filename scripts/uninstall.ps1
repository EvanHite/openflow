<#
.SYNOPSIS
  Stops OpenFlow and removes its sign-in task.

.PARAMETER Purge
  Also delete your settings, word list, logs and the downloaded speech models.
#>
param([switch]$Purge)

$ErrorActionPreference = 'Stop'
$TaskName = 'OpenFlow'

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed task '$TaskName'."
}

# Stop the supervisor first so it doesn't start OpenFlow again.
Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
    Where-Object { $_.CommandLine -like '*-m openflow*' } |
    Sort-Object { $_.CommandLine -notlike '*--supervise*' } |
    ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped OpenFlow (pid $($_.ProcessId))."
    }

if ($Purge) {
    foreach ($dir in @("$env:APPDATA\OpenFlow", "$env:LOCALAPPDATA\OpenFlow")) {
        if (Test-Path $dir) {
            Remove-Item -Recurse -Force $dir
            Write-Host "Deleted $dir"
        }
    }
}

Write-Host "`nOpenFlow is uninstalled. Delete this folder to remove the code."
Write-Host "To free the cleanup model too: ollama rm hf.co/superwhisper/s1-mini-GGUF:Q4_K_M"
