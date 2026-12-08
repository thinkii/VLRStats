@echo off
setlocal
REM Genera dist\VCTAnalyzer\VCTAnalyzer.exe (carpeta autocontenida, sin consola).
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY set "PY=python"
if not exist ".venv\Scripts\python.exe" (
    %PY% -m venv .venv || goto :err
)
set "VPY=.venv\Scripts\python.exe"
%VPY% -m pip install -r requirements.txt pyinstaller pytest || goto :err
%VPY% -m pytest tests -q || goto :err
%VPY% -m PyInstaller --noconfirm --clean --windowed --name VCTAnalyzer ^
    --collect-submodules vct_analyzer --collect-all vlrdevapi run.py || goto :err

REM La carpeta build\ solo contiene archivos intermedios (su .exe NO funciona): se borra.
if exist build rmdir /s /q build
if exist VCTAnalyzer.spec del VCTAnalyzer.spec

echo.
echo ==============================================
echo  LISTO. El programa esta en:
echo    %CD%\dist\VCTAnalyzer\VCTAnalyzer.exe
echo  Ejecuta SIEMPRE ese .exe y no lo muevas solo: necesita
echo  la carpeta _internal que hay a su lado. Para moverlo,
echo  copia la carpeta dist\VCTAnalyzer entera.
echo ==============================================
explorer "%CD%\dist\VCTAnalyzer"
goto :end
:err
echo.
echo ALGO HA FALLADO. Revisa el mensaje de arriba.
:end
pause
