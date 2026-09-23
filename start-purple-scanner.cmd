@echo off
setlocal
cd /d "%~dp0"

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_local.ps1" %*
if errorlevel 1 (
    echo.
    echo Purple Scanner failed to start.
    pause
    exit /b 1
)
