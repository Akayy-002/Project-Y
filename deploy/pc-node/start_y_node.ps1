param(
    [string]$BindHost = "0.0.0.0",
    [int]$Port = 4710,
    [string]$ConfigPath = "config.json"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $ConfigPath)) {
    Write-Host "Missing $ConfigPath. Copy config.example.json to config.json and set a real pc_node.token first." -ForegroundColor Yellow
    exit 1
}

Write-Host "Starting Project Y Worker Node for 192.168.29.200:$Port (binding ${BindHost}:$Port)..." -ForegroundColor Cyan
python "$PSScriptRoot\y_node.py" --config "$PSScriptRoot\$ConfigPath" --host $BindHost --port $Port
