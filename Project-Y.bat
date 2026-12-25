@echo off
title Project Y Launcher
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_project_y.ps1"
if errorlevel 1 (
    echo.
    echo [Project Y] Launch exited with an error.
    pause
)
