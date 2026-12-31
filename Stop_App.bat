@echo off
setlocal EnableExtensions
title Stop ForeignAssetDesk

cd /d "%~dp0"
if "%PORT%"=="" set PORT=8050
if "%FOREIGN_ASSET_DATA_ROOT%"=="" set FOREIGN_ASSET_DATA_ROOT=%~dp0..\ForeignAssetDesk_Data

echo Stopping ForeignAssetDesk on port %PORT%...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$port = [int]'%PORT%';" ^
  "$pidFile = Join-Path '%FOREIGN_ASSET_DATA_ROOT%' 'logs\server.pid';" ^
  "$killed = $false;" ^
  "if (Test-Path $pidFile) {" ^
  "  $p = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim();" ^
  "  if ($p -match '^\d+$') {" ^
  "    $proc = Get-Process -Id ([int]$p) -ErrorAction SilentlyContinue;" ^
  "    if ($proc -and $proc.ProcessName -match '^python') {" ^
  "      Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue;" ^
  "      Write-Host ('Stopped ForeignAssetDesk PID ' + $proc.Id) -ForegroundColor Green;" ^
  "      $killed = $true;" ^
  "    }" ^
  "  }" ^
  "  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue;" ^
  "}" ^
  "$conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue;" ^
  "foreach ($c in $conns) {" ^
  "  $proc = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue;" ^
  "  if ($proc -and $proc.ProcessName -match '^python') {" ^
  "    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue;" ^
  "    Write-Host ('Stopped Python listener on port ' + $port + ' (PID ' + $proc.Id + ')') -ForegroundColor Green;" ^
  "    $killed = $true;" ^
  "  }" ^
  "}" ^
  "if (-not $killed) { Write-Host ('ForeignAssetDesk is not running on port ' + $port + '.') -ForegroundColor Yellow }"

if "%1"=="/quiet" exit /b 0
timeout /t 2 >nul
