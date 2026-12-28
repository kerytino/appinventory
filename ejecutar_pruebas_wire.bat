@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Pruebas Integrales TEC-WIRE

echo ==================================================
echo   Ejecutando Pruebas Integrales TEC-WIRE
echo ==================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No se encontro .venv. Ejecuta primero iniciar_servidor.bat
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -c "import openpyxl, tzdata" >nul 2>&1
if errorlevel 1 (
    echo Instalando paquetes nuevos ^(openpyxl, tzdata^)...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

".venv\Scripts\python.exe" -m unittest tests\test_tec_wire.py -v
echo.
pause
