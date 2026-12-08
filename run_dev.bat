@echo off
setlocal
cd /d "%~dp0"
echo ==============================================
echo  VCT Analyzer - arranque
echo ==============================================

echo.
echo [1/4] Buscando Python...
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo No encuentro Python. Instalalo desde https://www.python.org/downloads/
    echo y marca la casilla "Add python.exe to PATH" en el instalador.
    goto :err
)
%PY% --version || (
    echo "%PY%" no funciona. Si abre la Microsoft Store, es un acceso directo falso:
    echo instala Python desde python.org y desactiva "Alias de ejecucion de aplicaciones"
    echo en Configuracion ^> Aplicaciones ^> Configuracion avanzada de aplicaciones.
    goto :err
)

echo.
echo [2/4] Preparando entorno virtual (.venv)...
if not exist ".venv\Scripts\python.exe" (
    if exist ".venv" rmdir /s /q ".venv"
    %PY% -m venv .venv || goto :err
)

echo.
echo [3/4] Instalando dependencias.
echo       La PRIMERA vez tarda varios minutos (PySide6 pesa unos 200 MB). Es normal.
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :err

echo.
echo [4/4] Abriendo VCT Analyzer...
".venv\Scripts\python.exe" run.py
if errorlevel 1 goto :err
goto :end

:err
echo.
echo ----------------------------------------------
echo  ALGO HA FALLADO. Copia el texto de arriba y mandamelo.
echo ----------------------------------------------

:end
echo.
pause
