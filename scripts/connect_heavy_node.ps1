# Run on the GATEWAY laptop (Raul). Opens an SSH tunnel so Radu's heavy node answers on this laptop's
# http://127.0.0.1:8001 (= AI_SERVER_URL, no .env change), and by default starts the heavy node on his
# laptop in the same session. Its log streams here; Ctrl+C stops the server and closes the tunnel.
#   .\scripts\connect_heavy_node.ps1 -HostName 100.x.y.z -User radu -RepoPath "C:\Users\radu\Seamly"
#   .\scripts\connect_heavy_node.ps1 -HostName 100.x.y.z -User radu -RepoPath "..." -VlmModel 35b  # planner model
#   .\scripts\connect_heavy_node.ps1 -HostName 100.x.y.z -User radu -NoStart    # he runs the server himself
# Check from a second terminal:  Invoke-RestMethod http://127.0.0.1:8001/health
# See docs/CONNECT.md.
param(
    [Parameter(Mandatory = $true)][string]$HostName,
    [Parameter(Mandatory = $true)][string]$User,
    [string]$RepoPath = "",
    [ValidateSet("diffusers", "preview", "auto", "comfyui")][string]$Driver = "diffusers",
    [string]$Python = ".venv\Scripts\python.exe",
    [string]$VlmModel = "",  # part of the LM Studio model id ('35b', 'supergemma4', 'qwen3-vl-8b'); empty = his VLM_MODEL env
    [int]$LocalPort = 8001,
    [switch]$NoStart
)
$ErrorActionPreference = "Stop"

if (Get-NetTCPConnection -State Listen -LocalPort $LocalPort -ErrorAction SilentlyContinue) {
    throw "Port $LocalPort is already in use here (a local preview heavy node?). Stop it, or pass -LocalPort and set AI_SERVER_URL to match."
}
$tunnel = @("-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=3",
            "-L", "${LocalPort}:127.0.0.1:8001", "$User@$HostName")

if ($NoStart) {
    Write-Host "Tunnel: http://127.0.0.1:$LocalPort -> $HostName 127.0.0.1:8001 (Ctrl+C to close)"
    ssh -N @tunnel
} else {
    if (-not $RepoPath) { throw "Pass -RepoPath (the Seamly folder on the heavy node), or -NoStart." }
    # remote side runs in cmd.exe (Windows OpenSSH default shell). The server binds 127.0.0.1 only: reachable
    # through this tunnel, not from the network. `lms server start` is a no-op if LM Studio's server is already up.
    # SSH sessions get only the system PATH: add the user-PATH folders of winget's ffmpeg and LM Studio's `lms`.
    $remote = "set `"PATH=%LOCALAPPDATA%\Microsoft\WinGet\Links;%USERPROFILE%\.lmstudio\bin;%PATH%`" & " +
              "(lms server start >nul 2>&1) & cd /d `"$RepoPath`" && `"$Python`" -u radu_heavy_node_16gb_vram\server.py " +
              "--host 127.0.0.1 --port 8001 --vace-driver $Driver" + $(if ($VlmModel) { " --vlm-model `"$VlmModel`"" } else { "" })
    Write-Host "Starting the heavy node on $HostName ($Driver) and tunnelling it to http://127.0.0.1:$LocalPort ..."
    $ttyArgs = if ([Console]::IsInputRedirected) { @() } else { @("-t") }
    ssh @ttyArgs @tunnel $remote
}
