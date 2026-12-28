@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Respaldo - The Excellence Collection

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" scripts\backup_project.py --tag manual
) else (
    python scripts\backup_project.py --tag manual
)
echo.
pause
