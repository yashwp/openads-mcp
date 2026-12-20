# Serve OpenAds MCP over http for a Claude custom connector.
# Read-only unless EXECUTION_ENABLED and MCP_ALLOW_REMOTE_WRITES are both true in .env (see the README).
# Run it from anywhere. Needs MCP_TOKEN in .env (32+ characters).
# Sets MCP_TRANSPORT only for this process, so Claude Desktop and Claude Code
# keep starting the server over stdio from the same .env.
#
#   .\scripts\serve-remote.ps1 -PublicHost ads.example.com

param([string]$PublicHost = $env:MCP_PUBLIC_HOST)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$env:MCP_TRANSPORT = "http"
if ($PublicHost) { $env:MCP_PUBLIC_HOST = $PublicHost }
& "$root\.venv\Scripts\python.exe" -m openads.server
exit $LASTEXITCODE
