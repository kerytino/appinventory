@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
title APP-INVENTORY - Servidor Local

echo ==================================================
echo   Iniciando APP-INVENTORY (Servidor Local)
echo ==================================================
echo.

set "PY_CMD="

REM 1. Probar comandos en PATH (incluyendo Python 3.12 de Microsoft Store)
for %%C in (python3.12 python3.13 python3.11 python3 python py) do (
    call :try_py "%%C"
)

REM 2. Probar ejecutables de Microsoft Store en WindowsApps
for %%P in (
    "%LOCALAPPDATA%\Microsoft\WindowsApps\python3.12.exe"
    "%LOCALAPPDATA%\Microsoft\WindowsApps\python3.13.exe"
    "%LOCALAPPDATA%\Microsoft\WindowsApps\python3.11.exe"
    "%LOCALAPPDATA%\Microsoft\WindowsApps\python3.exe"
    "%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe"
) do (
    if exist "%%~P" call :try_py "%%~P"
)

for /d %%D in ("%LOCALAPPDATA%\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.*") do (
    if exist "%%~D\python.exe" call :try_py "%%~D\python.exe"
    if exist "%%~D\python3.12.exe" call :try_py "%%~D\python3.12.exe"
)

REM 3. Probar carpetas de instalacion estandar de Windows y Conda
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "C:\Program Files\Python3*" "C:\Python3*") do (
    if exist "%%~D\python.exe" call :try_py "%%~D\python.exe"
)

for %%P in (
    "%USERPROFILE%\anaconda3\python.exe"
    "%USERPROFILE%\miniconda3\python.exe"
    "C:\ProgramData\anaconda3\python.exe"
    "C:\ProgramData\miniconda3\python.exe"
) do (
    if exist "%%~P" call :try_py "%%~P"
)

if "!PY_CMD!"=="" (
    echo [ERROR] No se pudo ejecutar Python automaticamente.
    echo.
    echo Como tienes Python 3.12 desde Microsoft Store, revisa en Windows:
    echo   Configuracion ^> Aplicaciones ^> Configuracion avanzada de aplicaciones ^> Alias de ejecucion de aplicaciones
    echo y activa "python.exe" y "python3.exe" ^(Python 3.12^).
    echo.
    pause
    exit /b 1
)

echo Python detectado: !PY_CMD!
"!PY_CMD!" --version
echo.

REM Crear entorno virtual si no existe
if not exist ".venv\Scripts\python.exe" (
    echo Creando entorno virtual .venv ...
    "!PY_CMD!" -m venv .venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear el entorno virtual .venv
        pause
        exit /b 1
    )
)

REM Instalar dependencias si faltan paquetes
".venv\Scripts\python.exe" -c "import flask, flask_sqlalchemy, apscheduler, dotenv, reportlab, PIL, openpyxl, tzdata" >nul 2>&1
if errorlevel 1 (
    echo Instalando dependencias desde requirements.txt ...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Fallo la instalacion de dependencias.
        pause
        exit /b 1
    )
)

set FLASK_DEBUG=True
echo.
echo Levantando servidor en http://localhost:5000 ...
echo ^(Deja esta ventana abierta mientras trabajas en el navegador^)
echo.
".venv\Scripts\python.exe" app.py

echo.
echo El servidor se detuvo.
pause
exit /b 0

:try_py
if not "!PY_CMD!"=="" exit /b 0
if exist ".py_ok" del /q ".py_ok" >nul 2>&1
"%~1" -c "open('.py_ok','w').close()" >nul 2>&1
if exist ".py_ok" (
    del /q ".py_ok" >nul 2>&1
    set "PY_CMD=%~1"
)
exit /b 0
