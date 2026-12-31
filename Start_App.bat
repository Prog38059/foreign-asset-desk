@echo off
setlocal EnableExtensions
title ForeignAssetDesk — Local Office Server

cd /d "%~dp0"
if "%PORT%"=="" set PORT=8050
if "%FOREIGN_ASSET_DATA_ROOT%"=="" set FOREIGN_ASSET_DATA_ROOT=%~dp0..\ForeignAssetDesk_Data

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not on PATH.
    pause
    exit /b 1
)

echo ==============================================================
echo   ForeignAssetDesk  (Standalone On-Premise CA Office Server)
echo ==============================================================
echo.
echo   This PC URL :  http://localhost:%PORT%
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /R /C:"IPv4 Address"') do (
    for /f "tokens=*" %%b in ("%%a") do echo   Office LAN  :  http://%%b:%PORT%
)
echo   Data Folder :  %FOREIGN_ASSET_DATA_ROOT%
echo.
echo   Keep this window OPEN while staff use ForeignAssetDesk.
echo   Press Ctrl+C to stop the server safely.
echo ==============================================================
echo.

start "" cmd /c "timeout /t 2 >nul & start http://localhost:%PORT%"
python -m uvicorn app.main:app --host 0.0.0.0 --port %PORT%

if errorlevel 1 (
    echo.
    echo [ERROR] Server exited unexpectedly. Check if port %PORT% is already in use.
    pause
)
