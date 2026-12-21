# Register the three Windows tasks that keep the remote connector and the daily pre-fetch running.
# Run it once, in a normal (not admin) PowerShell, from anywhere:
#
#   .\scripts\install-windows-tasks.ps1 -PublicHost ads-k7x2q9.paralleltree.com
#   .\scripts\install-windows-tasks.ps1 -Remove          # take them out again
#
# OpenAds-Server    at logon: the http server (scripts/serve-remote.ps1)
# OpenAds-Tunnel    at logon: the Cloudflare tunnel named "openads"
# OpenAds-Snapshot  daily:    track_changes: records today's bids, budgets and states, so changes are dated
# OpenAds-Prefetch  daily:    asks Amazon to build the reports so the daily report finds them ready
#
# Each runs hidden (scripts/run-hidden.vbs), as you, only while you are logged in. If one stops it is
# restarted up to 3 times, a minute apart. Add -WhatIf to see what would be registered without doing it.

[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$PublicHost = $env:MCP_PUBLIC_HOST,
    [string]$TunnelName = "openads",
    [string]$Cloudflared = "C:\Program Files (x86)\cloudflared\cloudflared.exe",
    [string]$PrefetchTime = "10:30",
    [string]$SnapshotTime = "10:25",
    [string[]]$Only,
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$names = "OpenAds-Server", "OpenAds-Tunnel", "OpenAds-Snapshot", "OpenAds-Prefetch"

if ($Remove) {
    foreach ($n in $names) {
        if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) {
            if ($PSCmdlet.ShouldProcess($n, "Unregister")) { Unregister-ScheduledTask -TaskName $n -Confirm:$false }
        }
    }
    return
}

if (-not $PublicHost) { throw "Give -PublicHost (the tunnel hostname, for example ads.example.com)." }
if (-not (Test-Path "$root\.venv\Scripts\openads-reports.exe")) { throw "Run 'uv sync' in $root first." }
if (-not (Test-Path $Cloudflared)) { throw "cloudflared not found at $Cloudflared. Install it: winget install Cloudflare.cloudflared" }
New-Item -ItemType Directory -Force "$root\logs" | Out-Null

$hidden = "`"$root\scripts\run-hidden.vbs`""
$me = "$env:USERDOMAIN\$env:USERNAME"
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited

function New-Settings([string]$Limit) {
    New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Hours $Limit)
}

function Register([string]$Name, [string]$Command, $Trigger, [string]$Description, [int]$LimitHours) {
    if ($Only -and $Name -notin $Only) { return }
    $action = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "$hidden $Command" -WorkingDirectory $root
    if ($PSCmdlet.ShouldProcess($Name, "Register: wscript.exe $hidden $Command")) {
        Register-ScheduledTask -TaskName $Name -Action $action -Trigger $Trigger -Principal $principal `
            -Settings (New-Settings $LimitHours) -Description $Description -Force | Out-Null
    }
}

$logon = New-ScheduledTaskTrigger -AtLogOn -User $me
$daily = New-ScheduledTaskTrigger -Daily -At $PrefetchTime
$snap = New-ScheduledTaskTrigger -Daily -At $SnapshotTime

Register "OpenAds-Server" `
    "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$root\scripts\serve-remote.ps1`" -PublicHost $PublicHost" `
    $logon "OpenAds MCP http server for the Claude connector" 0
Register "OpenAds-Tunnel" `
    "`"$Cloudflared`" tunnel --logfile `"$root\logs\tunnel.log`" run --url http://127.0.0.1:8765 $TunnelName" `
    $logon "Cloudflare tunnel to the OpenAds MCP server" 0
Register "OpenAds-Snapshot" `
    "`"$root\.venv\Scripts\openads-reports.exe`" snapshot --all" `
    $snap "Record today's bids, budgets and states (track_changes) so changes are dated" 1
Register "OpenAds-Prefetch" `
    "`"$root\.venv\Scripts\openads-reports.exe`" fetch --all --refresh" `
    $daily "Ask Amazon to build today's ad reports before the daily report" 2
