# One-time setup on the HEAVY NODE laptop (Radu, 16 GB). Run in an *Administrator* PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\heavy_node_setup.ps1 -GatewayPublicKey "ssh-ed25519 AAAA... seamly-gateway"
# Enables the Windows OpenSSH server and authorizes the gateway laptop's key, so the gateway can start
# radu_heavy_node_16gb_vram/server.py over SSH and reach it through a tunnel. Port 8001 is never opened:
# the server listens on 127.0.0.1 only. See docs/CONNECT.md.
param([Parameter(Mandatory = $true)][string]$GatewayPublicKey)
$ErrorActionPreference = "Stop"

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Run this in an Administrator PowerShell." }
if ($GatewayPublicKey -notmatch '^ssh-(ed25519|rsa) [A-Za-z0-9+/=]+') { throw "GatewayPublicKey must be one 'ssh-ed25519 AAAA...' line." }

# 1. OpenSSH server (installing it also creates the inbound firewall rule for TCP 22)
if ((Get-WindowsCapability -Online -Name "OpenSSH.Server*").State -ne "Installed") {
    Add-WindowsCapability -Online -Name "OpenSSH.Server~~~~0.0.1.0" | Out-Null
}
Set-Service sshd -StartupType Automatic
Start-Service sshd
if (-not (Get-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -DisplayName "OpenSSH Server (sshd)" -Enabled True `
        -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 | Out-Null
}

# 2. Authorize the gateway's key. This account is an administrator (it is running this elevated), and for
#    administrators Windows sshd ignores ~/.ssh/authorized_keys: the key must be in
#    ProgramData\ssh\administrators_authorized_keys, readable only by Administrators + SYSTEM.
$keys = "$env:ProgramData\ssh\administrators_authorized_keys"
if (-not (Test-Path $keys) -or -not (Select-String -Path $keys -SimpleMatch $GatewayPublicKey.Trim() -Quiet)) {
    Add-Content -Path $keys -Value $GatewayPublicKey.Trim() -Encoding ascii
}
icacls $keys /inheritance:r /grant "*S-1-5-32-544:F" /grant "*S-1-5-18:F" | Out-Null

# 3. What the gateway needs to know
Write-Host "`nOpenSSH server: $((Get-Service sshd).Status). Key authorized in $keys" -ForegroundColor Green
Write-Host "Send these to the gateway laptop (Raul):"
Write-Host "  user:     $env:USERNAME"
Write-Host "  repo:     $((Resolve-Path "$PSScriptRoot\..").Path)"
Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254*" } |
    ForEach-Object { Write-Host ("  ip:       {0,-16} ({1})" -f $_.IPAddress, $_.InterfaceAlias) }
Write-Host "Prefer the Tailscale 100.x.y.z address when it is listed: it works on any network."
Write-Host "Before connecting: LM Studio running with qwen/qwen3-vl-8b downloaded; Wan weights per docs/STATUS.md."
